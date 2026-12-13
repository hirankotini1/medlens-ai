"""
Avenqra AI / MedLens — HL7 FHIR R4 Interoperability & ABDM Readiness Router (Phase 12)
Maps database entities to HL7 FHIR R4 resources:
  Patient, Practitioner, Organization, Encounter, Observation, DiagnosticReport,
  MedicationRequest, Condition, Appointment, Consent.
Documents ABDM/ABHA integration hooks transparently without fabricating live credentials.
"""

from __future__ import annotations

from datetime import datetime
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


router = APIRouter(prefix="/api/fhir", tags=["HL7 FHIR R4 Interoperability"])

SUPPORTED_FHIR_RESOURCES: List[str] = [
    "Patient",
    "Practitioner",
    "Organization",
    "Encounter",
    "Observation",
    "DiagnosticReport",
    "MedicationRequest",
    "Condition",
    "Appointment",
    "Consent",
]


def _fhir_gender(raw: Optional[str]) -> str:
    g = str(raw or "").strip().lower()
    if g.startswith("m"):
        return "male"
    if g.startswith("f"):
        return "female"
    if g:
        return "other"
    return "unknown"


def build_patient_fhir_bundle(patient_id: str) -> Dict[str, Any]:
    """Constructs an HL7 FHIR R4 Bundle spanning all 10 clinical & administrative resource types."""
    patient = db.get_patient_by_id(patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail=f"Patient '{patient_id}' not found.")

    entries: List[Dict[str, Any]] = []

    def add_res(resource: Dict[str, Any]) -> None:
        rid = resource.get("id", f"res-{len(entries) + 1}")
        entries.append({"fullUrl": f"urn:uuid:{resource['resourceType']}-{rid}", "resource": resource})

    # 1. Organization
    add_res(
        {
            "resourceType": "Organization",
            "id": "org-avenqra-clinical",
            "active": True,
            "name": "Avenqra Clinical Partner Facility",
            "type": [{"text": "Healthcare Provider"}],
        }
    )

    # 2. Practitioner
    add_res(
        {
            "resourceType": "Practitioner",
            "id": "prac-attending-default",
            "active": True,
            "name": [{"text": "Attending Physician"}],
        }
    )

    # 3. Patient
    add_res(
        {
            "resourceType": "Patient",
            "id": patient_id,
            "identifier": [{"system": "urn:avenqra:patient-id", "value": patient_id}],
            "active": True,
            "name": [{"text": patient.get("name", "Patient")}],
            "gender": _fhir_gender(patient.get("gender")),
            "managingOrganization": {"reference": "Organization/org-avenqra-clinical"},
        }
    )

    # 4 & 5. Appointments & Encounters (from appointments, teleconsult sessions & clinical cases)
    appts = db.list_patient_appointments(patient_id=patient_id)
    for idx, apt in enumerate(appts[:20]):
        aid = str(apt.get("appointment_id") or f"APT-{idx + 1}")
        fhir_status = {
            "completed": "fulfilled",
            "cancelled": "cancelled",
            "in_consultation": "arrived",
        }.get(str(apt.get("status", "")).lower(), "booked")

        add_res(
            {
                "resourceType": "Appointment",
                "id": aid,
                "status": fhir_status,
                "description": f"{apt.get('department', 'OPD')} — {apt.get('reason_for_visit', 'Outpatient visit')}",
                "participant": [
                    {"actor": {"reference": f"Patient/{patient_id}"}, "status": "accepted"},
                    {"actor": {"reference": "Practitioner/prac-attending-default", "display": apt.get("doctor_name", "Clinician")}, "status": "accepted"},
                ],
            }
        )
        add_res(
            {
                "resourceType": "Encounter",
                "id": f"enc-{aid}",
                "status": "finished" if fhir_status == "fulfilled" else "in-progress",
                "class": {"system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": "AMB", "display": "ambulatory"},
                "subject": {"reference": f"Patient/{patient_id}"},
                "appointment": [{"reference": f"Appointment/{aid}"}],
            }
        )

    for sess in db.list_teleconsult_sessions(patient_id=patient_id, limit=10):
        sid = str(sess.get("session_id") or "TC-1")
        add_res(
            {
                "resourceType": "Encounter",
                "id": f"enc-{sid}",
                "status": "finished" if str(sess.get("status", "")).lower() in ("completed", "saved") else "in-progress",
                "class": {"system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": "VR", "display": "virtual"},
                "subject": {"reference": f"Patient/{patient_id}"},
            }
        )

    # 6 & 7. Observations & DiagnosticReports
    reports = db.get_reports_by_patient(patient_id)
    for rep in reports[:20]:
        rep_id = str(rep.get("report_id"))
        rdata = rep.get("report_data", {})
        if not isinstance(rdata, dict):
            rdata = {}
        obs_refs: List[Dict[str, str]] = []
        for k, v in rdata.items():
            if str(k).lower() in ("age", "sex", "gender", "patient_age", "patient_gender"):
                continue
            raw_val = v.get("value", v) if isinstance(v, dict) else v
            unit = str(v.get("unit", "")) if isinstance(v, dict) else ""
            obs_id = f"obs-{rep_id}-{abs(hash(str(k))) % 100000}"
            obs_res: Dict[str, Any] = {
                "resourceType": "Observation",
                "id": obs_id,
                "status": "final" if str(rep.get("verification_state", "")).lower() in ("approved", "corrected") else "preliminary",
                "code": {"text": str(k)},
                "subject": {"reference": f"Patient/{patient_id}"},
            }
            if isinstance(raw_val, (int, float)):
                obs_res["valueQuantity"] = {"value": raw_val, "unit": unit}
            else:
                obs_res["valueString"] = str(raw_val)
            add_res(obs_res)
            obs_refs.append({"reference": f"Observation/{obs_id}"})

        add_res(
            {
                "resourceType": "DiagnosticReport",
                "id": f"dr-{rep_id}",
                "status": "final" if str(rep.get("verification_state", "")).lower() in ("approved", "corrected") else "preliminary",
                "code": {"text": str(rep.get("test_category", "Laboratory Panel"))},
                "subject": {"reference": f"Patient/{patient_id}"},
                "issued": str(rep.get("created_at") or datetime.now().isoformat()),
                "result": obs_refs,
                "conclusion": str(rep.get("doctor_remarks") or "AI-assisted screening draft — verify with clinician."),
            }
        )

    # 8. MedicationRequests
    rxs = db.list_patient_prescriptions(patient_id=patient_id)
    for rx in rxs[:20]:
        rx_id = str(rx.get("rx_id") or rx.get("prescription_id") or "RX-1")
        meds = rx.get("medicines") or rx.get("medications") or []
        if not isinstance(meds, list):
            meds = []
        med_text = ", ".join(str(m.get("name", m) if isinstance(m, dict) else m) for m in meds) or "Prescribed regimen"
        add_res(
            {
                "resourceType": "MedicationRequest",
                "id": f"medreq-{rx_id}",
                "status": "active",
                "intent": "order",
                "medicationCodeableConcept": {"text": med_text},
                "subject": {"reference": f"Patient/{patient_id}"},
                "requester": {"reference": "Practitioner/prac-attending-default", "display": rx.get("doctor_name", "Attending Doctor")},
            }
        )

    # 9. Conditions (from patient-reported issues / clinician notes — labeled unconfirmed if patient-reported)
    issues = db.get_reported_issues(patient_id=patient_id)
    for iss in issues[:15]:
        iid = str(iss.get("id") or "ISS-1")
        add_res(
            {
                "resourceType": "Condition",
                "id": f"cond-{iid}",
                "clinicalStatus": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/condition-clinical", "code": "active"}]},
                "verificationStatus": {
                    "coding": [
                        {
                            "system": "http://terminology.hl7.org/CodeSystem/condition-ver-status",
                            "code": "confirmed" if iss.get("status") == "resolved" else "unconfirmed",
                        }
                    ]
                },
                "code": {"text": str(iss.get("symptoms", "Patient-reported complaint"))[:200]},
                "subject": {"reference": f"Patient/{patient_id}"},
            }
        )

    # 10. Consent
    conn = db.get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT * FROM consent_records WHERE patient_id = ? ORDER BY rowid DESC LIMIT 20", (patient_id,))
        for crow in cur.fetchall():
            cdict = dict(crow)
            add_res(
                {
                    "resourceType": "Consent",
                    "id": str(cdict["consent_id"]),
                    "status": "active" if cdict.get("status") == "active" else "inactive",
                    "scope": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/consentscope", "code": "patient-privacy"}]},
                    "category": [{"text": str(cdict.get("purpose", "clinical_care"))}],
                    "patient": {"reference": f"Patient/{patient_id}"},
                    "dateTime": str(cdict.get("granted_at") or datetime.now().isoformat()),
                }
            )
    finally:
        conn.close()

    return {
        "resourceType": "Bundle",
        "id": f"avenqra-bundle-{patient_id}",
        "type": "collection",
        "timestamp": datetime.now().isoformat(),
        "total": len(entries),
        "entry": entries,
    }


