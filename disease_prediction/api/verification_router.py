"""
Avenqra AI / MedLens — Doctor-in-the-Loop Clinical Verification Router (Phase 5)
Manages AI finding review states, clinician edits/sign-off, audit version history,
and split-screen original vs. extracted parameter verification.
"""

from __future__ import annotations

import json
import secrets
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

try:
    from disease_prediction.api import database as db
    from disease_prediction.api import security as sec
except ImportError:
    try:
        from api import database as db
        from api import security as sec
    except ImportError:
        import database as db
        import security as sec


router = APIRouter(prefix="/api/verifications", tags=["Clinical Verification Workflow"])

VALID_VERIFICATION_STATES: List[str] = [
    "Pending review",
    "Under review",
    "Approved",
    "Corrected",
    "Rejected",
    "Requires additional information",
]


class ClinicalReviewRequest(BaseModel):
    workflow_state: str
    clinical_notes: str = ""
    edited_biomarkers: Optional[Dict[str, Any]] = None
    corrected_summary: Optional[str] = None
    requested_investigations: Optional[List[str]] = None
    sign_off: bool = False


def _patient_status_label(state: str) -> str:
    if state in ("Approved", "Corrected"):
        return "Clinician-Verified"
    if state == "Rejected":
        return "AI Observation Rejected by Clinician"
    if state == "Requires additional information":
        return "Additional Clinical Information Requested"
    return "AI-Generated Draft (Pending Clinician Review)"


@router.get("/queue")
def get_verification_queue(
    state: Optional[str] = Query(None, description="Filter by workflow state"),
    limit: int = Query(50, ge=1, le=200),
    auth: Dict[str, Any] = Depends(sec.require_roles(sec.CLINICAL_AND_OPS_ROLES)),
):
    """Returns laboratory reports and AI findings queued for clinician inspection and sign-off."""
    conn = db.get_db_connection()
    try:
        cur = conn.cursor()
        sql = """
            SELECT r.report_id, r.patient_id, p.name AS patient_name, r.test_category,
                   r.status AS report_status, r.verification_state, r.verified_by,
                   r.content_sha256, r.created_at, r.updated_at, r.report_data
            FROM lab_reports r
            LEFT JOIN patients p ON r.patient_id = p.patient_id
        """
        params: List[Any] = []
        if state:
            sql += " WHERE COALESCE(r.verification_state, 'Pending review') = ?"
            params.append(state)
        sql += " ORDER BY r.updated_at DESC LIMIT ?"
        params.append(limit)
        cur.execute(sql, params)
        rows = [dict(row) for row in cur.fetchall()]
        for row in rows:
            try:
                row["report_data"] = json.loads(row["report_data"]) if isinstance(row.get("report_data"), str) else row.get("report_data", {})
            except Exception:
                row["report_data"] = {}
            wf_state = row.get("verification_state") or "Pending review"
            row["verification_state"] = wf_state
            row["patient_badge"] = _patient_status_label(wf_state)
        return {"total": len(rows), "queue": rows, "valid_states": VALID_VERIFICATION_STATES}
    finally:
        conn.close()


