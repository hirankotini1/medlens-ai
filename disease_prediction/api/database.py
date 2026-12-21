import os 
import sys
import sqlite3
from disease_prediction.api.postgres import ClinicalConnection, test_sqlite
import json 
import hashlib 
import secrets 
import shutil 
import time 
import re 
import logging
import threading
from datetime import datetime 
from typing import Dict ,Any ,List ,Optional ,Tuple 

logger = logging.getLogger(__name__) 

DB_PATH =os .path .abspath (os .path .join (os .path .dirname (__file__ ),'..','pathology.db'))
BACKUP_DIR =os .path .abspath (os .path .join (os .path .dirname (__file__ ),'..','backups'))




def hash_secret (secret :str ,salt :Optional [str ]=None )->str :
    """Hashes a password or PIN with PBKDF2-HMAC-SHA256 and a cryptographically secure salt."""
    if not salt :
        salt =secrets .token_hex (16 )
    iterations =100_000 
    derived =hashlib .pbkdf2_hmac (
    'sha256',
    secret .encode ('utf-8'),
    salt .encode ('utf-8'),
    iterations 
    )
    return f"{salt }${iterations }${derived .hex ()}"

def verify_secret (secret :str ,stored_hash :str )->bool :
    """Verifies a secret against a stored PBKDF2 hash string."""
    try :
        salt ,iterations_str ,hash_hex =stored_hash .split ('$')
        iterations =int (iterations_str )
        derived =hashlib .pbkdf2_hmac (
        'sha256',
        secret .encode ('utf-8'),
        salt .encode ('utf-8'),
        iterations 
        )
        return secrets .compare_digest (derived .hex (),hash_hex )
    except Exception :
        return False 





if not hasattr(sys, "_avenqra_db_init_state"):
    sys._avenqra_db_init_state = {
        "lock": threading.RLock(),
        "paths": set(),
    }


