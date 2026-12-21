-- Only executed inside the new schema. Never edit public source rows.
CREATE TABLE migration_originals (source_table text, source_row jsonb);
INSERT INTO migration_originals SELECT 'patient_admissions',to_jsonb(a) FROM patient_admissions a
UNION ALL SELECT 'billing_invoices',to_jsonb(b) FROM billing_invoices b
UNION ALL SELECT 'lab_order_to_result',to_jsonb(l) FROM lab_order_to_result l
UNION ALL SELECT 'sms_outbox',to_jsonb(s) FROM sms_outbox s;
CREATE TABLE migration_review (
    issue text NOT NULL, source_key text NOT NULL, original_value text,
    resolved_at timestamptz, PRIMARY KEY (issue,source_key)
);
CREATE TABLE identity_crosswalk (source_id text PRIMARY KEY, isolated_id text UNIQUE NOT NULL);
INSERT INTO identity_crosswalk
SELECT DISTINCT a.patient_id, 'ERP-' || gen_random_uuid()::text
FROM patient_admissions a JOIN patients p USING(patient_id)
WHERE lower(trim(a.full_name)) IS DISTINCT FROM lower(trim(p.name));
INSERT INTO migration_review SELECT 'identity_conflict', isolated_id, source_id FROM identity_crosswalk;
UPDATE patient_admissions a SET patient_id=x.isolated_id FROM identity_crosswalk x WHERE a.patient_id=x.source_id;
UPDATE hospital_beds b SET current_patient_id=x.isolated_id FROM identity_crosswalk x WHERE b.current_patient_id=x.source_id;
UPDATE billing_invoices b SET patient_id=x.isolated_id FROM identity_crosswalk x WHERE b.patient_id=x.source_id;
UPDATE lab_order_to_result l SET patient_id=x.isolated_id FROM identity_crosswalk x WHERE l.patient_id=x.source_id;
UPDATE his_admissions_discharges h SET patient_id=x.isolated_id FROM identity_crosswalk x WHERE h.patient_id=x.source_id;

CREATE TABLE patient_registry (patient_id text PRIMARY KEY, registered_at timestamptz DEFAULT now());
INSERT INTO patient_registry(patient_id) SELECT patient_id FROM patients UNION SELECT patient_id FROM patient_admissions;
CREATE FUNCTION register_identity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO patient_registry(patient_id) VALUES (NEW.patient_id) ON CONFLICT DO NOTHING;
    RETURN NEW;
END $$;
CREATE TRIGGER register_clinical BEFORE INSERT ON patients FOR EACH ROW EXECUTE FUNCTION register_identity();
CREATE TRIGGER register_admission BEFORE INSERT ON patient_admissions FOR EACH ROW EXECUTE FUNCTION register_identity();
ALTER TABLE patients ADD FOREIGN KEY(patient_id) REFERENCES patient_registry;
ALTER TABLE patient_admissions ADD FOREIGN KEY(patient_id) REFERENCES patient_registry,
    ADD FOREIGN KEY(assigned_bed_id) REFERENCES hospital_beds(bed_id),
    ADD UNIQUE(admission_id,patient_id);
CREATE UNIQUE INDEX one_active_admission ON patient_admissions(patient_id) WHERE status='Active';
CREATE UNIQUE INDEX one_active_bed ON patient_admissions(assigned_bed_id) WHERE status='Active';
ALTER TABLE hospital_beds ADD FOREIGN KEY(current_patient_id) REFERENCES patient_registry;

INSERT INTO migration_review SELECT 'missing_staff_user',m.id::text,m.user_id::text FROM staff_memberships m
WHERE NOT EXISTS(SELECT FROM users u WHERE u.id=m.user_id);
CREATE TABLE quarantined_memberships AS SELECT m.* FROM staff_memberships m
WHERE NOT EXISTS (SELECT FROM users u WHERE u.id=m.user_id);
DELETE FROM staff_memberships m USING quarantined_memberships q WHERE m.id=q.id;
ALTER TABLE staff_memberships VALIDATE CONSTRAINT staff_memberships_user_id_fkey;
SELECT setval(pg_get_serial_sequence('users','id'),greatest(coalesce((SELECT max(id) FROM users),0),
    coalesce((SELECT max(user_id) FROM staff_memberships),0))+1,false);

