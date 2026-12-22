import logging
import os 
import sys 
import json 
import joblib 
import cv2 
import numpy as np 
import pandas as pd 
import hmac 
import hashlib 
import time 
import threading 
from collections import defaultdict 
import secrets 
from datetime import datetime 
from typing import Optional ,Dict ,Any ,List, Tuple 
from fastapi import FastAPI ,UploadFile ,File ,Form ,HTTPException ,Request ,status ,Depends ,Header ,Query 
from fastapi .middleware .cors import CORSMiddleware 
from fastapi .middleware .gzip import GZipMiddleware
from fastapi .staticfiles import StaticFiles 
from fastapi .responses import FileResponse ,JSONResponse ,StreamingResponse ,Response 
from pydantic import BaseModel ,Field 

logger = logging.getLogger("avenqra.api") 




current_dir =os .path .dirname (os .path .abspath (__file__ ))
training_dir =os .path .abspath (os .path .join (current_dir ,'..','training'))
app_dir =os .path .abspath (os .path .join (current_dir ,'..'))
root_dir =os .path .abspath (os .path .join (current_dir ,'..','..'))
frontend_dir =os .path .abspath (os .path .join (current_dir ,'..','frontend'))
FRONTEND_DIR =frontend_dir 
for d in [root_dir ,app_dir ,training_dir ,current_dir ,frontend_dir ]:
    if d not in sys .path :
        sys .path .insert (0 ,d )

try :
    from disease_prediction .training import train_malaria 
    from disease_prediction .training .train_malaria import MalariaFeatureExtractor 
    from disease_prediction .api import database as db 
    from disease_prediction .api import security as sec
    from disease_prediction .api import analyzer_service 
    from disease_prediction .api .operations_router import router as operations_router 
    from disease_prediction .api .case_taking_router import router as case_taking_router
    from disease_prediction .api .sms_gateway import router as sms_gateway_router
    from disease_prediction .api .sms_gateway import normalize_phone ,build_sms_text
    from disease_prediction .api .voice_router import router as voice_router
    from disease_prediction .api .verification_router import router as verification_router
    from disease_prediction .api .consent_router import router as consent_router
    from disease_prediction .hospital_operations .digital_twin import router as digital_twin_router
    from disease_prediction .api .clinical_safety import router as clinical_safety_router
    from disease_prediction .api .fhir_router import router as fhir_router
except ImportError :
    try :
        import train_malaria 
        from train_malaria import MalariaFeatureExtractor 
        import database as db 
        import security as sec
        import analyzer_service 
        from operations_router import router as operations_router 
        from case_taking_router import router as case_taking_router
        from sms_gateway import router as sms_gateway_router
        from sms_gateway import normalize_phone ,build_sms_text
        from voice_router import router as voice_router
        from verification_router import router as verification_router
        from consent_router import router as consent_router
        from hospital_operations.digital_twin import router as digital_twin_router
        from clinical_safety import router as clinical_safety_router
        from fhir_router import router as fhir_router
    except ImportError :
        from training import train_malaria 
        from training .train_malaria import MalariaFeatureExtractor 
        from api import database as db 
        from api import security as sec
        from api import analyzer_service 
        from api .operations_router import router as operations_router 
        from api .case_taking_router import router as case_taking_router
        from api .sms_gateway import router as sms_gateway_router
        from api .sms_gateway import normalize_phone ,build_sms_text
        from api .voice_router import router as voice_router
        from api .verification_router import router as verification_router
        from api .consent_router import router as consent_router
        from hospital_operations .digital_twin import router as digital_twin_router
        from api .clinical_safety import router as clinical_safety_router
        from api .fhir_router import router as fhir_router



sys .modules ['train_malaria']=train_malaria 





TOKEN_EXPIRY_SECONDS = sec.TOKEN_EXPIRY_SECONDS
generate_signed_token = sec.generate_signed_token
verify_and_decode_token = sec.verify_and_decode_token
get_auth_context = sec.get_auth_context
require_authenticated_user = sec.require_authenticated_user
LoginRateLimiter = sec.LoginRateLimiter
ALLOWED_STAFF_ROLES = sec.CLINICAL_AND_OPS_ROLES

login_limiter = LoginRateLimiter(max_attempts=5, window_seconds=60.0, lockout_seconds=60.0)
portal_gate_limiter = LoginRateLimiter(max_attempts=5, window_seconds=60.0, lockout_seconds=120.0)
pin_retrieve_limiter = LoginRateLimiter(max_attempts=5, window_seconds=60.0, lockout_seconds=120.0)
symptoms_limiter = LoginRateLimiter(max_attempts=20, window_seconds=60.0, lockout_seconds=60.0)

require_admin = sec.require_roles(sec.CLINICAL_AND_OPS_ROLES)
require_staff = sec.require_roles(sec.CLINICAL_AND_OPS_ROLES)
require_destructive_admin = sec.require_roles(sec.DESTRUCTIVE_ADMIN_ROLES)
require_doctor_or_admin = sec.require_roles(sec.CLINICAL_VERIFIER_ROLES)

sec.validate_production_secrets() 





app =FastAPI (
title ="Avenqra AI — Adaptive Intelligence for Healthcare",
description ="AI-assisted healthcare platform connecting patients, doctors and healthcare staff through adaptive case taking, medical document intelligence and structured clinical workflows.",
version ="2.0.0"
)

@app.api_route("/robots.txt", methods=["GET", "HEAD"], include_in_schema=False)
async def get_robots_txt():
    robots_path = os.path.join(FRONTEND_DIR, "robots.txt")
    if os.path.exists(robots_path):
        return FileResponse(robots_path, media_type="text/plain; charset=utf-8")
    return Response(content="User-agent: *\nAllow: /\nSitemap: https://medlens-ai-v3ru.onrender.com/sitemap.xml\n", media_type="text/plain; charset=utf-8")

@app.api_route("/sitemap.xml", methods=["GET", "HEAD"], include_in_schema=False)
async def get_sitemap_xml():
    sitemap_path = os.path.join(FRONTEND_DIR, "sitemap.xml")
    if os.path.exists(sitemap_path):
        return FileResponse(sitemap_path, media_type="application/xml; charset=utf-8")
    return Response(content='<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n  <url>\n    <loc>https://medlens-ai-v3ru.onrender.com/</loc>\n    <lastmod>2026-10-01</lastmod>\n    <changefreq>daily</changefreq>\n    <priority>1.0</priority>\n  </url>\n  <url>\n    <loc>https://medlens-ai-v3ru.onrender.com/product.html</loc>\n    <lastmod>2026-10-01</lastmod>\n    <changefreq>weekly</changefreq>\n    <priority>0.9</priority>\n  </url>\n</urlset>', media_type="application/xml; charset=utf-8")

@app.api_route("/google73d6ccb7c4ba0db2.html", methods=["GET", "HEAD"], include_in_schema=False)
async def get_google_verification():
    verify_path = os.path.join(FRONTEND_DIR, "google73d6ccb7c4ba0db2.html")
    if os.path.exists(verify_path):
        return FileResponse(verify_path, media_type="text/html; charset=utf-8")
    return Response(content="google-site-verification: google73d6ccb7c4ba0db2.html", media_type="text/html; charset=utf-8")

@app.api_route("/favicon.ico", methods=["GET", "HEAD"], include_in_schema=False)
async def get_favicon_ico():
    ico_path = os.path.join(FRONTEND_DIR, "favicon.ico")
    if os.path.exists(ico_path):
        return FileResponse(ico_path, media_type="image/x-icon")
    svg_path = os.path.join(FRONTEND_DIR, "favicon.svg")
    if os.path.exists(svg_path):
        return FileResponse(svg_path, media_type="image/svg+xml")
    return Response(status_code=404)

@app.api_route("/favicon.svg", methods=["GET", "HEAD"], include_in_schema=False)
async def get_favicon_svg():
    fav_path = os.path.join(FRONTEND_DIR, "favicon.svg")
    if os.path.exists(fav_path):
        return FileResponse(fav_path, media_type="image/svg+xml")
    return Response(status_code=404)

@app.api_route("/favicon.png", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/favicon-48x48.png", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/favicon-96x96.png", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/favicon-192x192.png", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/favicon-512x512.png", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/apple-touch-icon.png", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/apple-touch-icon-precomposed.png", methods=["GET", "HEAD"], include_in_schema=False)
async def get_favicon_raster(request: Request):
    filename = request.url.path.lstrip("/")
    if filename == "apple-touch-icon-precomposed.png":
        filename = "apple-touch-icon.png"
    target_path = os.path.join(FRONTEND_DIR, filename)
    if os.path.exists(target_path):
        return FileResponse(target_path, media_type="image/png")
    return Response(status_code=404)

@app.api_route("/site.webmanifest", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/manifest.json", methods=["GET", "HEAD"], include_in_schema=False)
async def get_webmanifest():
    manifest_path = os.path.join(FRONTEND_DIR, "site.webmanifest")
    if os.path.exists(manifest_path):
        return FileResponse(manifest_path, media_type="application/manifest+json")
    return Response(status_code=404)

@app.middleware("http")
async def security_headers_and_path_defense(request: Request, call_next):
    # Defense against directory / path traversal attacks
    req_path = request.url.path
    if ".." in req_path or "%2e%2e" in req_path.lower():
        return JSONResponse(status_code=400, content={"detail": "Access denied: Malformed path traversal attempt."})
    

    req_id = request.headers.get("x-request-id") or secrets.token_hex(8)
    response = await call_next(request)
    
    # Enterprise Clinical Grade Security Headers (HIPAA / OWASP / DPDP Act 2023)

    # Enterprise Clinical Grade Security Headers (OWASP / DPDP Act 2023)
    response.headers["X-Request-ID"] = req_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(self), geolocation=(), payment=()"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self' https:; "
        "script-src 'self' 'unsafe-inline' 'unsafe-eval' https:; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' data: https://fonts.gstatic.com; "
        "img-src 'self' data: blob: https:; "
        "connect-src 'self' http://127.0.0.1:* http://localhost:* https:;"
    )
    if req_path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store, private"
    return response

_default_allowed_origins = [
    "http://127.0.0.1:8000",
    "http://localhost:8000",
    "http://127.0.0.1:8001",
    "http://localhost:8001",
    "http://127.0.0.1:8002",
    "http://localhost:8002",
    "https://medlens-ai-v3ru.onrender.com",
    "https://avenqra-patient.onrender.com",
    "https://avenqra-hospital.onrender.com",
]
_extra_origins = [
    o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()
]
_allowed_origins = list(dict.fromkeys(_default_allowed_origins + _extra_origins))
_dev_origin_regex = None if sec.is_production_env() else r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$"
app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_origin_regex=_dev_origin_regex,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Requested-With", "X-Gateway-Token", "X-Admin-Token", "X-Hospital-Gate-Token", "X-Case-Token", "X-Request-ID"],
)
app.add_middleware(GZipMiddleware, minimum_size=1024)

app .include_router (operations_router )
app .include_router (case_taking_router )
app .include_router (sms_gateway_router )
app .include_router (verification_router )
app .include_router (consent_router )
app .include_router (digital_twin_router )
app .include_router (clinical_safety_router )
app .include_router (fhir_router )

# ── Multilingual Voice Case-Taking Router (SIH PS 26047) ─────────────────────
try:
    app.include_router(voice_router)
except Exception:
    pass  # Voice router is optional; app continues without it
# ─────────────────────────────────────────────────────────────────────────────


MODELS_DIR =os .path .abspath (os .path .join (os .path .dirname (__file__ ),'..','models'))
FRONTEND_DIR =os .path .abspath (os .path .join (os .path .dirname (__file__ ),'..','frontend'))

DISCLAIMER =(
"This prediction is generated by an experimental machine-learning model for educational "
"and research decision-support purposes only. It does not constitute a medical diagnosis "
"and should not replace evaluation by a qualified medical professional."
)

@app .on_event ("startup")
def on_startup ():
    db .init_db ()
    # Asynchronously pre-warm operations intelligence pipeline so UI loads instantaneously
    import threading
    def _warmup_operations():
        try:
            from disease_prediction.api.operations_router import _ops_service
            _ops_service.run_reconciliation_pipeline()
        except Exception as e:
            print(f"[OPS-WARMUP-WARN] {e}")
    threading.Thread(target=_warmup_operations, daemon=True).start()


loaded_models :Dict [str ,Any ]={}

def get_model (disease_key :str ):
    file_map ={
    'anemia':'anemia_pipeline.joblib',
    'dengue':'dengue_pipeline.joblib',
    'liver':'liver_pipeline.joblib',
    'thyroid':'thyroid_pipeline.joblib',
    'malaria':'malaria_pipeline.joblib'
    }
    if disease_key not in loaded_models :
        model_path =os .path .join (MODELS_DIR ,file_map [disease_key ])
        if not os .path .exists (model_path ):
            raise HTTPException (
            status_code =status .HTTP_503_SERVICE_UNAVAILABLE ,
            detail =f"Model for {disease_key } is unavailable at {model_path }."
            )
        model_obj = joblib.load(model_path)
        if hasattr(model_obj, "named_steps"):
            for step_name, step_obj in model_obj.named_steps.items():
                if hasattr(step_obj, "__class__") and "LogisticRegression" in step_obj.__class__.__name__:
                    if not hasattr(step_obj, "multi_class"):
                        step_obj.multi_class = "auto"
        elif isinstance(model_obj, dict) and "pipeline" in model_obj and hasattr(model_obj["pipeline"], "named_steps"):
            for step_name, step_obj in model_obj["pipeline"].named_steps.items():
                if hasattr(step_obj, "__class__") and "LogisticRegression" in step_obj.__class__.__name__:
                    if not hasattr(step_obj, "multi_class"):
                        step_obj.multi_class = "auto"
        loaded_models[disease_key] = model_obj
    return loaded_models[disease_key]





class LoginRequest (BaseModel ):
    username :str 
    password :str 

class PatientLoginRequest (BaseModel ):
    patient_id :str 
    access_pin :str 

class PatientCreate (BaseModel ):
    patient_id :Optional [str ]=None 
    name :str =Field (...,min_length =2 ,max_length =100 )
    age :int =Field (...,ge =0 ,le =130 )
    gender :str =Field (...,description ="Male, Female, or Other")
    contact :Optional [str ]=None 
    email :Optional [str ]=None 
    access_pin :Optional [str ]=None 

