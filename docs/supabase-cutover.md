# MedLens Supabase cutover

This branch requires a migrated schema. Startup checks the migration manifest. Both portals use the backend. Keep all database credentials server-side. SQLite is used for the migration source and isolated unit tests. Portal session settings, sample data and analytics input files are separate from database records.

## Render startup configuration

Do not replace an instance holding the only copy of hosted SQLite data. Back up and reconcile that database before deploying this branch. An environment change can trigger a deploy. The staging snapshot is not a production copy.

After reconciliation, set `MEDLENS_SCHEMA` to the verified destination schema in the backend service's Environment settings. Supply one connection configuration there.

- Set `SUPABASE_DB_URL` to the Supabase PostgreSQL connection URI, including the pooler port and percent-encoded password. An HTTPS API URL or API key cannot connect to PostgreSQL.
- Alternatively set `SUPABASE_DB_HOST`, `SUPABASE_DB_USER` and `SUPABASE_DB_PASSWORD` together. These take precedence over any URI. Separate settings default to port 6543 and database postgres. Override with `SUPABASE_DB_PORT` and `SUPABASE_DB_NAME` when needed.

If neither configuration is complete, the application checks `DATABASE_URL` then `POSTGRES_URL` for a Supabase URI. Keep credentials out of source control and frontend settings. Startup still requires the migration manifest and never falls back to an empty SQLite database.

### Checking the original Render web service

A Git push does not copy local environment variables. The original dashboard-managed service runs `uvicorn disease_prediction.api.main:app --host 0.0.0.0 --port $PORT`. Keep that entry point. Use `pip install -r requirements.txt` from the repository root and set the health check path to `/readyz` at cutover. This checks database access without loading ML models. The preview has its own service, database login and entry point.

Configure Render environment variables or a Render secret file named `medlens.env` that the runtime reads from `/etc/secrets/medlens.env`. Dashboard variables take precedence. Use a dedicated production role, a verified production schema and separate strong values for `JWT_SECRET_KEY`, `PATHOLOGY_SECRET_KEY` and `HOSPITAL_PORTAL_PASSWORD`. Set `AVENQRA_ENV=production`, `AVENQRA_SEED_DEMO=false` and `SMS_GATEWAY_ENABLED=false` until reconciliation is complete. Never commit the secret file.

With the intended database settings loaded in a trusted environment, run `python -m disease_prediction.api.postgres` from the repository root. This read-only check verifies the database connection, schema, migration markers and key tables. It does not verify a backup, prove source row parity or grant write access. Do not deploy the original service until the hosted backup has been reconciled.

## Staging on 21 December 2026

The private Supabase schema `medlens_stage_20261221` contains a verified copy of 38 local SQLite tables and 8 Supabase public tables, totaling 2,363 source rows before reconciliation. Original source stores were left in place. The pre-migration observations are in [the audit](storage-audit.md). The hosted SQLite file has not been compared. Staging is a snapshot with no replication. Keep real users on the original deployment until cutover.

The migration recorded the following counts in `migration_review`. A row can have multiple issues.

| Review item | Count |
| --- | ---: |
| Conflicting patient ID isolated with a separate hospital ID | 1 |
| Staff memberships quarantined because users were missing | 29 |
| SMS records without matched patients | 19 |
| Unlinked lab orders | 22 |
| Lab records with inconsistent times | 34 |
| Invoices without matching beds | 69 |
| Payments requiring verification | 13 |

Use authoritative records to verify the identity crosswalk, membership ownership, lab reports and payment receipts before resolving flags. Historical result text never stored by the old application must come from original reports. Keep legacy bed data, migration originals and quarantined rows restricted. Validate outstanding foreign keys and checks after correcting historical data.

## Before production deployment

1. Pause writes and gateway processing on the old deployment. Preserve its filesystem before any restart or redeploy. Identify the actual SQLite path used by the running backend. Use SQLite's online backup API from its directory to create a new private snapshot. Example for a database named pathology.db:

   ```sh
   python -c "import sqlite3, uuid; src=sqlite3.connect('file:pathology.db?mode=ro',uri=True); path='/tmp/medlens-'+uuid.uuid4().hex+'.db'; dst=sqlite3.connect(path); src.backup(dst); print(path,dst.execute('PRAGMA integrity_check').fetchone()); dst.close(); src.close()"
   ```

2. Transfer the backup privately to durable storage before replacing the instance. Keep backups of local SQLite, deployment uploads and current Supabase data. Never stage database files or secrets in Git. Compare the hosted and local snapshots by table, key and contents. Reconcile any differences into a verified copy first. The importer takes one SQLite snapshot and the current public schema. It does not combine divergent SQLite databases. Check for additional production tables outside the importer's list.
3. From the repository root set the backend Supabase variables from the example environment and select a fresh `MEDLENS_SCHEMA`, such as `medlens_stage_rehearsal`. Run `python -m disease_prediction.migrate_storage PATH_TO_VERIFIED_COPY` for a rollback rehearsal. Add `--commit` only after confirming the source and target. A pre-existing schema is refused. Compare the printed digest, source counts, manifest and review queue. Run `python -m disease_prediction.check_staging` with a stage schema and an available general bed. Synthetic writes roll back, though sequence values may advance. SMS gateway dispatch and WhatsApp webhooks are disabled for schemas beginning with `medlens_stage_`.
4. Review and resolve discrepancies before repeating against the final frozen sources with a fresh production schema, such as `medlens_cutover_01`. Apply verified corrections to that schema and verify the records again. Keep the schema private. Set Render's `MEDLENS_SCHEMA` to the final schema, leave `MEDLENS_TEST_SQLITE` unset and deploy the reviewed backend and portals together. Verify sign-in, registration, queue, lab and billing before allowing writes. Reconcile outstanding messages before enabling dispatch.
5. Retain the old deployment and backups. Before new writes, rollback can restore the previous release with its original stores. After new writes, pause traffic and reconcile the new records before any rollback. Switching stores alone would lose visibility of newer records.
