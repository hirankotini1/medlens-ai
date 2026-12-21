"""Run with python -m disease_prediction.check_staging. No messages are sent."""
import os,sys,contextlib,io
from disease_prediction.api import postgres as pg
if not pg.schema_name().startswith("medlens_stage_") or not __debug__:
    raise RuntimeError("Requires a staging schema and enabled assertions")
from disease_prediction.api import database as db
from disease_prediction.hospital_operations.supabase_client import SupabaseHospitalClient as Client
conn=pg.erp_connection()
class Persistent:
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def cursor(self,*a,**k):return conn.cursor(*a,**k)
    def close(self):pass
    def commit(self):pass
    def rollback(self):pass
class Clinical(Persistent):
    def cursor(self):return conn.cursor(cursor_factory=pg.ClinicalCursor)
    def execute(self,q,params=None):return self.cursor().execute(q,params)
try:
    db.init_db()
    print("Schema accessible",flush=True)
    db.get_db_connection=Clinical
    Client.get_connection=staticmethod(Persistent)
    with contextlib.redirect_stdout(io.StringIO()):
        new=db.create_patient({"name":"Storage Check Two","age":28,"gender":"Other"})
        assert db.authenticate_patient(new["patient_id"],new["generated_pin"])
        from disease_prediction.api import whatsapp_bot
        whatsapp_bot.save_session("test-rollback", "menu")
        assert whatsapp_bot.get_session("test-rollback")["state"]=="menu"
        case=db.register_patient_appointment(dict(full_name="Storage Check",age=28,gender="Other",department="Cardiology"))
        assert db.authenticate_patient(case["patient_id"], case["pin"])
        assert db.get_live_opd_queue(viewer_patient_id=case["patient_id"])["patient_status"]
        assert db.create_sms_outbox_entry(case["patient_id"],"0000000000","test")["id"]
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM patient_admissions WHERE patient_id=%s",(case["patient_id"],))
            assert cur.fetchone()[0]==1
        stay=Client.create_admission(dict(full_name="Storage Check",patient_id=case["patient_id"],age=28,gender="Other",phone="0000000000",preferred_bed_type="General"))
    print("Registration, login, queue, SMS and admission passed",flush=True)
    with conn.cursor() as cur:
        cur.execute("INSERT INTO lab_order_to_result(order_id,patient_id,test_name,priority,department,ordered_at,status) VALUES ('TEST-ROLLBACK',%s,'Example','Normal','Lab',localtimestamp,'Pending')",(case["patient_id"],))
    r=Client.update_lab_result("TEST-ROLLBACK","5","range","test","units","tester")
    assert r["result_value"]=="5" and r["technician_notes"]=="test" and r["reference_range"]=="range"
    data=dict(admission_id=stay["admission_id"], patient_id=case["patient_id"],patient_name="Storage Check",bed_type="General",days_stayed=1,daily_bed_rate=800,total_bed_charges=800,total_doctor_charges=0,total_nursing_charges=0,total_lab_charges=0,total_pharmacy_charges=0,gross_subtotal=800,tax_gst=40,gross_total=840,is_insured=False,insurance_provider=None,policy_number=None,insurance_deduction=0,net_payable=840)
    inv=Client.save_billing_invoice(data)
    assert inv["invoice_id"]==Client.save_billing_invoice(data)["invoice_id"]
    try:Client.mark_paid(inv["invoice_id"],stay["admission_id"],"wrong",840)
    except ValueError:pass
    else:raise AssertionError()
    Client.mark_paid(inv["invoice_id"],stay["admission_id"],case["patient_id"],840)
    print("Lab and invoice round-trip, mismatched payment rejection passed")
except Exception as exc:
    import traceback
    print(type(exc).__name__,getattr(exc,"pgcode",None),[(os.path.basename(f.filename),f.lineno) for f in traceback.extract_tb(exc.__traceback__)])
    if getattr(exc,'diag',None):print(exc.diag.table_name,exc.diag.column_name,exc.diag.constraint_name)
    sys.exit(1)
finally:
    conn.rollback()
    conn.close()