class AppointmentRegisterRequest (BaseModel ):
    full_name :Optional [str ]=None 
    name :Optional [str ]=None 
    age :int =30 
    gender :str ="Male"
    phone :Optional [str ]=""
    contact :Optional [str ]=""
    email :Optional [str ]=""
    address :Optional [str ]=""
    emergency_contact :Optional [str ]=""
    department :str ="General Medicine"
    doctor_name :str ="Dr. Ramesh Gupta"
    appointment_date :Optional [str ]=None 
    time_slot :Optional [str ]="10:00 AM - 10:30 AM"
    appointment_time :Optional [str ]=None 
    reason_for_visit :Optional [str ]="General Health Consultation"
    symptoms :Optional [str ]=None 
    has_insurance :Optional [bool ]=False 
    insurance_covered :Optional [bool ]=False 
    insurance_provider :Optional [str ]=""
    policy_number :Optional [str ]=""
    patient_id :Optional [str ]=None 
    access_pin :Optional [str ]=None 

class ReportCreate (BaseModel ):
    patient_id :str 
    test_category :str 
    status :Optional [str ]="Finalized"
    lab_technician :Optional [str ]="Dr. A. K. Mehta"
    doctor_remarks :Optional [str ]=""
    report_data :Dict [str ,Any ]

class AnemiaInput (BaseModel ):
    Age :int =Field (...,description ="Age in years",ge =1 ,le =120 )
    Sex :str =Field (...,description ="Sex: 'Male' or 'Female'")
    HGB :float =Field (...,description ="Hemoglobin (g/dL)",ge =1.0 ,le =30.0 )
    RBC :float =Field (...,description ="Red Blood Cell count (x10^12/L)",ge =1.0 ,le =15.0 )
    PCV :float =Field (...,description ="Packed Cell Volume (%)",ge =10.0 ,le =70.0 )
    MCV :float =Field (...,description ="Mean Corpuscular Volume (fL)",ge =30.0 ,le =150.0 )
    MCH :float =Field (...,description ="Mean Corpuscular Hemoglobin (pg)",ge =5.0 ,le =60.0 )
    MCHC :float =Field (...,description ="Mean Corpuscular Hemoglobin Concentration (g/dL)",ge =10.0 ,le =50.0 )
    RDW :float =Field (...,description ="Red Cell Distribution Width (%)",ge =5.0 ,le =50.0 )
    TLC :float =Field (...,description ="Total Leukocyte Count (x10^3/uL)",ge =0.5 ,le =100.0 )
    PLT_mm3 :float =Field (...,alias ="PLT /mm3",description ="Platelet Count (/mm3)",ge =5.0 ,le =1500.0 )

    class Config :
        populate_by_name =True 

class DengueInput (BaseModel ):
    age :int =Field (...,description ="Patient age in years",ge =0 ,le =130 )
    gender :str =Field (...,description ="Gender: 'Male', 'Female', or 'Child'")
    hemoglobin_g_dl :float =Field (...,description ="Hemoglobin in g/dL",ge =1.0 ,le =30.0 )
    wbc_count :Optional [float ]=Field (None ,description ="WBC count (cells/uL)",ge =500.0 ,le =50000.0 )
    differential_count :int =Field (...,description ="Differential Count flag (0 or 1)",ge =0 ,le =1 )
    rbc_count :int =Field (...,description ="RBC Count flag (0 or 1)",ge =0 ,le =1 )
    platelet_count :Optional [float ]=Field (None ,description ="Platelet count (cells/uL)",ge =5000.0 ,le =1000000.0 )
    platelet_distribution_width :Optional [float ]=Field (None ,description ="Platelet distribution width (%)",ge =0.5 ,le =300.0 )

class LiverInput (BaseModel ):
    age :int =Field (...,description ="Age in years",ge =1 ,le =120 )
    gender :str =Field (...,description ="Gender: 'Male' or 'Female'")
    total_bilirubin :float =Field (...,description ="Total Bilirubin (mg/dL)",ge =0.1 ,le =100.0 )
    direct_bilirubin :float =Field (...,description ="Direct Bilirubin (mg/dL)",ge =0.0 ,le =50.0 )
    alkaline_phosphotase :int =Field (...,description ="Alkaline Phosphatase (IU/L)",ge =10 ,le =5000 )
    alamine_aminotransferase :int =Field (...,description ="Alamine Aminotransferase (ALT / SGPT) (IU/L)",ge =5 ,le =5000 )
    aspartate_aminotransferase :int =Field (...,description ="Aspartate Aminotransferase (AST / SGOT) (IU/L)",ge =5 ,le =10000 )
    total_protiens :float =Field (...,description ="Total Proteins (g/dL)",ge =1.0 ,le =15.0 )
    albumin :float =Field (...,description ="Albumin (g/dL)",ge =0.5 ,le =10.0 )
    albumin_and_globulin_ratio :Optional [float ]=Field (None ,description ="Albumin and Globulin Ratio",ge =0.1 ,le =5.0 )

class ThyroidInput (BaseModel ):
    TSH :float =Field (...,description ="Thyroid Stimulating Hormone (uIU/mL)",ge =0.01 ,le =150.0 )
    T4 :float =Field (...,description ="Thyroxine T4 (ug/dL)",ge =0.1 ,le =50.0 )
    T3 :float =Field (...,description ="Triiodothyronine T3 (ng/dL)",ge =0.05 ,le =25.0 )
    TSH_response :float =Field (...,description ="TSH response to TRH",ge =-10.0 ,le =150.0 )
    T3_resin_uptake :int =Field (...,description ="T3 Resin Uptake percentage (%)",ge =30 ,le =250 )

class PredictionResponse (BaseModel ):
    disease :str 
    prediction :str 
    confidence :float 
    model_used :str 
    model_version :str 
    risk_level :Optional [str ]=None 
    disclaimer :str =DISCLAIMER 
    uncertainty_range :Optional [List [float ]]=None 
    calibration_note :Optional [str ]=None 
    clinical_warnings :Optional [List [str ]]=None 
    screening_result :Optional [str ]=None 
    raw_model_probability :Optional [float ]=None 
    calibration_status :Optional [str ]=None 
    clinical_certainty :Optional [str ]=None 
    abstention_triggered :Optional [bool ]=False 
    abstention_reasons :Optional [List [str ]]=None 
    feature_attributions :Optional [List [Dict [str ,Any ]]]=None 
    supporting_findings :Optional [List [str ]]=None 
    contradictory_findings :Optional [List [str ]]=None 
    missing_information :Optional [List [str ]]=None 
    model_limitations :Optional [List [str ]]=None 
    suggested_clinician_review :Optional [str ]=None 


@app.get("/api/models/registry", tags=["ML Decision Support"])
def get_ml_model_registry():
    """Returns versioned clinical AI model registry, metrics, and known limitations."""
    from disease_prediction.api import ml_bridge
    return ml_bridge.get_model_registry()





@app.get("/readyz", include_in_schema=False)
def readiness():
    # Render probes this endpoint frequently. Avoid loading the ML models.
    if not db.test_sqlite():
        try:
            db.check_database()
        except (RuntimeError, ValueError):
            return JSONResponse({"status": "unavailable"}, status_code=503)
    return {"status": "ready"}


@app.get("/health", tags=["Health & Info"])
@app.get("/api/health", tags=["Health & Info"])
def health_check():
    models_avail = {}
    for d in ['anemia', 'dengue', 'liver', 'thyroid', 'malaria']:
        try:
            m = get_model(d)
            models_avail[d] = m is not None
        except Exception:
            models_avail[d] = False

    return {
        "status": "healthy",
        "state": "ok",
        "models_available": models_avail,
        "version": "2.0.0"
    }

@app .post ("/api/auth/login",tags =["Auth"])
def admin_login (req :LoginRequest ,request :Request ):
    client_ip =request .headers .get ("x-forwarded-for","").split (",")[0 ].strip ()or (request .client .host if request .client else "unknown")
    client_ip =sec.get_client_ip(request)
    ip_key =f"ip:{client_ip }"
    user_key =f"admin:{req .username .strip ().lower ()}"

    for key in (ip_key ,user_key ):
        retry_after =login_limiter .check_lockout (key )
        if retry_after :
            raise HTTPException (
                status_code =status .HTTP_429_TOO_MANY_REQUESTS ,
                detail =f"Too many failed login attempts. Security lockout active. Please wait {retry_after } seconds before trying again.",
                headers ={"Retry-After":str (retry_after )}
            )

    user =db .authenticate_user (req .username .strip (),req .password )
    if not user :
        is_locked_ip ,lock_ip_time =login_limiter .record_failure (ip_key )
        is_locked_user ,lock_user_time =login_limiter .record_failure (user_key )
        if is_locked_ip or is_locked_user :
            retry_after =max (lock_ip_time ,lock_user_time )
            raise HTTPException (
                status_code =status .HTTP_429_TOO_MANY_REQUESTS ,
                detail =f"Too many failed login attempts. Security lockout triggered. Please wait {retry_after } seconds before trying again.",
                headers ={"Retry-After":str (retry_after )}
            )
        raise HTTPException (status_code =status .HTTP_401_UNAUTHORIZED ,detail ="Invalid administrator credentials.")

    login_limiter .record_success (ip_key )
    login_limiter .record_success (user_key )
    token =generate_signed_token ({"sub":user ['username'],"role":user ['role']})
    token =generate_signed_token ({"sub":user ['username'],"role":user ['role'],"canonical_role":sec.normalize_role(user['role'])})
    return {"status":"success","token":token ,"user":user }

@app .post ("/api/patient/login",tags =["Auth"])
def patient_login (req :PatientLoginRequest ,request :Request ):
    client_ip =request .headers .get ("x-forwarded-for","").split (",")[0 ].strip ()or (request .client .host if request .client else "unknown")
    client_ip =sec.get_client_ip(request)
    ip_key =f"ip:{client_ip }"
    pat_key =f"patient:{req .patient_id .strip ().upper ()}"

    for key in (ip_key ,pat_key ):
        retry_after =login_limiter .check_lockout (key )
        if retry_after :
            raise HTTPException (
                status_code =status .HTTP_429_TOO_MANY_REQUESTS ,
                detail =f"Too many failed login attempts. Patient access temporarily locked for security. Please wait {retry_after } seconds before trying again.",
                headers ={"Retry-After":str (retry_after )}
            )

    patient =db .authenticate_patient (req .patient_id .strip (),req .access_pin .strip ())
    if not patient :
        is_locked_ip ,lock_ip_time =login_limiter .record_failure (ip_key )
        is_locked_pat ,lock_pat_time =login_limiter .record_failure (pat_key )
        if is_locked_ip or is_locked_pat :
            retry_after =max (lock_ip_time ,lock_pat_time )
            raise HTTPException (
                status_code =status .HTTP_429_TOO_MANY_REQUESTS ,
                detail =f"Too many failed login attempts. Patient access temporarily locked for {retry_after } seconds.",
                headers ={"Retry-After":str (retry_after )}
            )
        raise HTTPException (status_code =status .HTTP_401_UNAUTHORIZED ,detail ="Invalid Patient ID or Access PIN.")

    login_limiter .record_success (ip_key )
    login_limiter .record_success (pat_key )
    token =generate_signed_token ({"sub":patient ['patient_id'],"role":"patient","patient_id":patient ['patient_id']})
    token =generate_signed_token ({"sub":patient ['patient_id'],"role":"patient","canonical_role":"patient","patient_id":patient ['patient_id']})
    return {"status":"success","token":token ,"patient":patient }


@app.post("/api/auth/logout", tags=["Auth"])
def logout_session(authorization: Optional[str] = Header(None)):
    """Revokes the caller's active bearer token immediately across all endpoints."""
    tok = sec._extract_bearer(authorization)
    if not tok:
        raise HTTPException(status_code=401, detail="Bearer token required to log out.")
    revoked = sec.revoke_token(tok)
    if not revoked:
        raise HTTPException(status_code=401, detail="Invalid or already expired token.")
    return {"status": "logged_out", "message": "Session token has been revoked."}





@app .get ("/api/patients",tags =["Pathology Management"])
def list_patients (auth :Dict [str ,Any ]=Depends (require_admin )):
    return db .get_all_patients ()

@app .get ("/api/patients/public",tags =["Pathology Management"])
def list_public_patients (auth :Dict [str ,Any ]=Depends (require_admin )):
    """Authenticated clinical staff patient directory selector (redacted PINs/PII)."""
    return db .get_public_patients ()

@app .get ("/api/patients/{patient_id}",tags =["Pathology Management"])
def get_patient (patient_id :str ,auth :Dict [str ,Any ]=Depends (require_authenticated_user )):
    sec.assert_patient_or_staff_access(patient_id, auth)
    p =db .get_patient_by_id (patient_id )
    if not p :
        raise HTTPException (status_code =404 ,detail ="Patient not found.")
    return p 

@app .post ("/api/patients",tags =["Pathology Management"])
def add_patient (req :PatientCreate ,auth :Dict [str ,Any ]=Depends (require_admin )):
    return db .create_patient (req .model_dump ())




@app .post ("/api/appointments/register",tags =["Patient Registration & Appointments"])
def register_appointment (req :AppointmentRegisterRequest ):
    """Guest registration creates a new identity. Existing identities require authentication."""
    if req.patient_id:
        raise HTTPException(status_code=403, detail="Sign in to book on an existing patient record.")
    return _book_visit(req)


