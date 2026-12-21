# MedLens storage and ID audit before migration

See [Supabase cutover](supabase-cutover.md) for changes and remaining work.

21 December 2026 · Source revision 275e701

## Scope

Read-only review of the configured Supabase public schema, the local disease_prediction/pathology.db snapshot, and the portal and API code. The two local environment files agree on the database configuration. The deployed server's environment and SQLite file were not inspected. Counts describe the queried data, which may include demo or imported records. No production writes, identity merges, or payment tests were performed.

## Fix first

1. **Lab result loss.** patient_website/app.js near line 8942 sends result_value, reference_range and technician_notes. The handler in disease_prediction/api/operations_router.py near 763 only forwards is_delayed. hospital_operations/supabase_client.py near 548 updates resulted_at, turnaround_hours and is_delayed. The Supabase order table lacks the submitted result fields. The success message therefore confirms more than was stored. Stop displaying that confirmation until a saved result can be read back by order ID. Preserve the original result, units, range, notes, author and timestamp. Reconcile prior entries with their source reports.
2. **Identity conflict.** Of 5 local patients, one ID also appears in Supabase admissions, under a different normalized name. The patient list in api/operations_router.py near 541 adds SQLite patients first and skips Supabase rows with an already seen ID. The registration lookup in hospital_operations/supabase_client.py near 243 treats an ID match or name plus phone as an existing record. Verify the conflicting source records before linking. Do not merge on name, phone or ID alone. Generate a canonical patient identifier in one store and maintain an explicit source-to-patient mapping.
3. **Billing and discharge.** The UI generates an invoice ID from the last six milliseconds digits (app.js near 9337). The server calculation uses the patient ID or a fixed fallback (operations_router.py near 868). The frontend sends mark-paid without first persisting that calculated bill. The payment route near 958 attempts discharge before verifying that the invoice belongs to the admission and patient. It does not check the affected row count and can report success after zero updates. Without a bill ID it targets all unpaid invoices for that patient. No admission_id column exists on billing_invoices. Use one persisted invoice ID per invoice, link it to the admission, and validate the patient and admission in a transaction before confirming a payment. Treat discharge as a separate explicit action. The audit cannot establish how often a false success occurred.

## Live Supabase findings

| Table | Rows | Findings |
|---|---:|---|
| patient_admissions | 337 | 333 distinct patient IDs. One repeated ID has consistent name, age, phone and gender. No duplicate active patient or bed assignments. Registration and admission share a table. |
| hospital_beds | 99 | 41 occupied, 48 available, 9 need cleaning, 1 maintenance. All 41 active admissions match occupied beds in both directions. No repeated bed numbers within a ward. |
| billing_invoices | 92 | 69 nonblank bed IDs do not match hospital_beds. All patient IDs match admissions. No gross or net arithmetic mismatches in the checks. 79 Settled and 13 success. The latter is an API response label stored as an invoice status. |
| lab_order_to_result | 667 | 22 orders across 16 patient IDs match neither patient_admissions nor his_admissions_discharges. 34 rows have an ordering, collection or result timestamp out of sequence. These counts can overlap. |
| staff_users | 30 | No repeated usernames after trimming and lowercasing. |
| his_admissions_discharges | 307 | Historical dataset. Check imported identifiers separately from current operational IDs. |
| bed_occupancy_manual | 130 | No mismatches in occupied + available versus total beds. |
| reconciliation_conflicts_audit | 166 | 127 resolved and 39 marked Needs_Review. |

The five main operational tables have primary keys. No foreign keys were found in the public schema. Repeated patient IDs across visits can be valid. A unique constraint on patient_admissions.patient_id would prevent repeat visits. Instead, create a patient master, reference it from visits and orders, and enforce at most one active assignment per bed and patient after reviewing legacy records.

## Local storage and portal checks

The API uses SQLite for patient authentication, OPD appointments and queue state, reports, reminders, prescriptions and other clinical records. The Supabase public schema does not contain those corresponding tables. Booking writes SQLite first and catches Supabase registration failures (api/main.py near 595). A successful booking does not establish that an appointment is stored in Supabase. The ID generator in api/database.py near 922 inspects only SQLite. Supabase fallbacks for patient and admission IDs also use timestamps with minute or second precision.

SQLite quick_check passed. foreign_key_check reported 29 staff_memberships references missing from users. Separately, 19 sms_outbox rows have patient IDs absent from local patients. Confirm whether they refer to another identity store before correcting them. The 4 local appointment names matched their local patient IDs.

No duplicate static HTML IDs were found within the checked pages. Reusing IDs on separate pages is valid. Five top-level functions are declared twice in the shared app.js. The later definition replaces the earlier one. Review selectBiomarker, loadSupabaseAdmissions, closeAdmissionModal, onAdmissionBedTypeChange and handlePatientAdmissionSubmit. The later admission handler also reads adm-email, which is absent from the hospital form.

## Repair sequence

Back up each active store, confirm which deployment owns each record, and reconcile the conflicting identity and unmatched references in a restricted review. Fix lab persistence and invoice validation before relying on their success messages. Test against an isolated copy with repeat visits, two simultaneous admissions, invalid payment IDs, and a save-and-reload lab result. Add foreign keys and uniqueness rules only after reconciling the existing data. No patient identifiers or credentials are included in this report.
