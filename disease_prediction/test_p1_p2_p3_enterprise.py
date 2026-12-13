"""
Comprehensive Automated Verification Suite for P1, P2, and P3 Capabilities:
- P1: Model Registry, Explainability, Honest Uncertainty, Non-Fabrication & Abstention,
      Doctor Verification Lifecycle, Longitudinal Trends, Consent & Audit Hash Chain
- P2: Real Hospital Analytics
- P3: Digital Twin DES Simulation, Grounded WHO/ICMR RAG + Safety Engine, HL7 FHIR R4
"""

import os
import sys
import uuid

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from api import consent_router, database as db, feature_mapper, ml_bridge, security as sec
from api.main import app

client = TestClient(app)


def _staff_hdr(role: str = sec.ROLE_DOCTOR, sid: str = "DOC-TEST-1"):
    tok = sec.generate_signed_token(
        {"sub": sid, "staff_id": sid, "username": sid.lower(), "role": role, "hospital_id": "HOSP-A"}
    )
    return {"Authorization": f"Bearer {tok}"}


def _patient_hdr(pid: str = "PAT-1001"):
    tok = sec.generate_signed_token(
        {"sub": pid, "patient_id": pid, "role": sec.ROLE_PATIENT, "hospital_id": "HOSP-A"}
    )
    return {"Authorization": f"Bearer {tok}"}


# ------------------------------------------------------------------------------
# P1.1 Clinical AI Registry, Non-Fabrication, Explanations & Abstention
# ------------------------------------------------------------------------------

def test_model_registry_honest_calibration_and_liver_limitation():
    resp = client.get("/api/models/registry")
    assert resp.status_code == 200
    reg = resp.json()
    for key in ("anemia", "dengue", "liver", "thyroid", "malaria"):
        assert key in reg["models"]
        assert reg["models"][key]["calibration_status"] == "uncalibrated_raw_classifier_probability"
    assert reg["models"]["liver"]["holdout_metrics"]["specificity"] < 0.25
    assert any("18.18%" in lim for lim in reg["models"]["liver"]["known_limitations"])


def test_feature_mapper_never_fabricates_missing_demographics_and_catches_negative():
    params = [{"parameter": "HGB", "canonical_key": "HGB", "value": 9.2, "unit": "g/dL"}]
    mapped = feature_mapper.map_features_for_model("anemia", params, patient_meta={})
    assert mapped["can_evaluate"] is False
    assert "Age" in mapped["missing_features"]
    assert "Sex" in mapped["missing_features"]

    neg_params = [
        {"parameter": "HGB", "canonical_key": "HGB", "value": -4.0, "unit": "g/dL"},
        {"parameter": "RBC", "canonical_key": "RBC", "value": 4.2},
    ]
    neg_map = feature_mapper.map_features_for_model("anemia", neg_params, patient_meta={"age": 30, "gender": "Female"})
    assert neg_map["can_evaluate"] is False
    assert neg_map["hard_invalid_inputs"]


def test_report_analyze_ml_refuses_incomplete_panel_without_fabrication():
    rep_id = f"REP-INC-{uuid.uuid4().hex[:6].upper()}"
    db.create_report(
        {
            "report_id": rep_id,
            "patient_id": "PAT-1001",
            "test_category": "liver",
            "status": "Finalized",
            "report_data": {"total_bilirubin": {"value": 1.4, "unit": "mg/dL"}},
        }
    )
    resp = client.post(f"/api/reports/{rep_id}/analyze-ml", headers=_staff_hdr())
    assert resp.status_code == 422
    assert "missing" in resp.json()["detail"].lower()


def test_direct_predict_xai_and_dengue_abstention():
    # Complete Anemia sample returns real feature attributions & honest uncalibrated label
    r_an = client.post(
        "/predict/anemia",
        json={
            "Age": 28,
            "Sex": "Female",
            "HGB": 8.4,
            "RBC": 3.7,
            "PCV": 26.5,
            "MCV": 71.0,
            "MCH": 22.0,
            "MCHC": 29.0,
            "RDW": 18.2,
            "TLC": 6.5,
            "PLT /mm3": 210.0,
        },
    )
    assert r_an.status_code == 200
    d_an = r_an.json()
    assert d_an["calibration_status"] == "uncalibrated_raw_classifier_probability"
    assert d_an["feature_attributions"]
    assert d_an["supporting_findings"]

    # Incomplete Dengue sample triggers abstention cleanly
    r_dg = client.post(
        "/predict/dengue",
        json={"age": 25, "gender": "Female", "hemoglobin_g_dl": 13.5, "differential_count": 0, "rbc_count": 0},
    )
    assert r_dg.status_code == 200
    d_dg = r_dg.json()
    assert d_dg["abstention_triggered"] is True
    assert d_dg["risk_level"] == "Uncertain"
    assert set(d_dg["missing_information"]) >= {"wbc_count", "platelet_count"}


# ------------------------------------------------------------------------------
# P1.2 Doctor-in-the-Loop Verification & Report Lifecycle
# ------------------------------------------------------------------------------

