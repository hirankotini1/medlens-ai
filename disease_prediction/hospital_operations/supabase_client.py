"""
Supabase PostgreSQL Client & ERP Hospital Operations Service
Manages 3-tier hospital beds (General, AC, Premium), patient admissions, staff authentication, and laboratory workflows.
"""
import os 
import hmac
import hashlib 
import secrets
from contextlib import closing
from psycopg2.extras import Json
import psycopg2 
from psycopg2 .extras import RealDictCursor 
from typing import List ,Dict ,Any ,Optional 
from datetime import datetime 


from dotenv import load_dotenv
load_dotenv()

SUPABASE_HOST = os.getenv("SUPABASE_DB_HOST", "").strip()
SUPABASE_PORT = int(os.getenv("SUPABASE_DB_PORT", "6543") or "6543")
SUPABASE_USER = os.getenv("SUPABASE_DB_USER", "").strip()
SUPABASE_PASSWORD = os.getenv("SUPABASE_DB_PASSWORD", "").strip()
SUPABASE_DBNAME = os.getenv("SUPABASE_DB_NAME", "postgres").strip()


def _hash_password (pw :str )->str :
    salt = secrets.token_hex(16)
    derived = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
    return f"{salt}$100000${derived}"


def _verify_staff_password(password: str, stored_hash: Optional[str]) -> bool:
    if not password or not stored_hash:
        return False
    stored = str(stored_hash).strip()
    pw = password.strip()
    if "$" in stored:
        try:
            salt, iters_str, hex_hash = stored.split("$")
            derived = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt.encode("utf-8"), int(iters_str)).hex()
            return secrets.compare_digest(derived, hex_hash)
        except Exception:
            return False
    # Legacy unsalted SHA-256 verification for existing Supabase staff rows (constant-time)
    legacy_sha = hashlib.sha256(pw.encode("utf-8")).hexdigest()
    return hmac.compare_digest(stored, legacy_sha)