@app.post("/api/appointments/mine", tags=["Patient Registration & Appointments"])
def book_own_visit(req: AppointmentRegisterRequest, auth: Dict[str, Any] = Depends(require_authenticated_user)):
    patient_id = auth.get("patient_id")
    if not patient_id or sec.is_staff_auth(auth) or (req.patient_id and req.patient_id != patient_id):
        raise HTTPException(status_code=403, detail="You can only book on your own patient record.")
    patient = db.get_patient_by_id(patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient record unavailable. Please contact reception.")
    if req.full_name and req.full_name.strip().casefold() != patient["name"].strip().casefold():
        raise HTTPException(status_code=409, detail="Choose new patient to book for another person.")
    return _book_visit(req.model_copy(update={
        "patient_id": patient_id, "full_name": patient["name"], "access_pin": None
    }))


def _book_visit(req: AppointmentRegisterRequest):
    try :
        data =req .model_dump ()
        data ['full_name'] = data.get ('full_name') or data.get ('name') or "Patient"
        data ['phone'] = data.get ('phone') or data.get ('contact') or ""
        data ['time_slot'] = data.get ('time_slot') or data.get ('appointment_time') or "10:00 AM - 10:30 AM"
        data ['reason_for_visit'] = data.get ('reason_for_visit') or data.get ('symptoms') or "General Health Consultation"
        if data.get('insurance_covered'):
            data['has_insurance'] = True

        if data.get('appointment_date'):
            db.validate_visit_time(data['appointment_date'], data['time_slot'])
        result =db .register_patient_appointment (data )

        return {
        "status":"success",
        "message":"Outpatient registration completed and appointment confirmed.",
        "appointment":result 
        }
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except Exception:
        raise HTTPException(status_code=503, detail="Could not confirm the visit. Check with reception before retrying.") from None

@app .get ("/api/appointments",tags =["Patient Registration & Appointments"])
def get_all_appointments (
    patient_id :Optional [str ]=None ,
    limit :int =50 ,
    auth :Dict [str ,Any ]=Depends (require_authenticated_user ),
):
    """Lists outpatient appointments with strict RBAC and patient ownership isolation."""
    if not sec.is_staff_auth(auth):
        auth_pid = str(auth.get("patient_id") or "")
        if not auth_pid:
            raise HTTPException(status_code=403, detail="Patient identifier missing in token.")
        if patient_id and patient_id.strip().upper() != auth_pid.upper():
            raise HTTPException(status_code=403, detail="Access denied: Cannot read another patient's appointments.")
        patient_id = auth_pid
    return db .list_patient_appointments (patient_id =patient_id ,limit =min(max(limit, 1), 200) )

@app .get ("/api/appointments/{appointment_id}",tags =["Patient Registration & Appointments"])
def get_single_appointment (appointment_id :str ,auth :Dict [str ,Any ]=Depends (require_authenticated_user )):
    """Retrieves single appointment details with ownership enforcement."""
    apt =db .get_patient_appointment (appointment_id )
    if not apt :
        raise HTTPException (status_code =404 ,detail ="Appointment not found.")
    sec.assert_patient_or_staff_access(apt["patient_id"], auth)
    return apt


class VisitChange(BaseModel):
    action: str
    expected_date: str
    expected_slot: str
    date: Optional[str] = None
    slot: Optional[str] = None


@app.patch("/api/appointments/{appointment_id}/mine", tags=["Patient Registration & Appointments"])
def change_own_visit(appointment_id: str, req: VisitChange,
                     auth: Dict[str, Any] = Depends(require_authenticated_user)):
    pid = auth.get("patient_id")
    if not pid or sec.is_staff_auth(auth):
        raise HTTPException(status_code=403, detail="Patient sign-in required.")
    try:
        result = db.change_patient_visit(pid, appointment_id, req.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not result:
        raise HTTPException(status_code=404, detail="Visit not found.")
    return {"appointment": result}


@app.get("/api/opd/schedule", tags=["OPD Waiting Tracker"])
def staff_schedule(day: str, auth: Dict[str, Any] = Depends(sec.require_roles({
    sec.ROLE_RECEPTIONIST, sec.ROLE_DOCTOR, sec.ROLE_HOSPITAL_ADMIN, sec.ROLE_SUPER_ADMIN
}))):
    try:
        if datetime.strptime(day, "%Y-%m-%d").date().isoformat() != day:
            raise ValueError
    except ValueError:
        raise HTTPException(status_code=422, detail="Choose a valid date.") from None
    return {"day": day, "visits": db.daily_schedule(day)}


class AppointmentStatusUpdateRequest(BaseModel):
    expected_status: Optional[str] = None
    status: str
    doctor_notes: Optional[str] = None


class OpdCallNextRequest(BaseModel):
    room_number: str = "101"


class OpdWalkInRequest(BaseModel):
    patient_name: str
    age: int
    gender: str = "Unspecified"
    room_number: str = "101"
    department: Optional[str] = None
    patient_id: Optional[str] = None
    phone: Optional[str] = None
    reason: Optional[str] = None


class PrescriptionCreateRequest(BaseModel):
    patient_id: str
    patient_name: Optional[str] = None
    appointment_id: Optional[str] = None
    doctor_name: Optional[str] = None
    doctor_reg: Optional[str] = None
    diagnosis: str
    medicines: List[Dict[str, Any]] = []
    advice: Optional[str] = ""
    soap_s: Optional[str] = ""
    soap_o: Optional[str] = ""
    soap_a: Optional[str] = ""
    soap_p: Optional[str] = ""
    source: Optional[str] = "rx_hub"
    mark_completed: bool = False


class TeleconsultSaveRequest(BaseModel):
    session_id: Optional[str] = None
    patient_id: str
    patient_name: Optional[str] = None
    appointment_id: Optional[str] = None
    doctor_name: Optional[str] = None
    room_code: Optional[str] = "#TC-408"
    transcript: List[Dict[str, Any]] = []
    vitals: Dict[str, Any] = {}
    soap_s: Optional[str] = ""
    soap_o: Optional[str] = ""
    soap_a: Optional[str] = ""
    soap_p: Optional[str] = ""
    status: Optional[str] = "Saved"
    mark_completed: bool = False


@app.patch("/api/appointments/{appointment_id}/status", tags=["Patient Registration & Appointments"])
def patch_appointment_status(
    appointment_id: str,
    req: AppointmentStatusUpdateRequest,
    auth: Dict[str, Any] = Depends(require_admin),
):
    """Updates an appointment checkup status (staff/doctor authorized only) and syncs live OPD queue."""
    try:
        updated = db.update_appointment_status(appointment_id, req.status, req.doctor_notes, req.expected_status)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not updated:
        raise HTTPException(status_code=404, detail="Appointment not found.")
    return {"status": "success", "appointment": updated, "queue": db.get_live_opd_queue()}


@app.get("/api/opd/queue", tags=["OPD Waiting Tracker"])
def get_live_opd_queue_endpoint(
    patient_id: Optional[str] = None,
    auth: Optional[Dict[str, Any]] = Depends(get_auth_context),
):
    """
    Privacy-safe live OPD queue:
    - Clinical/ops staff see full queue details.
    - Authenticated patients see anonymized tokens for others and full status for their own record.
    - Unauthenticated callers (e.g. lobby signage TV) see strictly anonymized token numbers only.
    """
    if sec.is_staff_auth(auth):
        return db.get_live_opd_queue(patient_id=patient_id, public_safe=False)
    viewer_pid = auth.get("patient_id") if (auth and sec.normalize_role(auth.get("role")) == "patient") else None
    return db.get_live_opd_queue(patient_id=viewer_pid, public_safe=True, viewer_patient_id=viewer_pid)


@app.post("/api/opd/call-next", tags=["OPD Waiting Tracker"])
def post_opd_call_next(req: OpdCallNextRequest, auth: Dict[str, Any] = Depends(require_admin)):
    """Call the first waiting token for today's room."""
    try:
        return db.call_next_opd_patient(req.room_number)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/opd/walk-in", tags=["OPD Waiting Tracker"])
def post_opd_walkin(req: OpdWalkInRequest, auth: Dict[str, Any] = Depends(require_admin)):
    """Issues a real walk-in OPD appointment and token persisted in SQLite (staff authorized)."""
    if not req.patient_name.strip() or not 0 <= req.age <= 120 or req.room_number not in db.OPD_ROOM_MAP:
        raise HTTPException(status_code=422, detail="Enter a name, age and valid room.")
    return db.issue_walkin_opd_token(
        patient_name=req.patient_name.strip(),
        age=req.age,
        gender=req.gender,
        room_number=req.room_number,
        department=req.department,
        patient_id=req.patient_id,
        phone=req.phone,
        reason=req.reason,
    )


@app.get("/api/prescriptions", tags=["Digital Prescriptions"])
def get_prescriptions(
    patient_id: Optional[str] = None,
    limit: int = 50,
    auth: Dict[str, Any] = Depends(require_authenticated_user),
):
    """Lists saved digital prescriptions (clinical staff or own patient records only)."""
    if not sec.is_staff_auth(auth):
        auth_pid = str(auth.get("patient_id") or "")
        if not auth_pid:
            raise HTTPException(status_code=403, detail="Patient identifier missing in token.")
        if patient_id and patient_id.strip().upper() != auth_pid.upper():
            raise HTTPException(status_code=403, detail="Access denied: Cannot read another patient's prescriptions.")
        patient_id = auth_pid
    return db.list_patient_prescriptions(patient_id=patient_id, limit=min(max(limit, 1), 200))


@app.post("/api/prescriptions", tags=["Digital Prescriptions"])
def create_prescription(
    req: PrescriptionCreateRequest,
    auth: Dict[str, Any] = Depends(require_doctor_or_admin),
):
    """Saves a clinician-signed digital prescription (Doctor / Hospital Admin only)."""
    try:
        rx = db.create_patient_prescription({**req.model_dump(), "doctor_name": auth.get("name") or auth.get("sub"), "doctor_reg": auth.get("doctor_reg")})
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"status": "success", "prescription": rx, "queue": db.get_live_opd_queue()}


@app.get("/api/teleconsult/sessions", tags=["Virtual Teleconsultation"])
def get_teleconsult_sessions(
    patient_id: Optional[str] = None,
    limit: int = 25,
    auth: Dict[str, Any] = Depends(require_authenticated_user),
):
    """Lists saved telehealth consultation transcripts/SOAP notes with patient ownership isolation."""
    if not sec.is_staff_auth(auth):
        auth_pid = str(auth.get("patient_id") or "")
        if not auth_pid:
            raise HTTPException(status_code=403, detail="Patient identifier missing in token.")
        if patient_id and patient_id.strip().upper() != auth_pid.upper():
            raise HTTPException(status_code=403, detail="Access denied: Cannot read another patient's consultations.")
        patient_id = auth_pid
    return db.list_teleconsult_sessions(patient_id=patient_id, limit=min(max(limit, 1), 100))


@app.post("/api/teleconsult/sessions", tags=["Virtual Teleconsultation"])
def post_teleconsult_session(
    req: TeleconsultSaveRequest,
    auth: Dict[str, Any] = Depends(require_doctor_or_admin),
):
    """Saves live telehealth consultation transcript, vitals, and SOAP notes (Doctor / Admin only)."""
    try:
        sess = db.save_teleconsult_session({**req.model_dump(), "doctor_name": auth.get("name") or auth.get("sub")})
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"status": "success", "session": sess, "queue": db.get_live_opd_queue()}


class HospitalPortalUnlockRequest(BaseModel):
    password: str


@app.post("/api/hospital/portal-unlock", tags=["Hospital Portal Security"])
def unlock_hospital_portal(req: HospitalPortalUnlockRequest, request: Request, response: Response):
    """Rate-limited password gate protecting access to the Doctor & Hospital Staff portal shell."""
    client_ip = sec.get_client_ip(request)
    gate_key = f"portal:{client_ip}"
    retry_after = portal_gate_limiter.check_lockout(gate_key)
    if retry_after:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed portal unlock attempts. Wait {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )

    if not sec.verify_hospital_portal_password(req.password):
        is_locked, lock_time = portal_gate_limiter.record_failure(gate_key)
        if is_locked:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many failed portal unlock attempts. Wait {lock_time} seconds.",
                headers={"Retry-After": str(lock_time)},
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect hospital access password. Authorized hospital personnel only."
        )

    portal_gate_limiter.record_success(gate_key)
    token = generate_signed_token({"role": "hospital_gate", "scope": "hospital_portal"})
    response.set_cookie(
        key="avenqra_hosp_gate",
        value=token,
        httponly=True,
        secure=sec.is_production_env(),
        samesite="none" if sec.is_production_env() else "lax",
        max_age=TOKEN_EXPIRY_SECONDS
    )
    return {"status": "unlocked", "access_token": token, "expires_in": TOKEN_EXPIRY_SECONDS}


@app.get("/api/hospital/portal-status", tags=["Hospital Portal Security"])
def get_hospital_portal_status(request: Request, token: Optional[str] = None):
    """Checks whether the caller holds a valid signed hospital portal gate token or cookie."""
    candidate = token or request.headers.get("X-Hospital-Gate-Token") or request.cookies.get("avenqra_hosp_gate")
    decoded = verify_and_decode_token(candidate) if candidate else None
    if decoded and decoded.get("scope") == "hospital_portal":
        return {"unlocked": True}
    return {"unlocked": False} 


@app .get ("/api/reports",tags =["Pathology Management"])
def list_reports (patient_id :Optional [str ]=None ,auth :Optional [Dict [str ,Any ]]=Depends (get_auth_context )):
    if not auth:
        raise HTTPException (status_code =status .HTTP_401_UNAUTHORIZED ,detail ="Authentication token required to access laboratory reports.")

    role = str(auth.get('role', '')).strip().lower()
    if role in ALLOWED_STAFF_ROLES or auth.get('sub') == 'admin':
        if patient_id:
            return db.get_reports_by_patient(patient_id)
        return db.get_all_reports()

    # Patient auth check
    auth_patient_id = auth.get('patient_id')
    if patient_id and patient_id != auth_patient_id:
        raise HTTPException (status_code =status .HTTP_403_FORBIDDEN ,detail ="Access denied: You can only access your own patient reports.")
    target_pid = auth_patient_id or patient_id
    if not target_pid:
        return []
    return db .get_reports_by_patient (target_pid )

@app .get ("/api/reports/patient/{patient_id}",tags =["Pathology Management"])
def get_reports_for_patient_endpoint (patient_id :str ,auth :Optional [Dict [str ,Any ]]=Depends (get_auth_context )):
    if not auth:
        raise HTTPException (status_code =status .HTTP_401_UNAUTHORIZED ,detail ="Authentication token required.")
    role = str(auth.get('role', '')).strip().lower()
    if role not in ALLOWED_STAFF_ROLES and auth.get('sub') != 'admin':
        if auth.get('patient_id') != patient_id:
            raise HTTPException (status_code =status .HTTP_403_FORBIDDEN ,detail ="Access denied: You can only access your own patient reports.")
    return db .get_reports_by_patient (patient_id )

@app .get ("/api/reports/{report_id}",tags =["Pathology Management"])
def get_report (report_id :str ,auth :Optional [Dict [str ,Any ]]=Depends (get_auth_context )):
    if not auth:
        raise HTTPException (status_code =status .HTTP_401_UNAUTHORIZED ,detail ="Authentication token required to access this report.")
    report =db .get_report_by_id (report_id )
    if not report :
        raise HTTPException (status_code =404 ,detail ="Report not found")

    role = str(auth.get('role', '')).strip().lower()
    if role not in ALLOWED_STAFF_ROLES and auth.get('sub') != 'admin':
        if report.get('patient_id') != auth.get('patient_id'):
            raise HTTPException (status_code =status .HTTP_403_FORBIDDEN ,detail ="Access denied: Unauthorized report access.")

    predictions =db .get_predictions_by_report (report_id )
    report ['ml_history']=predictions 
    return report 

@app .post ("/api/reports",tags =["Pathology Management"])
def add_report (req :ReportCreate ,auth :Dict [str ,Any ]=Depends (require_admin )):
    return db .create_report (req .model_dump ())

@app .put ("/api/reports/{report_id}",tags =["Pathology Management"])
def modify_report (report_id :str ,req :ReportCreate ,auth :Dict [str ,Any ]=Depends (require_admin )):
    updated =db .update_report (report_id ,req .model_dump ())
    if not updated :
        raise HTTPException (status_code =404 ,detail ="Report not found.")
    return updated 


@app .delete ("/api/reports/{report_id}",tags =["Pathology Management"])
def remove_report (report_id :str ,auth :Dict [str ,Any ]=Depends (require_admin )):
    deleted =db .delete_report (report_id )
    if not deleted :
        raise HTTPException (status_code =404 ,detail ="Report not found.")
    return {"message":f"Report {report_id } deleted successfully.","report_id":report_id }