def test_verification_queue_and_six_state_clinician_signoff():
    # Unauthenticated & Patient cannot review/approve
    assert client.get("/api/verifications/queue").status_code == 401
    assert client.get("/api/verifications/queue", headers=_patient_hdr("PAT-1001")).status_code == 403
    assert client.post(
        "/api/verifications/REP-2026-001/review",
        json={"workflow_state": "Approved"},
        headers=_patient_hdr("PAT-1001"),
    ).status_code == 403
    assert client.post(
        "/api/verifications/REP-2026-001/review",
        json={"workflow_state": "Approved"},
        headers=_staff_hdr(sec.ROLE_RECEPTIONIST, "REC-1"),
    ).status_code == 403

    doc_hdr = _staff_hdr(sec.ROLE_DOCTOR, "DOC-VER-1")
    q = client.get("/api/verifications/queue", headers=doc_hdr)
    assert q.status_code == 200
    assert q.json()["total"] >= 1

    # Invalid state rejected
    bad = client.post(
        "/api/verifications/REP-2026-001/review",
        json={"workflow_state": "AutoPrescribed"},
        headers=doc_hdr,
    )
    assert bad.status_code == 400

    # Transition Under review -> Approved
    r1 = client.post(
        "/api/verifications/REP-2026-001/review",
        json={"workflow_state": "Under review", "clinical_notes": "Reviewing microcytic CBC profile."},
        headers=doc_hdr,
    )
    assert r1.status_code == 200

    r2 = client.post(
        "/api/verifications/REP-2026-001/review",
        json={
            "workflow_state": "Approved",
            "clinical_notes": "Confirmed iron-deficiency pattern; correlate ferritin.",
            "requested_investigations": ["Serum Ferritin", "Peripheral Blood Smear"],
            "sign_off": True,
        },
        headers=doc_hdr,
    )
    assert r2.status_code == 200
    assert r2.json()["autonomous_prescription_blocked"] is True

    # Patient sees verified status & full audit history without seeing other patient's data
    detail = client.get("/api/verifications/REP-2026-001", headers=_patient_hdr("PAT-1001"))
    assert detail.status_code == 200
    assert detail.json()["patient_visibility_label"] == "Clinician-Verified"
    assert len(detail.json()["version_history"]) >= 2
    assert client.get("/api/verifications/REP-2026-001", headers=_patient_hdr("PAT-1002")).status_code == 403


# ------------------------------------------------------------------------------
# P1.3 Longitudinal Health Timeline, Biomarker Trends & Consent Hash Chain
# ------------------------------------------------------------------------------

def test_longitudinal_timeline_and_biomarker_trends():
    hdr = _patient_hdr("PAT-1001")
    tl = client.get("/api/timeline/PAT-1001", headers=hdr)
    assert tl.status_code == 200
    body = tl.json()
    assert body["arbitrary_health_score_omitted"] is True
    assert any(item.get("information_source") == "documented_clinical" for item in body["timeline"])

    tr = client.get("/api/timeline/PAT-1001/trends", headers=hdr)
    assert tr.status_code == 200
    tbody = tr.json()
    assert tbody["arbitrary_health_score_omitted"] is True
    assert "HGB" in tbody["biomarkers"]
    assert tbody["biomarkers"]["HGB"]["unit_consistent"] is True


def test_consent_lifecycle_dpdp_export_and_hash_chain():
    pat_hdr = _patient_hdr("PAT-1001")
    grant = client.post(
        "/api/consent/grant",
        json={"patient_id": "PAT-1001", "purpose": "ai_screening", "expires_in_days": 30},
        headers=pat_hdr,
    )
    assert grant.status_code == 200
    cid = grant.json()["consent_id"]

    listed = client.get("/api/consent/patient/PAT-1001", headers=pat_hdr)
    assert listed.status_code == 200
    assert "ai_screening" in listed.json()["active_purposes"]

    exp = client.get("/api/consent/export/PAT-1001", headers=pat_hdr)
    assert exp.status_code == 200
    assert exp.json()["patient_profile"]["patient_id"] == "PAT-1001"

    rev = client.post(f"/api/consent/revoke/{cid}", headers=pat_hdr)
    assert rev.status_code == 200

    del_req = client.post(
        "/api/consent/deletion-request",
        json={"patient_id": "PAT-1001", "reason": "Test erasure workflow"},
        headers=pat_hdr,
    )
    assert del_req.status_code == 200
    req_id = del_req.json()["request_id"]

    # Admin processes deletion ticket
    proc = client.post(
        f"/api/consent/deletion-request/{req_id}/process",
        json={"status": "under_review", "resolution_notes": "Statutory retention check initiated"},
        headers=_staff_hdr(sec.ROLE_HOSPITAL_ADMIN, "ADM-1"),
    )
    assert proc.status_code == 200

    audit = client.get("/api/consent/audit/PAT-1001", headers=pat_hdr)
    assert audit.status_code == 200
    assert audit.json()["chain_valid"] is True
    assert audit.json()["patient_entries_count"] >= 4


