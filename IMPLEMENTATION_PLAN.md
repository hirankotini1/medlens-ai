# Phased Implementation Plan (`IMPLEMENTATION_PLAN.md`)

---

## P0 — Critical Security, Privacy & Stability (Must Pass Before P1+)
1. Create centralized `security.py` module:
   - Eliminate all hardcoded secrets (`PATHOLOGY_SECRET_KEY`, `JWT_SECRET_KEY`, `SMS_GATEWAY_TOKEN_SECRET`, `HOSPITAL_PORTAL_PASSWORD`, `SUPABASE_DB_PASSWORD`) and fail securely in `AVENQRA_ENV=production`.
   - Remove staff demo backdoors (`Staff@2026`, `admin123`) from `supabase_client.py` authentication bypass; remove predictable `PIN-<digits>` fallback overwrite in `database.py`; disable auto-adoption in `sms_gateway.py`.
   - Upgrade tokens to carry `jti` + revocation store (`POST /api/auth/logout`) and reject `hospital_gate` tokens on patient/clinical APIs.
   - Standardize 8-role RBAC dependencies (`super_admin`, `hospital_admin`, `doctor`, `nurse`, `lab_technician`, `pharmacist`, `receptionist`, `patient`).
2. Lock down unauthenticated PII/mutation endpoints:
   - Restrict `GET /api/patients/public` (disabled in production or requires staff auth; never expose plaintext `access_pin` or contact PII publicly).
   - Protect `GET/POST /api/operations/*`, `GET /api/appointments`, `PATCH /api/appointments/{id}/status`, `GET/POST /api/prescriptions`, `GET/POST /api/teleconsult/sessions`, `POST /api/opd/walk-in`/`call-next`, `/api/cases/*`, `/api/voice/*` with backend authorization & ownership.
   - Hash `patient_appointments.access_pin`; stop `POST /api/appointments/register` from overwriting existing patient accounts.
   - Make `GET /api/opd/queue` strictly privacy-safe (anonymous token codes + room + wait status only for public waiting room display).
   - Enforce Twilio webhook verification on `/api/whatsapp/webhook`, magic-byte + streaming upload limits, strict CORS `ALLOWED_ORIGINS`, security headers (CSP + `Cache-Control: no-store`), PII log redaction, and safe rate limiting on portal-unlock/PIN-retrieve/symptoms.
3. Align frontend portals (`app.js`, `hospital_website/`, `patient_website/`) cleanly so authenticated hospital/patient workflows pass Bearer tokens seamlessly while preserving UX.
4. Build comprehensive P0 security regression tests (`test_p0_security_regression.py`).

## P1 — Core Clinical AI, Report Verification, Longitudinal Records & Consent
1. **Clinical AI Engine (`ml_bridge.py`, `feature_mapper.py`, `main.py`, `models/model_registry.json`)**:
   - Remove all feature fabrication in `/api/reports/{id}/analyze-ml` and `/predict/*` — trigger explicit abstention (`ABSTAINED / INSUFFICIENT DATA`) when required labs or demographics are absent.
   - Fix silent `age=30`, `gender="Female"`, and magnitude unit-guessing without unit metadata (`feature_mapper.py`).
   - Distinguish raw model probability vs calibrated probability/uncertainty bounds honestly; expose sensitivity/specificity/Brier/ROC-AUC metrics, limitations (explicitly flagging Liver ILPD 18.2% specificity), feature attributions (tree/linear contributions or perturbation SHAP fallback), and model version from `model_registry.json`.
2. **Medical Report Analysis & Prompt-Injection Defense**:
   - Add content SHA-256 duplicate report detection, unit normalization traceability, source-page references, deterministic clinical safety checks, and prompt-injection neutralization framing for uploaded document text.
   - Add split-screen extracted-vs-original verification workflow in UI + doctor correction/approval API (`Pending review`, `Under review`, `Approved`, `Corrected`, `Rejected`, `Requires additional information`) preventing unverified AI outputs from masquerading as clinician-signed diagnoses.
3. **Longitudinal Patient Timeline & Consent Governance**:
   - Enrich `/api/timeline/{patient_id}` to clearly tag documented facts vs patient-reported vs AI observations across reports, prescriptions, vitals, teleconsults, and admissions.
   - Implement `consent_router.py` (grant, time-limit, revoke, access audit log, data export JSON, deletion request workflow aligned toward DPDP/ABDM).

## P2 — Hospital Operations & Enterprise Clinical UI/UX
1. Add transactional locking (`BEGIN IMMEDIATE`) around bed allocations, appointment booking, and pharmacy stock updates to prevent double-booking/race conditions.
2. Connect real DB metrics for Hospital Analytics (OPD load, wait times, bed occupancy, lab turnaround, pharmacy inventory, empty states when zero).
3. Upgrade frontend Patient/Doctor/Operations verification views with Doctor AI Review Queue, Split-Screen Report Comparison, Biomarker Trend Chart, Consent Panel, Digital Twin Tab, and FHIR Export.

## P3 — Differentiation & DevOps Readiness
1. **Hospital Digital Twin (`digital_twin.py`, `/api/twin/simulate`)**: Pure discrete-event simulation for patient arrivals, OPD wait queues, lab capacity, staffing, bed occupancy with explicit `SIMULATED` banner and assumption disclosure.
2. **Grounded Medical Knowledge RAG (`clinical_safety.py` + `/api/knowledge/*`)**: Curated offline WHO / ICMR / MoHFW protocol excerpts with real verifiable identifiers, passage retrieval, prompt-injection isolation, and explicit abstention when out of scope + critical lab alerts & deterministic drug-allergy/interaction checks.
3. **HL7 FHIR R4 Interoperability (`fhir_router.py`, `/api/fhir/*`)**: Standards-compliant R4 resource mapping + import/export schema tests + ABDM-ready ABHA/Consent placeholders (clearly flagged non-live).
4. **DevOps & Final Verification**: Update `Dockerfile`, `docker-compose.yml`, `.env.example`, `.gitignore`, `.github/workflows/ci.yml`, comprehensive `pytest` run, `CHANGELOG.md`, `MODEL_EVALUATION_REPORT.md`, and `DEPLOYMENT.md`.