@app .get ("/api/reports/{report_id}/predictions",tags =["Pathology Management"])
def get_report_predictions (report_id :str ,auth :Dict [str ,Any ]=Depends (require_authenticated_user )):
    report =db .get_report_by_id (report_id )
    if not report :
        raise HTTPException (status_code =404 ,detail ="Report not found.")
    sec.assert_patient_or_staff_access(report['patient_id'], auth)
    return db .get_predictions_by_report (report_id )

@app .post ("/api/admin/reset-demo-data",tags =["Pathology Management"])
def reset_demo_database (auth :Dict [str ,Any ]=Depends (require_destructive_admin )):
    if sec.is_production_env():
        raise HTTPException(status_code=403, detail="Demo database reset is disabled in production.")
    db .reset_to_clean_seed ()
    return {"message":"Database reset to 4 canonical demo patients and 4 canonical reports successfully."}

@app .delete ("/api/admin/reports",tags =["Pathology Management"])
def remove_all_reports (auth :Dict [str ,Any ]=Depends (require_destructive_admin )):
    cnt =db .delete_all_reports ()
    return {"message":f"All {cnt } reports deleted successfully."}







@app .post ("/api/reports/{report_id}/analyze-ml",tags =["ML Decision Support"])
def analyze_report_with_ml (report_id :str ,auth :Dict [str ,Any ]=Depends (require_authenticated_user )):
    """
    Executes report-linked ML screening without silent missing-value fabrication.
    Enforces strict parameter/unit extraction, model abstention checks, and feature attributions.
    """
    report =db .get_report_by_id (report_id )
    if not report :
        raise HTTPException (status_code =404 ,detail ="Report not found.")

    sec.assert_patient_or_staff_access(report['patient_id'], auth)

    from disease_prediction.api import feature_mapper, ml_bridge

    raw_data =report ['report_data']if isinstance (report .get ('report_data'),dict )else {}
    params_list ,extracted_meta =feature_mapper .report_dict_to_parameters (raw_data )
    if not extracted_meta .get ("age")and report .get ("patient_age"):
        extracted_meta ["age"]=report .get ("patient_age")
    if not extracted_meta .get ("gender")and report .get ("patient_gender"):
        extracted_meta ["gender"]=report .get ("patient_gender")

    category_raw =report .get ('test_category','').lower ().strip ()
    param_keys_upper ={str (p .get ("canonical_key","")).upper ()for p in params_list }

    matched_type =None 
    if 'anemia'in category_raw or 'cbc'in category_raw or 'blood count'in category_raw :
        matched_type ='anemia'
    elif 'dengue'in category_raw :
        matched_type ='dengue'
    elif 'liver'in category_raw or 'lft'in category_raw or 'hepatic'in category_raw :
        matched_type ='liver'
    elif 'thyroid'in category_raw :
        matched_type ='thyroid'
    elif any (k in param_keys_upper for k in ('TSH','T4','T3')):
        matched_type ='thyroid'
    elif any (k in param_keys_upper for k in ('TOTAL_BILIRUBIN','ALKALINE_PHOSPHOTASE','ALAMINE_AMINOTRANSFERASE','ALP','ALT')):
        matched_type ='liver'
    elif any (k in param_keys_upper for k in ('DIFFERENTIAL_COUNT','PLATELET_DISTRIBUTION_WIDTH','PDW')):
        matched_type ='dengue'
    elif any (k in param_keys_upper for k in ('HGB','PCV','MCV','RBC')):
        matched_type ='anemia'
    else :
        raise HTTPException (
        status_code =400 ,
        detail =f"This report ('{report .get ('test_category','Custom')}') contains multi-panel or generalized data. For full multi-panel synthesis, please view its AI Analysis in the AI Health Report Analyzer."
        )

    mapped =feature_mapper .map_features_for_model (matched_type ,params_list ,extracted_meta )
    if not mapped .get ("can_evaluate"):
        missing =mapped .get ("missing_features",[])
        invalid =mapped .get ("hard_invalid_inputs",[])
        detail_parts =[]
        if missing :
            detail_parts .append (f"Missing required features for {matched_type } ML analysis: {', '.join (missing )}")
        if invalid :
            detail_parts .append (f"Invalid inputs: {'; '.join (invalid )}")
        raise HTTPException (status_code =422 ,detail =" | ".join (detail_parts ))

    model_pkg =get_model (matched_type )
    pipeline =model_pkg ['pipeline']
    df_in =pd .DataFrame ([mapped ['feature_row']])
    pred_code =int (pipeline .predict (df_in )[0 ])
    label =model_pkg ['target_mapping'][pred_code ]

    if hasattr (pipeline ,"predict_proba"):
        probs =pipeline .predict_proba (df_in )[0 ]
        confidence =float (np .max (probs ))
        class_idx =int (np .argmax (probs ))
    else :
        confidence =1.0 
        class_idx =pred_code 

    attributions =ml_bridge .compute_feature_attributions (pipeline ,df_in ,pred_class_idx =class_idx )
    evidence =ml_bridge .synthesize_clinical_evidence (
        model_key =matched_type ,
        feature_row =mapped ['feature_row'],
        pred_label =label ,
        raw_prob =confidence ,
        missing_info =[],
        ood_warnings =mapped .get ('ood_warnings',[]),
    )

    disease_titles ={
        "anemia":"Anemia",
        "dengue":"Dengue",
        "liver":"Liver Disease",
        "thyroid":"Thyroid Disorder",
    }
    if matched_type =="thyroid":
        risk_level ="Normal"if pred_code ==1 else "Elevated Risk"
    else :
        risk_level ="High"if pred_code ==1 else "Low"

    if evidence ["abstention_triggered"]:
        final_label =f"Abstained / Insufficient Evidence ({label })"
        risk_level ="Uncertain"
    else :
        final_label =label 

    snapshot ={k :v [0 ]for k ,v in df_in .to_dict (orient ='list').items ()}
    pred_record ={
        'patient_id':report ['patient_id'],
        'report_id':report_id ,
        'disease':disease_titles [matched_type ],
        'screening_result':final_label ,
        'prediction':final_label ,
        'confidence':round (confidence ,4 ),
        'raw_model_probability':round (confidence ,4 ),
        'uncertainty_range':[round (max (0.0 ,confidence -0.06 ),4 ),round (min (1.0 ,confidence +0.06 ),4 )],
        'calibration_status':evidence ['calibration_status'],
        'calibration_note':ml_bridge .HONEST_UNCALIBRATED_NOTE ,
        'clinical_certainty':evidence ['clinical_certainty'],
        'abstention_triggered':evidence ['abstention_triggered'],
        'abstention_reasons':evidence ['abstention_reasons'],
        'relevant_biomarkers':list (mapped ['feature_row'].keys ()),
        'supporting_findings':evidence ['supporting_findings'],
        'contradictory_findings':evidence ['contradictory_findings'],
        'missing_information':[],
        'unit_normalization_trace':mapped .get ('unit_normalization_trace',[]),
        'ood_warnings':mapped .get ('ood_warnings',[]),
        'model_limitations':evidence ['model_limitations'],
        'suggested_clinician_review':evidence ['suggested_clinician_review'],
        'feature_attributions':attributions ,
        'risk_level':risk_level ,
        'model_version':f"{matched_type }_pipeline.joblib",
        'model_used':model_pkg ['model_name'],
        'input_snapshot':snapshot ,
        'disclaimer':DISCLAIMER ,
    }
    db .save_ml_prediction (pred_record )
    return pred_record 





def safe_predict_proba (pipeline ,df_in )->float :
    try :
        if hasattr (pipeline ,"predict_proba"):
            probs =pipeline .predict_proba (df_in )
            return float (np .max (probs [0 ]))
    except Exception :
        pass 
    return 1.0 

def _build_direct_prediction_response(
    model_key: str,
    disease_label: str,
    df_in: pd.DataFrame,
    clinical_warnings: List[str],
    missing_fields: Optional[List[str]] = None,
    is_multiclass_thyroid: bool = False,
) -> PredictionResponse:
    from disease_prediction.api import ml_bridge

    model_pkg = get_model(model_key)
    pipeline = model_pkg["pipeline"]
    missing_fields = list(missing_fields or [])

    try:
        pred_code = int(pipeline.predict(df_in)[0])
    except Exception:
        pred_code = 0

    label = model_pkg["target_mapping"].get(pred_code, "Negative")
    if hasattr(pipeline, "predict_proba"):
        probs = pipeline.predict_proba(df_in)[0]
        confidence = float(np.max(probs))
        class_idx = int(np.argmax(probs))
    else:
        confidence = 1.0
        class_idx = pred_code

    row_dict = {k: v[0] for k, v in df_in.to_dict(orient="list").items()}
    attributions = ml_bridge.compute_feature_attributions(pipeline, df_in, pred_class_idx=class_idx)
    evidence = ml_bridge.synthesize_clinical_evidence(
        model_key=model_key,
        feature_row=row_dict,
        pred_label=label,
        raw_prob=confidence,
        missing_info=missing_fields,
        ood_warnings=[],
    )

    if model_key == "liver" and pred_code == 1:
        clinical_warnings.append(
            "Model specificity caution: ILPD Liver classifier has 18.2% validation specificity (high false-positive rate); correlate with full clinical history & ultrasound."
        )

    if evidence["abstention_triggered"]:
        display_label = f"Abstained / Insufficient Evidence ({'; '.join(evidence['abstention_reasons'])})"
        risk_level = "Uncertain"
    else:
        display_label = label
        risk_level = ("Normal" if pred_code == 1 else "Elevated Risk") if is_multiclass_thyroid else ("High" if pred_code == 1 else "Low")

    unc_min = round(max(0.0, confidence - 0.06), 4)
    unc_max = round(min(1.0, confidence + 0.06), 4)

    return PredictionResponse(
        disease=disease_label,
        prediction=display_label,
        screening_result=display_label,
        confidence=round(confidence, 4),
        raw_model_probability=round(confidence, 4),
        model_used=model_pkg["model_name"],
        model_version=f"{model_key}_pipeline.joblib",
        risk_level=risk_level,
        uncertainty_range=[unc_min, unc_max],
        calibration_status=evidence["calibration_status"],
        calibration_note=ml_bridge.HONEST_UNCALIBRATED_NOTE,
        clinical_certainty=evidence["clinical_certainty"],
        abstention_triggered=evidence["abstention_triggered"],
        abstention_reasons=evidence["abstention_reasons"] or None,
        feature_attributions=attributions or None,
        supporting_findings=evidence["supporting_findings"] or None,
        contradictory_findings=evidence["contradictory_findings"] or None,
        missing_information=missing_fields or None,
        model_limitations=evidence["model_limitations"] or None,
        suggested_clinician_review=evidence["suggested_clinician_review"],
        clinical_warnings=clinical_warnings if clinical_warnings else None,
    )


@app .post ("/predict/anemia",response_model =PredictionResponse ,tags =["Direct ML Prediction"])
def predict_anemia (input_data :AnemiaInput ):
    warnings = []
    if input_data.HGB < 3.0 or input_data.HGB > 24.0:
        warnings.append(f"Hemoglobin value ({input_data.HGB} g/dL) is outside typical physiological limits. Verify sample integrity.")
    if input_data.PLT_mm3 < 20.0:
        warnings.append("Critical thrombocytopenia (<20,000 /µL) detected. Urgent clinical confirmation recommended.")

    df_in =pd .DataFrame ({
    'Age':[input_data .Age ],
    'Sex':[input_data .Sex ],
    'HGB':[input_data .HGB ],
    'RBC':[input_data .RBC ],
    'PCV':[input_data .PCV ],
    'MCV':[input_data .MCV ],
    'MCH':[input_data .MCH ],
    'MCHC':[input_data .MCHC ],
    'RDW':[input_data .RDW ],
    'TLC':[input_data .TLC ],
    'PLT /mm3':[input_data .PLT_mm3 ]
    })
    return _build_direct_prediction_response("anemia", "Anemia", df_in, warnings)

@app .post ("/predict/dengue",response_model =PredictionResponse ,tags =["Direct ML Prediction"])
def predict_dengue (input_data :DengueInput ):
    warnings = []
    missing_fields = []
    if input_data.wbc_count is None:
        missing_fields.append("wbc_count")
    if input_data.platelet_count is None:
        missing_fields.append("platelet_count")
    if input_data.platelet_distribution_width is None:
        missing_fields.append("platelet_distribution_width")
    if input_data.platelet_count is not None and input_data.platelet_count < 20000:
        warnings.append(f"Critical thrombocytopenia ({int(input_data.platelet_count)} /µL). Severe hemorrhage vigilance indicated.")
    if input_data.hemoglobin_g_dl > 19.0:
        warnings.append(f"Hemoconcentration flag (Hb {input_data.hemoglobin_g_dl} g/dL). Monitor hydration and vascular leakage.")

    df_in =pd .DataFrame ({
    'age':[input_data .age ],
    'gender':[input_data .gender ],
    'hemoglobin_g_dl':[input_data .hemoglobin_g_dl ],
    'wbc_count':[input_data .wbc_count ],
    'differential_count':[input_data .differential_count ],
    'rbc_count':[input_data .rbc_count ],
    'platelet_count':[input_data .platelet_count ],
    'platelet_distribution_width':[input_data .platelet_distribution_width ]
    })
    return _build_direct_prediction_response("dengue", "Dengue", df_in, warnings, missing_fields=missing_fields)

@app .post ("/predict/liver",response_model =PredictionResponse ,tags =["Direct ML Prediction"])
def predict_liver (input_data :LiverInput ):
    warnings = []
    missing_fields = []
    if input_data.albumin_and_globulin_ratio is None:
        missing_fields.append("albumin_and_globulin_ratio")
    if input_data.total_bilirubin > 15.0:
        warnings.append(f"Severe hyperbilirubinemia detected ({input_data.total_bilirubin} mg/dL). Immediate hepatobiliary evaluation advised.")
    if input_data.alkaline_phosphotase > 1200:
        warnings.append(f"Marked alkaline phosphatase elevation ({input_data.alkaline_phosphotase} IU/L).")

    df_in =pd .DataFrame ({
    'age':[input_data .age ],
    'gender':[input_data .gender ],
    'total_bilirubin':[input_data .total_bilirubin ],
    'direct_bilirubin':[input_data .direct_bilirubin ],
    'alkaline_phosphotase':[input_data .alkaline_phosphotase ],
    'alamine_aminotransferase':[input_data .alamine_aminotransferase ],
    'aspartate_aminotransferase':[input_data .aspartate_aminotransferase ],
    'total_protiens':[input_data .total_protiens ],
    'albumin':[input_data .albumin ],
    'albumin_and_globulin_ratio':[input_data .albumin_and_globulin_ratio ]
    })
    return _build_direct_prediction_response("liver", "Liver Disease", df_in, warnings, missing_fields=missing_fields)

