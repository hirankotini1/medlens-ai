# Avenqra AI / MedLens — Architecture Documentation (`ARCHITECTURE.md`)

**Runtime Stack:** FastAPI `0.139.2` · Python `3.12` (Render `.python-version`: `3.11.9`) · SQLite (`pathology.db`) + Optional Supabase PostgreSQL · scikit-learn `1.6.1` · Vanilla ES6 / Responsive Multi-Portal Frontend

---

## 1. High-Level Topology

```text
  Patient Browser / Phone                Hospital / Clinician Browser
             │                                        │
             ▼                                        ▼
   patient_website/ (or /)              hospital_website/ (or /hospital)
             └──────────────┬─────────────────────────┘
                            ▼
        FastAPI Application (disease_prediction/api/main.py)
        ├── Security Middleware (Headers, Request ID, CORS, Rate Limits)
        ├── Auth & RBAC Core (security.py: PBKDF2, Revocable Tokens, 8 Roles)
        ├── Core Patient & Pathology APIs (/api/patients, /api/reports, /api/timeline)
        ├── Doctor Verification & Consent APIs (/api/verification, /api/consent)
        ├── Clinical AI Engine (ml_bridge, feature_mapper, registry, abstention)
        ├── Operations Router (/api/operations/* + /api/twin/* Digital Twin)
        ├── Grounded Medical RAG & Clinical Safety (/api/knowledge, clinical_safety.py)
        ├── HL7 FHIR R4 Interoperability (/api/fhir/*)
        ├── Case Taking & Voice Services (/api/cases/*, /api/voice/*)
        └── SMS Gateway & WhatsApp Webhook (/api/sms-gateway/*, /api/whatsapp/*)
                            │
          ┌─────────────────┴─────────────────┐
          ▼                                   ▼
   SQLite (pathology.db)            Optional PostgreSQL (Supabase)
```

---

## 2. Role-Based Access Control (8 Roles)

| Role Key | Scope | Permitted Actions |
|---|---|---|
| `super_admin` | Platform-wide | System reset, audit inspection, configuration, all hospital/clinical actions |
| `hospital_admin` (`admin`) | Hospital-wide | Staff & inventory management, analytics, digital twin simulations, all ops |
| `doctor` | Clinical | View patients, verify/approve/correct/reject AI findings, prescriptions, case sign-off |
| `nurse` | Ward & Triage | OPD triage, vitals, ward bed updates, patient care timeline (read/update vitals) |
| `lab_technician` (`lab_staff`) | Diagnostics | Upload lab reports, run extraction, fulfill lab orders, verify raw lab values |
| `pharmacist` | Pharmacy | Read signed prescriptions, verify drug allergy/interaction alerts, dispense status |
| `receptionist` (`staff`) | Front Desk | Register patients/walk-ins, schedule appointments, manage non-clinical OPD queue |
| `patient` | Self-owned only | View own reports/timelines/prescriptions, manage own consents, submit symptom intake |

---

## 3. Target Modularization Strategy

Rather than risking breakage by rewriting `main.py` from scratch, new cross-cutting capabilities are extracted into clean, well-tested modules under `disease_prediction/api/` and `disease_prediction/services/` and wired cleanly via FastAPI routers/dependencies:
- `disease_prediction/api/security.py`: Centralized password/PIN hashing, token issuance + `jti` revocation, 8-role RBAC dependencies, rate limiting, PII log masking, prompt-injection delimiters, magic-byte file validator.
- `disease_prediction/api/consent_router.py`: DPDP/ABDM-aligned consent grants, revocation, access audit history, export, deletion request workflow.
- `disease_prediction/api/clinical_safety.py`: Deterministic critical lab value alerts, drug-allergy checks, duplicate medication detection, curated WHO/ICMR grounded knowledge base + citation retrieval.
- `disease_prediction/hospital_operations/digital_twin.py`: Isolated discrete-event hospital queue/bed/lab simulator (no mutation of real DB).
- `disease_prediction/api/fhir_router.py`: HL7 FHIR R4 Bundle/Resource builder (`Patient`, `Practitioner`, `Organization`, `Encounter`, `Observation`, `DiagnosticReport`, `MedicationRequest`, `Condition`, `Appointment`, `Consent`) + validation.
- `disease_prediction/models/model_registry.json`: Structured provenance, intended use, metrics, calibration notes, and limitations per model.