class SupabaseHospitalClient :
    """Handles direct PostgreSQL connection to Supabase for Hospital Staff & Operations ERP."""

    @staticmethod
    def is_configured() -> bool:
        return bool(SUPABASE_HOST and SUPABASE_USER and SUPABASE_PASSWORD)

    @staticmethod 
    def get_connection ():
        if not (SUPABASE_HOST and SUPABASE_USER and SUPABASE_PASSWORD):
            raise RuntimeError("Supabase database environment variables are not configured.")
        from disease_prediction.api.postgres import erp_connection, test_sqlite
        if test_sqlite():
            raise RuntimeError("Live Supabase disabled during SQLite tests")
        return erp_connection()

    @classmethod 
    def authenticate_staff (cls ,username :str ,password :str )->Optional [Dict [str ,Any ]]:
        """Authenticates a staff user strictly via stored password hash (no hardcoded demo backdoors)."""
        if not cls.is_configured():
            return None
        try :
            conn =cls .get_connection ()
            cur =conn .cursor (cursor_factory =RealDictCursor )
            u_clean = username.strip().lower()

            cur .execute ("""
            SELECT staff_id, name, username, role, department, status, created_at, password_hash
            FROM staff_users
            WHERE (LOWER(username) = %s OR LOWER(staff_id) = %s) AND status = 'Active';
            """,(u_clean, u_clean))
            staff =cur .fetchone ()
            conn .close ()
            
            if staff and _verify_staff_password(password, staff.get('password_hash')):
                staff_dict = dict(staff)
                staff_dict.pop('password_hash', None)
                return staff_dict
            return None 
        except Exception :
            return None 

    @classmethod 
    def get_staff_by_id (cls ,staff_id :str )->Optional [Dict [str ,Any ]]:
        """Fetches staff user details by staff_id."""
        try :
            conn =cls .get_connection ()
            cur =conn .cursor (cursor_factory =RealDictCursor )
            cur .execute ("""
            SELECT staff_id, name, username, role, department, status, created_at
            FROM staff_users
            WHERE staff_id = %s;
            """,(staff_id ,))
            staff =cur .fetchone ()
            conn .close ()
            return dict (staff )if staff else None 
        except Exception as e :
            print (f"[SUPABASE-ERROR] get_staff_by_id: {e }")
            return None 




    @classmethod 
    def get_bed_inventory (
    cls ,
    bed_type :Optional [str ]=None ,
    ward_name :Optional [str ]=None ,
    status :Optional [str ]=None 
    )->List [Dict [str ,Any ]]:
        """Returns live bed inventory from Supabase filtered by tier, ward, and status."""
        try :
            conn =cls .get_connection ()
            cur =conn .cursor (cursor_factory =RealDictCursor )

            query ="SELECT * FROM hospital_beds WHERE 1=1"
            params =[]

            if bed_type :
                query +=" AND bed_type = %s"
                params .append (bed_type )
            if ward_name :
                if ward_name in ("AC Semi-Private","AC Semi-Pvt","AC"):
                    query +=" AND (ward_name ILIKE '%%AC%%' OR bed_type = 'AC' OR bed_id LIKE '%%-AC%%')"
                elif ward_name in ("Premium Deluxe","Premium Deluxe Suites","Premium"):
                    query +=" AND (ward_name = 'Premium Deluxe' OR ward_name = 'Intensive Care Unit (ICU)' OR bed_id LIKE 'BED-ICU-%%')"
                elif ward_name in ("ICU & Emergency","ICU","Medical ICU (MICU)","Emergency"):
                    query +=" AND (ward_name = 'ICU & Emergency' OR ward_name = 'Medical ICU (MICU)' OR ward_name ILIKE '%%ICU%%' OR bed_id LIKE 'BED-MICU-%%')"
                else :
                    query +=" AND ward_name = %s"
                    params .append (ward_name )
            if status :
                query +=" AND status = %s"
                params .append (status )

            query +=" ORDER BY ward_name, bed_number;"
            cur .execute (query ,params )
            rows =cur .fetchall ()
            conn .close ()
            beds =[]
            for r in rows :
                b =dict (r )
                b ["tier"]=b .get ("bed_type")
                b ["room_number"]=b .get ("bed_number")
                beds .append (b )
            return beds 
        except Exception as e :
            print (f"[SUPABASE-ERROR] get_bed_inventory: {e }")
            return []

    @classmethod 
    def get_bed_tiers_summary (cls )->Dict [str ,Any ]:
        """Calculates live occupancy and capacity summary for General, AC, and Premium tiers."""
        try :
            conn =cls .get_connection ()
            cur =conn .cursor (cursor_factory =RealDictCursor )

            cur .execute ("""
            SELECT 
                bed_type,
                COUNT(*) as total_beds,
                COUNT(*) FILTER (WHERE status = 'Occupied') as occupied_beds,
                COUNT(*) FILTER (WHERE status = 'Available') as available_beds,
                COUNT(*) FILTER (WHERE status = 'Needs Cleaning') as cleaning_beds,
                ROUND(AVG(daily_rate_inr), 0) as avg_daily_rate
            FROM hospital_beds
            GROUP BY bed_type;
            """)
            rows =cur .fetchall ()
            conn .close ()

            tiers ={}
            total_all =0 
            occupied_all =0 
            available_all =0 

            for r in rows :
                btype =r ["bed_type"]
                tot =r ["total_beds"]
                occ =r ["occupied_beds"]
                avail =r ["available_beds"]
                rate =float (r ["avg_daily_rate"]or 0 )

                total_all +=tot 
                occupied_all +=occ 
                available_all +=avail 

                pct =round ((occ /tot *100 ),1 )if tot >0 else 0.0 
                tiers [btype ]={
                "bed_type":btype ,
                "total_beds":tot ,
                "occupied_beds":occ ,
                "available_beds":avail ,
                "occupancy_percentage":pct ,
                "avg_daily_rate_inr":rate 
                }

            overall_pct =round ((occupied_all /total_all *100 ),1 )if total_all >0 else 0.0 

            return {
            "overall":{
            "total_hospital_beds":total_all ,
            "total_occupied":occupied_all ,
            "total_available":available_all ,
            "overall_occupancy_percentage":overall_pct ,
            "is_full":(available_all ==0 )
            },
            "tiers":tiers 
            }
        except Exception as e :
            print (f"[SUPABASE-ERROR] get_bed_tiers_summary: {e }")
            return {"overall":{},"tiers":{}}




    @classmethod 
    def list_patients (cls ,query :Optional [str ]=None ,limit :int =50 )->List [Dict [str ,Any ]]:
        """Lists and searches unique patients from admissions & clinical history."""
        try :
            conn =cls .get_connection ()
            cur =conn .cursor (cursor_factory =RealDictCursor )

            sql ="""
            SELECT DISTINCT ON (patient_id) 
                patient_id, full_name, age, gender, phone, email, address, created_at, status
            FROM patient_admissions
            WHERE 1=1
            """
            params =[]
            if query :
                sql +=" AND (patient_id ILIKE %s OR full_name ILIKE %s OR phone ILIKE %s)"
                q =f"%{query }%"
                params .extend ([q ,q ,q ])

            sql +=" ORDER BY patient_id, created_at DESC LIMIT %s;"
            params .append (limit )

            cur .execute (sql ,params )
            rows =cur .fetchall ()
            conn .close ()
            return [dict (r )for r in rows ]
        except Exception as e :
            print (f"[SUPABASE-ERROR] list_patients: {e }")
            return []

    @classmethod 
    def create_admission (cls ,data :Dict [str ,Any ])->Dict [str ,Any ]:
        """
        Atomically admits a patient in Supabase with bed allocation.
        Enforces Bed Quota validation: if no beds are available in the selected tier, rejects admission.
        """
        try :
            conn =cls .get_connection ()
            cur =conn .cursor (cursor_factory =RealDictCursor )

            preferred_tier =data .get ("preferred_bed_type","General")
            requested_bed_id =data .get ("assigned_bed_id")


            if not requested_bed_id :
                cur .execute ("""
                SELECT bed_id, bed_number, ward_name, bed_type, daily_rate_inr 
                FROM hospital_beds 
                WHERE bed_type = %s AND status = 'Available'
                ORDER BY ward_name, bed_number
                LIMIT 1 FOR UPDATE SKIP LOCKED;
                """,(preferred_tier ,))
                avail_bed =cur .fetchone ()

                if not avail_bed :

                    conn .close ()
                    raise ValueError (f"BED_QUOTA_FULL: No available beds in tier '{preferred_tier }'. Please select another ward tier or discharge patients.")

                requested_bed_id =avail_bed ["bed_id"]
                assigned_ward =avail_bed ["ward_name"]
            else :
                cur .execute ("SELECT * FROM hospital_beds WHERE bed_id = %s FOR UPDATE;",(requested_bed_id ,))
                b_info =cur .fetchone ()
                if not b_info or b_info ["status"]!="Available":
                    conn .close ()
                    raise ValueError (f"BED_UNAVAILABLE: Bed {requested_bed_id } is currently {b_info ['status']if b_info else 'Non-existent'}.")
                assigned_ward =b_info ["ward_name"]

            admission_id = "ADM-" + secrets.token_hex(12).upper()
            patient_id =data .get ("patient_id")or "PAT-" + secrets.token_hex(12).upper()


            cur.execute("""
                SELECT full_name FROM patient_admissions WHERE patient_id=%s
                UNION ALL SELECT name FROM patients WHERE patient_id=%s
            """, (patient_id, patient_id))
            if any(r["full_name"].strip().casefold() != data["full_name"].strip().casefold() for r in cur.fetchall()):
                conn.close()
                raise ValueError("Patient ID and name do not match. Check the selected record.")
            cur.execute("SELECT admission_id FROM patient_admissions WHERE patient_id = %s AND status = 'Active'", (patient_id,))
            active_adm =cur .fetchone ()
            if active_adm :
                conn .close ()
                raise ValueError (f"PATIENT_ALREADY_ADMITTED: Patient {patient_id } already has an active admission ({active_adm ['admission_id']}).")


            # Keep the original registration as patient history.


            cur .execute ("""
            INSERT INTO patient_admissions (
                admission_id, patient_id, full_name, age, gender, phone, email, address,
                has_insurance, insurance_provider, policy_number, tpa_number, coverage_limit_inr, claim_status,
                preferred_bed_type, assigned_bed_id, assigned_ward, admitting_department, admitting_doctor,
                emergency_contact_name, emergency_contact_phone, emergency_contact_relation,
                clinical_notes, status
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s,
                %s, %s, %s,
                %s, 'Active'
            ) RETURNING *;
            """,(
            admission_id ,
            patient_id ,
            data .get ("full_name"),
            data .get ("age"),
            data .get ("gender"),
            data .get ("phone"),
            data .get ("email"),
            data .get ("address"),
            bool (data .get ("has_insurance",False )),
            data .get ("insurance_provider"),
            data .get ("policy_number"),
            data .get ("tpa_number"),
            float (data .get ("coverage_limit_inr")or 0 ),
            data .get ("claim_status","Pending Pre-Auth"),
            preferred_tier ,
            requested_bed_id ,
            assigned_ward ,
            data .get ("admitting_department","General Medicine"),
            data .get ("admitting_doctor","Dr. Ramesh Gupta"),
            data .get ("emergency_contact_name"),
            data .get ("emergency_contact_phone"),
            data .get ("emergency_contact_relation"),
            data .get ("clinical_notes")
            ))
            new_admission =cur .fetchone ()


            cur .execute ("""
            UPDATE hospital_beds 
            SET status = 'Occupied', current_patient_id = %s, updated_at = CURRENT_TIMESTAMP
            WHERE bed_id = %s;
            """,(patient_id ,requested_bed_id ))

            conn .commit ()
            conn .close ()
            res =dict (new_admission )if new_admission else {}
            if res :
                res ["id"]=res .get ("admission_id")
                res ["patient_name"]=res .get ("full_name")
                res ["preferred_bed_tier"]=res .get ("preferred_bed_type")
                res ["admitted_at"]=res .get ("admission_date")
            return res 
        except Exception as e :
            print (f"[SUPABASE-ERROR] create_admission: {e }")
            raise e 

    @classmethod 
    def list_admissions (cls ,status :Optional [str ]=None ,limit :int =50 )->List [Dict [str ,Any ]]:
        """Lists admissions from Supabase."""
        try :
            conn =cls .get_connection ()
            cur =conn .cursor (cursor_factory =RealDictCursor )
            query ="SELECT * FROM patient_admissions WHERE 1=1"
            params =[]
            if status :
                query +=" AND status = %s"
                params .append (status )
            query +=" ORDER BY created_at DESC LIMIT %s;"
            params .append (limit )
            cur .execute (query ,params )
            rows =cur .fetchall ()
            conn .close ()
            result =[]
            for r in rows :
                d =dict (r )
                d ["id"]=d .get ("admission_id")
                d ["patient_name"]=d .get ("full_name")
                d ["preferred_bed_tier"]=d .get ("preferred_bed_type")
                d ["admitted_at"]=d .get ("admission_date")
                result .append (d )
            return result 
        except Exception as e :
            print (f"[SUPABASE-ERROR] list_admissions: {e }")
            return []

    @classmethod 
    def discharge_patient (cls ,admission_id :str )->Dict [str ,Any ]:
        """Discharges a patient and atomically marks their assigned bed as Available."""
        try :
            conn =cls .get_connection ()
            cur =conn .cursor (cursor_factory =RealDictCursor )

            cur .execute ("""
            UPDATE patient_admissions 
            SET status = 'Discharged', discharge_date = CURRENT_TIMESTAMP
            WHERE admission_id = %s AND status = 'Active'
            RETURNING *;
            """,(admission_id ,))
            admission =cur .fetchone ()

            if admission and admission ["assigned_bed_id"]:
                cur .execute ("""
                UPDATE hospital_beds 
                SET status = 'Available', current_patient_id = NULL, updated_at = CURRENT_TIMESTAMP
                WHERE bed_id = %s;
                """,(admission ["assigned_bed_id"],))

            conn .commit ()
            conn .close ()
            if admission :
                res =dict (admission )
                res ["id"]=res .get ("admission_id")
                res ["patient_name"]=res .get ("full_name")
                return res 
            return {}
        except Exception as e :
            print (f"[SUPABASE-ERROR] discharge_patient: {e }")
            raise e 




    @classmethod 
    def list_lab_orders (cls ,status :Optional [str ]=None ,limit :int =50 )->List [Dict [str ,Any ]]:
        """Lists laboratory test orders from Supabase."""
        try :
            conn =cls .get_connection ()
            cur =conn .cursor (cursor_factory =RealDictCursor )
            query ="SELECT * FROM lab_order_to_result WHERE 1=1"
            params =[]
            if status =="Pending":
                query +=" AND resulted_at IS NULL"
            elif status =="Completed":
                query +=" AND resulted_at IS NOT NULL"
            elif status =="Delayed":
                query +=" AND is_delayed = TRUE"

            query +=" ORDER BY ordered_at DESC LIMIT %s;"
            params .append (limit )
            cur .execute (query ,params )
            rows =cur .fetchall ()
            conn .close ()
            return [dict (r )for r in rows ]
        except Exception as e :
            print (f"[SUPABASE-ERROR] list_lab_orders: {e }")
            return []

    @classmethod 
    def update_lab_result(cls, order_id, result_value, reference_range, technician_notes, result_unit, recorded_by, is_delayed=None):
        with closing(cls.get_connection()) as conn, conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""
                UPDATE lab_order_to_result
                SET result_value=%s, reference_range=%s, technician_notes=%s, result_unit=%s,
                    recorded_by=%s, status='Completed', resulted_at=localtimestamp,
                    turnaround_hours=round(extract(epoch from (localtimestamp-ordered_at))/3600, 2),
                    is_delayed=coalesce(%s, localtimestamp-ordered_at > interval '4 hours')
                WHERE order_id=%s AND resulted_at IS NULL
                  AND NOT EXISTS (SELECT FROM migration_review WHERE issue IN ('unknown_lab_patient','invalid_lab_time')
                                  AND source_key=%s AND resolved_at IS NULL)
                RETURNING *
            """, (result_value, reference_range, technician_notes, result_unit, recorded_by, is_delayed, order_id, order_id))
            row = cur.fetchone()
            if not row:
                raise ValueError("Order missing, already finalized or awaiting review.")
            return dict(row)

    @classmethod
    def update_bed_status (cls ,bed_id :str ,status :str ,current_patient_id :Optional [str ]=None )->Dict [str ,Any ]:
        """Updates bed status directly in Supabase (e.g. Available, Occupied, Needs Cleaning, Maintenance)."""
        try :
            conn =cls .get_connection ()
            cur =conn .cursor (cursor_factory =RealDictCursor )

            if status =="Available":
                current_patient_id =None 

            cur .execute ("""
            UPDATE hospital_beds 
            SET status = %s, 
                current_patient_id = COALESCE(%s, current_patient_id),
                updated_at = CURRENT_TIMESTAMP
            WHERE bed_id = %s
            RETURNING *;
            """,(status ,current_patient_id ,bed_id ))
            updated =cur .fetchone ()
            conn .commit ()
            conn .close ()
            return dict (updated )if updated else {}
        except Exception as e :
            print (f"[SUPABASE-ERROR] update_bed_status: {e }")
            raise e 

    @classmethod 
    def save_billing_invoice(cls, data):
        admission = data.get("admission_id")
        patient = data.get("patient_id")
        if not admission or not patient:
            raise ValueError("Select an admission and patient before saving.")
        with closing(cls.get_connection()) as conn, conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""SELECT * FROM patient_admissions WHERE admission_id=%s AND patient_id=%s
                           AND status IN ('Active','Discharged') FOR UPDATE""", (admission, patient))
            stay = cur.fetchone()
            if not stay or stay["full_name"].strip().casefold() != data["patient_name"].strip().casefold():
                raise ValueError("Admission does not match this patient.")
            cur.execute("SELECT * FROM billing_invoices WHERE admission_id=%s FOR UPDATE", (admission,))
            existing = cur.fetchone()
            if existing and existing["status"] != "Generated":
                raise ValueError("This admission already has a finalized invoice.")
            invoice_id = existing["invoice_id"] if existing else "INV-" + secrets.token_hex(12).upper()
            values = {key: data[key] for key in (
                "patient_id", "admission_id", "days_stayed", "daily_bed_rate", "total_bed_charges",
                "total_doctor_charges", "total_nursing_charges", "total_lab_charges", "total_pharmacy_charges",
                "gross_subtotal", "tax_gst", "gross_total", "is_insured", "insurance_provider",
                "policy_number", "insurance_deduction", "net_payable"
            )}
            values.update(patient_name=stay["full_name"], bed_id=stay["assigned_bed_id"],
                          bed_type=data["bed_type"], details=Json(data), status="Generated")
            # Column names come only from the fixed list above.
            columns = ",".join(values)
            marks = ",".join(["%s"] * len(values))
            cur.execute(f"""INSERT INTO billing_invoices (invoice_id,{columns})
                           VALUES (%s,{marks}) ON CONFLICT (admission_id) DO UPDATE
                           SET ({columns})=({','.join('EXCLUDED.' + k for k in values)})
                           WHERE billing_invoices.status='Generated' RETURNING *""",
                        (invoice_id, *values.values()))
            return dict(cur.fetchone())

    @classmethod
    def mark_paid(cls, invoice_id, admission_id, patient_id, amount):
        with closing(cls.get_connection()) as conn, conn, conn.cursor() as cur:
            cur.execute("""UPDATE billing_invoices SET status='Paid',paid_at=now()
                           WHERE invoice_id=%s AND admission_id=%s AND patient_id=%s
                             AND net_payable=%s AND status='Generated' RETURNING invoice_id""",
                        (invoice_id, admission_id, patient_id, amount))
            if not cur.fetchone():
                raise ValueError("Invoice changed, already paid, or does not match this admission.")

    @classmethod
    def list_billing_invoices (cls ,patient_id :Optional [str ]=None ,limit :int =50 )->List [Dict [str ,Any ]]:
        """Lists persistent billing invoices from Supabase."""
        try :
            conn =cls .get_connection ()
            cur =conn .cursor (cursor_factory =RealDictCursor )
            sql ="SELECT * FROM billing_invoices WHERE 1=1"
            params =[]
            if patient_id :
                sql +=" AND patient_id = %s"
                params .append (patient_id )
            sql +=" ORDER BY created_at DESC LIMIT %s;"
            params .append (limit )
            cur .execute (sql ,params )
            rows =cur .fetchall ()
            conn .close ()
            return [dict (r )for r in rows ]
        except Exception as e :
            print (f"[SUPABASE-ERROR] list_billing_invoices: {e }")
            return []