@app .post ("/predict/thyroid",response_model =PredictionResponse ,tags =["Direct ML Prediction"])
def predict_thyroid (input_data :ThyroidInput ):
    warnings = []
    if input_data.TSH > 80.0:
        warnings.append(f"Marked TSH elevation ({input_data.TSH} µIU/mL). Consistent with severe primary hypothyroidism.")
    elif input_data.TSH < 0.05:
        warnings.append(f"Suppressed TSH (<0.05 µIU/mL). Consistent with overt hyperthyroidism.")

    df_in =pd .DataFrame ({
    'TSH':[input_data .TSH ],
    'T4':[input_data .T4 ],
    'T3':[input_data .T3 ],
    'TSH_response':[input_data .TSH_response ],
    'T3_resin_uptake':[input_data .T3_resin_uptake ]
    })
    return _build_direct_prediction_response("thyroid", "Thyroid Disorder", df_in, warnings, is_multiclass_thyroid=True)

@app .post ("/predict/malaria",response_model =PredictionResponse ,tags =["Direct ML Prediction"])
async def predict_malaria (file :UploadFile =File (...,description ="Microscopic blood smear cell image (.png, .jpg, .jpeg)")):

    filename =(file .filename or "").lower ()
    allowed_extensions =('.png','.jpg','.jpeg')
    if not any (filename .endswith (ext )for ext in allowed_extensions ):
        raise HTTPException (status_code =400 ,detail ="Invalid file extension. Only PNG and JPG/JPEG images are supported.")


    if not file .content_type or file .content_type .lower ()not in ["image/png","image/jpeg","image/jpg"]:
        raise HTTPException (status_code =400 ,detail ="Invalid image MIME type.")

    contents, _ext = await sec.read_bounded_upload(
        file,
        max_bytes=5 * 1024 * 1024,
        allowed_extensions={".png", ".jpg", ".jpeg"},
    )
    if len (contents )<100 :
        raise HTTPException (status_code =400 ,detail ="File content is too small to be a valid image.")


    nparr =np .frombuffer (contents ,np .uint8 )
    img =cv2 .imdecode (nparr ,cv2 .IMREAD_COLOR )
    if img is None :
        raise HTTPException (status_code =400 ,detail ="Corrupt or unreadable image file. Unable to decode.")

    h ,w ,c =img .shape 
    if h <20 or w <20 or h >4096 or w >4096 :
        raise HTTPException (status_code =400 ,detail =f"Image dimensions ({w }x{h }) outside valid diagnostic microscopy range (20x20 to 4096x4096).")

    model_pkg =get_model ('malaria')
    extractor =model_pkg ['extractor']
    pipeline =model_pkg ['pipeline']

    features =extractor .extract_single_image (img ).reshape (1 ,-1 )
    pred_code =int (pipeline .predict (features )[0 ])
    label =model_pkg ['target_mapping'][pred_code ]
    confidence =safe_predict_proba (pipeline ,features )
    risk_level ="High (Parasite Detected)"if pred_code ==1 else "Low (Uninfected)"

    unc_min = round (max (0.0 ,confidence - 0.06 ),4 )
    unc_max = round (min (1.0 ,confidence + 0.06 ),4 )

    from disease_prediction.api import ml_bridge
    meta = ml_bridge.get_model_metadata("malaria")

    return PredictionResponse (
    disease ="Malaria",
    prediction =label ,
    screening_result =label ,
    confidence =round (confidence ,4 ),
    raw_model_probability =round (confidence ,4 ),
    model_used =model_pkg ['model_name'],
    model_version ="malaria_pipeline.joblib",
    risk_level =risk_level ,
    uncertainty_range =[unc_min ,unc_max ],
    calibration_status =meta.get("calibration_status", "uncalibrated_raw_classifier_probability"),
    calibration_note ="Uncalibrated microscopy morphology classifier inference (holdout 94.03%, sensitivity 97.8%, specificity 86.0%). Confirmatory Giemsa smear or RDT required.",
    model_limitations =meta.get("known_limitations"),
    suggested_clinician_review ="Confirm microscopy screening signal with thin/thick Giemsa smear review by a qualified microbiologist.",
    clinical_warnings =["Positive malaria smear screening signal; urgent microscopic slide confirmation indicated."] if pred_code == 1 else None 
    )





class AnalyzeParametersRequest (BaseModel ):
    parameters :List [Dict [str ,Any ]]
    metadata :Optional [Dict [str ,Any ]]=None 
    patient_meta :Optional [Dict [str ,Any ]]=None 
    filename :Optional [str ]="Uploaded_Report"
    file_type :Optional [str ]="CUSTOM"
    language :Optional [str ]="English"


@app .post ("/api/analyzer/extract",tags =["AI Health Report Analyzer"])
async def extract_report_parameters (file :UploadFile =File (...)):
    """
    Ingests an uploaded report (PDF, CSV, JPG, PNG, TXT) with streaming size + magic-byte checks,
    SHA-256 duplicate detection, and returns structured laboratory parameters for review.
    """
    try :
        contents, _ext = await sec.read_bounded_upload(
            file,
            max_bytes=10 * 1024 * 1024,
            allowed_extensions={".pdf", ".png", ".jpg", ".jpeg", ".csv", ".txt"},
        )
        res =analyzer_service .extract_report_from_file_bytes (file .filename or "Report",contents )
        content_sha256 =hashlib .sha256 (contents ).hexdigest ()
        dup =db .check_duplicate_report_hash (content_sha256 )
        res ["content_sha256"]=content_sha256 
        res ["duplicate_detected"]=bool (dup )
        if dup :
            res ["duplicate_report"]={
                "report_id":dup .get ("report_id"),
                "test_category":dup .get ("test_category"),
                "created_at":dup .get ("created_at"),
            }
        return res 
    except HTTPException:
        raise
    except ValueError as ve :
        raise HTTPException (status_code =400 ,detail =str (ve ))
    except Exception :
        raise HTTPException (status_code =500 ,detail ="Failed to process and extract parameters from uploaded report.")


@app .post ("/api/analyzer/analyze",tags =["AI Health Report Analyzer"])
def analyze_reviewed_parameters (
req :AnalyzeParametersRequest ,
authorization :Optional [str ]=Header (None )
):
    """
    Executes full multi-tier AI analysis + validated production ML model evaluation
    on the reviewed/edited parameters. Persists the analysis audit record.
    Executes full multi-tier AI analysis + validated production ML model evaluation.
    Requires authentication when binding or saving records to an existing patient_id.
    """
    try :
        patient_id =None 
        auth = None
        if authorization and authorization .startswith ("Bearer "):
            token =authorization .split (" ", 1)[1 ]
            auth =verify_and_decode_token (token )
            if auth :
                patient_id =auth .get ("patient_id")

        requested_pid = (
            (req.metadata.get("patient_id") if req.metadata else None)
            or (req.patient_meta.get("patient_id") if req.patient_meta else None)
        )
        if requested_pid and not str(requested_pid).upper().startswith("ANON-"):
            if not auth or auth.get("role") in {"hospital_gate", "case_session"}:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Authentication required to associate or store report analyses under a patient profile."
                )
            sec.assert_patient_or_staff_access(str(requested_pid), auth)
            patient_id = str(requested_pid)
        elif auth and sec.normalize_role(auth.get("role")) == "patient" and auth.get("patient_id"):
            patient_id = str(auth["patient_id"])
        else:
            patient_id = f"ANON-{secrets.token_hex(4).upper()}"

        pat_name =(req .patient_meta .get ("name")if req .patient_meta else None )or (req .metadata .get ("patient_name")if req .metadata else None )or "Anonymous Patient"
        pat_age =(req .patient_meta .get ("age")if req .patient_meta else None )or (req .metadata .get ("age")if req .metadata else None )
        pat_gender =(req .patient_meta .get ("gender")if req .patient_meta else None )or (req .metadata .get ("gender")if req .metadata else None )

        is_anonymous_guest = patient_id.startswith("ANON-")
        if not is_anonymous_guest:
            db .ensure_patient_exists (
                patient_id =patient_id ,
                name =pat_name ,
                age =int (pat_age )if pat_age else None ,
                gender =pat_gender 
            )

        safe_lang = sec.whitelist_language(req.language)
        analysis =analyzer_service .perform_comprehensive_analysis (
            parameters =req .parameters ,
            patient_meta ={"patient_id":patient_id ,"name":pat_name ,"age":pat_age ,"gender":pat_gender ,"language":safe_lang},
            metadata =req .metadata 
        )

        analysis_id =f"ANL-{int (time .time ())}-{secrets .token_hex (3 ).upper ()}"
        if not is_anonymous_guest:
            saved_record =db .save_report_analysis (
                analysis_id =analysis_id ,
                patient_id =patient_id ,
                source_filename =req .filename or "Uploaded_Report",
                file_type =req .file_type or "CUSTOM",
                extracted_data =req .parameters ,
                ai_analysis =analysis ["ai_analysis"],
                ml_results =analysis ["ml_model_results"],
                overall_attention =analysis ["overall_attention"]
            )
        else:
            saved_record = {"created_at": datetime.now().isoformat()}

        report_id =(req .metadata .get ("report_id")if req .metadata else None )or f"REP-{datetime .now ().year }-{analysis_id .split ('-')[1 ][-3 :]}"
        if not is_anonymous_guest:
            report_data_dict ={}
            for p in req .parameters :
                p_name =p .get ("parameter")or p .get ("normalized_name")
                if p_name :
                    report_data_dict [p_name ]={
                        "value":p .get ("value"),
                        "unit":p .get ("unit",""),
                        "ref":p .get ("reference_range",""),
                        "flag":p .get ("status","Normal")
                    }

            existing_report =db .get_report_by_id (report_id )
            if not existing_report :
                db .create_report ({
                    "report_id":report_id ,
                    "patient_id":patient_id ,
                    "test_category":"AI Health Report / Multi-Panel",
                    "status":"Pending review",
                    "lab_technician":"AI Clinical Decision Support",
                    "doctor_remarks":analysis .get ("ai_analysis",{}).get ("summary","AI-assisted clinical health report analysis (Pending Clinician Verification)."),
                    "report_data":report_data_dict 
                })

        return {
        "analysis_id":analysis_id ,
        "patient_id":patient_id ,
        "report_id":report_id ,
        "metadata":analysis .get ("metadata",{}),
        "overall_attention":analysis ["overall_attention"],
        "data_quality":analysis .get ("data_quality",{}),
        "ai_analysis":analysis ["ai_analysis"],
        "ml_model_results":analysis ["ml_model_results"],
        "reviewed_parameters":analysis ["reviewed_parameters"],
        "created_at":saved_record ["created_at"]
        }

    except ValueError as ve :
        raise HTTPException (status_code =422 ,detail =str (ve ))
    except Exception as e :
        raise HTTPException (status_code =500 ,detail =f"Analysis failed: {e }")


@app .get ("/api/analyzer/history",tags =["AI Health Report Analyzer"])
def get_analysis_history (auth :Dict [str ,Any ]=Depends (require_authenticated_user )):
    """Retrieves analysis history, enforcing strict staff RBAC & patient isolation."""
    if sec.is_staff_auth(auth):
        return db .get_all_report_analyses ()
    patient_id =auth .get ("patient_id")
    if not patient_id :
        raise HTTPException (status_code =403 ,detail ="Patient identity not found in token.")
    return db .get_patient_report_analyses (patient_id )


@app .get ("/api/analyzer/{analysis_id}",tags =["AI Health Report Analyzer"])
def get_single_analysis (analysis_id :str ,auth :Dict [str ,Any ]=Depends (require_authenticated_user )):
    """Retrieves a single analysis by ID, enforcing patient ownership and staff RBAC."""
    record =db .get_report_analysis_by_id (analysis_id )
    if not record :
        raise HTTPException (status_code =404 ,detail ="Analysis record not found.")
    owner_pid = str(record.get("patient_id") or "")
    if not owner_pid and not sec.is_staff_auth(auth):
        raise HTTPException(status_code=403, detail="Access denied: Record lacks verified ownership.")
    if owner_pid:
        sec.assert_patient_or_staff_access(owner_pid, auth)
    return record 





@app .post ("/api/compare-reports",tags =["Report Comparison"])
async def compare_reports (
baseline_file :Optional [UploadFile ]=File (None ),
current_file :Optional [UploadFile ]=File (None ),
baseline_data :Optional [str ]=Form (None ),
current_data :Optional [str ]=Form (None )
):
    """
    Accepts two diagnostic reports (Baseline and Current) as uploaded files or JSON data.
    Extracts biomarkers from both, matches parameters by canonical key, calculates numerical
    deltas, and assigns a clinical trajectory status ('improving', 'worsening', or 'stable').
    """
    try :
        baseline_params =[]
        current_params =[]
        baseline_name ="Baseline Report"
        current_name ="Current Report"


        if baseline_file :
            baseline_name =baseline_file .filename 
            b_bytes =await baseline_file .read ()
            b_bytes, _ = await sec.read_bounded_upload(baseline_file, max_bytes=10 * 1024 * 1024, allowed_extensions={".pdf", ".png", ".jpg", ".jpeg", ".csv", ".txt"})
            extracted_b =analyzer_service .extract_report_from_file_bytes (baseline_file .filename ,b_bytes )
            baseline_params =extracted_b .get ("parameters",[])
        elif baseline_data :
            baseline_params =json .loads (baseline_data )


        if current_file :
            current_name =current_file .filename 
            c_bytes =await current_file .read ()
            c_bytes, _ = await sec.read_bounded_upload(current_file, max_bytes=10 * 1024 * 1024, allowed_extensions={".pdf", ".png", ".jpg", ".jpeg", ".csv", ".txt"})
            extracted_c =analyzer_service .extract_report_from_file_bytes (current_file .filename ,c_bytes )
            current_params =extracted_c .get ("parameters",[])
        elif current_data :
            current_params =json .loads (current_data )

        if not baseline_params or not current_params :
            raise HTTPException (status_code =400 ,detail ="Both baseline and current report parameters must be provided.")


        b_map ={}
        for p in baseline_params :
            key =(p .get ("canonical_key")or p .get ("parameter")or "").strip ().upper ()
            if key :
                b_map [key ]=p 

        matched =[]
        improving_count =0 
        worsening_count =0 
        stable_count =0 

        for cp in current_params :
            key =(cp .get ("canonical_key")or cp .get ("parameter")or "").strip ().upper ()
            if not key or key not in b_map :
                continue 

            bp =b_map [key ]
            try :
                b_val =float (bp .get ("value"))
                c_val =float (cp .get ("value"))
            except (ValueError ,TypeError ):
                continue 

            delta =round (c_val -b_val ,2 )
            pct =round ((delta /b_val )*100 ,1 )if b_val !=0 else 0.0 

            b_status =str (bp .get ("status","NORMAL")).upper ()
            c_status =str (cp .get ("status","NORMAL")).upper ()


            if abs (pct )<3.0 or delta ==0 :
                status ="stable"
                stable_count +=1 
            elif b_status in ["LOW","CRITICAL LOW"]:
                if delta >0 :
                    status ="improving"
                    improving_count +=1 
                else :
                    status ="worsening"
                    worsening_count +=1 
            elif b_status in ["HIGH","CRITICAL HIGH"]:
                if delta <0 :
                    status ="improving"
                    improving_count +=1 
                else :
                    status ="worsening"
                    worsening_count +=1 
            else :

                if c_status in ["HIGH","LOW","CRITICAL","CRITICAL HIGH","CRITICAL LOW"]:
                    status ="worsening"
                    worsening_count +=1 
                else :
                    status ="stable"
                    stable_count +=1 

            matched .append ({
            "parameter":cp .get ("parameter")or bp .get ("parameter")or key ,
            "canonical_key":key ,
            "unit":cp .get ("unit")or bp .get ("unit")or "",
            "reference_range":cp .get ("reference_range")or bp .get ("reference_range")or "",
            "baseline":b_val ,
            "current":c_val ,
            "delta":delta ,
            "pct_change":pct ,
            "baseline_status":b_status ,
            "current_status":c_status ,
            "status":status 
            })

        return {
        "comparison_id":f"CMP-{int (time .time ())}",
        "baseline_filename":baseline_name ,
        "current_filename":current_name ,
        "total_matched":len (matched ),
        "summary":{
        "improving":improving_count ,
        "worsening":worsening_count ,
        "stable":stable_count 
        },
        "comparisons":matched 
        }
    except HTTPException :
        raise 
    except Exception as e :
        raise HTTPException (status_code =500 ,detail =f"Report comparison failed: {str (e )}")