INSERT INTO migration_review SELECT 'unknown_sms_patient',s.id::text,s.patient_id FROM sms_outbox s
WHERE s.patient_id IS NOT NULL AND NOT EXISTS(SELECT FROM patient_registry p WHERE p.patient_id=s.patient_id);
UPDATE sms_outbox SET status='held' WHERE status IN ('queued','processing') AND id::text IN
    (SELECT source_key FROM migration_review WHERE issue='unknown_sms_patient');
ALTER TABLE sms_outbox ADD FOREIGN KEY(patient_id) REFERENCES patient_registry NOT VALID;

ALTER TABLE lab_order_to_result ADD COLUMN IF NOT EXISTS result_value text,
    ADD COLUMN IF NOT EXISTS reference_range text, ADD COLUMN IF NOT EXISTS technician_notes text,
    ADD COLUMN IF NOT EXISTS result_unit text, ADD COLUMN IF NOT EXISTS recorded_by text;
INSERT INTO migration_review SELECT 'unknown_lab_patient',l.order_id,l.patient_id FROM lab_order_to_result l
WHERE NOT EXISTS(SELECT FROM patient_admissions p WHERE p.patient_id=l.patient_id);
-- A matching number in the clinical snapshot alone is not proof of identity.
CREATE TABLE legacy_lab_links AS
SELECT DISTINCT original_value AS source_id, 'UNLINKED-' || gen_random_uuid()::text AS placeholder
FROM (SELECT DISTINCT original_value FROM migration_review WHERE issue='unknown_lab_patient') q;
UPDATE lab_order_to_result l SET patient_id=x.placeholder
FROM legacy_lab_links x WHERE l.patient_id=x.source_id;
INSERT INTO migration_review SELECT 'invalid_lab_time',order_id,NULL FROM lab_order_to_result
WHERE ordered_at>collected_at OR collected_at>resulted_at OR ordered_at>resulted_at;
ALTER TABLE lab_order_to_result ADD FOREIGN KEY(patient_id) REFERENCES patient_registry NOT VALID,
    ADD CHECK(ordered_at<=collected_at AND collected_at<=resulted_at AND ordered_at<=resulted_at) NOT VALID;

ALTER TABLE billing_invoices ADD COLUMN IF NOT EXISTS admission_id varchar(50),
    ADD COLUMN IF NOT EXISTS details jsonb, ADD COLUMN IF NOT EXISTS paid_at timestamptz;
INSERT INTO migration_review SELECT 'unknown_invoice_bed',invoice_id,bed_id FROM billing_invoices b
WHERE NOT EXISTS(SELECT FROM hospital_beds h WHERE h.bed_id=b.bed_id);
INSERT INTO migration_review SELECT 'unverified_payment',invoice_id,status FROM billing_invoices WHERE status='success';
UPDATE billing_invoices SET status='Needs review' WHERE status='success';
ALTER TABLE billing_invoices ADD FOREIGN KEY(patient_id) REFERENCES patient_registry,
    ADD FOREIGN KEY(admission_id,patient_id) REFERENCES patient_admissions(admission_id,patient_id),
    ADD FOREIGN KEY(bed_id) REFERENCES hospital_beds(bed_id) NOT VALID;
CREATE UNIQUE INDEX one_invoice_per_admission ON billing_invoices(admission_id);

-- Keep the schema private even if default privileges grant access to REST roles.
REVOKE ALL ON ALL TABLES IN SCHEMA __SCHEMA__ FROM PUBLIC, anon, authenticated;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA __SCHEMA__ FROM PUBLIC, anon, authenticated;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA __SCHEMA__ FROM PUBLIC, anon, authenticated;
