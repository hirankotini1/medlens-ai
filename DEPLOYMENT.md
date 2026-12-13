# Avenqra AI / MedLens — Deployment & Local Setup Guide

## 1. Local Development Setup

### Prerequisites
- Python `3.12+` (verified on `3.12.1`)
- Optional: Tesseract OCR binary if scanning non-searchable image/scanned PDF lab reports locally
- Optional: PostgreSQL / Supabase connection credentials for inpatient bed/billing ERP

### Setup Steps
```powershell
cd "FINAL MEDLENS (2) (1)\FINAL MEDLENS (2)\FINAL MEDLENS\MEDLENS AI\learnathon"
copy .env.example .env
pip install -r requirements.txt
```

Set local development values in `.env` (never commit `.env` to git):
- `AVENQRA_ENV=development`
- `AVENQRA_SEED_DEMO=true` (populates synthetic demo data only in non-production)
- Generate local signing keys:
  `python -c "import secrets; print(secrets.token_urlsafe(48))"`

Start backend API from the `learnathon` root directory:
```powershell
python -m uvicorn disease_prediction.api.main:app --host 127.0.0.1 --port 8000
```

Verify health & model registry:
- Health: `GET http://127.0.0.1:8000/health`
- OpenAPI docs: `http://127.0.0.1:8000/docs`
- Model Registry: `GET http://127.0.0.1:8000/api/models/registry`

---

## 2. Docker & Docker Compose Deployment

Files provided at `learnathon/` root:
- [Dockerfile](file:///c:/Users/aashr/OneDrive/Desktop/learnathon%20medlens/FINAL%20MEDLENS%20(2)%20(1)/FINAL%20MEDLENS%20(2)/FINAL%20MEDLENS/MEDLENS%20AI/learnathon/Dockerfile)
- [docker-compose.yml](file:///c:/Users/aashr/OneDrive/Desktop/learnathon%20medlens/FINAL%20MEDLENS%20(2)%20(1)/FINAL%20MEDLENS%20(2)/FINAL%20MEDLENS/MEDLENS%20AI/learnathon/docker-compose.yml)

```bash
docker compose up --build
```

The container runs as non-root user `avenqra` (`uid=10001`), exposes port `8000`, and polls `/health` for container healthchecks.

---

## 3. Production Fail-Closed Security Checklist

When setting `AVENQRA_ENV=production`:
1. `JWT_SECRET_KEY` and/or `PATHOLOGY_SECRET_KEY` **must** be set to strong random values (`RuntimeError` raised on boot if empty or matching legacy defaults).
2. `HOSPITAL_PORTAL_PASSWORD` **must** be configured (`>=10` chars, non-default).
3. `AVENQRA_SEED_DEMO` should remain `false`; demo seeding and `/api/admin/reset-demo-data` are disabled in production.
4. `ALLOWED_ORIGINS` must list explicit HTTPS origins (wildcard subdomain regexes are disabled in production).
5. `TWILIO_AUTH_TOKEN` is mandatory for `/api/whatsapp/webhook` (`X-Twilio-Signature` HMAC-SHA1 verification is enforced).
6. `SMS_GATEWAY_TOKEN_SECRET` is mandatory before pairing Android SIM gateway devices.

---

## 4. Backup & Restoration Procedures

- **SQLite (Local / Single-Node):** Stop write traffic or use SQLite online backup before copying `disease_prediction/data/medlens.db`:
  ```powershell
  python -c "import sqlite3; src=sqlite3.connect('disease_prediction/data/medlens.db'); dst=sqlite3.connect('backups/medlens_backup.db'); src.backup(dst); dst.close(); src.close()"
  ```
- **PostgreSQL:** Use `pg_dump --format=custom --no-owner -f backups/avenqra_pg.dump "$DATABASE_URL"` and restore via `pg_restore`.
- **Hygiene:** Never commit `.db`, `.sqlite`, `.bak`, or `backups/` artifacts (`*.db`, `*.bak`, `backups/` are excluded in `.gitignore`).