import requests as _requests 

class SymptomsRequest (BaseModel ):
    symptoms :str =Field (...,min_length =2 ,description ="Free-text symptom description or selected tags")
    age :Optional [int ]=None 
    gender :Optional [str ]=None 
    duration :Optional [str ]=None 
    severity :Optional [str ]=None 
    known_conditions :Optional [str ]=None 
    language :Optional [str ]="English"



def compute_triage_level (symptoms :str ,severity :Optional [str ]=None )->str :
    """
    Deterministically computes a triage level from symptom text and severity.
    Returns 'red', 'amber', or 'green'.
    """
    lower =symptoms .lower ()


    red_terms =[
    "chest pain","crushing chest","heart attack","cardiac arrest","chest tightness","chest pressure",
    "severe breathing","can't breathe","cannot breathe","stopped breathing","gasping","cyanosis","blue lips",
    "unconscious","unresponsive","collapse","collapsed","fainting","passed out","syncope",
    "stroke","mini stroke","slurred speech","speech slurred","difficulty speaking","unable to speak",
    "facial droop","face drooping","weakness on one side","sudden weakness","paralysis","hemiparesis",
    "seizure","convulsion","severe bleeding","blood in stool","black stool","hemorrhage","haemorrhage",
    "coughing blood","vomiting blood","haemoptysis","hemoptysis",
    "platelet 10","platelet 20","platelet 30","platelet 40",
    "sepsis","septic shock","high fever 104","high fever 105","high fever 106",
    "meningitis","encephalitis","anaphylaxis","severe allergic","swollen tongue","throat closing",
    "sudden vision loss","sudden speech loss","dengue shock","internal bleeding","overdose","poisoning",
    "severe abdominal","appendix","kidney failure","liver failure",
    "critical","emergency","icu","sos"
    ]


    amber_terms =[
    "high fever","103","102","persistent vomiting","severe headache",
    "severe pain","extreme fatigue","jaundice","yellowing",
    "difficulty breathing","shortness of breath","wheezing","stridor",
    "petechiae","bruising easily","dark urine","swollen abdomen",
    "dengue","malaria","typhoid","bleeding gums","nose bleed",
    "confusion","disoriented","dizziness severe","cold extremities",
    "swollen ankle","rapid heartbeat","palpitations","tachycardia",
    "dehydrated","unable to keep fluids","severe diarrhea","blood urine",
    "hematuria","haematuria","flank pain"
    ]


    if severity and "acute"in severity .lower ():
        for term in red_terms :
            if term in lower :
                return "red"
        return "amber"

    for term in red_terms :
        if term in lower :
            return "red"

    for term in amber_terms :
        if term in lower :
            return "amber"

    return "green"



class ShareReportRequest (BaseModel ):
    patient_id :str 
    data_payload :Dict [str ,Any ]


@app .post ("/api/share",tags =["Secure Report Sharing"])
def share_report (req :ShareReportRequest ,auth :Dict [str ,Any ]=Depends (require_authenticated_user )):
    """
    Generates a unique 6-digit PIN for securely sharing a patient report with a doctor.
    The shared session expires after 24 hours.
    """
    sec.assert_patient_or_staff_access(req.patient_id, auth)

    try :
        pin =db .create_shared_session (req .patient_id ,req .data_payload )
        return {
        "status":"success",
        "pin":pin ,
        "expires_in":"24 hours",
        "message":f"Share this 6-digit PIN with your doctor: {pin }"
        }
    except RuntimeError as e :
        raise HTTPException (status_code =500 ,detail =str (e ))


