# Avenqra AI / MedLens — Phase 0 Repository Audit Report

**Audit Date:** 2026-12-13  
**Branch:** `feat/enterprise-hardening` (branched cleanly from `main`)  
**Scope:** Full-repository inspection of architecture, backend APIs, databases, frontend portals, Clinical AI/ML pipelines, operations, SMS/WhatsApp integrations, and deployment configuration.

> **Clinical & Regulatory Notice:** This platform is an engineering prototype/pilot architecture for clinical decision support and hospital operations. It is **not** CDSCO, FDA, HIPAA, or ABDM certified and must not be represented as clinically approved or used for unsupervised autonomous medical diagnosis or prescribing.

---

## 1. Executive Summary

The repository provides substantial functional breadth across a dual-portal healthcare web application (**Patient Portal** and **Hospital Clinical Portal**) backed by FastAPI (`disease_prediction/api/main.py`), SQLite (`pathology.db` via `database.py`), optional Supabase PostgreSQL (`supabase_client.py`), scikit-learn screening models (`models/`), multilingual voice intake (`case_taking_router.py`, `voice_router.py`), Android SMS gateway (`sms_gateway.py`), and WhatsApp webhook (`whatsapp_bot.py`).

However, the audit identified **critical security vulnerabilities**, **unsafe missing-value defaults in secondary ML code paths**, **unauthenticated PHI endpoints**, **hardcoded credentials/secrets**, and **uncalibrated ML probability claims** that must be fixed immediately in P0 and P1.

---

## 2. Architecture Audit

### Key Components
- **Entry Point (`disease_prediction/api/main.py`)**: FastAPI app (~2,516 lines) combining auth, core pathology CRUD, ML prediction endpoints, report analyzer/comparison, OPD queue/appointments/prescriptions/teleconsults, hospital gate unlock, admin reset, LLM symptom streaming, WhatsApp webhook, and static portal serving.
- **Modular Sub-Routers**:
  - `disease_prediction/api/operations_router.py` — Hospital admissions, beds, lab orders, billing, patient tracking, staff login.
  - `disease_prediction/api/case_taking_router.py` & `clinical_interview/` — Multi-step symptom intake, red-flag detection, provenance, PDF export, doctor review.
  - `disease_prediction/api/sms_gateway.py` — SMS queue & Android gateway token pairing.
  - `disease_prediction/api/voice_router.py` — Multilingual voice TTS/STT & transcript storage.
- **Persistence**:
  - Local SQLite (`disease_prediction/api/database.py`, ~3,087 lines): direct `sqlite3` connections without unified repository abstraction or versioned schema migrations; mixed `try...finally` connection cleanup; plaintext `access_pin` stored in `patient_appointments`.
  - Optional external Supabase PostgreSQL (`disease_prediction/hospital_operations/supabase_client.py`): raw `psycopg2` queries and unsalted SHA-256 `staff_users` hashing.
- **Frontends**:
  - `disease_prediction/frontend/` (unified Patient + `/hospital` served by FastAPI)
  - `patient_website/` and `hospital_website/` (duplicated standalone static mirrors of `style.css` and `app.js` synced via script; high maintenance surface).
- **Technical Debt & Code Smells**:
  - Duplicate frontend trees (`disease_prediction/frontend/`, `patient_website/`, `hospital_website/`).
  - Unused dependencies in `operations_router.py` (`get_staff_context`, `require_staff_role` defined at L305–342 but unused on routes).
  - Conflicting token signing keys (`PATHOLOGY_SECRET_KEY` in `main.py` vs `JWT_SECRET_KEY` in `operations_router.py` vs PyJWT `HS256` in `whatsapp_bot.py`).
  - scikit-learn `1.9.0` vs runtime `1.6.1` unpickling warning handled via `multi_class="auto"` runtime patch (`ml_bridge.py` L26–41, `main.py` L355–365).
  - Unbound `logger.warning(...)` reference in `main.py:615` (`NameError` if Supabase appointment sync fails).
  - Duplicate unreachable `except` block at `operations_router.py:684–687`.

---

## 3. Clinical AI & ML Audit Summary

