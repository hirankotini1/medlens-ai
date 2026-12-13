# Changelog — Enterprise Security, Clinical AI & Interoperability Upgrade (`feat/enterprise-hardening`)

## Pre-Existing Capabilities (Preserved)
- FastAPI modular application (`disease_prediction/api/main.py`) with SQLite clinical store (`database.py`) & optional Supabase PostgreSQL ERP (`supabase_client.py`).
- Static multi-page web portals (`patient_website/`, `hospital_website/`, `disease_prediction/frontend/`).
- 5 trained disease screening `.joblib` pipelines (Anemia, Dengue, Liver ILPD, Thyroid, Malaria microscopy).
- Multimodal report extractor (`file_parser.py`, `report_extractor.py`, `analyzer_service.py`) and rare-disease rule engine.
- Multilingual clinical case-taking interview engine (`case_taking_router.py`, `clinical_interview.py`, `voice_router.py`, Odia/Hindi/Telugu/English support).
- Android SIM SMS gateway & WhatsApp Twilio chatbot routers.

## Improved Existing Capabilities
- **Security Core & Auth (`security.py`, `main.py`, `database.py`, `operations_router.py`, `supabase_client.py`, `sms_gateway.py`, `whatsapp_bot.py`, `case_taking_router.py`, `voice_router.py`)**:
  - Removed hardcoded JWT defaults, default Supabase DB connection credentials, `Staff@2026`/`admin123` auth bypasses, predictable `PIN-<id>` authentication fallbacks, SMS gateway hardcoded secret & zero-device auto-adoption, and admin password-reset bug.
  - Enforced 8 canonical RBAC roles, hospital tenant checks, resource ownership IDOR protection, `jti` token revocation (`/api/auth/logout`), fail-closed production secret enforcement (`AVENQRA_ENV=production`), Twilio `X-Twilio-Signature` HMAC validation, strict CORS, HTTP security headers, streaming magic-byte upload checks, prompt-injection sanitization, and PII log redaction.
- **Clinical ML Pipeline (`feature_mapper.py`, `ml_bridge.py`, `main.py`, `validation/audit_models.py`)**:
  - Eliminated synthetic biomarker and demographic fallback fabrication across report analysis and feature mapping.
  - Replaced misleading calibration text with honest `uncalibrated_raw_classifier_probability` reporting, added empirical model registry metrics + Liver `18.18%` specificity flag, fixed Malaria accuracy prose (`94.03%`), and added linear/perturbation feature attributions + abstention thresholds.
- **Database Integrity & Analytics (`database.py`, `supabase_client.py`, `operations_router.py`)**:
  - Added `BEGIN IMMEDIATE` / `FOR UPDATE SKIP LOCKED` guards, SHA-256 duplicate report hash checking, anonymized public OPD display, longitudinal date-filtered trends, and live DB-backed `/api/operations/analytics`.
- **Frontend Auth Continuity (`disease_prediction/frontend/app.js`)**:
  - Installed transparent API Bearer & `X-Case-Token` header attachment on `/api/*` requests, `/api/auth/logout` revocation on logout, removed hardcoded staff fallback credential literal, and converted HTML operations report iframe loading to authenticated fetch + `srcdoc`.

## Newly Implemented Modules
- **Doctor-in-the-Loop Verification Workflow (`verification_router.py`, `ai_report_verifications` table)**: 6-state review lifecycle, clinician edits, investigation requests, versioned audit history, and patient visibility badges.
- **Consent & DPDP Governance (`consent_router.py`, `consent_records` / `consent_audit_log` / `data_deletion_requests` tables)**: purpose-scoped time-limited consent grant/revocation, SHA-256 hash-chained immutable audit log with chain verification, DPDP portability export, and erasure request workflow.
- **Hospital Digital Twin (`hospital_operations/digital_twin.py`)**: isolated discrete-event capacity simulator (`/api/twin/simulate`) labeled `SIMULATED` with zero impact on live operational tables.
- **Grounded Medical Knowledge RAG & Clinical Safety (`clinical_safety.py`)**: curated WHO/ICMR guidance passage retrieval (no fabricated DOIs) + deterministic critical lab alerts, allergy cross-reactivity, duplicate drug class, and DDI checks.
- **HL7 FHIR R4 Interoperability (`fhir_router.py`)**: Bundle exporter covering 10 FHIR R4 resource types + validator (`/api/fhir/Bundle/{patient_id}`, `/api/fhir/validate`, `/api/fhir/abdm-readiness`).
- **DevOps & Regression Suites**: `Dockerfile`, `docker-compose.yml`, `.github/workflows/ci.yml`, `DEPLOYMENT.md`, `MODEL_EVALUATION_REPORT.md`, `DEMO_GUIDE.md`, `test_p0_security_regression.py`, `test_p1_p2_p3_enterprise.py`.

## Incomplete / External-Dependency Items
- **PostgreSQL / Supabase migrations**: SQLite tables & migrations run locally; live Supabase/PostgreSQL schema migration requires live `SUPABASE_DB_*` credentials.
- **Live ABDM / NHA Sandbox & External LLM / SMS / Twilio Dispatch**: Live ABDM HIE/ABHA exchange, real OpenRouter inference, Android SIM gateway dispatch, and Twilio live WhatsApp delivery require external environment API keys/credentials and remain disabled/mocked cleanly when unconfigured.
- **Clinical Regulatory Validation & Full React/TS Frontend Rewrite**: Multi-hospital external clinical validation trials and a full React+TypeScript frontend consolidation remain future roadmap items (existing HTML/JS portal preserved & hardened cleanly).