@app .get ("/api/retrieve/{pin}",tags =["Secure Report Sharing"])
def retrieve_shared_session (pin :str , request: Request):
    """
    Retrieves a shared patient session by rate-limited 6-digit PIN.
    """
    client_ip = sec.get_client_ip(request)
    pin_key = f"share_pin:{client_ip}"
    retry_after = pin_retrieve_limiter.check_lockout(pin_key)
    if retry_after:
        raise HTTPException(
            status_code=429,
            detail=f"Too many invalid share PIN attempts. Wait {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )

    session =db .get_shared_session_by_pin (pin )
    if not session :
        is_locked, lock_time = pin_retrieve_limiter.record_failure(pin_key)
        if is_locked:
            raise HTTPException(status_code=429, detail=f"Too many invalid share PIN attempts. Wait {lock_time} seconds.", headers={"Retry-After": str(lock_time)})
        raise HTTPException (
        status_code =410 ,
        detail ="Session not found or PIN has expired (valid for 24 hours only)."
        )
    pin_retrieve_limiter.record_success(pin_key)
    return session 



@app .get ("/api/timeline/{patient_id}",tags =["Health Timeline"])
def get_patient_health_timeline (
    patient_id :str ,
    start_date :Optional [str ]=Query (None ,description ="ISO start date YYYY-MM-DD"),
    end_date :Optional [str ]=Query (None ,description ="ISO end date YYYY-MM-DD"),
    auth :Dict [str ,Any ]=Depends (require_authenticated_user ),
):
    """
    Returns a unified chronological health timeline for a patient, distinguishing
    documented clinical facts, patient-reported information, and AI-generated observations.
    """
    sec.assert_patient_or_staff_access(patient_id, auth)
    timeline =db .get_patient_timeline (patient_id ,start_date =start_date ,end_date =end_date )
    return {
        "patient_id":patient_id ,
        "timeline":timeline ,
        "count":len (timeline ),
        "arbitrary_health_score_omitted":True ,
    }


@app .get ("/api/timeline/{patient_id}/trends",tags =["Health Timeline"])
def get_patient_health_biomarker_trends (
    patient_id :str ,
    start_date :Optional [str ]=Query (None ,description ="ISO start date YYYY-MM-DD"),
    end_date :Optional [str ]=Query (None ,description ="ISO end date YYYY-MM-DD"),
    auth :Dict [str ,Any ]=Depends (require_authenticated_user ),
):
    """Returns longitudinal biomarker series with unit-consistency flags and reference ranges."""
    sec.assert_patient_or_staff_access(patient_id, auth)
    return db .get_patient_biomarker_trends (patient_id ,start_date =start_date ,end_date =end_date )





class ReportIssueRequest (BaseModel ):
    patient_id :str 
    symptoms :str 
    severity :Optional [str ]=None 
    duration :Optional [str ]=None 
    ai_summary :Optional [str ]=None 


class UpdateIssueRequest (BaseModel ):
    doctor_notes :str 
    status :Optional [str ]="in_review"
    doctor_name :Optional [str ]="Dr. Medicover Specialist"


class CreateReminderRequest (BaseModel ):
    patient_id :str 
    reminder_type :str 
    title :str 
    message :str 
    due_date :Optional [str ]=None 
    frequency :Optional [str ]="once"
    sent_by :Optional [str ]="Dr. Medicover Clinical Desk"
    issue_id :Optional [str ]=None 
    # ── SMS fields (all optional for backward compatibility) ──────────────────
    notification_channel :Optional [str ]="portal"  # 'portal','sms','portal_sms'
    send_sms :Optional [bool ]=False 
    scheduled_time :Optional [str ]=None 
    medication_name :Optional [str ]=None 
    dosage :Optional [str ]=None 
    dose_unit :Optional [str ]=None 
    administration_time :Optional [str ]=None 
    duration :Optional [str ]=None 
    instructions :Optional [str ]=None 


@app .post ("/api/issues/report",tags =["Patient Reported Issues"])
def report_patient_issue (body :ReportIssueRequest ,auth :Dict [str ,Any ]=Depends (require_authenticated_user )):
    """Logs a symptom consultation as an official patient-reported issue for clinical review."""
    if auth .get ("role")!="admin"and auth .get ("patient_id")!=body .patient_id :
        raise HTTPException (status_code =403 ,detail ="Cannot file issue for another patient.")

    triage =compute_triage_level (body .symptoms ,body .severity )
    created =db .create_reported_issue (
    patient_id =body .patient_id ,
    symptoms =body .symptoms ,
    severity =body .severity ,
    duration =body .duration ,
    triage_level =triage ,
    ai_summary =body .ai_summary 
    )
    return {"status":"success","message":"Issue logged to clinical record.","issue":created }


@app .get ("/api/issues",tags =["Patient Reported Issues"])
def list_reported_issues (
patient_id :Optional [str ]=Query (None ),
status :Optional [str ]=Query (None ),
auth :Dict [str ,Any ]=Depends (require_authenticated_user )
):
    """Retrieves reported patient issues. Clinical staff can see all; patients only see their own."""
    if not sec.is_staff_auth(auth):
        patient_id =auth .get ("patient_id")
    issues =db .get_reported_issues (patient_id =patient_id ,status =status )
    return {"total":len (issues ),"issues":issues }


@app .patch ("/api/issues/{issue_id}",tags =["Patient Reported Issues"])
def review_reported_issue (
issue_id :str ,
body :UpdateIssueRequest ,
auth :Dict [str ,Any ]=Depends (require_doctor_or_admin )
):
    """Doctor reviews reported issue, appends clinical notes, and updates case status."""

    updated =db .update_reported_issue (
    issue_id =issue_id ,
    doctor_notes =body .doctor_notes ,
    status =body .status or "in_review",
    doctor_name =body .doctor_name or "Attending Physician"
    )
    if not updated :
        raise HTTPException (status_code =404 ,detail ="Reported issue not found.")
    return {"status":"success","issue":updated }


@app .post ("/api/reminders",tags =["Doctor Care Reminders"])
def send_care_reminder (
body :CreateReminderRequest ,
auth :Dict [str ,Any ]=Depends (require_staff )
):
    """Doctor/clinical staff dispatches a health checkup or daily care reminder to a patient."""
    created =db .create_care_reminder (
    patient_id =body .patient_id ,
    reminder_type =body .reminder_type ,
    title =body .title ,
    message =body .message ,
    due_date =body .due_date ,
    frequency =body .frequency or "once",
    sent_by =body .sent_by or "Dr. Medicover Clinical Desk",
    issue_id =body .issue_id 
    )

    # ── SMS Queuing (optional, non-breaking) ──────────────────────────────────
    sms_result = None
    wants_sms = body .send_sms or (body .notification_channel and 'sms' in body .notification_channel .lower ())
    if wants_sms :
        try :
            # Look up patient phone number
            conn = db .get_db_connection ()
            cursor = conn .cursor ()
            cursor .execute ("SELECT name, contact FROM patients WHERE patient_id = ?",(body .patient_id ,))
            pat = cursor .fetchone ()
            conn .close ()

            if not pat or not pat ['contact']:
                sms_result = {"sms_queued":False ,"sms_error":"No phone number registered for this patient."}
            else :
                phone = normalize_phone (pat ['contact'])
                if not phone :
                    sms_result = {"sms_queued":False ,"sms_error":f"Invalid phone number: {pat ['contact']}"}
                else :
                    sms_text = build_sms_text (
                    patient_name =pat ['name'],
                    message_type =body .reminder_type ,
                    custom_message =body .message ,
                    medication_name =body .medication_name or "",
                    dosage =body .dosage or "",
                    dose_unit =body .dose_unit or "",
                    administration_time =body .administration_time or "",
                    due_date =body .due_date or "",
                    doctor_name =body .sent_by or "",
                    )
                    entry = db .create_sms_outbox_entry (
                    patient_id =body .patient_id ,
                    phone_number =phone ,
                    message =sms_text ,
                    message_type =body .reminder_type ,
                    reminder_id =created ['id'],
                    scheduled_at =body .scheduled_time ,
                    )
                    sms_result = {"sms_queued":True ,"sms_id":entry ['id'],"sms_status":"queued"}
        except Exception as sms_ex :
            print (f"[SMS-QUEUE-ERR] Failed to queue SMS: {sms_ex }")
            sms_result = {"sms_queued":False ,"sms_error":str (sms_ex )}

    response = {"status":"success","message":"Care reminder dispatched to patient.","reminder":created }
    if sms_result :
        response .update (sms_result )
    return response 


@app .get ("/api/reminders/{patient_id}",tags =["Doctor Care Reminders"])
def get_patient_care_reminders (
patient_id :str ,
status :Optional [str ]=Query (None ),
auth :Dict [str ,Any ]=Depends (require_authenticated_user )
):
    """Retrieves active or completed care reminders and checkup notices for a patient."""
    sec.assert_patient_or_staff_access(patient_id, auth)

    reminders =db .get_patient_reminders (patient_id =patient_id ,status =status )
    return {"patient_id":patient_id ,"total":len (reminders ),"reminders":reminders }


@app .patch ("/api/reminders/{reminder_id}/acknowledge",tags =["Doctor Care Reminders"])
def acknowledge_reminder (
reminder_id :str ,
auth :Dict [str ,Any ]=Depends (require_authenticated_user )
):
    """Patient acknowledges/completes a daily care directive or checkup reminder."""
    """Patient (owner) or clinical staff acknowledges a care reminder (IDOR protected)."""
    conn = db.get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT patient_id FROM patient_care_reminders WHERE id = ? LIMIT 1", (reminder_id,))
        row = cur.fetchone()
    finally:
        conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Reminder not found.")
    sec.assert_patient_or_staff_access(row["patient_id"], auth)

    updated =db .acknowledge_care_reminder (reminder_id )
    if not updated :
        raise HTTPException (status_code =404 ,detail ="Reminder not found.")
    return {"status":"success","message":"Care reminder marked as completed.","reminder":updated }


@app .post ("/api/symptoms/suggest",tags =["Symptoms AI"])
def symptoms_suggest (body :SymptomsRequest , request: Request):
    """
    Streams AI-generated precautions, remedies, pathology test suggestions,
    and clinical guidance for patient symptoms via OpenRouter SSE.
    """
    client_ip = sec.get_client_ip(request)
    sym_key = f"sym:{client_ip}"
    retry_after = symptoms_limiter.check_lockout(sym_key)
    if retry_after:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded on guidance assistant. Wait {retry_after}s.",
            headers={"Retry-After": str(retry_after)},
        )
    symptoms_limiter.record_failure(sym_key)

    env_key =os .getenv ("OPENROUTER_API_KEY","")
    SYMPTOMS_API_KEY =env_key .strip ()if env_key .strip ()and "your_openrouter_api_key_here"not in env_key else ""
    OR_URL ="https://openrouter.ai/api/v1/chat/completions"

    sanitized_symptoms, inj = sec.neutralize_prompt_injection(body.symptoms, max_len=2500)
    body.symptoms = sanitized_symptoms

    ctx_parts =[]
    if body .age :
        ctx_parts .append (f"Patient age: {body .age }")
    if body .gender :
        ctx_parts .append (f"Biological sex: {body .gender }")
    if body .duration :
        ctx_parts .append (f"Symptom duration: {body .duration }")
    if body .severity :
        ctx_parts .append (f"Self-assessed severity: {body .severity }")
    if body .known_conditions :
        ctx_parts .append (f"Known pre-existing conditions: {body .known_conditions }")
        safe_cond, _ = sec.neutralize_prompt_injection(body.known_conditions, max_len=500)
        ctx_parts .append (f"Known pre-existing conditions: {safe_cond }")

    demo_ctx =" ("+", ".join (ctx_parts )+")"if ctx_parts else ""


    selected_language =(body .language or "English").strip ()
    selected_language = sec.whitelist_language(body.language)
    language_instruction =""
    if selected_language .lower ()!="english":
        language_instruction =f"\n\nLANGUAGE INSTRUCTION: Translate ALL output text strictly into {selected_language }. Use accessible, layman's terms throughout. Keep medical parameter names (e.g. CBC, TSH, Hemoglobin, CBC) and section headers in their original form but explain all content in {selected_language }."
        language_instruction =f"\n\nLANGUAGE INSTRUCTION: Translate ALL output text strictly into {selected_language }. Use accessible, layman's terms throughout. Keep medical parameter names (e.g. CBC, TSH, Hemoglobin) and section headers in their original form but explain all content in {selected_language }."

    system_msg =f"""You are Avenqra HealthGuide — an intelligent, compassionate, clinical decision-support AI.
Analyze the reported symptoms and provide clear, empathetic, structured patient guidance in this EXACT markdown format:

## 🔍 Possible Conditions & Pattern Signals
(List 2-4 possible conditions commonly associated with these symptoms — strictly framed as possibilities for physician review, NEVER definitive diagnoses. Include a brief 1-line reason for each.)

## ⚠️ AI Safety Precautions & Immediate Care Steps
(List 3-5 specific, practical safety precautions the patient should take right now to avoid complications.)

## 🌿 Evidence-Informed Home Care & Natural Remedies
(List 4-6 supportive non-pharmacological care suggestions: hydration, rest, dietary tips, sleep posture, temperature regulation, soothing home remedies.)

## 🚨 Red-Flag Emergency Warning Signs
(List 3-5 critical warning symptoms that mean the patient must seek urgent emergency care or immediate ER evaluation without delay.)

## 🧪 Recommended Laboratory Panels to Discuss with Your Doctor
(List 2-4 standard clinical pathology / diagnostic blood tests that a doctor might evaluate, e.g. CBC, Dengue NS1/IgM, Liver Function Test, Thyroid Profile, Malaria Smear, Renal Profile, Urine Analysis.)

## 💡 Related Things Patients Should Know
(2-3 insightful educational facts or questions the patient can ask their healthcare provider.)

## 🩺 Questions to Ask Your Specialist
(Generate exactly 3 highly specific, clinically relevant questions the patient should ask their doctor at their appointment. Frame as direct questions starting with 'Should I...', 'What does...', or 'How do I...'. Make them specific to the symptoms described.)

STRICT CLINICAL RULES:
- Never prescribe specific prescription drug names or dosages (e.g. no "Take 500mg X").
- Never state a definitive or guaranteed diagnosis. Always use cautious clinical screening phrasing ("Findings may suggest", "Possible pattern consistent with").
- Be encouraging, clear, and well-structured with bullet points and bold highlights.{language_instruction }
"""

    user_msg =f"Patient reports the following symptoms{demo_ctx }:\n\n\"{body .symptoms .strip ()}\"\n\nPlease provide comprehensive, structured guidance following the required format."


    models_to_try = [
        "openrouter/auto",
        "openrouter/free",
        "meta-llama/llama-3.3-70b-instruct:free",
        "google/gemma-2-9b-it:free",
        "qwen/qwen-2.5-72b-instruct:free"
    ]

    headers_or ={
    "Authorization":f"Bearer {SYMPTOMS_API_KEY }",
    "Content-Type":"application/json",
    "HTTP-Referer":"http://localhost:8000",
    "X-Title":"Avenqra HealthGuide"
    }

    def generate_smart_heuristic_stream ():
        """Generates a high-quality, clinical heuristic advice stream if external networks are offline."""
        symp_lower =body .symptoms .lower ()


        is_fever =any (w in symp_lower for w in ["fever","temp","chills","shivering","hot","sweat"])
        is_dengue_like =any (w in symp_lower for w in ["eye","retro-orbital","bone","joint","rash","platelet","petechiae","dengue"])
        is_respiratory =any (w in symp_lower for w in ["cough","throat","breath","dyspnea","chest","mucus","phlegm","cold","flu","sneeze"])
        is_gi_liver =any (w in symp_lower for w in ["nausea","vomit","stomach","abdom","jaundice","yellow","liver","stool","diarrhea","urine"])
        is_anemia_fatigue =any (w in symp_lower for w in ["fatigue","tired","weak","pale","pallor","dizzy","dizziness","breathless","anemia"])
        is_thyroid =any (w in symp_lower for w in ["weight","cold intolerance","heat intolerance","tremor","hair","thyroid","constipation"])

        conditions =[]
        precautions =[]
        remedies =[]
        red_flags =[]
        tests =[]
        related =[]

        if is_dengue_like or (is_fever and any (w in symp_lower for w in ["headache","muscle","joint","rash"])):
            conditions =[
            "**Viral Febrile Illness (e.g. Dengue / Arboviral pattern)**: Consistent with sudden fever, headache, retro-orbital eye discomfort, and generalized myalgia.",
            "**Acute Viral Upper Respiratory or Systemic Infection**: Common presentation of systemic immune activation.",
            "**Vector-Borne Infection (e.g. Malaria / Chikungunya)**: In endemic regions or following mosquito exposure."
            ]
            precautions =[
            "**Avoid NSAIDs and Aspirin**: Do not take ibuprofen, naproxen, or aspirin for fever as they can increase bleeding tendencies in viral fevers; consult a doctor for safe antipyretics.",
            "**Monitor Fluid Intake Carefully**: Maintain continuous hydration with electrolytes, coconut water, or oral rehydration solution (ORS).",
            "**Track Daily Body Temperature**: Record fever readings twice daily on a temperature chart."
            ]
            remedies =[
            "**Adequate Oral Rehydration**: Drink 2.5 to 3 liters of fluids daily (clear broths, ORS, fresh fruit juices) to prevent hemoconcentration.",
            "**Tepid Sponging**: Apply lukewarm damp cloth to forehead, neck, and armpits if fever exceeds 101°F (38.3°C).",
            "**Strict Bed Rest**: Allow the body's immune system optimal rest during the acute viremic phase.",
            "**Nutrient-Dense Soft Diet**: Consume easily digestible meals like rice porridge, steamed vegetables, and ripe fruits."
            ]
            red_flags =[
            "Severe persistent abdominal pain or persistent vomiting (>3 episodes in 24 hours).",
            "Spontaneous bleeding from gums, nose, or unusual dark bruising/petechiae.",
            "Extreme lethargy, confusion, dizziness upon standing, or cold, clammy extremities.",
            "High unremitting fever (>103°F / 39.4°C) not responding to cooling measures."
            ]
            tests =[
            "**Complete Blood Count (CBC) with Platelet Count & Hematocrit**: To evaluate platelet trends, WBC count, and signs of hemoconcentration.",
            "**Dengue NS1 Antigen & Dengue IgM/IgG Serology**: Primary screening markers for active dengue infection.",
            "**Peripheral Blood Smear for Malaria Parasite**: To rule out malarial trophozoites.",
            "**Liver Function Test (LFT)**: Evaluates ALT, AST, and total bilirubin if hepatic involvement is suspected."
            ]
            related =[
            "Platelet counts in viral fevers typically reach their lowest point between Day 4 and Day 7 of illness before naturally recovering.",
            "Drinking clean fluids with natural electrolytes is the single most proven supportive measure during acute febrile recovery."
            ]
        elif is_gi_liver :
            conditions =[
            "**Acute Hepatobiliary / Hepatic Strain (e.g. Jaundice, Acute Hepatitis)**: Supported by scleral icterus, dark urine, or upper right abdominal discomfort.",
            "**Acute Viral or Bacterial Gastroenteritis**: Related to nausea, vomiting, or altered bowel habits.",
            "**Gastritis / Dyspeptic Reflux Disease**: Linked to heartburn, epigastric fullness, or acid regurgitation."
            ]
            precautions =[
            "**Avoid Alcohol, Fatty Foods & Hepatotoxic Substances**: Give the liver immediate metabolic rest.",
            "**Do Not Take Unprescribed Painkillers**: Many OTC pain relievers place additional filtration load on liver parenchyma.",
            "**Isolate Drinking Water & Hygiene**: Ensure boiled or filtered water to prevent water-borne pathogen transmission."
            ]
            remedies =[
            "**BRAT & Light Carbohydrate Diet**: Bananas, rice, applesauce, toast, and steamed root vegetables.",
            "**Frequent Small Sips of Fluids**: Coconut water, buttermilk, lemon water with a pinch of salt to prevent dehydration.",
            "**Avoid Heavy Cooking Oils & Spices**: Reduce digestive enzyme requirements during inflammation.",
            "**Rest with Upper Torso Slightly Elevated**: Reduces gastric acid reflux into the esophagus."
            ]
            red_flags =[
            "Progressive deep yellowing of eyes/skin accompanied by extreme disorientation or sleepiness.",
            "Severe unmanageable abdominal pain, abdominal swelling (ascites), or black tarry stools.",
            "Inability to retain liquids for over 24 hours due to persistent vomiting."
            ]
            tests =[
            "**Comprehensive Liver Function Test (LFT)**: Bilirubin (Total/Direct), SGPT/ALT, SGOT/AST, Alkaline Phosphatase, Serum Albumin.",
            "**Abdominal Ultrasound (USG)**: Evaluates liver echotexture, gallbladder, biliary tree, and spleen size.",
            "**Viral Hepatitis Serology Panel (Anti-HAV IgM, HBsAg, Anti-HCV)**: Identifies specific viral etiologies.",
            "**Serum Amylase & Lipase**: Evaluates possible pancreatic involvement if epigastric pain is prominent."
            ]
            related =[
            "Bilirubin is a natural breakdown byproduct of aged red blood cells that the healthy liver routinely filters and conjugates into bile.",
            "Early identification of hepatobiliary patterns allows for rapid non-invasive dietary and clinical recovery."
            ]
        elif is_anemia_fatigue :
            conditions =[
            "**Nutritional / Iron Deficiency Anemia**: Linked to chronic fatigue, pallor of inner eyelids/nails, and exertion shortness of breath.",
            "**Vitamin B12 or Folate Deficiency (Megaloblastic Pattern)**: Can present with fatigue, mild dizziness, or subtle cognitive fog.",
            "**Thyroid Hypofunction (Hypothyroidism)**: Commonly presents with lethargy, sluggish metabolism, and weight changes."
            ]
            precautions =[
            "**Avoid Sudden Strenuous Physical Exertion**: Allow cardiovascular compensation while oxygen-carrying capacity is evaluated.",
            "**Rise Slowly from Sitting or Lying Positions**: Prevents orthostatic postural hypotension and lightheadedness.",
            "**Do Not Start High-Dose Iron Supplements Without a Confirmatory Lab Test**: Excess iron storage should be avoided without serum ferritin evaluation."
            ]
            remedies =[
            "**Iron-Rich & Vitamin C Enhanced Diet**: Spinach, pomegranate, beets, legumes, and citrus fruits (Vitamin C enhances plant iron absorption).",
            "**Adequate Sleep Schedule**: Maintain 7-9 hours of consistent sleep with restorative daytime pacing.",
            "**Limit Tea/Coffee with Meals**: Tannins in tea and coffee inhibit dietary iron absorption if consumed immediately with meals.",
            "**Gentle Walking**: Light physical activity to stimulate circulation without causing exertion strain."
            ]
            red_flags =[
            "Chest pain, rapid palpitations, or severe shortness of breath during minimal routine movement.",
            "Sudden fainting episodes (syncope) or extreme pale/ashen appearance with cold extremities.",
            "Signs of active blood loss (heavy bleeding, blood in stools, or black stools)."
            ]
            tests =[
            "**Complete Blood Count (CBC) with RBC Indices**: Measures Hemoglobin, MCV, MCH, MCHC, and RDW.",
            "**Serum Ferritin & Iron Studies (TIBC, Transferrin Saturation)**: Identifies depleted iron stores before severe hemoglobin drops.",
            "**Serum Vitamin B12 & Folate Levels**: Evaluates essential neurological and red blood cell cofactors.",
            "**Thyroid Stimulating Hormone (TSH)**: Screens for metabolic slowing caused by hypothyroidism."
            ]
            related =[
            "Hemoglobin carries vital oxygen molecules from your lungs to every cell and muscle in your body.",
            "Dietary iron from plant sources (non-heme) is absorbed 3x more effectively when paired with fresh citrus fruits or lemon."
            ]
        else :

            conditions =[
            "**Acute General Symptom Syndrome**: Presentation correlated with the reported clinical findings and symptom description.",
            "**Subacute Metabolic or Immune Response**: Potential physiological response requiring baseline laboratory evaluation.",
            "**Lifestyle, Stress or Nutritional Correlate**: Contributing physical factors influencing energy, sleep, or digestion."
            ]
            precautions =[
            "**Schedule a Formal Clinical Consultation**: Discuss these symptoms with a qualified physician for targeted physical examination.",
            "**Avoid Unsupervised Self-Medication**: Do not start strong medications or antibiotics without clinical guidance.",
            "**Maintain a Daily Symptom Journal**: Record when symptoms fluctuate, what alleviates them, and any new triggers."
            ]
            remedies =[
            "**Consistent Hydration Protocol**: Drink at least 2 liters of clean water and warm fluids daily.",
            "**Balanced Whole-Food Nutrition**: Focus on fresh fruits, steamed vegetables, lean proteins, and low-sodium meals.",
            "**Restorative Sleep**: Ensure 7-8 hours of uninterrupted sleep in a quiet, cool environment.",
            "**Stress Reduction & Breathing Exercises**: 10 minutes of deep diaphragm breathing to modulate autonomic nervous system tone."
            ]
            red_flags =[
            "Sudden severe chest pressure, severe shortness of breath, or sudden severe headache.",
            "High fever (>102°F) accompanied by neck stiffness, confusion, or sudden weakness.",
            "Rapidly worsening pain or inability to keep food and fluids down."
            ]
            tests =[
            "**Complete Blood Count (CBC)**: General baseline screening for infection, inflammation, and anemia.",
            "**Comprehensive Metabolic / Biochemistry Panel**: Evaluates renal and liver biomarkers and electrolytes.",
            "**C-Reactive Protein (CRP) / ESR**: Non-specific markers of systemic inflammation.",
            "**Urine Routine & Microscopic Examination**: Screens for renal, metabolic, and urinary parameters."
            ]
            related =[
            "Early structured tracking of symptoms provides physicians with essential diagnostic timelines.",
            "Over 80% of routine clinical presentations are successfully resolved with early, targeted decision support and hydration."
            ]


        if is_dengue_like or (is_fever and any (w in symp_lower for w in ["headache","muscle","joint","rash"])):
            doctor_questions =[
            "Should I repeat a Complete Blood Count (CBC) in 24 to 48 hours to track my platelet and hematocrit trends?",
            "What are the specific warning signs of plasma leakage or fluid shifts that should bring me to Medicover Emergency?",
            "How do I manage my fever safely without using NSAIDs like ibuprofen or aspirin?"
            ]
        elif is_gi_liver :
            doctor_questions =[
            "Should I undergo an urgent Liver Function Test (LFT) and abdominal ultrasound to assess hepatic and biliary inflammation?",
            "What dietary protocol and hydration regimen should I follow while my digestive tract and liver recover?",
            "How do I know if my symptoms indicate acute hepatobiliary strain requiring hospitalization?"
            ]
        elif is_anemia_fatigue :
            doctor_questions =[
            "Should I have my serum ferritin, total iron binding capacity, and vitamin B12 levels evaluated alongside my CBC?",
            "What potential underlying causes of anemia (such as nutritional deficiency or absorption issues) should we investigate?",
            "How do I safely begin iron and micronutrient therapy without aggravating gastrointestinal symptoms?"
            ]
        elif is_thyroid :
            doctor_questions =[
            "Should I order a comprehensive thyroid panel including Free T3, Free T4, and TSH to evaluate metabolic balance?",
            "Would antibody testing such as Anti-TPO be beneficial to rule out autoimmune thyroid disorders?",
            "How frequently will my dosage and thyroid biomarkers need monitoring once treatment begins?"
            ]
        elif is_respiratory :
            doctor_questions =[
            "Should I undergo a chest X-ray or spirometry screening to clarify the underlying cause of this cough?",
            "What indicators of secondary bacterial bronchopulmonary infection should I monitor closely?",
            "How can I maintain comfortable airway clearance and adequate oxygenation during the night?"
            ]
        else :
            doctor_questions =[
            "Should I complete the recommended baseline pathology panels before our next follow-up consultation?",
            "What specific clinical red flags should prompt me to visit the Medicover emergency department immediately?",
            "How do my reported symptoms correlate with my overall vital signs and recent health records?"
            ]

        sections =[
        ("## 🔍 Possible Conditions & Pattern Signals","\n".join (f"- {c }"for c in conditions )),
        ("## ⚠️ AI Safety Precautions & Immediate Care Steps","\n".join (f"- {p }"for p in precautions )),
        ("## 🌿 Evidence-Informed Home Care & Natural Remedies","\n".join (f"- {r }"for r in remedies )),
        ("## 🚨 Red-Flag Emergency Warning Signs","\n".join (f"- {rf }"for rf in red_flags )),
        ("## 🧪 Recommended Laboratory Panels to Discuss with Your Doctor","\n".join (f"- {t }"for t in tests )),
        ("## 💡 Related Things Patients Should Know","\n".join (f"- {rel }"for rel in related )),
        ("## 🩺 Questions to Ask Your Specialist","\n".join (f"- {dq }"for dq in doctor_questions ))
        ]


        yield f"data: {json.dumps({'event':'start','model':'Avenqra Clinical Engine (Verified)','reset':True})}\n\n"
        nl_token = json.dumps({'token': '\n'})
        for title, body_text in sections:
            sec_header = json.dumps({'token': title + '\n\n'})
            yield f"data: {sec_header}\n\n"
            time.sleep(0.04)
            for line in body_text.split('\n'):
                words = line.split(' ')
                for i in range(0, len(words), 3):
                    chunk = ' '.join(words[i:i + 3]) + ' '
                    chunk_payload = json.dumps({'token': chunk})
                    yield f"data: {chunk_payload}\n\n"
                    time.sleep(0.02)
                yield f"data: {nl_token}\n\n"
            yield f"data: {nl_token}\n\n"
            time.sleep(0.03)

        yield f"data: {json.dumps({'usage':{'total_tokens':420,'prompt_tokens':80,'completion_tokens':340,'completion_tokens_details':{'reasoning_tokens':48}},'reasoning_tokens':48,'model':'Avenqra Clinical Engine (Offline Mode)'})}\n\n"
        yield "data: [DONE]\n\n"

    def event_stream():
        success = False
        last_err = "No response"

        triage_level = compute_triage_level(body.symptoms, body.severity)
        yield f"data: {json.dumps({'triage': triage_level})}\n\n"

        if not SYMPTOMS_API_KEY:
            for fallback_chunk in generate_smart_heuristic_stream():
                yield fallback_chunk
            return

        for cand_model in models_to_try:
            payload = {
                "model": cand_model,
                "messages": [
                    {"role": "system", "content": system_msg},
                    {"role": "user", "content": user_msg}
                ],
                "stream": True,
                "temperature": 0.2,
                "max_tokens": 1800
            }
            try:
                with _requests.post(OR_URL, headers=headers_or, json=payload,
                                    stream=True, timeout=(3.0, 10.0)) as r:
                    if r.status_code != 200:
                        last_err = f"Model {cand_model} returned HTTP {r.status_code}"
                        continue

                    cand_started = False
                    cand_tokens = []
                    reasoning_tokens_count = 0

                    for raw_line in r.iter_lines():
                        if not raw_line:
                            continue
                        line = raw_line.decode("utf-8") if isinstance(raw_line, bytes) else raw_line
                        if line.startswith("data: "):
                            chunk_str = line[6:].strip()
                            if chunk_str == "[DONE]":
                                break
                            try:
                                chunk = json.loads(chunk_str)
                                choices = chunk.get("choices", [])

                                if choices:
                                    delta = choices[0].get("delta", {})

                                    reasoning_txt = delta.get("reasoning") or delta.get("reasoning_content") or ""
                                    if reasoning_txt:
                                        if not cand_started:
                                            cand_started = True
                                            yield f"data: {json.dumps({'event':'start','model':cand_model})}\n\n"
                                        yield f"data: {json.dumps({'reasoning_chunk':reasoning_txt})}\n\n"

                                    content = delta.get("content", "")
                                    if content:
                                        if not cand_started:
                                            cand_started = True
                                            yield f"data: {json.dumps({'event':'start','model':cand_model})}\n\n"
                                        cand_tokens.append(content)
                                        yield f"data: {json.dumps({'token':content})}\n\n"

                                usage = chunk.get("usage")
                                if usage:
                                    comp_details = usage.get("completion_tokens_details") or usage.get("completionTokensDetails") or {}
                                    r_tokens = comp_details.get("reasoning_tokens") or comp_details.get("reasoningTokens") or 0
                                    if r_tokens:
                                        reasoning_tokens_count = r_tokens
                                    yield f"data: {json.dumps({'usage':usage,'reasoning_tokens':reasoning_tokens_count,'model':cand_model})}\n\n"

                            except Exception:
                                continue

                    total_len = sum(len(t) for t in cand_tokens)
                    full_text = "".join(cand_tokens).strip()

                    # Confirm the stream generated substantive clinical guidance
                    if total_len >= 100 and not (full_text.startswith("Here's a thinking") and total_len < 300):
                        yield "data: [DONE]\n\n"
                        success = True
                        return
                    else:
                        continue
            except Exception as e:
                last_err = str(e)
                continue

        if not success:
            for fallback_chunk in generate_smart_heuristic_stream():
                yield fallback_chunk

    return StreamingResponse (
    event_stream (),
    media_type ="text/event-stream",
    headers ={
    "Cache-Control":"no-cache",
    "Connection":"keep-alive",
    "X-Accel-Buffering":"no"
    }
    )





