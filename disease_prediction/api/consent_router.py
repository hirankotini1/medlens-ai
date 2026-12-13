"""
Avenqra AI / MedLens — Patient Consent, DPDP Privacy & Tamper-Evident Audit Router (Phase 6)
Aligned strictly with database.py schemas (`consent_records`, `consent_audit_log`, `data_deletion_requests`).
"""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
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


router = APIRouter(prefix="/api/consent", tags=["Patient Consent & Governance"])

ALLOWED_PURPOSES = {
    "clinical_care",
    "ai_screening",
    "teleconsult",
    "research_deidentified",
    "abha_exchange",
}


class ConsentGrantRequest(BaseModel):
    patient_id: str
    purpose: str
    authorized_provider: Optional[str] = "hospital_clinical_team"
    scope: str = "reports,timeline,prescriptions"
    expires_in_days: int = 30
    consent_version: str = "dpdp-v1.0"


class DeletionRequestCreate(BaseModel):
    patient_id: str
    reason: str = "Patient requested erasure under DPDP Act right to erasure"


class DeletionProcessRequest(BaseModel):
    status: str  # under_review | approved_anonymized | rejected
    resolution_notes: str = ""


def append_tamper_evident_audit(
    conn: Any,
    patient_id: str,
    actor_id: str,
    actor_role: str,
    action: str,
    resource_type: str,
    resource_id: Optional[str] = None,
    purpose: str = "governance",
) -> str:
    """Appends an immutable SHA-256 hash-chained audit entry without storing PHI body text."""
    cur = conn.cursor()
    cur.execute("SELECT record_hash FROM consent_audit_log ORDER BY rowid DESC LIMIT 1")
    prev_row = cur.fetchone()
    prev_hash = prev_row["record_hash"] if prev_row else ("0" * 64)
    now = datetime.now().isoformat()
    audit_id = f"AUD-{datetime.now().strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(4).upper()}"
    res_id_val = resource_id or ""

    material = json.dumps(
        {
            "audit_id": audit_id,
            "patient_id": patient_id,
            "actor_id": actor_id,
            "actor_role": actor_role,
            "action": action,
            "resource_type": resource_type,
            "resource_id": res_id_val,
            "purpose": purpose,
            "prev_hash": prev_hash,
            "created_at": now,
        },
        sort_keys=True,
    )
    record_hash = hashlib.sha256(material.encode("utf-8")).hexdigest()

    cur.execute(
        """
        INSERT INTO consent_audit_log (
            audit_id, actor_id, actor_role, patient_id,
            resource_type, resource_id, action, purpose,
            prev_hash, record_hash, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            audit_id,
            actor_id,
            actor_role,
            patient_id,
            resource_type,
            res_id_val,
            action,
            purpose,
            prev_hash,
            record_hash,
            now,
        ),
    )
    return record_hash


def verify_audit_chain(patient_id: Optional[str] = None) -> Dict[str, Any]:
    """Verifies SHA-256 prev_hash -> record_hash linkage across the audit log."""
    conn = db.get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT audit_id, actor_id, actor_role, patient_id, resource_type,
                   resource_id, action, purpose, prev_hash, record_hash, created_at
            FROM consent_audit_log
            ORDER BY rowid ASC
            """
        )
        rows = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

    expected_prev = "0" * 64
    valid = True
    broken_at = None
    patient_entries = []

    for row in rows:
        if row["prev_hash"] != expected_prev:
            valid = False
            broken_at = row["audit_id"]
            break
        material = json.dumps(
            {
                "audit_id": row["audit_id"],
                "patient_id": row["patient_id"],
                "actor_id": row["actor_id"],
                "actor_role": row["actor_role"],
                "action": row["action"],
                "resource_type": row["resource_type"],
                "resource_id": row["resource_id"] or "",
                "purpose": row["purpose"] or "governance",
                "prev_hash": row["prev_hash"],
                "created_at": row["created_at"],
            },
            sort_keys=True,
        )
        recomputed = hashlib.sha256(material.encode("utf-8")).hexdigest()
        if recomputed != row["record_hash"]:
            valid = False
            broken_at = row["audit_id"]
            break
        expected_prev = row["record_hash"]
        if patient_id is None or row["patient_id"] == patient_id:
            patient_entries.append(row)

    return {
        "chain_valid": valid,
        "broken_at_audit_id": broken_at,
        "total_chain_entries": len(rows),
        "patient_entries_count": len(patient_entries),
        "entries": list(reversed(patient_entries)),
    }