# ------------------------------------------------------------------------------
# P2/P3 Analytics, Digital Twin, Grounded RAG + Safety, HL7 FHIR R4
# ------------------------------------------------------------------------------

def test_hospital_analytics_and_isolated_digital_twin():
    # Live analytics requires staff role
    assert client.get("/api/operations/analytics").status_code == 401
    assert client.get("/api/operations/analytics", headers=_patient_hdr("PAT-1001")).status_code == 403
    analytics = client.get("/api/operations/analytics", headers=_staff_hdr(sec.ROLE_HOSPITAL_ADMIN, "ADM-1"))
    assert analytics.status_code == 200
    adata = analytics.json()
    assert "patient_volume" in adata
    before_patients = adata["patient_volume"]["registered_patients"]

    # Digital twin isolated simulation
    sim = client.post(
        "/api/twin/simulate",
        json={
            "scenario_name": "OPD Surge Test",
            "horizon_hours": 8,
            "opd_arrivals_per_hour": 24.0,
            "active_doctors": 2,
            "total_beds": 30,
            "initial_occupied_beds": 25,
            "seed": 123,
        },
        headers=_staff_hdr(sec.ROLE_HOSPITAL_ADMIN, "ADM-1"),
    )
    assert sim.status_code == 200
    sdata = sim.json()
    assert sdata["is_simulated"] is True
    assert sdata["modifies_live_operations"] is False
    assert "SIMULATED" in sdata["simulation_disclaimer"]
    assert sdata["projected_outcomes"]["simulated_opd_arrivals"] > 0

    # Verify DB untouched after simulation
    after_patients = client.get("/api/operations/analytics", headers=_staff_hdr(sec.ROLE_HOSPITAL_ADMIN, "ADM-1")).json()["patient_volume"]["registered_patients"]
    assert after_patients == before_patients


def test_grounded_rag_and_clinical_safety_checks():
    hdr = _staff_hdr(sec.ROLE_DOCTOR, "DOC-1")
    hit = client.get("/api/knowledge/retrieve", params={"query": "dengue nsaid platelet"}, headers=hdr)
    assert hit.status_code == 200
    assert hit.json()["evidence_found"] is True
    assert any(c["doc_id"] == "WHO-DENGUE-2009" for c in hit.json()["citations"])

    miss = client.get("/api/knowledge/retrieve", params={"query": "quantum teleportation xqz"}, headers=hdr)
    assert miss.status_code == 200
    assert miss.json()["evidence_found"] is False
    assert "Insufficient" in miss.json()["limitation_notice"]

    safety = client.post(
        "/api/knowledge/safety-check",
        json={
            "medications": ["Amoxicillin", "Ibuprofen", "Diclofenac", "Warfarin", "Aspirin"],
            "allergies": ["Penicillin"],
            "biomarkers": {"HGB": 6.4, "PLATELET_COUNT": 18000},
            "suspected_conditions": ["Dengue"],
        },
        headers=hdr,
    )
    assert safety.status_code == 200
    sbody = safety.json()
    assert sbody["has_critical_alerts"] is True
    cats = {a["category"] for a in sbody["alerts"]}
    assert "ALLERGY_CONFLICT" in cats
    assert "CRITICAL_LAB" in cats
    assert "DUPLICATE_THERAPEUTIC_CLASS" in cats
    assert "DRUG_INTERACTION" in cats
    assert "CLINICAL_CONTRAINDICATION" in cats


def test_fhir_r4_bundle_export_validation_and_abdm_honesty():
    pat_hdr = _patient_hdr("PAT-1001")
    abdm = client.get("/api/fhir/abdm-readiness", headers=pat_hdr)
    assert abdm.status_code == 200
    assert abdm.json()["abdm_live_connected"] is False

    # Ensure PAT-1001 has an outpatient appointment -> exercises Appointment + Encounter + MedicationRequest
    db.register_patient_appointment({
        "patient_id": "PAT-1001",
        "full_name": "Priya Sharma",
        "department": "General Medicine",
        "doctor_name": "Dr. Priya Sharma, MD",
        "reason_for_visit": "Follow-up CBC Review",
    })

    bundle_resp = client.get("/api/fhir/Bundle/PAT-1001", headers=pat_hdr)
    assert bundle_resp.status_code == 200
    bundle = bundle_resp.json()
    assert bundle["resourceType"] == "Bundle"
    rtypes = {e["resource"]["resourceType"] for e in bundle["entry"]}
    for required_rt in ("Patient", "Practitioner", "Organization", "Encounter", "Observation", "DiagnosticReport", "Appointment", "Consent"):
        assert required_rt in rtypes

    val = client.post("/api/fhir/validate", json=bundle, headers=pat_hdr)
    assert val.status_code == 200
    assert val.json()["valid"] is True

    bad = client.post("/api/fhir/validate", json={"resourceType": "Patient"}, headers=pat_hdr)
    assert bad.status_code == 200
    assert bad.json()["valid"] is False