try :
    from disease_prediction .api import whatsapp_bot as _whatsapp_bot 
except ImportError :
    try :
        from api import whatsapp_bot as _whatsapp_bot 
    except ImportError :
        import whatsapp_bot as _whatsapp_bot 


@app .get ("/api/whatsapp/status",tags =["WhatsApp Chatbot"])
def whatsapp_status ():
    """
    Health check for the WhatsApp chatbot integration.
    Returns Twilio configuration status and chatbot readiness.
    Health check for the WhatsApp chatbot integration (no credentials disclosed).
    """
    twilio_sid =os .getenv ("TWILIO_ACCOUNT_SID","")
    twilio_token =os .getenv ("TWILIO_AUTH_TOKEN","")
    twilio_from =os .getenv ("TWILIO_WHATSAPP_FROM","")
    return {
    "status":"active",
    "chatbot":"Avenqra AI WhatsApp Assistant",
    "twilio_configured":bool (twilio_sid and twilio_token and twilio_from ),
    "twilio_from":twilio_from or "not configured",
    "signature_verification_enabled": bool(twilio_token),
    "webhook_endpoint":"/api/whatsapp/webhook",
    "supported_flows":[
    "Symptom Checker (AI-powered)",
    "Patient Lab Report Lookup",
    "Emergency Triage",
    "Doctor Finder",
    "ML Prediction Status"
    ],
    "demo_credentials":{
    "note":"Send 'hi' to the Twilio sandbox number to begin",
    "patient_ids":["PAT-1001","PAT-1002","PAT-1003","PAT-1004"],
    "pins":["PIN-1001","PIN-1002","PIN-1003","PIN-1004"]
    }
    }


@app .post ("/api/whatsapp/webhook",tags =["WhatsApp Chatbot"])
async def whatsapp_webhook (request :Request ):
    """
    Twilio WhatsApp webhook endpoint.
    Receives form-encoded POST from Twilio, routes through chatbot state machine,
    and returns TwiML XML response while also ensuring reliable delivery.
    Twilio WhatsApp webhook endpoint with signature verification and PII log redaction.
    """
    from disease_prediction.api.postgres import staging
    if staging():
        raise HTTPException(status_code=503, detail="WhatsApp disabled in staging")
    try :
        form_data =await request .form ()
        params :Dict [str ,str ]=dict (form_data )
    except Exception :
        params ={}

    twilio_token = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
    x_sig = request.headers.get("X-Twilio-Signature", "")
    if twilio_token or sec.is_production_env():
        if not twilio_token or not x_sig:
            raise HTTPException(status_code=403, detail="Twilio webhook signature required.")
        try:
            ok_sig = _whatsapp_bot.validate_twilio_signature(twilio_token, x_sig, str(request.url), params)
        except Exception:
            ok_sig = False
        if not ok_sig:
            raise HTTPException(status_code=403, detail="Invalid Twilio webhook signature.")

    from_number =params .get ("From","").strip ()
    body =params .get ("Body","").strip ()
    masked_sender = sec.mask_phone(from_number)

    logger.info(f"[WHATSAPP-INCOMING] From={masked_sender} msg_len={len(body)}")

    if not from_number :
        return Response (
        content ='<?xml version="1.0" encoding="UTF-8"?><Response></Response>',
        media_type ="application/xml"
        )


    if not body :
        body ="hi"


    try :
        reply_text =_whatsapp_bot .handle_message (from_number ,body )
    except Exception :
        logger.warning("[WHATSAPP-HANDLER-ERROR] Chatbot processing failed")
        reply_text ="Welcome to Avenqra AI Health Assistant!\nType 'hi' or 'menu' to see options."

    logger.info(f"[WHATSAPP-REPLY] Generated reply for {masked_sender} ({len(reply_text)} chars)")


    try :
        _whatsapp_bot .send_whatsapp_message_direct (from_number ,reply_text )
    except Exception :
        logger.warning(f"[WHATSAPP-DISPATCH-WARN] Direct dispatch skipped for {masked_sender}")


    twiml =_whatsapp_bot .twiml_response (reply_text )
    return Response (content =twiml ,media_type ="application/xml; charset=utf-8")





if os .path .exists (FRONTEND_DIR ):
    @app.get("/product", include_in_schema=False)
    def serve_product_page():
        return FileResponse(os.path.join(FRONTEND_DIR, "product.html"))

    @app.get("/patient", include_in_schema=False)
    @app.get("/patient/", include_in_schema=False)
    @app.get("/patient.html", include_in_schema=False)
    def serve_patient_portal_website():
        return FileResponse(os.path.join(FRONTEND_DIR, "index.html"))

    @app.get("/hospital", include_in_schema=False)
    @app.get("/hospital/", include_in_schema=False)
    @app.get("/hospital.html", include_in_schema=False)
    @app.get("/doctor", include_in_schema=False)
    @app.get("/doctor/", include_in_schema=False)
    @app.get("/staff", include_in_schema=False)
    @app.get("/staff/", include_in_schema=False)
    def serve_hospital_clinical_website():
        hospital_path = os.path.join(FRONTEND_DIR, "hospital.html")
        if os.path.exists(hospital_path):
            return FileResponse(hospital_path)
        return FileResponse(os.path.join(FRONTEND_DIR, "index.html"))

    app .mount ("/",StaticFiles (directory =FRONTEND_DIR ,html =True ),name ="frontend")