def validate_fhir_resource(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Validates HL7 FHIR R4 Bundle or single Resource structural conformance."""
    errors: List[str] = []
    rt = payload.get("resourceType")
    if not rt:
        errors.append("Missing required top-level field 'resourceType'.")
        return {"valid": False, "errors": errors, "checked_resources": 0}

    required_by_type = {
        "Patient": ["id"],
        "Practitioner": ["id"],
        "Organization": ["id", "name"],
        "Encounter": ["id", "status", "class", "subject"],
        "Observation": ["id", "status", "code", "subject"],
        "DiagnosticReport": ["id", "status", "code", "subject"],
        "MedicationRequest": ["id", "status", "intent", "subject"],
        "Condition": ["id", "code", "subject"],
        "Appointment": ["id", "status", "participant"],
        "Consent": ["id", "status", "scope", "patient"],
    }

    if rt == "Bundle":
        entries = payload.get("entry")
        if not isinstance(entries, list):
            errors.append("Bundle requires an 'entry' list.")
            return {"valid": False, "errors": errors, "checked_resources": 0}
        checked = 0
        for idx, item in enumerate(entries):
            res = item.get("resource") if isinstance(item, dict) else None
            if not isinstance(res, dict):
                errors.append(f"entry[{idx}] missing resource object.")
                continue
            r_type = res.get("resourceType")
            if r_type not in required_by_type:
                errors.append(f"entry[{idx}] unsupported resourceType '{r_type}'.")
                continue
            checked += 1
            for req_field in required_by_type[r_type]:
                if not res.get(req_field):
                    errors.append(f"entry[{idx}] ({r_type}) missing required field '{req_field}'.")
        return {"valid": len(errors) == 0, "errors": errors, "checked_resources": checked}

    if rt not in required_by_type:
        errors.append(f"Unsupported resourceType '{rt}'. Supported: {', '.join(SUPPORTED_FHIR_RESOURCES)}")
    else:
        for req_field in required_by_type[rt]:
            if not payload.get(req_field):
                errors.append(f"{rt} missing required field '{req_field}'.")
    return {"valid": len(errors) == 0, "errors": errors, "checked_resources": 1}


@router.get("/abdm-readiness")
def get_abdm_readiness_status(
    auth: Dict[str, Any] = Depends(sec.require_authenticated_user),
):
    """Documents HL7 FHIR R4 & ABDM architectural hooks transparently without simulating live NHA connection."""
    return {
        "fhir_version": "R4",
        "supported_resources": SUPPORTED_FHIR_RESOURCES,
        "abdm_architecture_ready": True,
        "abdm_live_connected": False,
        "note": "Live ABDM / NHA gateway sandbox credentials are not configured; no simulated ABHA IDs are generated.",
    }


@router.get("/Bundle/{patient_id}")
def export_patient_fhir_bundle(
    patient_id: str,
    auth: Dict[str, Any] = Depends(sec.require_authenticated_user),
):
    """Exports the patient's longitudinal record as an HL7 FHIR R4 Bundle."""
    sec.assert_patient_or_staff_access(patient_id, auth, {sec.ROLE_SUPER_ADMIN, sec.ROLE_HOSPITAL_ADMIN, sec.ROLE_DOCTOR, sec.ROLE_NURSE})
    return build_patient_fhir_bundle(patient_id)


@router.post("/validate")
def validate_fhir_payload(
    payload: Dict[str, Any],
    auth: Dict[str, Any] = Depends(sec.require_authenticated_user),
):
    """Validates an HL7 FHIR R4 Resource or Bundle payload schema."""
    return validate_fhir_resource(payload)