@router.get("/{target_id}")
def get_verification_detail(
    target_id: str,
    auth: Dict[str, Any] = Depends(sec.require_authenticated_user),
):
    """
    Returns side-by-side original extracted data, latest AI predictions,
    clinician corrections, and full immutable verification history for a report.
    """
    report = db.get_report_by_id(target_id)
    if not report:
        raise HTTPException(status_code=404, detail=f"Report '{target_id}' not found.")

    sec.assert_patient_or_staff_access(report["patient_id"], auth)

    conn = db.get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT verification_id, report_id, patient_id, workflow_state, verified_by,
                   reviewer_role, notes, extracted_corrections_json, ai_snapshot_json,
                   created_at, updated_at
            FROM ai_report_verifications
            WHERE report_id = ?
            ORDER BY rowid DESC
            """,
            (target_id,),
        )
        history = []
        for idx_rev, r in enumerate(cur.fetchall()):
            d = dict(r)
            for jf in ("extracted_corrections_json", "ai_snapshot_json"):
                try:
                    d[jf] = json.loads(d[jf]) if d.get(jf) else {}
                except Exception:
                    d[jf] = {}
            history.append(d)

        cur.execute(
            """
            SELECT disease, prediction, confidence, risk_level, model_version, created_at
            FROM ml_predictions
            WHERE report_id = ?
            ORDER BY id DESC LIMIT 10
            """,
            (target_id,),
        )
        ml_preds = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

    current_state = history[0]["workflow_state"] if history else (report.get("verification_state") or "Pending review")
    latest_edits = history[0]["extracted_corrections_json"] if history else {}

    return {
        "target_id": target_id,
        "patient_id": report["patient_id"],
        "workflow_state": current_state,
        "patient_visibility_label": _patient_status_label(current_state),
        "verified_by": history[0]["verified_by"] if history else report.get("verified_by"),
        "original_extracted_data": report.get("report_data", {}),
        "clinician_verified_edits": latest_edits,
        "ml_predictions": ml_preds,
        "version_history": history,
        "autonomous_prescription_blocked": True,
        "disclaimer": "AI outputs are non-autonomous decision-support artifacts requiring qualified physician sign-off.",
    }


@router.post("/{target_id}/review")
def submit_clinical_verification_review(
    target_id: str,
    payload: ClinicalReviewRequest,
    auth: Dict[str, Any] = Depends(sec.require_roles(sec.CLINICAL_VERIFIER_ROLES)),
):
    """
    Allows an attending doctor/clinical verifier to inspect AI evidence, edit extracted
    biomarkers or summary text, request follow-up tests, or sign off across canonical workflow states.
    Never issues autonomous prescriptions or treatment orders.
    """
    if payload.workflow_state not in VALID_VERIFICATION_STATES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid workflow_state. Must be one of: {', '.join(VALID_VERIFICATION_STATES)}",
        )

    report = db.get_report_by_id(target_id)
    if not report:
        raise HTTPException(status_code=404, detail=f"Report '{target_id}' not found.")

    verifier_id = str(auth.get("staff_id") or auth.get("username") or auth.get("sub") or "clinician")
    verifier_role = sec.normalize_role(auth.get("role"))
    now = datetime.now().isoformat()

    conn = db.get_db_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.cursor()
        cur.execute(
            "SELECT COUNT(*) AS cnt FROM ai_report_verifications WHERE report_id = ?",
            (target_id,),
        )
        next_ver = int(cur.fetchone()["cnt"] or 0) + 1

        edits_payload = {
            "edited_biomarkers": payload.edited_biomarkers or {},
            "corrected_summary": payload.corrected_summary,
            "requested_investigations": payload.requested_investigations or [],
            "version": next_ver,
            "signed_off": bool(payload.sign_off or payload.workflow_state in ("Approved", "Corrected")),
        }
        ver_id = f"VER-{datetime.now().strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(3).upper()}"
        signed_at = now if edits_payload["signed_off"] else None

        cur.execute(
            """
            INSERT INTO ai_report_verifications (
                verification_id, report_id, patient_id, workflow_state,
                verified_by, reviewer_role, notes,
                extracted_corrections_json, ai_snapshot_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ver_id,
                target_id,
                report["patient_id"],
                payload.workflow_state,
                verifier_id,
                verifier_role,
                payload.clinical_notes,
                json.dumps(edits_payload),
                json.dumps(report.get("report_data", {})),
                now,
                now,
            ),
        )

        cur.execute(
            "UPDATE lab_reports SET verification_state = ?, verified_by = ?, doctor_remarks = ?, updated_at = ? WHERE report_id = ?",
            (
                payload.workflow_state,
                verifier_id,
                payload.clinical_notes or report.get("doctor_remarks", ""),
                now,
                target_id,
            ),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    return {
        "status": "recorded",
        "verification_id": ver_id,
        "target_id": target_id,
        "patient_id": report["patient_id"],
        "workflow_state": payload.workflow_state,
        "patient_visibility_label": _patient_status_label(payload.workflow_state),
        "version": next_ver,
        "verified_by": verifier_id,
        "signed_at": signed_at,
        "autonomous_prescription_blocked": True,
    }