@router.post("/grant")
def grant_patient_consent(
    req: ConsentGrantRequest,
    auth: Dict[str, Any] = Depends(sec.require_authenticated_user),
):
    """Records purpose-specific, time-limited patient consent with hash-chained audit logging."""
    sec.assert_patient_or_staff_access(req.patient_id, auth)
    purpose = req.purpose.strip().lower()
    if purpose not in ALLOWED_PURPOSES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported consent purpose '{purpose}'. Allowed: {', '.join(sorted(ALLOWED_PURPOSES))}",
        )

    days = max(1, min(int(req.expires_in_days or 30), 365))
    now_dt = datetime.now()
    now = now_dt.isoformat()
    expires_at = (now_dt + timedelta(days=days)).isoformat()
    consent_id = f"CONS-{now_dt.strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(3).upper()}"
    actor_id = str(auth.get("staff_id") or auth.get("patient_id") or auth.get("sub") or req.patient_id)
    actor_role = sec.normalize_role(auth.get("role"))
    grantee = req.authorized_provider or "hospital_clinical_team"

    conn = db.get_db_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO consent_records (
                consent_id, patient_id, grantee_role, purpose,
                scope, status, expires_at, granted_at
            ) VALUES (?, ?, ?, ?, ?, 'active', ?, ?)
            """,
            (
                consent_id,
                req.patient_id,
                grantee,
                purpose,
                req.scope,
                expires_at,
                now,
            ),
        )
        entry_hash = append_tamper_evident_audit(
            conn,
            patient_id=req.patient_id,
            actor_id=actor_id,
            actor_role=actor_role,
            action="CONSENT_GRANTED",
            resource_type="consent",
            resource_id=consent_id,
            purpose=purpose,
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    return {
        "status": "active",
        "consent_id": consent_id,
        "patient_id": req.patient_id,
        "purpose": purpose,
        "authorized_provider": grantee,
        "expires_at": expires_at,
        "audit_entry_hash": entry_hash,
    }


@router.post("/revoke/{consent_id}")
def revoke_patient_consent(
    consent_id: str,
    auth: Dict[str, Any] = Depends(sec.require_authenticated_user),
):
    """Revokes an active consent artifact immediately and records hash-chained revocation."""
    conn = db.get_db_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.cursor()
        cur.execute("SELECT * FROM consent_records WHERE consent_id = ?", (consent_id,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"Consent '{consent_id}' not found.")
        rec = dict(row)
        sec.assert_patient_or_staff_access(rec["patient_id"], auth)

        now = datetime.now().isoformat()
        cur.execute(
            "UPDATE consent_records SET status = 'revoked', revoked_at = ? WHERE consent_id = ?",
            (now, consent_id),
        )
        actor_id = str(auth.get("staff_id") or auth.get("patient_id") or auth.get("sub") or rec["patient_id"])
        actor_role = sec.normalize_role(auth.get("role"))
        entry_hash = append_tamper_evident_audit(
            conn,
            patient_id=rec["patient_id"],
            actor_id=actor_id,
            actor_role=actor_role,
            action="CONSENT_REVOKED",
            resource_type="consent",
            resource_id=consent_id,
            purpose=rec.get("purpose", "governance"),
        )
        conn.commit()
    except HTTPException:
        conn.rollback()
        raise
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    return {
        "status": "revoked",
        "consent_id": consent_id,
        "patient_id": rec["patient_id"],
        "revoked_at": now,
        "audit_entry_hash": entry_hash,
    }


@router.get("/patient/{patient_id}")
def list_patient_consents(
    patient_id: str,
    auth: Dict[str, Any] = Depends(sec.require_authenticated_user),
):
    """Lists active, expired, and revoked consents for a patient."""
    sec.assert_patient_or_staff_access(patient_id, auth)
    now_iso = datetime.now().isoformat()
    conn = db.get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT * FROM consent_records WHERE patient_id = ? ORDER BY rowid DESC",
            (patient_id,),
        )
        items = []
        active_purposes = set()
        for r in cur.fetchall():
            d = dict(r)
            st = str(d.get("status", "")).lower()
            if st == "active" and d.get("expires_at") and d["expires_at"] < now_iso:
                st = "expired"
            d["status"] = st
            d["authorized_provider"] = d.get("grantee_role")
            if st == "active":
                active_purposes.add(d["purpose"])
            items.append(d)
    finally:
        conn.close()

    return {
        "patient_id": patient_id,
        "consents": items,
        "active_purposes": sorted(active_purposes),
        "governance_note": "Designed with DPDP Act 2023 and ABDM consent artifact principles; formal legal/ABDM sandbox certification requires independent accreditation.",
    }


@router.get("/audit/{patient_id}")
def get_consent_audit_history(
    patient_id: str,
    auth: Dict[str, Any] = Depends(sec.require_authenticated_user),
):
    """Returns tamper-evident hash-chained access/consent history for the patient."""
    sec.assert_patient_or_staff_access(patient_id, auth, {sec.ROLE_SUPER_ADMIN, sec.ROLE_HOSPITAL_ADMIN, sec.ROLE_DOCTOR})
    chain = verify_audit_chain(patient_id=patient_id)
    return {
        "patient_id": patient_id,
        **chain,
    }


@router.get("/export/{patient_id}")
def export_patient_dpdp_bundle(
    patient_id: str,
    auth: Dict[str, Any] = Depends(sec.require_authenticated_user),
):
    """Generates a patient-accessible DPDP data portability bundle while logging access in the audit chain."""
    sec.assert_patient_or_staff_access(patient_id, auth, {sec.ROLE_SUPER_ADMIN, sec.ROLE_HOSPITAL_ADMIN, sec.ROLE_DOCTOR})
    patient = db.get_patient_by_id(patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail=f"Patient '{patient_id}' not found.")

    reports = db.get_reports_by_patient(patient_id)
    appointments = db.list_patient_appointments(patient_id=patient_id)
    issues = db.get_reported_issues(patient_id=patient_id)
    prescriptions = db.list_patient_prescriptions(patient_id=patient_id)

    conn = db.get_db_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.cursor()
        cur.execute("SELECT * FROM consent_records WHERE patient_id = ? ORDER BY rowid DESC", (patient_id,))
        consents = [dict(r) for r in cur.fetchall()]
        append_tamper_evident_audit(
            conn,
            patient_id=patient_id,
            actor_id=str(auth.get("staff_id") or auth.get("patient_id") or auth.get("sub")),
            actor_role=sec.normalize_role(auth.get("role")),
            action="DATA_EXPORT",
            resource_type="patient_bundle",
            resource_id=patient_id,
            purpose="dpdp_data_portability",
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "export_generated_at": datetime.now().isoformat(),
        "patient_profile": {k: v for k, v in patient.items() if k not in ("pin_hash", "access_pin", "access_pin_hash")},
        "documented_clinical_records": {
            "appointments": appointments,
            "lab_reports": reports,
            "prescriptions": prescriptions,
        },
        "patient_reported_information": {
            "reported_issues": issues,
        },
        "consents": consents,
    }


@router.post("/deletion-request")
def create_data_deletion_request(
    req: DeletionRequestCreate,
    auth: Dict[str, Any] = Depends(sec.require_authenticated_user),
):
    """Submits a DPDP erasure/deletion workflow request for review."""
    sec.assert_patient_or_staff_access(req.patient_id, auth)
    now = datetime.now().isoformat()
    req_id = f"DEL-{datetime.now().strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(3).upper()}"
    conn = db.get_db_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO data_deletion_requests (request_id, patient_id, reason, status, requested_at)
            VALUES (?, ?, ?, 'pending_review', ?)
            """,
            (req_id, req.patient_id, req.reason, now),
        )
        append_tamper_evident_audit(
            conn,
            patient_id=req.patient_id,
            actor_id=str(auth.get("staff_id") or auth.get("patient_id") or auth.get("sub")),
            actor_role=sec.normalize_role(auth.get("role")),
            action="DELETION_REQUESTED",
            resource_type="patient_data",
            resource_id=req_id,
            purpose="dpdp_erasure",
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    return {"status": "pending_review", "request_id": req_id, "patient_id": req.patient_id, "requested_at": now}


@router.post("/deletion-request/{request_id}/process")
def process_data_deletion_request(
    request_id: str,
    req: DeletionProcessRequest,
    auth: Dict[str, Any] = Depends(sec.require_roles(sec.DESTRUCTIVE_ADMIN_ROLES)),
):
    """Admin workflow transition for pending data deletion requests."""
    if req.status not in ("under_review", "approved_anonymized", "rejected"):
        raise HTTPException(status_code=400, detail="Invalid status.")

    now = datetime.now().isoformat()
    conn = db.get_db_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.cursor()
        cur.execute("SELECT * FROM data_deletion_requests WHERE request_id = ?", (request_id,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"Deletion request '{request_id}' not found.")
        rec = dict(row)
        actor_id = str(auth.get("staff_id") or auth.get("sub") or "admin")
        cur.execute(
            "UPDATE data_deletion_requests SET status = ?, processed_at = ? WHERE request_id = ?",
            (req.status, now, request_id),
        )
        append_tamper_evident_audit(
            conn,
            patient_id=rec["patient_id"],
            actor_id=actor_id,
            actor_role=sec.normalize_role(auth.get("role")),
            action=f"DELETION_{req.status.upper()}",
            resource_type="patient_data",
            resource_id=request_id,
            purpose="dpdp_erasure",
        )
        conn.commit()
    except HTTPException:
        conn.rollback()
        raise
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    return {"status": req.status, "request_id": request_id, "resolved_by": actor_id, "processed_at": now}
