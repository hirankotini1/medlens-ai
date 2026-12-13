# Avenqra AI / MedLens — Feature Matrix (`FEATURE_MATRIX.md`)

| Capability | Category | Pre-Existing State | Target Upgrade | Priority |
|---|---|---|---|---|
| Patient Auth & Registration | Security / Auth | Predictable PIN fallback (`PIN-<digits>`) & account overwrite on register | Strict hashed PIN verification, revocation, CSPRNG IDs/PINs, safe registration | P0 |
| Staff & Hospital Gate Auth | Security / Auth | Backdoor demo passwords (`supabase_client.py`), unthrottled portal unlock | Remove backdoor bypass, role-based RBAC (8 roles), logout revocation, lockout | P0 |
| Privacy & Public Endpoints | Security / Privacy | `/api/patients/public`, `/api/appointments`, `/api/prescriptions`, `/api/cases/*`, `/api/operations/*` unauthenticated | Backend RBAC + ownership checks; anonymous-only public OPD board | P0 |
| API Hardening & Hygiene | Security / API | Wildcard PaaS CORS + credentials, unsigned Twilio webhook, raw PII WhatsApp logs | Strict `ALLOWED_ORIGINS`, Twilio signature verification, streaming upload + magic bytes, log redaction | P0 |
| Clinical Screening Models (5) | Clinical AI | `/analyze-ml` fabricated missing values; claims of calibration without calibration | True abstention (`INSUFFICIENT DATA`), honest uncertainty/limitations, `model_registry.json`, attributions | P1 |
| Medical Report Extraction | Document AI | Regex/PDF/CSV extraction + LLM explanation | Duplicate hash detection, magic-byte check, prompt-injection sandbox, clinician manual correction | P1 |
| Doctor-in-the-Loop Workflow | Clinical Workflow | Partial `/cases/{id}/doctor-review` (unauthenticated) | Full 6-state AI report verification lifecycle, audit trail, split-screen compare UI | P1 |
| Longitudinal Patient Timeline | Patient Intel | `/api/timeline/{patient_id}` basic timeline | Unified provenance-tagged timeline (facts vs patient-reported vs AI) + biomarker trend filter | P1 |
| Consent & Governance (DPDP/ABDM) | Governance | None | Purpose-bound time-limited consent grant/revoke, tamper-evident audit hash chain, export/deletion requests | P1 |
| Hospital ERP Operations | Operations | Unauthenticated SQLite/Supabase ops routes | RBAC-protected + `BEGIN IMMEDIATE` transactional safety + live DB analytics | P2 |
| Hospital Digital Twin | Simulation | None | Isolated discrete-event simulator (`arrivals`, `OPD`, `beds`, `labs`, `staff`) labeled `SIMULATED` | P3 |
| Grounded Medical RAG & Safety | Clinical Safety | Unvalidated LLM streaming in `/api/symptoms/suggest` | Curated WHO/ICMR protocol retrieval, citations, deterministic critical lab & allergy/interaction alerts | P3 |
| HL7 FHIR R4 Interoperability | Interop | None | FHIR R4 exporters + validators for 10 resource types + ABDM architecture mapping | P3 |
| DevOps & CI | DevOps | `render.yaml`, `Procfile`, `requirements.txt` | Safe `.env.example`, `Dockerfile`, `docker-compose.yml`, GitHub Actions pytest CI | P3 |