| Disease Model | Dataset | Train/Eval Quality | Critical Audit Findings |
| :--- | :--- | :--- | :--- |
| **Anemia** | `anemia_clean.csv` (355 rows) | Holdout Acc `1.0000`, 5-Fold CV `0.9549 ± 0.0164` | Small cohort; secondary endpoint `/api/reports/{id}/analyze-ml` (`main.py:968–985`) silently fabricates missing HGB/RBC/RDW/TLC/PLT defaults instead of abstaining. |
| **Dengue** | `dengue_clean.csv` (989 rows) | Holdout Acc `0.9293`, CV `0.9130 ± 0.0236` | `DengueInput` allows `None` for WBC/Platelets/PDW (`main.py:441–445`); `/analyze-ml` fabricates WBC/PLT (`L1011–1040`). |
| **Liver (ILPD)** | `liver_clean.csv` (570 rows) | Holdout Acc `0.7281`, **CV `0.6930 ± 0.0294`**, Spec **`0.1818`** | **HIGH RISK:** Holdout confusion matrix `[[6, 27], [4, 77]]` shows **81.8% False Positive Rate (27/33 negatives misclassified)**. `/analyze-ml` runs Liver inference with **0 LFT values** by fabricating all 9 inputs (`main.py:1051–1081`). |
| **Thyroid** | `thyroid_clean.csv` (215 rows) | Holdout Acc `1.0000`, CV `0.9581 ± 0.0309` | Small UCI sample; `/analyze-ml` sets `T3_resin_uptake=100` (out-of-range vs canonical 24–39%). |
| **Malaria** | `malaria_simple/` (550 images) | Holdout Acc `0.9403` (GradBoost) | `validation/audit_models.py:492` hardcodes stale `97.76%` in markdown text instead of `94.03%` (`validation_results.csv`). |

### Cross-Cutting ML Findings
1. **Secondary Endpoint Feature Fabrication (`HIGH`)**: `POST /api/reports/{report_id}/analyze-ml` (`main.py:879–1149`) fabricates missing lab inputs, bypassing the abstention rules implemented in `ml_bridge.py` (`feature_mapper.py:337`).
2. **Silent Demographic Imputation (`MEDIUM-HIGH`)**: `feature_mapper.py:136–163` silently fills missing `age=30.0` and `gender="Female"` while marking them `state: "EXTRACTED"`.
3. **Uncalibrated Probabilities (`HIGH`)**: Outputs label raw classifier probabilities as `"calibrated against historical cross-validation cohort"` (`ml_bridge.py:138–139`) with hardcoded `±0.05` interval (`main.py:1197–1208`).

---

## 4. Prioritized Remediation Roadmap

1. **P0 (Immediate)**: Eliminate hardcoded secrets/passwords/PIN bypasses; lock down all unauthenticated patient/operations/clinical/case/teleconsult/prescription endpoints with strict RBAC and ownership; verify Twilio & SMS gateway auth; enforce upload bounds, CORS allowlists, security headers, PII log redaction; create `.env.example` & P0 regression tests.
2. **P1 (Core Clinical Value)**: Eliminate missing-feature fabrication across `/analyze-ml` and `/predict/*`; add explicit abstention, out-of-distribution/unit guards, honest calibration & uncertainty intervals, and a versioned `model_registry.json` + SHAP-compatible/permutation attribution; implement doctor-in-the-loop report verification states (`Pending review` → `Approved` / `Corrected` / `Rejected`), prompt-injection sanitization for uploaded reports, unified longitudinal health timeline, and DPDP/ABDM-aligned consent management with audit logs.
3. **P2 (Operations & UX)**: Transactional bed/appointment/inventory safety, role-tailored clinical dashboard widgets, privacy-safe public OPD displays, multilingual case-taking consent & disclaimer controls.
4. **P3 (Differentiation)**: Isolated discrete-event Hospital Digital Twin simulator (clearly labeled simulated), grounded WHO/ICMR clinical knowledge retrieval (no fabricated citations), and HL7 FHIR R4 / ABDM-ready mapping + validation tests.
