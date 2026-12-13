# Avenqra AI / MedLens — End-to-End Synthetic Demonstration Guide

> **Note:** Demonstration accounts and seeded patient records (`PAT-1001` through `PAT-1004`) exist **only** when `AVENQRA_ENV=development` (not in production) and use 100% synthetic data.

## End-to-End Clinical Verification Walkthrough

1. **Start Backend & Portals (Development Mode)**
   - Ensure `.env` has `AVENQRA_ENV=development` and `AVENQRA_SEED_DEMO=true`.
   - Start FastAPI backend: `python -m uvicorn disease_prediction.api.main:app --host 127.0.0.1 --port 8000`
   - Open `http://127.0.0.1:8000/patient` (Patient Portal) and `http://127.0.0.1:8000/hospital` (Hospital & Clinical Portal).

2. **Patient Consent & Report Upload / Extraction**
   - Patient signs in to Patient Health Vault via `/api/patient/login` (`PAT-1001`) to receive a short-lived revocable Bearer token.
   - Grant purpose-specific consent via `POST /api/consent/grant` (`purpose="ai_screening"`).
   - Upload a synthetic CBC / blood test slip (`POST /api/analyzer/extract`). System performs streaming size & magic-byte validation, computes `content_sha256` duplicate hash, extracts structured biomarkers & reference ranges cleanly without fabricating missing values.

3. **Evidence-Based AI & ML Screening (`/api/reports/{report_id}/analyze-ml`)**
   - Triggers ML evaluation on verified complete panels (`REP-2026-001` Anemia CBC, `REP-2026-002` Dengue, `REP-2026-003` Liver, `REP-2026-004` Thyroid).
   - Inspect returned `feature_attributions`, `supporting_findings`, `contradictory_findings`, `calibration_status` (`uncalibrated_raw_classifier_probability`), `clinical_certainty`, and `model_limitations`.
   - Try calling `/api/reports/{incomplete_id}/analyze-ml` on a partial report or `POST /predict/dengue` without platelets/WBC to demonstrate clean `422` / `abstention_triggered: true` behavior.

4. **Doctor-in-the-Loop Verification & Sign-Off (`/api/verifications/*`)**
   - Clinician authenticates (`role="doctor"` / `hospital_admin`).
   - Reviews queued reports on `GET /api/verifications/queue`.
   - Transitions finding via `POST /api/verifications/REP-2026-001/review` (`Under review` -> `Approved` / `Corrected`), adding clinical notes and follow-up test recommendations.
   - Autonomous prescriptions remain explicitly blocked (`autonomous_prescription_blocked: true`).

5. **Patient Receives Clinician-Verified Status, Longitudinal Trends & FHIR Export**
   - Patient views `GET /api/verifications/REP-2026-001` (`patient_visibility_label: "Clinician-Verified"`), longitudinal history (`GET /api/timeline/PAT-1001` and `/api/timeline/PAT-1001/trends`), and standards-compliant R4 export (`GET /api/fhir/Bundle/PAT-1001`).

6. **Hospital Analytics & Isolated Digital Twin Simulation**
   - Hospital admin checks real database metrics at `GET /api/operations/analytics`.
   - Runs capacity stress-test on `POST /api/twin/simulate` (explicitly badged `SIMULATED`, zero mutation to live hospital DB).