def _raw_db_connect(db_path: str):
    parent = os.path.dirname(os.path.abspath(db_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
    except Exception:
        pass
    return conn


def ensure_db_initialized() -> None:
    """Idempotently initializes schema on fresh/unseen SQLite DB files (e.g., CI/TestClient without lifespan)."""
    abs_path = os.path.abspath(DB_PATH)
    state = sys._avenqra_db_init_state
    needs_init = (
        abs_path not in state["paths"]
        or not os.path.exists(abs_path)
        or os.path.getsize(abs_path) == 0
    )
    if needs_init:
        with state["lock"]:
            if (
                abs_path not in state["paths"]
                or not os.path.exists(abs_path)
                or os.path.getsize(abs_path) == 0
            ):
                init_db()


def get_db_connection():
    if not test_sqlite():
        return ClinicalConnection()
    ensure_db_initialized()
    return _raw_db_connect(DB_PATH)


def init_db ():
    if not test_sqlite():
        conn = get_db_connection()
        try:
            if conn.execute("SELECT count(*) FROM migration_manifest WHERE source_table IN ('sqlite.patients', 'public.staff_users')").fetchone()[0] != 2:
                raise RuntimeError("Supabase migration is incomplete")
        finally:
            conn.close()
        return
    abs_path = os.path.abspath(DB_PATH)
    conn = _raw_db_connect(abs_path)
    cursor = conn.cursor ()


    cursor .execute ("""
    CREATE TABLE IF NOT EXISTS patients (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        patient_id TEXT UNIQUE NOT NULL,
        name TEXT NOT NULL,
        age INTEGER NOT NULL,
        gender TEXT NOT NULL,
        contact TEXT,
        email TEXT,
        access_pin_hash TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    """)


    cursor .execute ("""
    CREATE TABLE IF NOT EXISTS lab_reports (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        report_id TEXT UNIQUE NOT NULL,
        patient_id TEXT NOT NULL,
        test_category TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'Finalized',
        lab_technician TEXT,
        doctor_remarks TEXT,
        report_data TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (patient_id) REFERENCES patients (patient_id)
    );
    """)


    cursor .execute ("""
    CREATE TABLE IF NOT EXISTS ml_predictions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        patient_id TEXT NOT NULL,
        report_id TEXT NOT NULL,
        disease TEXT NOT NULL,
        prediction TEXT NOT NULL,
        confidence REAL NOT NULL,
        risk_level TEXT,
        model_version TEXT NOT NULL,
        model_used TEXT NOT NULL,
        input_snapshot TEXT NOT NULL,
        disclaimer TEXT NOT NULL,
        created_at TEXT NOT NULL,
        FOREIGN KEY (patient_id) REFERENCES patients (patient_id),
        FOREIGN KEY (report_id) REFERENCES lab_reports (report_id)
    );
    """)


    cursor .execute ("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        role TEXT NOT NULL DEFAULT 'staff',
        password_hash TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    """)


    cursor .execute ("""
    CREATE TABLE IF NOT EXISTS report_analyses (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        analysis_id TEXT UNIQUE NOT NULL,
        patient_id TEXT,
        source_filename TEXT NOT NULL,
        file_type TEXT NOT NULL,
        extracted_data TEXT NOT NULL,
        ai_analysis TEXT NOT NULL,
        ml_results TEXT NOT NULL,
        overall_attention TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    """)


    cursor .execute ("""
    CREATE TABLE IF NOT EXISTS shared_sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        patient_id TEXT NOT NULL,
        data_payload TEXT NOT NULL,
        access_pin TEXT UNIQUE NOT NULL,
        expires_at TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    """)


    cursor .execute ("SELECT name FROM sqlite_master WHERE type='table' AND name='shared_sessions'")
    if not cursor .fetchone ():
        cursor .execute ("""
        CREATE TABLE shared_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_id TEXT NOT NULL,
            data_payload TEXT NOT NULL,
            access_pin TEXT UNIQUE NOT NULL,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """)


    cursor .execute ("""
    CREATE TABLE IF NOT EXISTS patient_reported_issues (
        id TEXT PRIMARY KEY,
        patient_id TEXT NOT NULL,
        symptoms TEXT NOT NULL,
        severity TEXT,
        duration TEXT,
        triage_level TEXT DEFAULT 'green',
        ai_summary TEXT,
        doctor_notes TEXT,
        doctor_name TEXT,
        status TEXT DEFAULT 'open',
        created_at TEXT NOT NULL,
        reviewed_at TEXT,
        FOREIGN KEY (patient_id) REFERENCES patients (patient_id) ON DELETE CASCADE
    );
    """)


    cursor .execute ("""
    CREATE TABLE IF NOT EXISTS patient_care_reminders (
        id TEXT PRIMARY KEY,
        patient_id TEXT NOT NULL,
        issue_id TEXT,
        reminder_type TEXT NOT NULL,
        title TEXT NOT NULL,
        message TEXT NOT NULL,
        due_date TEXT,
        frequency TEXT,
        status TEXT DEFAULT 'active',
        sent_by TEXT DEFAULT 'Dr. Medicover Clinical Desk',
        created_at TEXT NOT NULL,
        acknowledged_at TEXT,
        FOREIGN KEY (patient_id) REFERENCES patients (patient_id) ON DELETE CASCADE
    );
    """)


    cursor .execute ("""
    CREATE TABLE IF NOT EXISTS patient_appointments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        appointment_id TEXT UNIQUE NOT NULL,
        patient_id TEXT NOT NULL,
        full_name TEXT NOT NULL,
        age INTEGER NOT NULL,
        gender TEXT NOT NULL,
        phone TEXT NOT NULL,
        email TEXT,
        address TEXT,
        emergency_contact TEXT,
        department TEXT NOT NULL,
        doctor_name TEXT NOT NULL,
        appointment_date TEXT NOT NULL,
        time_slot TEXT NOT NULL,
        reason_for_visit TEXT,
        has_insurance INTEGER DEFAULT 0,
        insurance_provider TEXT,
        policy_number TEXT,
        status TEXT DEFAULT 'Confirmed',
        access_pin TEXT NOT NULL,
        created_at TEXT NOT NULL,
        FOREIGN KEY (patient_id) REFERENCES patients (patient_id) ON DELETE CASCADE
    );
    """)


    cursor .execute ("""
    CREATE TABLE IF NOT EXISTS hospital_beds (
        bed_id TEXT PRIMARY KEY,
        bed_number TEXT NOT NULL,
        ward_name TEXT NOT NULL,
        bed_type TEXT NOT NULL,
        daily_rate_inr REAL DEFAULT 0,
        status TEXT DEFAULT 'Available',
        current_patient_id TEXT,
        amenities TEXT,
        updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (current_patient_id) REFERENCES patients (patient_id) ON DELETE SET NULL
    );
    """)


    cursor .execute ("""
    CREATE TABLE IF NOT EXISTS shared_sessions_v2 (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        patient_id TEXT NOT NULL,
        data_payload TEXT NOT NULL,
        access_pin TEXT UNIQUE NOT NULL,
        expires_at TEXT NOT NULL,
        created_at TEXT NOT NULL,
        FOREIGN KEY (patient_id) REFERENCES patients (patient_id) ON DELETE CASCADE
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS clinical_cases (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        case_id TEXT UNIQUE NOT NULL,
        patient_id TEXT NOT NULL,
        abha_id TEXT,
        status TEXT DEFAULT 'in_progress',
        triage_urgency TEXT DEFAULT 'routine',
        red_flags_json TEXT DEFAULT '[]',
        chief_complaint TEXT DEFAULT '',
        ayush_data_json TEXT DEFAULT '{}',
        summary_json TEXT DEFAULT '{}',
        doctor_id TEXT,
        doctor_notes TEXT DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        confirmed_at TEXT,
        FOREIGN KEY (patient_id) REFERENCES patients (patient_id) ON DELETE CASCADE
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS case_history_records (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        case_id TEXT NOT NULL,
        section_id TEXT NOT NULL,
        section_title TEXT NOT NULL,
        raw_input TEXT DEFAULT '',
        structured_data_json TEXT DEFAULT '{}',
        input_mode TEXT DEFAULT 'text',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (case_id) REFERENCES clinical_cases (case_id) ON DELETE CASCADE
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS case_documents (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        case_id TEXT NOT NULL,
        document_id TEXT UNIQUE NOT NULL,
        report_id TEXT,
        document_type TEXT DEFAULT 'lab_report',
        filename TEXT NOT NULL,
        extracted_data_json TEXT DEFAULT '{}',
        created_at TEXT NOT NULL,
        FOREIGN KEY (case_id) REFERENCES clinical_cases (case_id) ON DELETE CASCADE
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS case_consents (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        case_id TEXT NOT NULL,
        patient_id TEXT NOT NULL,
        consent_version TEXT DEFAULT '1.0',
        consent_given INTEGER DEFAULT 1,
        consent_text TEXT NOT NULL,
        timestamp TEXT NOT NULL,
        FOREIGN KEY (case_id) REFERENCES clinical_cases (case_id) ON DELETE CASCADE
    );
    """)

    # ── SMS Gateway Tables (safe migration — CREATE IF NOT EXISTS) ──────────────
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS gateway_devices (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        device_id TEXT UNIQUE NOT NULL,
        device_name TEXT NOT NULL,
        auth_token_hash TEXT NOT NULL,
        status TEXT DEFAULT 'active',
        last_seen_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS sms_outbox (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        patient_id TEXT,
        phone_number TEXT NOT NULL,
        message TEXT NOT NULL,
        message_type TEXT NOT NULL DEFAULT 'custom',
        reminder_id TEXT,
        status TEXT NOT NULL DEFAULT 'queued',
        priority INTEGER DEFAULT 5,
        scheduled_at TEXT,
        attempt_count INTEGER DEFAULT 0,
        last_attempt_at TEXT,
        sent_at TEXT,
        failed_at TEXT,
        failure_reason TEXT,
        gateway_device_id TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    """)
    # ── End SMS Gateway Tables ──────────────────────────────────────────────────

    # ── Voice Case-Taking Tables (safe migration — CREATE IF NOT EXISTS) ────────
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS voice_case_sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id TEXT UNIQUE NOT NULL,
        case_id TEXT,
        patient_id TEXT NOT NULL,
        language_code TEXT NOT NULL DEFAULT 'en-IN',
        tts_provider TEXT DEFAULT 'browser',
        stt_provider TEXT DEFAULT 'browser',
        status TEXT DEFAULT 'active',
        voice_consent_given INTEGER DEFAULT 1,
        kiosk_mode INTEGER DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        completed_at TEXT,
        FOREIGN KEY (patient_id) REFERENCES patients (patient_id) ON DELETE CASCADE
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS voice_transcripts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        transcript_id TEXT UNIQUE NOT NULL,
        case_id TEXT,
        session_id TEXT,
        question_key TEXT NOT NULL,
        question_text TEXT NOT NULL,
        answer_original TEXT NOT NULL,
        answer_normalized TEXT,
        language_code TEXT NOT NULL DEFAULT 'en-IN',
        confidence REAL,
        source TEXT DEFAULT 'browser',
        timestamp TEXT NOT NULL
    );
    """)
    # ── End Voice Case-Taking Tables ─────────────────────────────────────────────

    cursor .execute ("PRAGMA table_info(patients)")
    cols =[r ['name']for r in cursor .fetchall ()]
    if 'access_pin_hash'not in cols :
        cursor .execute ("ALTER TABLE patients ADD COLUMN access_pin_hash TEXT DEFAULT ''")
        cursor .execute ("SELECT patient_id FROM patients")
        for row in cursor .fetchall ():
            pid =row ['patient_id']
            pin_code =f"PIN-{pid .split ('-')[-1 ]}"if '-'in pid else "PIN-1000"
            cursor .execute ("UPDATE patients SET access_pin_hash = ? WHERE patient_id = ?",(hash_secret (pin_code ),pid ))

    cursor.execute("PRAGMA table_info(clinical_cases)")
    cc_cols = [r['name'] for r in cursor.fetchall()]
    if 'interview_state_json' not in cc_cols:
        cursor.execute("ALTER TABLE clinical_cases ADD COLUMN interview_state_json TEXT DEFAULT '{}'")

    # ── Interlinked OPD Queue, Prescriptions & Telehealth Tables ─────────────────
    cursor.execute("PRAGMA table_info(patient_appointments)")
    apt_cols = [r['name'] for r in cursor.fetchall()]
    if 'room_number' not in apt_cols:
        cursor.execute("ALTER TABLE patient_appointments ADD COLUMN room_number TEXT DEFAULT '101'")
    if 'token_number' not in apt_cols:
        cursor.execute("ALTER TABLE patient_appointments ADD COLUMN token_number TEXT DEFAULT ''")
    if 'completed_at' not in apt_cols:
        cursor.execute("ALTER TABLE patient_appointments ADD COLUMN completed_at TEXT")
    if 'doctor_notes' not in apt_cols:
        cursor.execute("ALTER TABLE patient_appointments ADD COLUMN doctor_notes TEXT")

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS patient_prescriptions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        rx_id TEXT UNIQUE NOT NULL,
        patient_id TEXT NOT NULL,
        patient_name TEXT NOT NULL,
        appointment_id TEXT,
        doctor_name TEXT NOT NULL,
        doctor_reg TEXT DEFAULT 'NMC/2018/049182',
        diagnosis TEXT NOT NULL,
        medicines_json TEXT NOT NULL DEFAULT '[]',
        advice TEXT DEFAULT '',
        soap_s TEXT DEFAULT '',
        soap_o TEXT DEFAULT '',
        soap_a TEXT DEFAULT '',
        soap_p TEXT DEFAULT '',
        source TEXT DEFAULT 'rx_hub',
        created_at TEXT NOT NULL
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS teleconsult_sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id TEXT UNIQUE NOT NULL,
        patient_id TEXT NOT NULL,
        patient_name TEXT NOT NULL,
        appointment_id TEXT,
        doctor_name TEXT NOT NULL DEFAULT 'Dr. Priya Sharma, MD',
        room_code TEXT DEFAULT '#TC-408',
        transcript_json TEXT NOT NULL DEFAULT '[]',
        vitals_json TEXT NOT NULL DEFAULT '{}',
        soap_s TEXT DEFAULT '',
        soap_o TEXT DEFAULT '',
        soap_a TEXT DEFAULT '',
        soap_p TEXT DEFAULT '',
        status TEXT DEFAULT 'Active',
        created_at TEXT NOT NULL,
        completed_at TEXT
    );
    """)

    cursor.execute("CREATE INDEX IF NOT EXISTS idx_rx_patient ON patient_prescriptions(patient_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_teleconsult_patient ON teleconsult_sessions(patient_id);")

    # Enterprise security, verification, consent & tamper-evident audit tables
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS revoked_tokens (
        jti TEXT PRIMARY KEY,
        expires_at INTEGER NOT NULL,
        revoked_at TEXT NOT NULL
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS ai_report_verifications (
        verification_id TEXT PRIMARY KEY,
        report_id TEXT NOT NULL,
        patient_id TEXT NOT NULL,
        workflow_state TEXT NOT NULL DEFAULT 'Pending review',
        verified_by TEXT DEFAULT '',
        reviewer_role TEXT DEFAULT '',
        notes TEXT DEFAULT '',
        extracted_corrections_json TEXT DEFAULT '{}',
        ai_snapshot_json TEXT DEFAULT '{}',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS consent_records (
        consent_id TEXT PRIMARY KEY,
        patient_id TEXT NOT NULL,
        grantee_role TEXT NOT NULL,
        purpose TEXT NOT NULL,
        scope TEXT DEFAULT 'reports,timeline,prescriptions',
        status TEXT NOT NULL DEFAULT 'Active',
        expires_at TEXT NOT NULL,
        granted_at TEXT NOT NULL,
        revoked_at TEXT
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS consent_audit_log (
        audit_id TEXT PRIMARY KEY,
        actor_id TEXT NOT NULL,
        actor_role TEXT NOT NULL,
        patient_id TEXT NOT NULL,
        resource_type TEXT NOT NULL,
        resource_id TEXT NOT NULL,
        action TEXT NOT NULL,
        purpose TEXT DEFAULT '',
        prev_hash TEXT NOT NULL,
        record_hash TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS data_deletion_requests (
        request_id TEXT PRIMARY KEY,
        patient_id TEXT NOT NULL,
        reason TEXT DEFAULT '',
        status TEXT NOT NULL DEFAULT 'Pending Review',
        requested_at TEXT NOT NULL,
        processed_at TEXT
    );
    """)

    try:
        cursor.execute("ALTER TABLE patient_appointments ADD COLUMN access_pin_hash TEXT DEFAULT ''")
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE lab_reports ADD COLUMN content_sha256 TEXT DEFAULT ''")
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE lab_reports ADD COLUMN verification_state TEXT DEFAULT 'Pending review'")
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE lab_reports ADD COLUMN verified_by TEXT DEFAULT ''")
    except Exception:
        pass

    cursor.execute("CREATE INDEX IF NOT EXISTS idx_ai_verif_report ON ai_report_verifications(report_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_consent_patient ON consent_records(patient_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_audit_patient ON consent_audit_log(patient_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_lab_reports_sha ON lab_reports(content_sha256);")

    # ── Database Performance & Query Optimization Indexes ──────────────────────
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_patients_name ON patients(name);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_lab_reports_patient ON lab_reports(patient_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_lab_reports_created ON lab_reports(created_at);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_lab_reports_status ON lab_reports(status);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_ml_predictions_patient ON ml_predictions(patient_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_ml_predictions_report ON ml_predictions(report_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_report_analyses_patient ON report_analyses(patient_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_shared_sessions_pin ON shared_sessions(access_pin);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_shared_sessions_patient ON shared_sessions(patient_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_patient_issues_patient ON patient_reported_issues(patient_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_patient_reminders_patient ON patient_care_reminders(patient_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_patient_reminders_status ON patient_care_reminders(status);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_appointments_patient ON patient_appointments(patient_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_appointments_date ON patient_appointments(appointment_date);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_hospital_beds_ward ON hospital_beds(ward_name);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_hospital_beds_status ON hospital_beds(status);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_clinical_cases_patient ON clinical_cases(patient_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_clinical_cases_status ON clinical_cases(status);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_case_history_case ON case_history_records(case_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_case_docs_case ON case_documents(case_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_sms_outbox_status_prio ON sms_outbox(status, priority);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_sms_outbox_patient ON sms_outbox(patient_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_voice_transcripts_case ON voice_transcripts(case_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_voice_transcripts_session ON voice_transcripts(session_id);")

    conn .commit ()
    sys._avenqra_db_init_state["paths"].add(abs_path)
    seed_demo_data (conn )
    ensure_interlinked_demo_data(conn)
    conn .close ()


def seed_demo_data (conn ):
    is_prod = os.environ.get("AVENQRA_ENV", os.environ.get("ENVIRONMENT", "development")).strip().lower() in {"prod", "production"}
    if is_prod or os.environ.get("AVENQRA_SEED_DEMO", "true").strip().lower() == "false":
        return
    cursor =conn .cursor ()
    cursor .execute ("SELECT COUNT(*) as count FROM patients")
    if cursor .fetchone ()['count']>0 :
        return 

    print ("Seeding initial demo pathology patients & laboratory reports...")
    now =datetime .now ().isoformat ()


    patients =[
    ("PAT-1001","Priya Sharma",28 ,"Female","+91-9876543210","priya.s@example.com",hash_secret ("PIN-1001"),now ),
    ("PAT-1002","Rahul Verma",43 ,"Male","+91-9876543211","rahul.v@example.com",hash_secret ("PIN-1002"),now ),
    ("PAT-1003","Amitabh Sen",65 ,"Male","+91-9876543212","amitabh.s@example.com",hash_secret ("PIN-1003"),now ),
    ("PAT-1004","Sunita Nair",36 ,"Female","+91-9876543213","sunita.n@example.com",hash_secret ("PIN-1004"),now )
    ]
    cursor .executemany (
    "INSERT INTO patients (patient_id, name, age, gender, contact, email, access_pin_hash, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
    patients 
    )

    reports =[

    (
    "REP-2026-001","PAT-1001","anemia","Finalized","Dr. A. K. Mehta (Pathologist)",
    "Microcytic hypochromic red blood cell picture observed. Correlate with iron studies.",
    json .dumps ({
    "Age":28 ,
    "Sex":"Female",
    "HGB":{"value":8.5 ,"unit":"g/dL","ref":"12.0 - 15.5","flag":"Low"},
    "RBC":{"value":3.8 ,"unit":"x10^12/L","ref":"3.80 - 5.20","flag":"Normal"},
    "PCV":{"value":27.0 ,"unit":"%","ref":"36.0 - 46.0","flag":"Low"},
    "MCV":{"value":71.0 ,"unit":"fL","ref":"80.0 - 100.0","flag":"Low"},
    "MCH":{"value":22.0 ,"unit":"pg","ref":"27.0 - 32.0","flag":"Low"},
    "MCHC":{"value":29.0 ,"unit":"g/dL","ref":"31.5 - 34.5","flag":"Low"},
    "RDW":{"value":18.5 ,"unit":"%","ref":"11.5 - 14.5","flag":"High"},
    "TLC":{"value":6.8 ,"unit":"x10^3/uL","ref":"4.0 - 11.0","flag":"Normal"},
    "PLT /mm3":{"value":195.0 ,"unit":"/mm3","ref":"150.0 - 450.0","flag":"Normal"}
    }),
    now ,now 
    ),

    (
    "REP-2026-002","PAT-1002","dengue","Finalized","Dr. S. Roy (Clinical Hematologist)",
    "Thrombocytopenia and leukopenia detected. High clinical index of suspicion for viral etiology.",
    json .dumps ({
    "age":43 ,
    "gender":"Male",
    "hemoglobin_g_dl":{"value":12.6 ,"unit":"g/dL","ref":"13.5 - 17.5","flag":"Low"},
    "wbc_count":{"value":2200 ,"unit":"cells/uL","ref":"4000 - 11000","flag":"Low"},
    "differential_count":{"value":1 ,"unit":"flag","ref":"0 - 1","flag":"Abnormal"},
    "rbc_count":{"value":1 ,"unit":"flag","ref":"0 - 1","flag":"Normal"},
    "platelet_count":{"value":62000 ,"unit":"cells/uL","ref":"150000 - 450000","flag":"Critical Low"},
    "platelet_distribution_width":{"value":11.0 ,"unit":"%","ref":"9.0 - 17.0","flag":"Normal"}
    }),
    now ,now 
    ),

    (
    "REP-2026-003","PAT-1003","liver","Finalized","Dr. R. Kapoor (Biochemist)",
    "Elevated total bilirubin and hepatic transaminases. Suggest clinical gastroenterology follow-up.",
    json .dumps ({
    "age":65 ,
    "gender":"Male",
    "total_bilirubin":{"value":3.8 ,"unit":"mg/dL","ref":"0.2 - 1.2","flag":"High"},
    "direct_bilirubin":{"value":1.8 ,"unit":"mg/dL","ref":"0.0 - 0.3","flag":"High"},
    "alkaline_phosphotase":{"value":350 ,"unit":"IU/L","ref":"44 - 147","flag":"High"},
    "alamine_aminotransferase":{"value":85 ,"unit":"IU/L","ref":"10 - 40","flag":"High"},
    "aspartate_aminotransferase":{"value":95 ,"unit":"IU/L","ref":"10 - 40","flag":"High"},
    "total_protiens":{"value":5.8 ,"unit":"g/dL","ref":"6.0 - 8.3","flag":"Low"},
    "albumin":{"value":2.7 ,"unit":"g/dL","ref":"3.5 - 5.0","flag":"Low"},
    "albumin_and_globulin_ratio":{"value":0.7 ,"unit":"ratio","ref":"1.0 - 2.2","flag":"Low"}
    }),
    now ,now 
    ),

    (
    "REP-2026-004","PAT-1004","thyroid","Finalized","Dr. A. K. Mehta (Pathologist)",
    "Marked TSH elevation with reduced free thyroid hormones. Profile characteristic of primary hypothyroidism.",
    json .dumps ({
    "TSH":{"value":25.0 ,"unit":"uIU/mL","ref":"0.4 - 4.2","flag":"Critical High"},
    "T4":{"value":3.2 ,"unit":"ug/dL","ref":"4.5 - 12.0","flag":"Low"},
    "T3":{"value":0.8 ,"unit":"ng/dL","ref":"0.8 - 2.0","flag":"Borderline Low"},
    "TSH_response":{"value":28.5 ,"unit":"response","ref":"1.0 - 5.0","flag":"High"},
    "T3_resin_uptake":{"value":85 ,"unit":"%","ref":"95 - 120","flag":"Low"}
    }),
    now ,now 
    )
    ]
    cursor .executemany (
    "INSERT INTO lab_reports (report_id, patient_id, test_category, status, lab_technician, doctor_remarks, report_data, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
    reports 
    )


    cursor .execute (
    "INSERT INTO users (username, role, password_hash, created_at) VALUES (?, ?, ?, ?)",
    ("admin","hospital_admin",hash_secret (os.environ.get("DEV_ADMIN_PASSWORD", "admin123")),now )
    )


    cursor .execute ("""
    INSERT INTO patient_reported_issues (
        id, patient_id, symptoms, severity, duration, triage_level, ai_summary, doctor_notes, doctor_name, status, created_at, reviewed_at
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """,(
    "ISSUE-1001-DEMO","PAT-1001",
    "Persistent fatigue, mild shortness of breath upon stair climbing, occasional cold extremities for 2 weeks",
    "Moderate","1-2 Weeks","amber",
    "Symptoms correlate with microcytic hypochromic anemia. Iron studies and peripheral blood smear recommended.",
    "Patient shows microcytic anemia indices on recent CBC. Initiated oral iron therapy and dietary adjustments.",
    "Dr. Rajesh Varma (Medicover Vizag Hematology)","in_review",now ,now 
    ))


    reminders =[
    (
    "REM-1001-01","PAT-1001","ISSUE-1001-DEMO","daily_care",
    "Hydration & Iron Supplementation",
    "Take Ferrous Ascorbate 100mg once daily after lunch with Vitamin C (lemon juice or orange juice). Avoid taking with tea/dairy. Maintain minimum 2.5L daily water intake.",
    now [:10 ],"daily","active","Dr. Rajesh Varma (Hematology, Medicover Vizag)",now ,None 
    ),
    (
    "REM-1001-02","PAT-1001","ISSUE-1001-DEMO","diagnosis",
    "Repeat Complete Blood Count (CBC) Follow-Up",
    "Repeat CBC test at Medicover Vizag Laboratory to evaluate Hemoglobin and Reticulocyte recovery.",
    "2026-09-12","once","active","Dr. Rajesh Varma (Hematology, Medicover Vizag)",now ,None 
    ),
    (
    "REM-1001-03","PAT-1001",None ,"checkup",
    "Annual Comprehensive Health Checkup",
    "Schedule annual comprehensive metabolic panel and ECG at Medicover Hospital MVP Colony.",
    "2026-10-15","once","active","Medicover Preventive Health Desk",now ,None 
    )
    ]
    cursor .executemany ("""
    INSERT INTO patient_care_reminders (
        id, patient_id, issue_id, reminder_type, title, message, due_date, frequency, status, sent_by, created_at, acknowledged_at
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """,reminders )

    conn .commit ()
    print ("Database seeded with cryptographic security hashes and clinical care reminders.")





def authenticate_user (username :str ,password_plain :str )->Optional [Dict [str ,Any ]]:
    conn =get_db_connection ()
    cursor =conn .cursor ()
    cursor .execute ("SELECT * FROM users WHERE username = ?",(username ,))
    row =cursor .fetchone ()
    conn .close ()
    if row and verify_secret (password_plain ,row ['password_hash']):
        user_dict =dict (row )
        user_dict .pop ('password_hash',None )
        return user_dict 
    return None 

def normalize_patient_id(pid: str) -> List[str]:
    # Numeric aliases can accidentally join two distinct patients.
    return [str(pid or "").strip()]


def authenticate_patient (patient_id :str ,access_pin :str )->Optional [Dict [str ,Any ]]:
    conn =get_db_connection ()
    cursor =conn .cursor ()
    
    candidate_ids = normalize_patient_id(patient_id)
    placeholders = ','.join(['?'] * len(candidate_ids))
    cursor.execute(f"SELECT * FROM patients WHERE patient_id IN ({placeholders}) LIMIT 1", candidate_ids)
    row = cursor.fetchone()
    clean_pin = access_pin.strip()

    if row:
        if verify_secret(clean_pin, row["access_pin_hash"]):
            conn.close()
            p_dict = dict(row)
            p_dict.pop("access_pin_hash", None)
            return p_dict

    conn.close()
    return None


def generate_next_patient_id(conn=None) -> Tuple[str, str]:
    return "MCH-" + secrets.token_hex(12).upper(), f"PIN-{secrets.randbelow(900000) + 100000}"


def get_all_patients ()->List [Dict [str ,Any ]]:
    conn =get_db_connection ()
    cursor =conn .cursor ()
    cursor .execute ("SELECT id, patient_id, name, age, gender, contact, email, created_at FROM patients ORDER BY created_at DESC, id DESC")
    rows =[dict (row )for row in cursor .fetchall ()]
    conn .close ()
    return rows 

def get_all_patients_public ()->List [Dict [str ,Any ]]:
    """Returns all patients from SQLite ordered newest first with normalized fields."""
    conn =get_db_connection ()
    cursor =conn .cursor ()
    cursor .execute ("""
    SELECT id, patient_id, name, age, gender, contact as phone, email, created_at, 'Registered' as status
    FROM patients
    ORDER BY created_at DESC, id DESC
    """)
    rows =[dict (r )for r in cursor .fetchall ()]
    conn .close ()
    return rows

def get_patient_by_id (patient_id :str )->Optional [Dict [str ,Any ]]:
    conn =get_db_connection ()
    cursor =conn .cursor ()
    candidate_ids = normalize_patient_id(patient_id)
    placeholders = ','.join(['?'] * len(candidate_ids))
    cursor.execute(f"SELECT id, patient_id, name, age, gender, contact, email, created_at FROM patients WHERE patient_id IN ({placeholders}) LIMIT 1", candidate_ids)
    row =cursor .fetchone ()
    conn .close ()
    return dict (row )if row else None 

def _register_directory_entry(cursor, patient_id, pat_name, pat_age, pat_gender, pat_phone, pat_email, data):
    if not test_sqlite():
        cursor.execute("SELECT full_name FROM patient_admissions WHERE patient_id = ?", (patient_id,))
        records = cursor.fetchall()
        if any(row[0].strip().casefold() != pat_name.strip().casefold() for row in records):
            raise ValueError("Patient identity requires review")
        if not records:
            cursor.execute("""
                INSERT INTO patient_admissions (
                    admission_id, patient_id, full_name, age, gender, phone, email, address,
                    has_insurance, insurance_provider, policy_number, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ? = 1, ?, ?, 'Registered')
            """, ("REG-" + secrets.token_hex(12).upper(), patient_id, pat_name,
                  pat_age, pat_gender, pat_phone, pat_email, data.get("address"),
                  bool(data.get("insurance_covered") or data.get("has_insurance")),
                  data.get("insurance_provider"), data.get("policy_number")))



def create_patient(data: Dict[str, Any]) -> Dict[str, Any]:
    conn = get_db_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        generated_id, default_pin = generate_next_patient_id(conn)
        patient_id = data.get("patient_id") or generated_id
        raw_pin = data.get("access_pin") or data.get("pin") or default_pin
        cursor.execute("SELECT patient_id FROM patients WHERE patient_id = ?", (patient_id,))
        if cursor.fetchone():
            raise ValueError("Patient ID is already registered")
        if data.get("patient_id") and not test_sqlite():
            cursor.execute("SELECT 1 FROM patient_registry WHERE patient_id = ?", (patient_id,))
            if cursor.fetchone():
                raise ValueError("Patient ID is reserved. Verify the existing record first.")
        age, gender = int(data.get("age", 30)), data.get("gender", "Other")
        contact, email = data.get("contact", ""), data.get("email", "")
        cursor.execute("""
            INSERT INTO patients (patient_id, name, age, gender, contact, email, access_pin_hash, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (patient_id, data["name"], age, gender, contact, email, hash_secret(raw_pin), datetime.now().isoformat()))
        _register_directory_entry(cursor, patient_id, data["name"], age, gender, contact, email, data)
        cursor.execute("SELECT id, patient_id, name, age, gender, contact, email, created_at FROM patients WHERE patient_id = ?", (patient_id,))
        result = dict(cursor.fetchone())
        conn.commit()
        result["generated_pin"] = raw_pin
        return result
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def ensure_patient_exists (patient_id :str ,name :str ,age :int ,gender :str ,contact :str ="",email :str ="",access_pin :Optional [str ]=None )->Dict [str ,Any ]:
    """Retrieves an existing patient by ID or inserts a new persistent record if not present."""
    existing =get_patient_by_id (patient_id )
    if existing :
        return existing 

    return create_patient ({
    'patient_id':patient_id ,
    'name':name or f"Patient {patient_id }",
    'age':age or 30 ,
    'gender':gender or 'Other',
    'contact':contact ,
    'email':email ,
    'access_pin':access_pin
    })

def get_public_patients ()->List [Dict [str ,Any ]]:
    """Returns redacted patient directory for authorized staff UI without exposing PINs or unmasked PII."""
    conn =get_db_connection ()
    try:
        cursor =conn .cursor ()
        cursor .execute ("SELECT patient_id, name, age, gender, created_at FROM patients ORDER BY created_at DESC, id DESC")
        rows =[]
        seen_ids =set ()
        for r in cursor .fetchall ():
            pid =r ['patient_id']
            seen_ids .add (pid )
            rows .append ({
            "id":pid ,
            "patient_id":pid ,
            "name":r ['name'],
            "age":r ['age'],
            "gender":r ['gender'],
            "created_at":r ['created_at']
            })
    finally:
        conn .close ()

    rows .sort (key =lambda x :str (x .get ('created_at')or ''),reverse =True )
    return rows 

def get_all_reports ()->List [Dict [str ,Any ]]:
    conn =get_db_connection ()
    cursor =conn .cursor ()
    cursor .execute ("""
    SELECT r.*, 
           COALESCE(p.name, 'Patient ' || r.patient_id) as patient_name, 
           COALESCE(p.gender, 'Unspecified') as patient_gender, 
           COALESCE(p.age, '--') as patient_age
    FROM lab_reports r
    LEFT JOIN patients p ON TRIM(LOWER(r.patient_id)) = TRIM(LOWER(p.patient_id))
    ORDER BY r.id DESC
    """)
    rows =[]
    for r in cursor .fetchall ():
        item =dict (r )
        try:
            item ['report_data']=json .loads (item ['report_data'])
        except Exception:
            item ['report_data'] = {}
        rows .append (item )
    conn .close ()
    return rows 

def get_reports_by_patient (patient_id :str )->List [Dict [str ,Any ]]:
    if not patient_id:
        return []
    conn =get_db_connection ()
    cursor =conn .cursor ()
    candidate_ids = normalize_patient_id(patient_id)
    placeholders = ','.join(['?'] * len(candidate_ids))
    cursor .execute (f"""
    SELECT r.*, 
           COALESCE(p.name, 'Patient ' || r.patient_id) as patient_name, 
           COALESCE(p.gender, 'Unspecified') as patient_gender, 
           COALESCE(p.age, '--') as patient_age
    FROM lab_reports r
    LEFT JOIN patients p ON TRIM(LOWER(r.patient_id)) = TRIM(LOWER(p.patient_id))
    WHERE r.patient_id IN ({placeholders})
    ORDER BY r.id DESC
    """, candidate_ids)
    rows =[]
    for r in cursor .fetchall ():
        item =dict (r )
        try:
            item ['report_data']=json .loads (item ['report_data'])
        except Exception:
            item ['report_data'] = {}
        rows .append (item )
    conn .close ()
    return rows 

def get_report_by_id (report_id :str )->Optional [Dict [str ,Any ]]:
    conn =get_db_connection ()
    cursor =conn .cursor ()
    cursor .execute ("""
    SELECT r.*, p.name as patient_name, p.gender as patient_gender, p.age as patient_age, p.contact as patient_contact
    FROM lab_reports r
    JOIN patients p ON r.patient_id = p.patient_id
    WHERE r.report_id = ?
    """,(report_id ,))
    row =cursor .fetchone ()
    conn .close ()
    if not row :
        return None 
    item =dict (row )
    item ['report_data']=json .loads (item ['report_data'])
    return item 

def create_report (data :Dict [str ,Any ])->Dict [str ,Any ]:
    conn =get_db_connection ()
    cursor =conn .cursor ()
    now =datetime .now ().isoformat ()

    patient_id = data.get('patient_id', '').strip()
    # Guard: Ensure patient exists in SQLite to satisfy FOREIGN KEY (patient_id) REFERENCES patients (patient_id)
    cursor.execute("SELECT patient_id FROM patients WHERE patient_id = ?", (patient_id,))
    if not cursor.fetchone():
        # Attempt to resolve demographic details from Supabase admissions
        p_name = data.get('patient_name') or f"Patient {patient_id}"
        p_age = data.get('patient_age', 0)
        p_gender = data.get('patient_gender', 'Not provided')
        try:
            from disease_prediction.hospital_operations.supabase_client import SupabaseHospitalClient
            supa_p = SupabaseHospitalClient.list_patients(query=patient_id, limit=1)
            if supa_p:
                p_name = supa_p[0].get('full_name') or supa_p[0].get('name') or p_name
                p_age = supa_p[0].get('age') or p_age
                p_gender = supa_p[0].get('gender') or p_gender
        except Exception:
            pass
        cursor.execute(
            "INSERT INTO patients (patient_id, name, age, gender, contact, email, access_pin_hash, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (patient_id, p_name, p_age, p_gender, 'Not provided', 'Not provided', hash_secret("123456"), now)
        )
        conn.commit()

    report_id =data .get ('report_id')
    if not report_id :
        year =datetime .now ().year 
        cursor .execute ("SELECT COUNT(*) as count FROM lab_reports")
        cnt =cursor .fetchone ()['count']+1 
        report_id =f"REP-{year }-{cnt :03d}"

    report_data_json =json .dumps (data ['report_data'])

    cursor .execute ("SELECT report_id FROM lab_reports WHERE report_id = ?",(report_id ,))
    if cursor .fetchone ():
        cursor .execute (
        "UPDATE lab_reports SET patient_id = ?, test_category = ?, status = ?, lab_technician = ?, doctor_remarks = ?, report_data = ?, updated_at = ? WHERE report_id = ?",
        (patient_id,data ['test_category'],data .get ('status','Finalized'),data .get ('lab_technician',''),data .get ('doctor_remarks',''),report_data_json ,now ,report_id )
        )
    else :
        cursor .execute (
        "INSERT INTO lab_reports (report_id, patient_id, test_category, status, lab_technician, doctor_remarks, report_data, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (report_id ,patient_id,data ['test_category'],data .get ('status','Finalized'),data .get ('lab_technician',''),data .get ('doctor_remarks',''),report_data_json ,now ,now )
        )
    conn .commit ()
    conn .close ()

    # Real-time synchronization with Supabase ERP (lab_order_to_result)
    try:
        from disease_prediction.hospital_operations.supabase_client import SupabaseHospitalClient
        conn_supa = SupabaseHospitalClient.get_connection()
        cur_supa = conn_supa.cursor()
        cur_supa.execute("""
        INSERT INTO lab_order_to_result (
            order_id, patient_id, test_name, priority, department,
            ordered_at, collected_at, resulted_at, turnaround_hours, is_delayed, status
        ) VALUES (
            %s, %s, %s, %s, %s,
            NOW() - INTERVAL '1 hour', NOW() - INTERVAL '30 minutes', NOW(), 1.0, FALSE, %s
        )
        ON CONFLICT (order_id) DO UPDATE SET
            status = EXCLUDED.status,
            resulted_at = EXCLUDED.resulted_at;
        """, (
            report_id, patient_id, data['test_category'], 'Routine', 'Diagnostic Pathology', data.get('status', 'Finalized')
        ))
        conn_supa.commit()
        conn_supa.close()
    except Exception as supa_sync_err:
        print(f"[SUPABASE-SYNC-NOTICE] Lab report sync to Supabase: {supa_sync_err}")

    return get_report_by_id (report_id )

def update_report (report_id :str ,data :Dict [str ,Any ])->Optional [Dict [str ,Any ]]:
    conn =get_db_connection ()
    cursor =conn .cursor ()
    now =datetime .now ().isoformat ()


    cursor .execute ("SELECT status FROM lab_reports WHERE report_id = ?",(report_id ,))
    row =cursor .fetchone ()
    if not row :
        conn .close ()
        return None 

    report_data_json =json .dumps (data ['report_data'])
    cursor .execute ("""
    UPDATE lab_reports
    SET status = ?, lab_technician = ?, doctor_remarks = ?, report_data = ?, updated_at = ?
    WHERE report_id = ?
    """,(data .get ('status','Finalized'),data .get ('lab_technician',''),data .get ('doctor_remarks',''),report_data_json ,now ,report_id ))
    conn .commit ()
    conn .close ()

    # Sync status update to Supabase
    try:
        from disease_prediction.hospital_operations.supabase_client import SupabaseHospitalClient
        conn_supa = SupabaseHospitalClient.get_connection()
        cur_supa = conn_supa.cursor()
        cur_supa.execute("""
        UPDATE lab_order_to_result
        SET status = %s, resulted_at = NOW()
        WHERE order_id = %s;
        """, (data.get('status', 'Finalized'), report_id))
        conn_supa.commit()
        conn_supa.close()
    except Exception as supa_sync_err:
        print(f"[SUPABASE-SYNC-NOTICE] Lab report update sync to Supabase: {supa_sync_err}")

    return get_report_by_id (report_id )

def save_ml_prediction (pred_data :Dict [str ,Any ]):
    conn =get_db_connection ()
    cursor =conn .cursor ()
    now =datetime .now ().isoformat ()

    cursor .execute ("""
    INSERT INTO ml_predictions (
        patient_id, report_id, disease, prediction, confidence, risk_level, model_version, model_used, input_snapshot, disclaimer, created_at
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """,(
    pred_data ['patient_id'],pred_data ['report_id'],pred_data ['disease'],
    pred_data ['prediction'],float (pred_data ['confidence']),pred_data .get ('risk_level',''),
    pred_data ['model_version'],pred_data ['model_used'],
    json .dumps (pred_data .get ('input_snapshot',{})),
    pred_data ['disclaimer'],now 
    ))
    conn .commit ()
    conn .close ()

def get_predictions_by_report (report_id :str )->List [Dict [str ,Any ]]:
    conn =get_db_connection ()
    cursor =conn .cursor ()
    cursor .execute ("SELECT * FROM ml_predictions WHERE report_id = ? ORDER BY id DESC",(report_id ,))
    rows =[]
    for r in cursor .fetchall ():
        item =dict (r )
        item ['input_snapshot']=json .loads (item ['input_snapshot'])
        rows .append (item )
    conn .close ()
    return rows 




def delete_report (report_id :str )->bool :
    """Deletes a report and associated ML prediction audit records."""
    conn =get_db_connection ()
    cursor =conn .cursor ()
    cursor .execute ("DELETE FROM ml_predictions WHERE report_id = ?",(report_id ,))
    cursor .execute ("DELETE FROM lab_reports WHERE report_id = ?",(report_id ,))
    deleted =cursor .rowcount >0 
    conn .commit ()
    conn .close ()
    return deleted 

def delete_all_reports ()->int :
    """Deletes all laboratory reports and prediction logs."""
    conn =get_db_connection ()
    cursor =conn .cursor ()
    cursor .execute ("DELETE FROM ml_predictions")
    cursor .execute ("DELETE FROM lab_reports")
    count =cursor .rowcount 
    conn .commit ()
    conn .close ()
    return count 

def reset_to_clean_seed ():
    if not test_sqlite():
        raise RuntimeError("Demo reset is disabled on Supabase")
    """Resets database to the 4 canonical demo patients and 4 canonical reports."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("PRAGMA foreign_keys = OFF")
    tables_to_clear = [
        "case_history_records", "case_documents", "case_consents", "clinical_cases",
        "patient_care_reminders", "patient_reported_issues", "patient_appointments",
        "shared_sessions_v2", "shared_sessions", "report_analyses", "ml_predictions",
        "lab_reports", "patients", "users"
    ]
    for tbl in tables_to_clear:
        try:
            cursor.execute(f"DELETE FROM {tbl}")
        except Exception:
            pass
    cursor.execute("PRAGMA foreign_keys = ON")
    conn.commit()
    seed_demo_data(conn)
    conn.close()





def save_report_analysis (
analysis_id :str ,
patient_id :Optional [str ],
source_filename :str ,
file_type :str ,
extracted_data :List [Dict [str ,Any ]],
ai_analysis :Dict [str ,Any ],
ml_results :Dict [str ,Any ],
overall_attention :str 
)->Dict [str ,Any ]:
    """Persists a complete AI report analysis record."""
    conn =get_db_connection ()
    cursor =conn .cursor ()
    created_at =datetime .now ().isoformat ()

    cursor .execute ("""
    INSERT INTO report_analyses (
        analysis_id, patient_id, source_filename, file_type,
        extracted_data, ai_analysis, ml_results, overall_attention, created_at
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """,(
    analysis_id ,
    patient_id ,
    source_filename ,
    file_type ,
    json .dumps (extracted_data ),
    json .dumps (ai_analysis ),
    json .dumps (ml_results ),
    overall_attention ,
    created_at 
    ))
    conn .commit ()
    conn .close ()

    return {
    "analysis_id":analysis_id ,
    "patient_id":patient_id ,
    "source_filename":source_filename ,
    "file_type":file_type ,
    "extracted_data":extracted_data ,
    "ai_analysis":ai_analysis ,
    "ml_results":ml_results ,
    "overall_attention":overall_attention ,
    "created_at":created_at 
    }


def get_report_analysis_by_id (analysis_id :str )->Optional [Dict [str ,Any ]]:
    """Retrieves an analysis record by analysis_id."""
    conn =get_db_connection ()
    cursor =conn .cursor ()
    cursor .execute ("SELECT * FROM report_analyses WHERE analysis_id = ?",(analysis_id ,))
    row =cursor .fetchone ()
    conn .close ()
    if not row :
        return None 

    return {
    "id":row ["id"],
    "analysis_id":row ["analysis_id"],
    "patient_id":row ["patient_id"],
    "source_filename":row ["source_filename"],
    "file_type":row ["file_type"],
    "extracted_data":json .loads (row ["extracted_data"]),
    "ai_analysis":json .loads (row ["ai_analysis"]),
    "ml_results":json .loads (row ["ml_results"]),
    "overall_attention":row ["overall_attention"],
    "created_at":row ["created_at"]
    }


def get_patient_report_analyses (patient_id :str )->List [Dict [str ,Any ]]:
    """Retrieves all report analyses associated with a specific patient."""
    conn =get_db_connection ()
    cursor =conn .cursor ()
    cursor .execute ("SELECT * FROM report_analyses WHERE patient_id = ? ORDER BY created_at DESC",(patient_id ,))
    rows =cursor .fetchall ()
    conn .close ()

    results =[]
    for row in rows :
        results .append ({
        "id":row ["id"],
        "analysis_id":row ["analysis_id"],
        "patient_id":row ["patient_id"],
        "source_filename":row ["source_filename"],
        "file_type":row ["file_type"],
        "extracted_data":json .loads (row ["extracted_data"]),
        "ai_analysis":json .loads (row ["ai_analysis"]),
        "ml_results":json .loads (row ["ml_results"]),
        "overall_attention":row ["overall_attention"],
        "created_at":row ["created_at"]
        })
    return results 


def get_all_report_analyses ()->List [Dict [str ,Any ]]:
    """Retrieves all report analyses across the platform (for staff/admin review)."""
    conn =get_db_connection ()
    cursor =conn .cursor ()
    cursor .execute ("SELECT * FROM report_analyses ORDER BY created_at DESC")
    rows =cursor .fetchall ()
    conn .close ()

    results =[]
    for row in rows :
        results .append ({
        "id":row ["id"],
        "analysis_id":row ["analysis_id"],
        "patient_id":row ["patient_id"],
        "source_filename":row ["source_filename"],
        "file_type":row ["file_type"],
        "extracted_data":json .loads (row ["extracted_data"]),
        "ai_analysis":json .loads (row ["ai_analysis"]),
        "ml_results":json .loads (row ["ml_results"]),
        "overall_attention":row ["overall_attention"],
        "created_at":row ["created_at"]
        })
    return results 






import random 
from datetime import datetime ,timedelta 

def _ensure_shared_sessions_table (cursor ):
    if not test_sqlite():
        return
    cursor .execute ("""
    CREATE TABLE IF NOT EXISTS shared_sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        patient_id TEXT NOT NULL,
        data_payload TEXT NOT NULL,
        access_pin TEXT UNIQUE NOT NULL,
        expires_at TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    """)

def create_shared_session (patient_id :str ,data_payload :Dict [str ,Any ])->str :
    """
    Generates a unique 6-digit PIN and stores the session payload.
    The session expires after 24 hours.
    Returns the 6-digit PIN string.
    """
    conn =get_db_connection ()
    cursor =conn .cursor ()
    _ensure_shared_sessions_table (cursor )
    now =datetime .now ()
    expires_at =(now +timedelta (hours =24 )).isoformat ()
    created_at =now .isoformat ()
    payload_json =json .dumps (data_payload )


    for _ in range (10 ):
        pin = f"{secrets.randbelow(900000) + 100000}"
        cursor .execute ("SELECT id FROM shared_sessions WHERE access_pin = ?",(pin ,))
        if not cursor .fetchone ():
            break 
    else :
        conn .close ()
        raise RuntimeError ("Could not generate a unique PIN. Please try again.")

    cursor .execute ("""
    INSERT INTO shared_sessions (patient_id, data_payload, access_pin, expires_at, created_at)
    VALUES (?, ?, ?, ?, ?)
    """,(patient_id ,payload_json ,pin ,expires_at ,created_at ))
    conn .commit ()
    conn .close ()
    return pin 


def get_shared_session_by_pin (pin :str )->Optional [Dict [str ,Any ]]:
    """
    Retrieves a shared session by PIN. Returns None if not found or expired.
    """
    conn =get_db_connection ()
    cursor =conn .cursor ()
    _ensure_shared_sessions_table (cursor )
    cursor .execute ("SELECT * FROM shared_sessions WHERE access_pin = ?",(pin .strip (),))
    row =cursor .fetchone ()
    conn .close ()

    if not row :
        return None 


    expires_at =datetime .fromisoformat (row ["expires_at"])
    if datetime .now ()>expires_at :
        return None 

    return {
    "id":row ["id"],
    "patient_id":row ["patient_id"],
    "data_payload":json .loads (row ["data_payload"]),
    "access_pin":row ["access_pin"],
    "expires_at":row ["expires_at"],
    "created_at":row ["created_at"]
    }





def get_patient_timeline (
    patient_id :str ,
    start_date :Optional [str ]=None ,
    end_date :Optional [str ]=None ,
)->List [Dict [str ,Any ]]:
    """
    Fetches a unified chronological longitudinal health timeline for a patient.
    Explicitly separates documented clinical records, patient-reported issues, and AI-generated observations.
    """
    conn =get_db_connection ()
    cursor =conn .cursor ()
    timeline_items =[]

    cursor .execute ("""
    SELECT report_id, test_category, status, verification_state, verified_by, doctor_remarks, created_at
    FROM lab_reports
    WHERE patient_id = ?
    ORDER BY created_at DESC
    """,(patient_id ,))
    for r in cursor .fetchall ():
        remarks =r ["doctor_remarks"]or ""
        summary_text =remarks [:140 ]+"..."if len (remarks )>140 else remarks 
        wf_state =r ["verification_state"]or "Pending review"
        timeline_items .append ({
        "type":"lab_report",
        "information_source":"documented_clinical",
        "verification_state":wf_state ,
        "verified_by":r ["verified_by"],
        "icon":"📋",
        "title":f"{r ['test_category'].title ()} — Lab Report",
        "summary":summary_text or "Laboratory report recorded.",
        "status":r ["status"],
        "id":r ["report_id"],
        "date":r ["created_at"]
        })

    cursor .execute ("""
    SELECT analysis_id, source_filename, overall_attention, created_at
    FROM report_analyses
    WHERE patient_id = ?
    ORDER BY created_at DESC
    """,(patient_id ,))
    for r in cursor .fetchall ():
        attention =r ["overall_attention"]or "NORMAL"
        timeline_items .append ({
        "type":"ai_analysis",
        "information_source":"ai_generated",
        "verification_state":"AI-Generated Observation",
        "icon":"🤖",
        "title":f"AI Report Analysis — {r ['source_filename']}",
        "summary":f"AI clinical observation (requires clinician review). Attention level: {attention }.",
        "status":attention ,
        "id":r ["analysis_id"],
        "date":r ["created_at"]
        })

    try :
        cursor .execute ("""
        SELECT appointment_id, department, doctor_name, appointment_date, time_slot, status, created_at
        FROM patient_appointments
        WHERE patient_id = ?
        ORDER BY created_at DESC
        """,(patient_id ,))
        for r in cursor .fetchall ():
            timeline_items .append ({
            "type":"appointment",
            "information_source":"documented_clinical",
            "icon":"📅",
            "title":f"OPD Visit — {r ['department'] or 'General Medicine'}",
            "summary":f"Doctor: {r ['doctor_name'] or 'Attending Clinician'} ({r ['appointment_date'] or ''} {r ['time_slot'] or ''})".strip (),
            "status":r ["status"]or "Scheduled",
            "id":r ["appointment_id"],
            "date":r ["created_at"]or r ["appointment_date"]
            })
    except Exception :
        pass 

    try :
        cursor .execute ("""
        SELECT rx_id, doctor_name, diagnosis, created_at
        FROM patient_prescriptions
        WHERE patient_id = ?
        ORDER BY id DESC
        """,(patient_id ,))
        for r in cursor .fetchall ():
            timeline_items .append ({
            "type":"prescription",
            "information_source":"documented_clinical",
            "verification_state":"Clinician-Verified",
            "icon":"💊",
            "title":"Clinician Prescription",
            "summary":(r ["diagnosis"]or f"Issued by {r ['doctor_name'] or 'Physician'}")[:140 ],
            "status":"Issued",
            "id":r ["rx_id"],
            "date":r ["created_at"]
            })
    except Exception :
        pass 

    try :
        cursor .execute ("""
        SELECT id, symptoms, severity, triage_level, doctor_notes, status, created_at
        FROM patient_reported_issues
        WHERE patient_id = ?
        ORDER BY created_at DESC
        """,(patient_id ,))
        for r in cursor .fetchall ():
            timeline_items .append ({
            "type":"patient_reported_symptom",
            "information_source":"patient_reported",
            "icon":"🩺",
            "title":f"Patient-Reported Symptoms ({r ['severity'] or 'Unspecified'})",
            "summary":(r ["symptoms"]or "")[:140 ],
            "clinician_annotation":r ["doctor_notes"],
            "status":r ["status"]or "open",
            "id":r ["id"],
            "date":r ["created_at"]
            })
    except Exception :
        pass 

    conn .close ()

    if start_date :
        timeline_items =[item for item in timeline_items if str (item .get ("date")or "")[:10 ]>=start_date ]
    if end_date :
        timeline_items =[item for item in timeline_items if str (item .get ("date")or "")[:10 ]<=end_date ]

    timeline_items .sort (key =lambda x :str (x .get ("date")or ""),reverse =True )
    return timeline_items 





def _ensure_issues_and_reminders_tables (cursor ):
    if not test_sqlite():
        return
    """Self-healing migration guaranteeing tables exist even if DB was initialized prior."""
    cursor .execute ("""
    CREATE TABLE IF NOT EXISTS patient_reported_issues (
        id TEXT PRIMARY KEY,
        patient_id TEXT NOT NULL,
        symptoms TEXT NOT NULL,
        severity TEXT,
        duration TEXT,
        triage_level TEXT DEFAULT 'green',
        ai_summary TEXT,
        doctor_notes TEXT,
        doctor_name TEXT,
        status TEXT DEFAULT 'open',
        created_at TEXT NOT NULL,
        reviewed_at TEXT
    );
    """)
    cursor .execute ("""
    CREATE TABLE IF NOT EXISTS patient_care_reminders (
        id TEXT PRIMARY KEY,
        patient_id TEXT NOT NULL,
        issue_id TEXT,
        reminder_type TEXT NOT NULL,
        title TEXT NOT NULL,
        message TEXT NOT NULL,
        due_date TEXT,
        frequency TEXT,
        status TEXT DEFAULT 'active',
        sent_by TEXT DEFAULT 'Dr. Medicover Clinical Desk',
        created_at TEXT NOT NULL,
        acknowledged_at TEXT
    );
    """)


def create_reported_issue (
patient_id :str ,
symptoms :str ,
severity :Optional [str ]=None ,
duration :Optional [str ]=None ,
triage_level :str ="green",
ai_summary :Optional [str ]=None 
)->Dict [str ,Any ]:
    conn =get_db_connection ()
    cursor =conn .cursor ()
    _ensure_issues_and_reminders_tables (cursor )

    issue_id =f"ISSUE-{int (time .time ())}-{secrets .token_hex (2 ).upper ()}"
    now_iso =datetime .now ().isoformat ()

    cursor .execute ("""
    INSERT INTO patient_reported_issues (
        id, patient_id, symptoms, severity, duration, triage_level, ai_summary, doctor_notes, doctor_name, status, created_at, reviewed_at
    ) VALUES (?, ?, ?, ?, ?, ?, ?, '', '', 'open', ?, NULL)
    """,(issue_id ,patient_id ,symptoms ,severity ,duration ,triage_level ,ai_summary ,now_iso ))

    conn .commit ()
    conn .close ()

    return {
    "id":issue_id ,
    "patient_id":patient_id ,
    "symptoms":symptoms ,
    "severity":severity ,
    "duration":duration ,
    "triage_level":triage_level ,
    "ai_summary":ai_summary ,
    "status":"open",
    "created_at":now_iso 
    }


def get_reported_issues (patient_id :Optional [str ]=None ,status :Optional [str ]=None )->List [Dict [str ,Any ]]:
    conn =get_db_connection ()
    cursor =conn .cursor ()
    _ensure_issues_and_reminders_tables (cursor )

    query ="""
    SELECT i.*, p.name as patient_name, p.age as patient_age, p.gender as patient_gender
    FROM patient_reported_issues i
    LEFT JOIN patients p ON i.patient_id = p.patient_id
    WHERE 1=1
    """
    params =[]
    if patient_id :
        query +=" AND i.patient_id = ?"
        params .append (patient_id )
    if status :
        query +=" AND i.status = ?"
        params .append (status )

    query +=" ORDER BY i.created_at DESC"

    cursor .execute (query ,tuple (params ))
    rows =[dict (r )for r in cursor .fetchall ()]
    conn .close ()
    return rows 


def update_reported_issue (
issue_id :str ,
doctor_notes :str ,
status :str ="in_review",
doctor_name :str ="Dr. Medicover Specialist"
)->Optional [Dict [str ,Any ]]:
    conn =get_db_connection ()
    cursor =conn .cursor ()
    _ensure_issues_and_reminders_tables (cursor )

    now_iso =datetime .now ().isoformat ()
    cursor .execute ("""
    UPDATE patient_reported_issues
    SET doctor_notes = ?, status = ?, doctor_name = ?, reviewed_at = ?
    WHERE id = ?
    """,(doctor_notes ,status ,doctor_name ,now_iso ,issue_id ))

    conn .commit ()

    cursor .execute ("SELECT * FROM patient_reported_issues WHERE id = ?",(issue_id ,))
    row =cursor .fetchone ()
    conn .close ()
    return dict (row )if row else None 


def create_care_reminder (
patient_id :str ,
reminder_type :str ,
title :str ,
message :str ,
due_date :Optional [str ]=None ,
frequency :Optional [str ]="once",
sent_by :str ="Dr. Medicover Clinical Desk",
issue_id :Optional [str ]=None 
)->Dict [str ,Any ]:
    conn =get_db_connection ()
    cursor =conn .cursor ()
    _ensure_issues_and_reminders_tables (cursor )

    reminder_id =f"REM-{int (time .time ())}-{secrets .token_hex (2 ).upper ()}"
    now_iso =datetime .now ().isoformat ()

    cursor .execute ("""
    INSERT INTO patient_care_reminders (
        id, patient_id, issue_id, reminder_type, title, message, due_date, frequency, status, sent_by, created_at, acknowledged_at
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, NULL)
    """,(reminder_id ,patient_id ,issue_id ,reminder_type ,title ,message ,due_date ,frequency ,sent_by ,now_iso ))

    conn .commit ()
    conn .close ()

    return {
    "id":reminder_id ,
    "patient_id":patient_id ,
    "issue_id":issue_id ,
    "reminder_type":reminder_type ,
    "title":title ,
    "message":message ,
    "due_date":due_date ,
    "frequency":frequency ,
    "status":"active",
    "sent_by":sent_by ,
    "created_at":now_iso 
    }


def get_patient_reminders (patient_id :str ,status :Optional [str ]=None )->List [Dict [str ,Any ]]:
    conn =get_db_connection ()
    cursor =conn .cursor ()
    _ensure_issues_and_reminders_tables (cursor )

    query = """
        SELECT r.*, s.id AS sms_id, s.status AS sms_status, s.sent_at AS sms_sent_at
        FROM patient_care_reminders r
        LEFT JOIN (
            SELECT reminder_id, MAX(id) as max_id FROM sms_outbox WHERE reminder_id IS NOT NULL GROUP BY reminder_id
        ) latest_sms ON r.id = latest_sms.reminder_id
        LEFT JOIN sms_outbox s ON s.id = latest_sms.max_id
        WHERE r.patient_id = ?
    """
    params = [patient_id]
    if status:
        query += " AND r.status = ?"
        params.append(status)

    query += " ORDER BY r.created_at DESC"
    cursor.execute(query, tuple(params))
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return rows 


def acknowledge_care_reminder (reminder_id :str )->Optional [Dict [str ,Any ]]:
    conn =get_db_connection ()
    cursor =conn .cursor ()
    _ensure_issues_and_reminders_tables (cursor )

    now_iso =datetime .now ().isoformat ()
    cursor .execute ("""
    UPDATE patient_care_reminders
    SET status = 'completed', acknowledged_at = ?
    WHERE id = ?
    """,(now_iso ,reminder_id ))

    conn .commit ()
    cursor .execute ("SELECT * FROM patient_care_reminders WHERE id = ?",(reminder_id ,))
    row =cursor .fetchone ()
    conn .close ()
    return dict (row )if row else None 





def backup_database (destination_dir :Optional [str ]=None )->str :
    if not test_sqlite():
        raise RuntimeError("Use a PostgreSQL backup for Supabase")
    if not destination_dir :
        destination_dir =BACKUP_DIR 
    os .makedirs (destination_dir ,exist_ok =True )

    timestamp =datetime .now ().strftime ("%Y%m%d_%H%M%S")
    backup_file =os .path .join (destination_dir ,f"pathology_backup_{timestamp }.db")


    conn =get_db_connection ()
    backup_conn =sqlite3 .connect (backup_file )
    with backup_conn :
        conn .backup (backup_conn ,pages =100 )
    backup_conn .close ()
    conn .close ()

    return backup_file 





VISIT_SLOTS = (
    "09:00 AM - 09:30 AM", "10:00 AM - 10:30 AM", "11:30 AM - 12:00 PM",
    "02:30 PM - 03:00 PM", "04:30 PM - 05:00 PM", "06:00 PM - 06:30 PM",
)


def validate_visit_time(day, slot):
    from datetime import timezone
    if slot not in VISIT_SLOTS:
        raise ValueError("Choose a listed appointment time.")
    try:
        start = datetime.strptime(day + " " + slot.split(" - ")[0], "%Y-%m-%d %I:%M %p")
    except (TypeError, ValueError):
        raise ValueError("Choose a valid appointment date.") from None
    india = timezone(timedelta(hours=5, minutes=30))
    if start.date().isoformat() != day or start.replace(tzinfo=india) <= datetime.now(india):
        raise ValueError("Choose a future appointment time in IST.")


def check_visit_overlap(cursor, patient_id, day, slot, exclude=""):
    cursor.execute("""
        SELECT 1 FROM patient_appointments
        WHERE patient_id=? AND appointment_date=? AND time_slot=? AND appointment_id<>?
        AND lower(trim(status)) NOT IN ('cancelled','canceled','no-show','no show','completed','done','discharged')
    """, (patient_id, day, slot, exclude))
    if cursor.fetchone():
        raise ValueError("You already have a visit at that time. Choose a different slot.")


def change_patient_visit(patient_id, appointment_id, change):
    """Serialize with queue calls and reject edits based on stale passes."""
    conn = get_db_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        key = (patient_id, appointment_id)
        cursor.execute("SELECT * FROM patient_appointments WHERE patient_id=? AND appointment_id=?", key)
        visit = cursor.fetchone()
        if not visit:
            return None
        if (visit["status"].strip().lower() not in ("confirmed", "pending", "waiting")
                or visit["appointment_date"] < opd_today()
                or visit["appointment_date"] != change["expected_date"]
                or visit["time_slot"] != change["expected_slot"]):
            raise ValueError("This visit has changed or is no longer editable. Refresh your visits.")
        if change["action"] == "cancel":
            cursor.execute("""
                UPDATE patient_appointments SET status='Cancelled'
                WHERE patient_id=? AND appointment_id=?
            """, key)
        elif change["action"] == "reschedule":
            day, slot = change.get("date"), change.get("slot")
            validate_visit_time(day, slot)
            if day == visit["appointment_date"] and slot == visit["time_slot"]:
                raise ValueError("Choose a different date or time.")
            check_visit_overlap(cursor, patient_id, day, slot, appointment_id)
            cursor.execute("""
                UPDATE patient_appointments SET appointment_date=?, time_slot=?, status='Confirmed'
                WHERE patient_id=? AND appointment_id=?
            """, (day, slot, *key))
        else:
            raise ValueError("Unsupported visit change.")
        cursor.execute("SELECT * FROM patient_appointments WHERE patient_id=? AND appointment_id=?", key)
        result = _sanitize_appointment_row(dict(cursor.fetchone()))
        conn.commit()
        return result
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def daily_schedule(day):
    conn = get_db_connection()
    try:
        rows = conn.execute("""
            SELECT appointment_id, patient_id, full_name, doctor_name, department,
                   appointment_date, time_slot, room_number, token_number, status
            FROM patient_appointments WHERE appointment_date=? ORDER BY id
        """, (day,)).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def verify_encounter(cursor, patient_id, appointment_id, completing):
    cursor.execute("SELECT name FROM patients WHERE patient_id=?", (patient_id,))
    patient = cursor.fetchone()
    if not patient:
        raise ValueError("Choose a registered patient.")
    if appointment_id:
        cursor.execute("""SELECT status, appointment_date FROM patient_appointments
            WHERE appointment_id=? AND patient_id=?""", (appointment_id, patient_id))
        visit = cursor.fetchone()
        if not visit or visit["status"].strip().lower() in ("cancelled", "canceled", "no-show", "no show"):
            raise ValueError("Select a valid appointment for this patient.")
        if completing and visit["appointment_date"] != opd_today():
            raise ValueError("Only today's visits can be completed from this desk.")
    elif completing:
        raise ValueError("Select the visit in today's queue before completing it.")
    return patient["name"]


def register_patient_appointment (data :Dict [str ,Any ])->Dict [str ,Any ]:
    conn = get_db_connection()
    conn.execute("BEGIN IMMEDIATE")
    try:
        cursor = conn.cursor()
        timestamp_suffix = datetime.now().strftime("%y%m%d%H%M")
        rand_suffix = secrets.token_hex(10).upper()
        appointment_id = f"APT-{timestamp_suffix}-{rand_suffix}"

        supplied_pid = data.get("patient_id")
        existing_pat = None
        if supplied_pid:
            cursor.execute("SELECT * FROM patients WHERE patient_id = ?", (supplied_pid,))
            existing_pat = cursor.fetchone()

        csprng_pin = f"PIN-{secrets.randbelow(900000) + 100000}"
        if not supplied_pid:
            patient_id, _ = generate_next_patient_id(conn)
            raw_pin = data.get("access_pin") or data.get("pin") or csprng_pin
        else:
            patient_id = supplied_pid
            raw_pin = data.get("access_pin") or data.get("pin") or csprng_pin

        now_iso = datetime.now().isoformat()
        pat_name = data.get("full_name") or data.get("name") or "Patient"
        pat_age = int(data.get("age", 30))
        pat_gender = data.get("gender", "Male")
        pat_phone = data.get("phone", "")
        pat_email = data.get("email", "")
        pin_hashed = hash_secret(raw_pin)

        if not existing_pat:
            if supplied_pid and not test_sqlite():
                raise ValueError("Use an existing clinical ID or omit it for a new registration")
            cursor.execute("""
            INSERT INTO patients (patient_id, name, age, gender, contact, email, access_pin_hash, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                patient_id,
                pat_name,
                pat_age,
                pat_gender,
                pat_phone,
                pat_email,
                pin_hashed,
                now_iso,
            ))
        elif existing_pat["name"].strip().casefold() != pat_name.strip().casefold():
            raise ValueError("Patient identity requires review")

        if existing_pat and data.get("time_slot") in VISIT_SLOTS:
            check_visit_overlap(cursor, patient_id, data.get("appointment_date") or opd_today(), data["time_slot"])
        _register_directory_entry(cursor, patient_id, pat_name, pat_age, pat_gender, pat_phone, pat_email, data)

        dept_val = data.get("department") or "General Medicine"
        room_num, token_prefix, default_doc = resolve_opd_room(dept_val, data.get("room_number"))
        next_tok_num = _next_room_token_number(cursor, room_num)
        token_str = f"#{token_prefix}-{next_tok_num:02d}"

        cursor.execute("""
        INSERT INTO patient_appointments (
            appointment_id, patient_id, full_name, age, gender, phone, email, address,
            emergency_contact, department, doctor_name, appointment_date, time_slot,
            reason_for_visit, has_insurance, insurance_provider, policy_number, status,
            access_pin, access_pin_hash, room_number, token_number, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Confirmed', ?, ?, ?, ?, ?)
        """, (
            appointment_id,
            patient_id,
            pat_name,
            pat_age,
            pat_gender,
            pat_phone,
            pat_email,
            data.get("address") or "",
            data.get("emergency_contact") or "",
            dept_val,
            data.get("doctor_name") or data.get("doctor") or default_doc,
            data.get("appointment_date") or opd_today(),
            data.get("time_slot") or data.get("appointment_time") or "10:00 AM - 10:30 AM",
            data.get("reason_for_visit") or data.get("reason") or data.get("symptoms") or "General Clinical Consultation",
            1 if (data.get("has_insurance") or data.get("insurance_covered")) else 0,
            data.get("insurance_provider") or "",
            data.get("policy_number") or "",
            "[HASHED]",
            pin_hashed,
            room_num,
            token_str,
            now_iso,
        ))
        conn.commit()

        cursor.execute("SELECT * FROM patient_appointments WHERE appointment_id = ?", (appointment_id,))
        new_apt = cursor.fetchone()
        res = dict(new_apt)
        res.pop("access_pin_hash", None)
        res.pop("access_pin", None)
        if not existing_pat:
            # Return generated temporary access PIN strictly once on initial registration response
            res["access_pin"] = raw_pin
            res["pin"] = raw_pin
        res["patient_id"] = patient_id
        return res
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _sanitize_appointment_row(row_dict: Dict[str, Any]) -> Dict[str, Any]:
    row_dict.pop("access_pin", None)
    row_dict.pop("access_pin_hash", None)
    return row_dict


def list_patient_appointments (patient_id :Optional [str ]=None ,limit :int =50 )->List [Dict [str ,Any ]]:
    conn =get_db_connection ()
    try:
        cursor =conn .cursor ()
        if patient_id :
            cursor .execute ("SELECT * FROM patient_appointments WHERE patient_id = ? ORDER BY id DESC LIMIT ?",(patient_id ,limit ))
        else :
            cursor .execute ("SELECT * FROM patient_appointments ORDER BY id DESC LIMIT ?",(limit ,))
        return [_sanitize_appointment_row(dict (r ))for r in cursor .fetchall ()]
    finally:
        conn .close ()


def get_patient_appointment (appointment_id :str )->Optional [Dict [str ,Any ]]:
    conn =get_db_connection ()
    try:
        cursor =conn .cursor ()
        cursor .execute ("SELECT * FROM patient_appointments WHERE appointment_id = ?",(appointment_id ,))
        row =cursor .fetchone ()
        return _sanitize_appointment_row(dict (row ))if row else None
    finally:
        conn .close () 


# ==============================================================================
# SIH CLINICAL CASE-TAKING DATABASE HELPERS
# ==============================================================================

def create_clinical_case(
    patient_id: str,
    chief_complaint: str = "",
    abha_id: Optional[str] = None,
    consent_text: str = "Standard SIH Clinical Case Taking Consent"
) -> Dict[str, Any]:
    """Initializes a new Clinical Case taking session with consent."""
    conn = get_db_connection()
    cursor = conn.cursor()
    now_iso = datetime.now().isoformat()
    case_id = f"CASE-{datetime.now().strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}"

    # Ensure patient exists to satisfy foreign key constraint
    cursor.execute("SELECT id FROM patients WHERE patient_id = ?", (patient_id,))
    if not cursor.fetchone():
        if not test_sqlite():
            conn.close()
            raise ValueError("Register the patient before opening a case")
        prov_pin_hash = hash_secret(secrets.token_urlsafe(32))
        cursor.execute("""
        INSERT INTO patients (patient_id, name, age, gender, contact, access_pin_hash, created_at)
        VALUES (?, ?, 0, 'Not provided', 'Not provided', ?, ?) ON CONFLICT DO NOTHING
        """, (patient_id, f"Patient {patient_id}", prov_pin_hash, now_iso))

    cursor.execute("""
    INSERT INTO clinical_cases (
        case_id, patient_id, abha_id, status, triage_urgency,
        red_flags_json, chief_complaint, ayush_data_json, summary_json,
        doctor_notes, created_at, updated_at
    ) VALUES (?, ?, ?, 'in_progress', 'routine', '[]', ?, '{}', '{}', '', ?, ?)
    """, (case_id, patient_id, abha_id or "", chief_complaint, now_iso, now_iso))

    cursor.execute("""
    INSERT INTO case_consents (
        case_id, patient_id, consent_version, consent_given, consent_text, timestamp
    ) VALUES (?, ?, '1.0', 1, ?, ?)
    """, (case_id, patient_id, consent_text, now_iso))

    conn.commit()
    cursor.execute("SELECT * FROM clinical_cases WHERE case_id = ?", (case_id,))
    row = dict(cursor.fetchone())
    conn.close()
    return row

def get_clinical_case(case_id: str) -> Optional[Dict[str, Any]]:
    """Retrieves full case details including sections, documents, and consent."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM clinical_cases WHERE case_id = ?", (case_id,))
    case_row = cursor.fetchone()
    if not case_row:
        conn.close()
        return None

    res = dict(case_row)
    try:
        res["red_flags"] = json.loads(res.get("red_flags_json") or "[]")
    except Exception:
        res["red_flags"] = []
    try:
        res["ayush_data"] = json.loads(res.get("ayush_data_json") or "{}")
    except Exception:
        res["ayush_data"] = {}
    try:
        res["summary"] = json.loads(res.get("summary_json") or "{}")
    except Exception:
        res["summary"] = {}
    try:
        res["interview_state"] = json.loads(res.get("interview_state_json") or "{}")
    except Exception:
        res["interview_state"] = {}

    cursor.execute("SELECT * FROM case_history_records WHERE case_id = ? ORDER BY id ASC", (case_id,))
    sections = []
    for r in cursor.fetchall():
        s = dict(r)
        try:
            s["structured_data"] = json.loads(s.get("structured_data_json") or "{}")
        except Exception:
            s["structured_data"] = {}
        sections.append(s)
    res["sections"] = sections

    cursor.execute("SELECT * FROM case_documents WHERE case_id = ? ORDER BY id ASC", (case_id,))
    docs = []
    for r in cursor.fetchall():
        d = dict(r)
        try:
            d["extracted_data"] = json.loads(d.get("extracted_data_json") or "{}")
        except Exception:
            d["extracted_data"] = {}
        docs.append(d)
    res["documents"] = docs

    cursor.execute("SELECT * FROM patients WHERE patient_id = ?", (res["patient_id"],))
    p_row = cursor.fetchone()
    if p_row:
        p_dict = dict(p_row)
        res["patient_name"] = p_dict.get("name", "")
        res["patient_age"] = p_dict.get("age", 0)
        res["patient_gender"] = p_dict.get("gender", "")
        res["patient_contact"] = p_dict.get("contact", "")

    conn.close()
    return res

def list_patient_clinical_cases(patient_id: str) -> List[Dict[str, Any]]:
    """Lists all clinical cases for a given patient."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM clinical_cases WHERE patient_id = ? ORDER BY id DESC", (patient_id,))
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    for r in rows:
        try:
            r["red_flags"] = json.loads(r.get("red_flags_json") or "[]")
            r["summary"] = json.loads(r.get("summary_json") or "{}")
        except Exception:
            pass
    return rows

def list_all_clinical_cases(limit: int = 50) -> List[Dict[str, Any]]:
    """Lists recent clinical cases across all patients for doctor console review."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
    SELECT c.*, p.name as patient_name, p.age as patient_age, p.gender as patient_gender
    FROM clinical_cases c
    LEFT JOIN patients p ON c.patient_id = p.patient_id
    ORDER BY c.id DESC LIMIT ?
    """, (limit,))
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    for r in rows:
        try:
            r["red_flags"] = json.loads(r.get("red_flags_json") or "[]")
            r["summary"] = json.loads(r.get("summary_json") or "{}")
        except Exception:
            pass
    return rows

def save_case_section(
    case_id: str,
    section_id: str,
    section_title: str,
    raw_input: str,
    structured_data: Dict[str, Any],
    input_mode: str = "text"
) -> Dict[str, Any]:
    """Saves or updates a structured history section for an active case."""
    conn = get_db_connection()
    cursor = conn.cursor()
    now_iso = datetime.now().isoformat()

    cursor.execute("""
    SELECT id FROM case_history_records WHERE case_id = ? AND section_id = ?
    """, (case_id, section_id))
    existing = cursor.fetchone()

    struct_json = json.dumps(structured_data)
    if existing:
        cursor.execute("""
        UPDATE case_history_records
        SET section_title = ?, raw_input = ?, structured_data_json = ?, input_mode = ?, updated_at = ?
        WHERE case_id = ? AND section_id = ?
        """, (section_title, raw_input, struct_json, input_mode, now_iso, case_id, section_id))
    else:
        cursor.execute("""
        INSERT INTO case_history_records (
            case_id, section_id, section_title, raw_input, structured_data_json, input_mode, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (case_id, section_id, section_title, raw_input, struct_json, input_mode, now_iso, now_iso))

    cursor.execute("UPDATE clinical_cases SET updated_at = ? WHERE case_id = ?", (now_iso, case_id))
    conn.commit()
    conn.close()
    return {"status": "saved", "case_id": case_id, "section_id": section_id}

def save_case_document(
    case_id: str,
    report_id: Optional[str],
    document_type: str,
    filename: str,
    extracted_data: Dict[str, Any]
) -> Dict[str, Any]:
    """Associates an extracted lab report or medical document with the clinical case."""
    conn = get_db_connection()
    cursor = conn.cursor()
    now_iso = datetime.now().isoformat()
    doc_id = f"DOC-{secrets.token_hex(4).upper()}"

    cursor.execute("""
    INSERT INTO case_documents (
        case_id, document_id, report_id, document_type, filename, extracted_data_json, created_at
    ) VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (case_id, doc_id, report_id or "", document_type, filename, json.dumps(extracted_data), now_iso))

    cursor.execute("UPDATE clinical_cases SET updated_at = ? WHERE case_id = ?", (now_iso, case_id))
    conn.commit()
    conn.close()
    return {"status": "attached", "document_id": doc_id, "case_id": case_id}

def update_case_summary_and_triage(
    case_id: str,
    summary_data: Dict[str, Any],
    triage_urgency: str,
    red_flags: List[str],
    ayush_data: Optional[Dict[str, Any]] = None,
    chief_complaint: Optional[str] = None
) -> Dict[str, Any]:
    """Updates the physician-ready structured summary, triage alerts, and AYUSH profile."""
    conn = get_db_connection()
    cursor = conn.cursor()
    now_iso = datetime.now().isoformat()

    updates = ["summary_json = ?", "triage_urgency = ?", "red_flags_json = ?", "status = 'submitted'", "updated_at = ?"]
    params = [json.dumps(summary_data), triage_urgency, json.dumps(red_flags), now_iso]

    if ayush_data is not None:
        updates.append("ayush_data_json = ?")
        params.append(json.dumps(ayush_data))
    if chief_complaint is not None:
        updates.append("chief_complaint = ?")
        params.append(chief_complaint)

    params.append(case_id)
    cursor.execute(f"UPDATE clinical_cases SET {', '.join(updates)} WHERE case_id = ?", params)
    conn.commit()
    conn.close()
    return {"status": "submitted", "case_id": case_id, "triage_urgency": triage_urgency}

def doctor_review_case(
    case_id: str,
    doctor_id: str,
    doctor_notes: str,
    updated_summary: Optional[Dict[str, Any]] = None,
    status: str = "confirmed"
) -> Dict[str, Any]:
    """Allows doctor to review, edit, confirm, and append clinical notes to the case sheet."""
    conn = get_db_connection()
    cursor = conn.cursor()
    now_iso = datetime.now().isoformat()

    if updated_summary:
        cursor.execute("""
        UPDATE clinical_cases
        SET doctor_id = ?, doctor_notes = ?, summary_json = ?, status = ?, confirmed_at = ?, updated_at = ?
        WHERE case_id = ?
        """, (doctor_id, doctor_notes, json.dumps(updated_summary), status, now_iso, now_iso, case_id))
    else:
        cursor.execute("""
        UPDATE clinical_cases
        SET doctor_id = ?, doctor_notes = ?, status = ?, confirmed_at = ?, updated_at = ?
        WHERE case_id = ?
        """, (doctor_id, doctor_notes, status, now_iso, now_iso, case_id))

    conn.commit()
    conn.close()
    return {"status": "reviewed", "case_id": case_id, "confirmed_at": now_iso}

def save_case_interview_state(case_id: str, state_dict: Dict[str, Any]) -> bool:
    """Saves structured interview state and synchronizes chief complaint / triage urgency."""
    conn = get_db_connection()
    cursor = conn.cursor()
    now_iso = datetime.now().isoformat()
    state_json = json.dumps(state_dict, ensure_ascii=False)
    chief = state_dict.get("chief_complaint", "")
    urgency = state_dict.get("triage_urgency", "ROUTINE").lower()
    red_flags = json.dumps(state_dict.get("red_flags_detected", []))

    cursor.execute("""
    UPDATE clinical_cases
    SET interview_state_json = ?,
        chief_complaint = CASE WHEN ? != '' THEN ? ELSE chief_complaint END,
        triage_urgency = ?,
        red_flags_json = ?,
        updated_at = ?
    WHERE case_id = ?
    """, (state_json, chief, chief, urgency, red_flags, now_iso, case_id))

    conn.commit()
    conn.close()
    return True

def get_case_interview_state(case_id: str) -> Optional[Dict[str, Any]]:
    """Retrieves full clinical interview state for a case."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT interview_state_json FROM clinical_cases WHERE case_id = ?", (case_id,))
    row = cursor.fetchone()
    conn.close()
    if not row or not row["interview_state_json"]:
        return None
    try:
        return json.loads(row["interview_state_json"])
    except Exception:
        return None
 


# ==============================================================================
# SMS GATEWAY DATABASE HELPERS
# ==============================================================================

def register_gateway_device(
    device_id: str,
    device_name: str,
    raw_token: str
) -> Dict[str, Any]:
    """Registers or updates an Android SMS gateway device."""
    conn = get_db_connection()
    cursor = conn.cursor()
    now_iso = datetime.now().isoformat()
    token_hash = hash_secret(raw_token)

    cursor.execute("SELECT id FROM gateway_devices WHERE device_id = ?", (device_id,))
    existing = cursor.fetchone()
    if existing:
        cursor.execute("""
        UPDATE gateway_devices SET device_name = ?, auth_token_hash = ?, status = 'active',
        last_seen_at = ?, updated_at = ? WHERE device_id = ?
        """, (device_name, token_hash, now_iso, now_iso, device_id))
    else:
        cursor.execute("""
        INSERT INTO gateway_devices (device_id, device_name, auth_token_hash, status, last_seen_at, created_at, updated_at)
        VALUES (?, ?, ?, 'active', ?, ?, ?)
        """, (device_id, device_name, token_hash, now_iso, now_iso, now_iso))

    conn.commit()
    conn.close()
    return {"device_id": device_id, "device_name": device_name, "status": "active", "registered_at": now_iso}


def get_gateway_device_by_token(raw_token: str) -> Optional[Dict[str, Any]]:
    """Looks up a gateway device by verifying a raw token against stored hashes."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM gateway_devices WHERE status = 'active'")
    rows = cursor.fetchall()
    conn.close()
    for row in rows:
        d = dict(row)
        if verify_secret(raw_token, d["auth_token_hash"]):
            return d
    return None


def touch_gateway_device(device_id: str) -> None:
    """Updates last_seen_at for heartbeat tracking."""
    conn = get_db_connection()
    cursor = conn.cursor()
    now_iso = datetime.now().isoformat()
    cursor.execute(
        "UPDATE gateway_devices SET last_seen_at = ?, updated_at = ? WHERE device_id = ?",
        (now_iso, now_iso, device_id)
    )
    conn.commit()
    conn.close()


def create_sms_outbox_entry(
    patient_id: str,
    phone_number: str,
    message: str,
    message_type: str = "custom",
    reminder_id: Optional[str] = None,
    scheduled_at: Optional[str] = None,
    priority: int = 5
) -> Dict[str, Any]:
    """Creates a new SMS entry in the outbox queue with status=queued."""
    conn = get_db_connection()
    cursor = conn.cursor()
    now_iso = datetime.now().isoformat()

    cursor.execute("""
    INSERT INTO sms_outbox (
        patient_id, phone_number, message, message_type, reminder_id,
        status, priority, scheduled_at, attempt_count,
        created_at, updated_at
    ) VALUES (?, ?, ?, ?, ?, 'queued', ?, ?, 0, ?, ?) RETURNING id
    """, (patient_id, phone_number, message, message_type, reminder_id,
          priority, scheduled_at, now_iso, now_iso))

    sms_id = cursor.fetchone()[0]
    conn.commit()
    conn.close()
    print(f"[SMS-QUEUE] Queued SMS id={sms_id} to ***{phone_number[-4:]} type={message_type}")
    return {"id": sms_id, "patient_id": patient_id, "message_type": message_type,
            "status": "queued", "created_at": now_iso}


def get_sms_queue(limit: int = 10) -> List[Dict[str, Any]]:
    """Returns pending queued SMS messages ready to be sent.
    Also recovers stale 'processing' entries older than 5 minutes back to 'queued'."""
    conn = get_db_connection()
    cursor = conn.cursor()
    now_iso = datetime.now().isoformat()

    # Recover stale processing entries (> 5 min) back to queued
    cursor.execute("""
    UPDATE sms_outbox SET status = 'queued', gateway_device_id = NULL, updated_at = ?
    WHERE status = 'processing'
    AND last_attempt_at < ?
    AND attempt_count < 3
    """, (now_iso, (datetime.now() - timedelta(minutes=5)).isoformat()))

    # Mark permanently failed (3+ attempts)
    cursor.execute("""
    UPDATE sms_outbox SET status = 'failed', failure_reason = 'Max retries exceeded', updated_at = ?
    WHERE status = 'queued' AND attempt_count >= 3
    """, (now_iso,))

    cursor.execute("""
    SELECT * FROM sms_outbox
    WHERE status = 'queued'
    AND (scheduled_at IS NULL OR scheduled_at <= ?)
    ORDER BY priority ASC, created_at ASC
    LIMIT ?
    """, (now_iso, limit))

    rows = [dict(r) for r in cursor.fetchall()]
    conn.commit()
    conn.close()
    return rows


def claim_sms_message(sms_id: int, device_id: str) -> Optional[Dict[str, Any]]:
    """Gateway claims a message for sending. Prevents duplicate sends."""
    conn = get_db_connection()
    cursor = conn.cursor()
    now_iso = datetime.now().isoformat()

    # Only claim if still queued (atomic check)
    cursor.execute("""
    UPDATE sms_outbox
    SET status = 'processing', gateway_device_id = ?, last_attempt_at = ?,
        attempt_count = attempt_count + 1, updated_at = ?
    WHERE id = ? AND status = 'queued'
    """, (device_id, now_iso, now_iso, sms_id))

    if cursor.rowcount == 0:
        conn.close()
        return None  # Already claimed or not queued

    conn.commit()
    cursor.execute("SELECT * FROM sms_outbox WHERE id = ?", (sms_id,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


def update_sms_status(
    sms_id: int,
    device_id: str,
    status: str,  # 'sent' or 'failed'
    failure_reason: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    """Gateway reports final SMS delivery status."""
    conn = get_db_connection()
    cursor = conn.cursor()
    now_iso = datetime.now().isoformat()

    if status == "sent":
        cursor.execute("""
        UPDATE sms_outbox SET status = 'sent', sent_at = ?, updated_at = ?
        WHERE id = ? AND gateway_device_id = ? AND status = 'processing'
        """, (now_iso, now_iso, sms_id, device_id))
        print(f"[SMS-SENT] SMS id={sms_id} marked SENT by device={device_id}")
    elif status == "failed":
        cursor.execute("""
        UPDATE sms_outbox
        SET status = 'failed', failed_at = ?, failure_reason = ?,
            updated_at = ?
        WHERE id = ? AND gateway_device_id = ? AND status = 'processing'
        """, (now_iso, failure_reason or "Gateway reported failure", now_iso, sms_id, device_id))
        print(f"[SMS-FAIL] SMS id={sms_id} FAILED reason={failure_reason}")
    else:
        conn.close()
        return None

    if cursor.rowcount == 0:
        conn.close()
        return None  # Not owned by this device or already finalized

    conn.commit()
    cursor.execute("SELECT * FROM sms_outbox WHERE id = ?", (sms_id,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


def retry_sms_message(sms_id: int) -> Optional[Dict[str, Any]]:
    """Resets a failed SMS back to queued for retry."""
    conn = get_db_connection()
    cursor = conn.cursor()
    now_iso = datetime.now().isoformat()

    cursor.execute("""
    UPDATE sms_outbox
    SET status = 'queued', failure_reason = NULL, failed_at = NULL,
        gateway_device_id = NULL, updated_at = ?
    WHERE id = ? AND status = 'failed'
    """, (now_iso, sms_id))

    if cursor.rowcount == 0:
        conn.close()
        return None

    conn.commit()
    cursor.execute("SELECT * FROM sms_outbox WHERE id = ?", (sms_id,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


def cancel_sms_message(sms_id: int) -> Optional[Dict[str, Any]]:
    """Cancels a queued SMS."""
    conn = get_db_connection()
    cursor = conn.cursor()
    now_iso = datetime.now().isoformat()

    cursor.execute("""
    UPDATE sms_outbox SET status = 'cancelled', updated_at = ?
    WHERE id = ? AND status IN ('queued')
    """, (now_iso, sms_id))

    if cursor.rowcount == 0:
        conn.close()
        return None

    conn.commit()
    cursor.execute("SELECT * FROM sms_outbox WHERE id = ?", (sms_id,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


def get_sms_history(
    patient_id: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = 50
) -> List[Dict[str, Any]]:
    """Returns SMS history with patient name joined."""
    conn = get_db_connection()
    cursor = conn.cursor()

    query = """
    SELECT s.*, p.name as patient_name
    FROM sms_outbox s
    LEFT JOIN patients p ON s.patient_id = p.patient_id
    WHERE 1=1
    """
    params: List[Any] = []
    if patient_id:
        query += " AND s.patient_id = ?"
        params.append(patient_id)
    if status:
        query += " AND s.status = ?"
        params.append(status)
    query += " ORDER BY s.id DESC LIMIT ?"
    params.append(limit)

    cursor.execute(query, tuple(params))
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    # Mask phone numbers in returned data: show last 4 digits only
    for r in rows:
        ph = r.get("phone_number", "")
        masked = ("*" * max(3, len(ph) - 4) + ph[-4:]) if ph and len(ph) > 4 else "***"
        r["phone_number_masked"] = masked
        r["phone_number"] = masked
    return rows


def get_sms_daily_count(device_id: Optional[str] = None) -> Dict[str, int]:
    """Returns today's SMS count (sent + processing)."""
    conn = get_db_connection()
    cursor = conn.cursor()
    today = datetime.now().strftime("%Y-%m-%d")

    query = """
    SELECT COUNT(*) as total FROM sms_outbox
    WHERE status IN ('sent', 'processing')
    AND date(created_at) = ?
    """
    params: List[Any] = [today]
    if device_id:
        query += " AND gateway_device_id = ?"
        params.append(device_id)

    cursor.execute(query, tuple(params))
    total = cursor.fetchone()["total"]

    cursor.execute("""
    SELECT COUNT(*) as sent_count FROM sms_outbox
    WHERE status = 'sent' AND date(created_at) = ?
    """, (today,))
    sent = cursor.fetchone()["sent_count"]

    cursor.execute("""
    SELECT COUNT(*) as failed_count FROM sms_outbox
    WHERE status = 'failed' AND date(created_at) = ?
    """, (today,))
    failed = cursor.fetchone()["failed_count"]

    cursor.execute("""
    SELECT COUNT(*) as queued_count FROM sms_outbox WHERE status = 'queued'
    """)
    queued = cursor.fetchone()["queued_count"]

    conn.close()
    return {"today_total": total, "sent": sent, "failed": failed, "queued": queued}


# ==============================================================================
# VOICE TRANSCRIPT FUNCTIONS (Multilingual Voice Case-Taking)
# ==============================================================================

def save_voice_transcript(
    case_id: str,
    session_id: Optional[str],
    question_key: str,
    question_text: str,
    answer_original: str,
    language_code: str = "en-IN",
    normalized_answer: Optional[str] = None,
    confidence: Optional[float] = None,
    source: str = "browser"
) -> Dict[str, Any]:
    """
    Saves a single voice transcript entry (one Q&A pair).
    Raw audio is NOT stored — only text transcript is persisted.
    """
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        now = datetime.now().isoformat()
        transcript_id = f"VT-{secrets.token_hex(8).upper()}"

        cursor.execute("""
        INSERT INTO voice_transcripts
            (transcript_id, case_id, session_id, question_key, question_text,
             answer_original, answer_normalized, language_code, confidence, source, timestamp)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            transcript_id, case_id, session_id, question_key, question_text,
            answer_original, normalized_answer or answer_original,
            language_code, confidence, source, now
        ))
        conn.commit()
        return {"transcript_id": transcript_id, "saved_at": now}
    finally:
        conn.close()


def get_voice_transcripts(case_id: str) -> List[Dict[str, Any]]:
    """
    Retrieves all voice transcripts for a given case.
    Used by Doctor Console to review original patient voice responses.
    """
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("""
        SELECT * FROM voice_transcripts WHERE case_id = ? ORDER BY timestamp ASC
        """, (case_id,))
        rows = cursor.fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


# ==============================================================================
# INTERLINKED OPD QUEUE, PRESCRIPTIONS & TELECONSULTATION HELPERS
# ==============================================================================

def opd_today():
    """OPD dates follow the hospital clock in India, including on UTC hosts."""
    from datetime import timezone
    return datetime.now(timezone(timedelta(hours=5, minutes=30))).date().isoformat()


OPD_ROOM_MAP = {
    "101": {"room": "101", "prefix": "A", "dept": "General Medicine", "doctor": "Dr. Priya Sharma, MD"},
    "104": {"room": "104", "prefix": "C", "dept": "Cardiology", "doctor": "Dr. Rajiv Menon, DM"},
    "202": {"room": "202", "prefix": "N", "dept": "Neurology", "doctor": "Dr. Sunita Rao, DM"},
    "305": {"room": "305", "prefix": "P", "dept": "Pediatrics", "doctor": "Dr. Anand Verma, MD"},
}


def resolve_opd_room(department: Optional[str] = None, room_number: Optional[str] = None):
    """Maps a department or room number to canonical (room_number, token_prefix, doctor_name)."""
    if room_number and str(room_number) in OPD_ROOM_MAP:
        cfg = OPD_ROOM_MAP[str(room_number)]
        return cfg["room"], cfg["prefix"], cfg["doctor"]
    dept_low = (department or "").lower()
    if "cardio" in dept_low:
        cfg = OPD_ROOM_MAP["104"]
    elif "neuro" in dept_low:
        cfg = OPD_ROOM_MAP["202"]
    elif "pediat" in dept_low or "child" in dept_low:
        cfg = OPD_ROOM_MAP["305"]
    else:
        cfg = OPD_ROOM_MAP["101"]
    return cfg["room"], cfg["prefix"], cfg["doctor"]


def _next_room_token_number(cursor, room_num: str) -> int:
    cursor.execute("SELECT token_number FROM patient_appointments WHERE room_number = ?", (room_num,))
    max_num = 0
    for row in cursor.fetchall():
        tok = (row["token_number"] or "").strip()
        if "-" in tok:
            try:
                val = int(tok.split("-")[-1])
                if val > max_num:
                    max_num = val
            except ValueError:
                pass
    return max_num + 1


def ensure_interlinked_demo_data(conn):
    """Seeds realistic initial OPD appointments, prescriptions, and teleconsult notes in non-production."""
    is_prod = os.environ.get("AVENQRA_ENV", os.environ.get("ENVIRONMENT", "development")).strip().lower() in {"prod", "production"}
    if is_prod or os.environ.get("AVENQRA_SEED_DEMO", "true").strip().lower() == "false":
        return
    cursor = conn.cursor()
    now = datetime.now().isoformat()
    today = now[:10]

    cursor.execute("SELECT COUNT(*) AS cnt FROM patient_appointments")
    if cursor.fetchone()["cnt"] == 0:
        demo_apts = [
            ("APT-2026-101", "PAT-1001", "Priya Sharma", 28, "Female", "+91-9876543210", "priya.s@example.com",
             "General Medicine", "Dr. Priya Sharma, MD", today, "09:30 AM", "Fatigue & low hemoglobin review",
             "In Consultation", "[HASHED]", hash_secret("PIN-1001"), "101", "#A-01", now, None),
            ("APT-2026-102", "PAT-1002", "Rahul Verma", 43, "Male", "+91-9876543211", "rahul.v@example.com",
             "Cardiology", "Dr. Rajiv Menon, DM", today, "10:00 AM", "High fever & platelet monitoring",
             "Confirmed", "[HASHED]", hash_secret("PIN-1002"), "104", "#C-01", now, None),
            ("APT-2026-103", "PAT-1003", "Amitabh Sen", 65, "Male", "+91-9876543212", "amitabh.s@example.com",
             "General Medicine", "Dr. Priya Sharma, MD", today, "10:15 AM", "Liver panel follow-up",
             "Confirmed", "[HASHED]", hash_secret("PIN-1003"), "101", "#A-02", now, None),
            ("APT-2026-104", "PAT-1004", "Sunita Nair", 36, "Female", "+91-9876543213", "sunita.n@example.com",
             "Neurology", "Dr. Sunita Rao, DM", today, "10:30 AM", "Headache & thyroid evaluation",
             "Confirmed", "[HASHED]", hash_secret("PIN-1004"), "202", "#N-01", now, None),
        ]
        cursor.executemany("""
        INSERT INTO patient_appointments (
            appointment_id, patient_id, full_name, age, gender, phone, email,
            department, doctor_name, appointment_date, time_slot, reason_for_visit,
            status, access_pin, access_pin_hash, room_number, token_number, created_at, completed_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, demo_apts)
    else:
        # Backfill room_number / token_number on legacy appointments created without them
        cursor.execute("SELECT appointment_id, department, room_number, token_number FROM patient_appointments")
        for row in cursor.fetchall():
            if not (row["token_number"] or "").strip():
                r_num, pfx, _ = resolve_opd_room(row["department"], row["room_number"])
                n_tok = _next_room_token_number(cursor, r_num)
                cursor.execute(
                    "UPDATE patient_appointments SET room_number = ?, token_number = ? WHERE appointment_id = ?",
                    (r_num, f"#{pfx}-{n_tok:02d}", row["appointment_id"])
                )

    cursor.execute("SELECT COUNT(*) AS cnt FROM patient_prescriptions")
    if cursor.fetchone()["cnt"] == 0:
        sample_meds = json.dumps([
            {"num": 1, "name": "Tab. Ferrous Ascorbate + Folic Acid 100mg", "sub": "Hematinic / Iron Support", "dose": "1 Tablet", "freq": "1 - 0 - 0 (OD)", "food": "After Lunch with Vit C", "dur": "30 Days"},
            {"num": 2, "name": "Tab. Vitamin C 500mg", "sub": "Enhances Iron Absorption", "dose": "1 Tablet", "freq": "1 - 0 - 0 (OD)", "food": "After Breakfast", "dur": "30 Days"},
        ])
        cursor.execute("""
        INSERT INTO patient_prescriptions (
            rx_id, patient_id, patient_name, appointment_id, doctor_name, doctor_reg,
            diagnosis, medicines_json, advice, soap_s, soap_o, soap_a, soap_p, source, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            "RX-2026-1001", "PAT-1001", "Priya Sharma", "APT-2026-101",
            "Dr. Priya Sharma, MD", "NMC/2018/049182",
            "Microcytic Hypochromic Anemia (D50.9)", sample_meds,
            "Repeat CBC after 4 weeks. Avoid tea/coffee within 1 hour of iron dose.",
            "2-week fatigue and exertional tiredness.", "Hb 8.5 g/dL, MCV 71 fL.",
            "Iron-deficiency anemia workup.", "Oral iron supplementation & repeat CBC.",
            "seed", now
        ))

    conn.commit()


def get_live_opd_queue(
    patient_id: Optional[str] = None,
    public_safe: bool = False,
    viewer_patient_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Builds the live OPD queue. When public_safe=True, omits names/IDs/notes from other patients."""
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        day = opd_today()
        cursor.execute("""
            SELECT * FROM patient_appointments WHERE appointment_date = ?
            AND lower(trim(status)) NOT IN ('cancelled', 'canceled', 'no show', 'no-show')
            ORDER BY id ASC
        """, (day,))
        rows = [dict(r) for r in cursor.fetchall()]

        rooms_out: Dict[str, Any] = {}
        for r_num, cfg in OPD_ROOM_MAP.items():
            rooms_out[r_num] = {
                "room": r_num,
                "prefix": cfg["prefix"],
                "department": cfg["dept"],
                "doctor": cfg["doctor"],
                "now_serving": None,
                "waiting": [],
                "completed": [],
                "waiting_count": 0,
                "completed_count": 0,
            }

        queue_flat: List[Dict[str, Any]] = []
        active_ticker = None
        viewer_up = str(viewer_patient_id or "").strip().upper()

        for apt in rows:
            r_num, pfx, default_doc = resolve_opd_room(apt.get("department"), apt.get("room_number"))
            token = (apt.get("token_number") or "").strip() or f"#{pfx}-{apt['id']:02d}"
            status_val = (apt.get("status") or "Confirmed").strip()
            apt_pid_up = str(apt.get("patient_id") or "").strip().upper()
            is_owner = bool(viewer_up and apt_pid_up == viewer_up)
            redact = public_safe and not is_owner

            item = {
                "appointment_id": apt["appointment_id"] if not redact else f"TOK-{apt['id']:03d}",
                "patient_id": apt["patient_id"] if not redact else "REDACTED",
                "full_name": apt["full_name"] if not redact else f"Token {token}",
                "age": apt.get("age") if not redact else None,
                "gender": apt.get("gender") if not redact else None,
                "department": apt.get("department") or OPD_ROOM_MAP[r_num]["dept"],
                "doctor_name": apt.get("doctor_name") or default_doc,
                "room_number": r_num,
                "token_number": token,
                "time_slot": apt.get("time_slot") or "Walk-In",
                "reason_for_visit": (apt.get("reason_for_visit") or "OPD Consultation") if not redact else "OPD Consultation",
                "status": status_val,
                "doctor_notes": (apt.get("doctor_notes") or "") if not redact else "",
                "created_at": apt.get("created_at"),
                "completed_at": apt.get("completed_at"),
            }
            queue_flat.append(item)
            room_bucket = rooms_out.get(r_num)
            if room_bucket is None:
                continue

            low = status_val.lower()
            if low in ("completed", "done", "discharged"):
                room_bucket["completed"].append(item)
            elif low in ("in consultation", "in_consultation", "serving", "active"):
                room_bucket["now_serving"] = item
                label = token if public_safe else f"{token} ({item['full_name']})"
                active_ticker = (
                    f"Now Serving: Token {label} in Room {r_num} "
                    f"({room_bucket['department']} • {room_bucket['doctor']})"
                )
            elif low not in ("cancelled",):
                room_bucket["waiting"].append(item)

        total_waiting = 0
        total_serving = 0
        total_completed = 0
        for r_num, b in rooms_out.items():
            for position, waiting in enumerate(b["waiting"], 1):
                waiting["queue_position"] = position
            b["waiting_count"] = len(b["waiting"])
            b["completed_count"] = len(b["completed"])
            total_waiting += b["waiting_count"]
            total_completed += b["completed_count"]
            if b["now_serving"]:
                total_serving += 1

        patient_status = None
        target_pid = viewer_patient_id or (patient_id if not public_safe else None)
        if target_pid:
            pat_items = [q for q in queue_flat if str(q["patient_id"]).upper() == str(target_pid).upper()]
            if pat_items:
                latest = min(pat_items, key=lambda item: (
                    0 if item is rooms_out[item["room_number"]]["now_serving"] else
                    1 if item.get("queue_position") else 2
                ))
                r_b = rooms_out.get(latest["room_number"], {})
                pos = None
                for idx, w in enumerate(r_b.get("waiting", []), start=1):
                    if w["appointment_id"] == latest["appointment_id"]:
                        pos = idx
                        break
                patient_status = {**latest, "queue_position": pos}

        if not active_ticker:
            if total_waiting > 0:
                first_waiting = next((q for q in queue_flat if q["status"].lower() not in ("completed", "cancelled")), None)
                if first_waiting:
                    lbl = first_waiting["token_number"] if public_safe else f"{first_waiting['token_number']} ({first_waiting['full_name']})"
                    active_ticker = (
                        f"Next in Queue: Token {lbl} "
                        f"for Room {first_waiting['room_number']} ({first_waiting['department']})"
                    )
            else:
                active_ticker = f"All scheduled OPD checkups completed ({total_completed} completed today)."

        # Stable sort preserves registration order inside each state.
        queue_flat.sort(key=lambda item: (
            0 if item is rooms_out[item["room_number"]]["now_serving"] else
            1 if item.get("queue_position") else 2
        ))
        return {
            "date": day,
            "can_manage": not public_safe,
            "rooms": rooms_out,
            "queue": queue_flat,
            "counts": {
                "waiting": total_waiting,
                "in_consultation": total_serving,
                "completed": total_completed,
                "total": len(queue_flat),
            },
            "ticker": active_ticker,
            "patient_status": patient_status,
        }
    finally:
        conn.close()


def update_appointment_status(appointment_id: str, new_status: str, doctor_notes: Optional[str] = None, expected_status: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Updates an OPD appointment status (Confirmed / In Consultation / Completed) and timestamps completion."""
    conn = get_db_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM patient_appointments WHERE appointment_id = ?", (appointment_id,))
        row = cursor.fetchone()
        if not row:
            return None

        now = datetime.now().isoformat()
        if expected_status and row["status"] != expected_status:
            raise ValueError("This visit has changed. Refresh the schedule.")
        if row["status"].strip().lower() in ("cancelled", "canceled") or row["appointment_date"] != opd_today():
            raise ValueError("Visit cancelled or moved. Refresh today's queue.")
        if new_status not in ("Confirmed", "Completed", "No Show"):
            raise ValueError("Use the room queue to call the next visit.")
        if new_status == "No Show" and row["status"].lower() not in ("confirmed", "pending", "waiting"):
            raise ValueError("Only waiting visits can be marked absent.")
        completed_at = now if new_status.lower() == "completed" else None
        notes_val = doctor_notes if doctor_notes is not None else (row["doctor_notes"] or "")
        cursor.execute(
            "UPDATE patient_appointments SET status = ?, completed_at = ?, doctor_notes = ? WHERE appointment_id = ?",
            (new_status, completed_at, notes_val, appointment_id)
        )
        conn.commit()
        cursor.execute("SELECT * FROM patient_appointments WHERE appointment_id = ?", (appointment_id,))
        updated = dict(cursor.fetchone())
        updated.pop("access_pin_hash", None)
        updated.pop("access_pin", None)
        return updated
    finally:
        conn.close()


def call_next_opd_patient(room_number: str) -> Dict[str, Any]:
    """Claim one waiting token atomically. Never finish a visit implicitly."""
    if room_number not in OPD_ROOM_MAP:
        raise ValueError("Unknown OPD room.")
    conn = get_db_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        scope = (room_number, opd_today())
        active = conn.execute("""
            SELECT 1 FROM patient_appointments WHERE room_number=? AND appointment_date=?
            AND lower(trim(status)) IN ('in consultation','in_consultation','serving','active')
        """, scope).fetchone()
        if active:
            raise ValueError("Finish the current consultation before calling another token.")
        row = conn.execute("""
            SELECT appointment_id, token_number, doctor_name FROM patient_appointments
            WHERE room_number=? AND appointment_date=?
            AND lower(trim(status)) IN ('confirmed','waiting','pending')
            ORDER BY id LIMIT 1
        """, scope).fetchone()
        if not row:
            raise ValueError("Nobody is waiting in this room.")
        conn.execute("UPDATE patient_appointments SET status='In Consultation' WHERE appointment_id=?",
                     (row["appointment_id"],))
        conn.commit()
    finally:
        conn.close()
    queue = get_live_opd_queue()
    return {"called": dict(row), "room": room_number, "doctor": row["doctor_name"], "queue": queue}


def issue_walkin_opd_token(
    patient_name: str,
    room_number: str = "101",
    department: Optional[str] = None,
    patient_id: Optional[str] = None,
    phone: Optional[str] = None,
    reason: Optional[str] = None,
    age: int = 0,
    gender: str = "Unspecified",
) -> Dict[str, Any]:
    """Creates a real walk-in patient appointment with a sequential OPD room token."""
    r_num, _, default_doc = resolve_opd_room(department, room_number)
    dept_name = department or OPD_ROOM_MAP[r_num]["dept"]
    payload = {
        "patient_id": patient_id,
        "full_name": patient_name or "Walk-In Patient",
        "age": age,
        "gender": gender,
        "phone": phone or "",
        "appointment_date": opd_today(),
        "department": dept_name,
        "doctor_name": default_doc,
        "room_number": r_num,
        "time_slot": "Walk-In",
        "reason_for_visit": reason or "OPD Walk-In Consultation",
    }
    created = register_patient_appointment(payload)
    queue_state = get_live_opd_queue()
    return {"appointment": created, "queue": queue_state}


def create_patient_prescription(data: Dict[str, Any]) -> Dict[str, Any]:
    """Saves a real digital prescription in SQLite and optionally completes the linked OPD checkup."""
    conn = get_db_connection()
    now = datetime.now().isoformat()
    rx_id = f"RX-{datetime.now().strftime('%Y%m%d')}-{secrets.token_hex(10).upper()}"
    patient_id = (data.get("patient_id") or "").strip()
    patient_name = (data.get("patient_name") or "").strip()
    appointment_id = (data.get("appointment_id") or "").strip() or None

    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        patient_name = verify_encounter(cursor, patient_id, appointment_id, data.get("mark_completed"))

        meds = data.get("medicines") or []
        meds_json = json.dumps(meds) if not isinstance(meds, str) else meds

        cursor.execute("""
        INSERT INTO patient_prescriptions (
            rx_id, patient_id, patient_name, appointment_id, doctor_name, doctor_reg,
            diagnosis, medicines_json, advice, soap_s, soap_o, soap_a, soap_p, source, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            rx_id,
            patient_id,
            patient_name,
            appointment_id,
            data.get("doctor_name") or "Clinician",
            data.get("doctor_reg") or "",
            data.get("diagnosis") or "General Clinical Assessment",
            meds_json,
            data.get("advice") or "",
            data.get("soap_s") or "",
            data.get("soap_o") or "",
            data.get("soap_a") or "",
            data.get("soap_p") or "",
            data.get("source") or "rx_hub",
            now
        ))

        completed_apt_id = None
        if data.get("mark_completed"):
            if appointment_id:
                cursor.execute(
                    "UPDATE patient_appointments SET status = 'Completed', completed_at = ? WHERE appointment_id = ?",
                    (now, appointment_id)
                )
                completed_apt_id = appointment_id

        conn.commit()
        cursor.execute("SELECT * FROM patient_prescriptions WHERE rx_id = ?", (rx_id,))
        row = dict(cursor.fetchone())
        row["medicines"] = json.loads(row.get("medicines_json") or "[]")
        row["completed_appointment_id"] = completed_apt_id
        return row
    finally:
        conn.close()


def list_patient_prescriptions(patient_id: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
    """Lists saved prescriptions (optionally filtered by patient_id), newest first."""
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        if patient_id:
            cursor.execute(
                "SELECT * FROM patient_prescriptions WHERE patient_id = ? ORDER BY id DESC LIMIT ?",
                (patient_id, limit)
            )
        else:
            cursor.execute("SELECT * FROM patient_prescriptions ORDER BY id DESC LIMIT ?", (limit,))
        out = []
        for r in cursor.fetchall():
            d = dict(r)
            try:
                d["medicines"] = json.loads(d.get("medicines_json") or "[]")
            except Exception:
                d["medicines"] = []
            out.append(d)
        return out
    finally:
        conn.close()


def check_duplicate_report_hash(content_sha256: str) -> Optional[Dict[str, Any]]:
    """Checks if a lab report with the exact SHA-256 content hash already exists."""
    if not content_sha256:
        return None
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT report_id, patient_id, test_category, created_at FROM lab_reports WHERE content_sha256 = ? LIMIT 1",
            (content_sha256,),
        )
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_patient_biomarker_trends(
    patient_id: str,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Aggregates longitudinal numeric biomarkers across lab_reports & verified edits,
    enforcing unit-consistency flags, reference ranges, and clinician annotation markers.
    """
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT report_id, test_category, report_data, verification_state, verified_by, doctor_remarks, created_at
            FROM lab_reports
            WHERE patient_id = ?
            ORDER BY created_at ASC
            """,
            (patient_id,),
        )
        reports = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

    series: Dict[str, List[Dict[str, Any]]] = {}
    units_by_key: Dict[str, set] = {}

    for rep in reports:
        rep_date = str(rep.get("created_at") or "")[:10]
        if start_date and rep_date < start_date:
            continue
        if end_date and rep_date > end_date:
            continue
        try:
            data = json.loads(rep["report_data"]) if isinstance(rep.get("report_data"), str) else rep.get("report_data", {})
        except Exception:
            data = {}
        if not isinstance(data, dict):
            continue

        for k, v in data.items():
            if str(k).lower() in ("age", "sex", "gender", "patient_age", "patient_gender"):
                continue
            raw_val = v.get("value", v) if isinstance(v, dict) else v
            try:
                num_val = float(raw_val)
            except (ValueError, TypeError):
                continue
            unit = str(v.get("unit", "")).strip() if isinstance(v, dict) else ""
            ref_range = str(v.get("ref", v.get("reference_range", ""))).strip() if isinstance(v, dict) else ""
            flag = str(v.get("flag", v.get("status", "NORMAL"))).upper() if isinstance(v, dict) else "NORMAL"
            canon = str(k).upper().strip()
            units_by_key.setdefault(canon, set()).add(unit or "unspecified")
            series.setdefault(canon, []).append(
                {
                    "date": rep.get("created_at"),
                    "report_id": rep.get("report_id"),
                    "value": num_val,
                    "unit": unit,
                    "reference_range": ref_range,
                    "abnormality_flag": flag,
                    "verification_state": rep.get("verification_state") or "Pending review",
                    "clinician_annotation": rep.get("doctor_remarks") or "",
                }
            )

    formatted_trends = {}
    for key, points in series.items():
        unit_set = {u for u in units_by_key.get(key, set()) if u != "unspecified"}
        formatted_trends[key] = {
            "biomarker": key,
            "points": points,
            "point_count": len(points),
            "unit_consistent": len(unit_set) <= 1,
            "units_observed": sorted(units_by_key.get(key, set())),
        }

    return {
        "patient_id": patient_id,
        "biomarkers": formatted_trends,
        "biomarker_count": len(formatted_trends),
        "arbitrary_health_score_omitted": True,
    }


def save_teleconsult_session(data: Dict[str, Any]) -> Dict[str, Any]:
    """Persists a live Telehealth encounter transcript, vitals, and SOAP note in SQLite."""
    conn = get_db_connection()
    now = datetime.now().isoformat()
    session_id = (data.get("session_id") or "").strip() or f"TC-{datetime.now().strftime('%Y%m%d')}-{secrets.token_hex(10).upper()}"
    patient_id = (data.get("patient_id") or "").strip()
    patient_name = (data.get("patient_name") or "").strip()
    appointment_id = (data.get("appointment_id") or "").strip() or None
    mark_completed = bool(data.get("mark_completed"))

    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        patient_name = verify_encounter(cursor, patient_id, appointment_id, data.get("mark_completed"))
        cursor.execute("SELECT patient_id, appointment_id FROM teleconsult_sessions WHERE session_id=?", (session_id,))
        prior = cursor.fetchone()
        if prior and (prior["patient_id"] != patient_id or prior["appointment_id"] != appointment_id):
            raise ValueError("Session does not belong to this visit.")

        transcript_val = data.get("transcript") or []
        transcript_json = json.dumps(transcript_val) if not isinstance(transcript_val, str) else transcript_val
        vitals_val = data.get("vitals") or {}
        vitals_json = json.dumps(vitals_val) if not isinstance(vitals_val, str) else vitals_val
        status_val = "Completed" if mark_completed else (data.get("status") or "Saved")
        completed_at = now if mark_completed else None

        cursor.execute("""
        INSERT INTO teleconsult_sessions (
            session_id, patient_id, patient_name, appointment_id, doctor_name, room_code,
            transcript_json, vitals_json, soap_s, soap_o, soap_a, soap_p, status, created_at, completed_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(session_id) DO UPDATE SET
            transcript_json = excluded.transcript_json,
            vitals_json = excluded.vitals_json,
            soap_s = excluded.soap_s,
            soap_o = excluded.soap_o,
            soap_a = excluded.soap_a,
            soap_p = excluded.soap_p,
            status = excluded.status,
            completed_at = COALESCE(excluded.completed_at, teleconsult_sessions.completed_at)
        """, (
            session_id, patient_id, patient_name, appointment_id,
            data.get("doctor_name") or "Clinician",
            data.get("room_code") or "#TC-408",
            transcript_json, vitals_json,
            data.get("soap_s") or "", data.get("soap_o") or "",
            data.get("soap_a") or "", data.get("soap_p") or "",
            status_val, now, completed_at
        ))

        if mark_completed:
            if appointment_id:
                cursor.execute(
                    "UPDATE patient_appointments SET status = 'Completed', completed_at = ?, doctor_notes = ? WHERE appointment_id = ?",
                    (now, data.get("soap_a") or data.get("soap_p") or "Teleconsultation Completed", appointment_id)
                )

        conn.commit()
        cursor.execute("SELECT * FROM teleconsult_sessions WHERE session_id = ?", (session_id,))
        res = dict(cursor.fetchone())
        res["transcript"] = json.loads(res.get("transcript_json") or "[]")
        res["vitals"] = json.loads(res.get("vitals_json") or "{}")
        return res
    finally:
        conn.close()


def list_teleconsult_sessions(patient_id: Optional[str] = None, limit: int = 25) -> List[Dict[str, Any]]:
    """Lists saved teleconsultation encounters, newest first."""
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        if patient_id:
            cursor.execute(
                "SELECT * FROM teleconsult_sessions WHERE patient_id = ? ORDER BY id DESC LIMIT ?",
                (patient_id, limit)
            )
        else:
            cursor.execute("SELECT * FROM teleconsult_sessions ORDER BY id DESC LIMIT ?", (limit,))
        out = []
        for r in cursor.fetchall():
            d = dict(r)
            try:
                d["transcript"] = json.loads(d.get("transcript_json") or "[]")
            except Exception:
                d["transcript"] = []
            try:
                d["vitals"] = json.loads(d.get("vitals_json") or "{}")
            except Exception:
                d["vitals"] = {}
            out.append(d)
        return out
    finally:
        conn.close()


def check_duplicate_report_hash(content_sha256: str) -> Optional[Dict[str, Any]]:
    """Checks if a lab report with the exact SHA-256 content hash already exists."""
    if not content_sha256:
        return None
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT report_id, patient_id, test_category, created_at FROM lab_reports WHERE content_sha256 = ? LIMIT 1",
            (content_sha256,),
        )
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_patient_biomarker_trends(
    patient_id: str,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Aggregates longitudinal numeric biomarkers across lab_reports & verified edits,
    enforcing unit-consistency flags, reference ranges, and clinician annotation markers.
    """
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT report_id, test_category, report_data, verification_state, verified_by, doctor_remarks, created_at
            FROM lab_reports
            WHERE patient_id = ?
            ORDER BY created_at ASC
            """,
            (patient_id,),
        )
        reports = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

    series: Dict[str, List[Dict[str, Any]]] = {}
    units_by_key: Dict[str, set] = {}

    for rep in reports:
        rep_date = str(rep.get("created_at") or "")[:10]
        if start_date and rep_date < start_date:
            continue
        if end_date and rep_date > end_date:
            continue
        try:
            data = json.loads(rep["report_data"]) if isinstance(rep.get("report_data"), str) else rep.get("report_data", {})
        except Exception:
            data = {}
        if not isinstance(data, dict):
            continue

        for k, v in data.items():
            if str(k).lower() in ("age", "sex", "gender", "patient_age", "patient_gender"):
                continue
            raw_val = v.get("value", v) if isinstance(v, dict) else v
            try:
                num_val = float(raw_val)
            except (ValueError, TypeError):
                continue
            unit = str(v.get("unit", "")).strip() if isinstance(v, dict) else ""
            ref_range = str(v.get("ref", v.get("reference_range", ""))).strip() if isinstance(v, dict) else ""
            flag = str(v.get("flag", v.get("status", "NORMAL"))).upper() if isinstance(v, dict) else "NORMAL"
            canon = str(k).upper().strip()
            units_by_key.setdefault(canon, set()).add(unit or "unspecified")
            series.setdefault(canon, []).append(
                {
                    "date": rep.get("created_at"),
                    "report_id": rep.get("report_id"),
                    "value": num_val,
                    "unit": unit,
                    "reference_range": ref_range,
                    "abnormality_flag": flag,
                    "verification_state": rep.get("verification_state") or "Pending review",
                    "clinician_annotation": rep.get("doctor_remarks") or "",
                }
            )

    formatted_trends = {}
    for key, points in series.items():
        unit_set = {u for u in units_by_key.get(key, set()) if u != "unspecified"}
        formatted_trends[key] = {
            "biomarker": key,
            "points": points,
            "point_count": len(points),
            "unit_consistent": len(unit_set) <= 1,
            "units_observed": sorted(units_by_key.get(key, set())),
        }

    return {
        "patient_id": patient_id,
        "biomarkers": formatted_trends,
        "biomarker_count": len(formatted_trends),
        "arbitrary_health_score_omitted": True,
    }


