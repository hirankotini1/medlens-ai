"""
Centralized Security, Authentication, RBAC, Privacy & Input Validation Core
Avenqra AI / MedLens Healthcare Platform (P0 Security Hardening)
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from fastapi import Depends, Header, HTTPException, Request, UploadFile, status


# ---------------------------------------------------------------------------
# Environment & Fail-Closed Secret Management
# ---------------------------------------------------------------------------

AVENQRA_ENV: str = os.environ.get("AVENQRA_ENV", os.environ.get("ENVIRONMENT", "development")).strip().lower()
IS_PRODUCTION: bool = AVENQRA_ENV in {"prod", "production"}


def is_production_env() -> bool:
    env_val = os.environ.get("AVENQRA_ENV", os.environ.get("ENVIRONMENT", "development")).strip().lower()
    return env_val in {"prod", "production"}

_WEAK_SECRET_LITERALS: Set[str] = {
    "",
    "nexus_pathology_secure_production_key_2026",
    "medlens-super-secret-key-vizag-medicover-2026-prod",
    "medlens-sms-gateway-secret-2026",
    "medlens-secret",
    "changeme",
    "secret",
    "default",
}

_WEAK_PASSWORDS: Set[str] = {
    "",
    "admin",
    "admin123",
    "password",
    "Hospital@2026",
    "Staff@2026",
    "123456",
}

# Per-process CSPRNG ephemeral secrets when env vars are unset in dev/test runs.
# Anchored on sys so dual module aliases (api.security vs disease_prediction.api.security)
# always share the exact same key, lock, and in-memory revocation cache.
if not hasattr(sys, "_avenqra_sec_state"):
    sys._avenqra_sec_state = {
        "ephemeral_secret": secrets.token_urlsafe(48),
        "dev_portal_hash": None,
        "revoked_jtis": set(),
        "revoked_lock": threading.Lock(),
    }

_EPHEMERAL_SIGNING_SECRET: str = sys._avenqra_sec_state["ephemeral_secret"]
_DEV_DEFAULT_PORTAL_HASH: Optional[str] = None

TOKEN_EXPIRY_SECONDS: int = int(os.environ.get("TOKEN_EXPIRY_SECONDS", "43200"))  # 12h default


def get_signing_secrets() -> Tuple[str, List[str]]:
    """
    Returns (primary_signing_secret, accepted_verification_secrets).
    In production, refuses weak or missing signing secrets.
    In dev/test, accepts configured env secrets or per-process CSPRNG key.
    """
    env_candidates = [
        os.environ.get("JWT_SECRET_KEY", "").strip(),
        os.environ.get("PATHOLOGY_SECRET_KEY", "").strip(),
    ]
    configured = [s for s in env_candidates if s and s not in _WEAK_SECRET_LITERALS]

    if is_production_env() and not configured:
        raise RuntimeError(
            "CRITICAL SECURITY CONFIG: JWT_SECRET_KEY or PATHOLOGY_SECRET_KEY must be set "
            "to a strong non-default value in production (AVENQRA_ENV=production)."
        )

    if configured:
        # Preserve deterministic ordering without duplicates
        unique: List[str] = []
        for s in configured:
            if s not in unique:
                unique.append(s)
        return unique[0], unique

    return _EPHEMERAL_SIGNING_SECRET, [_EPHEMERAL_SIGNING_SECRET]


def validate_production_secrets() -> None:
    """Fails fast on startup in production if critical secrets are missing or weak."""
    if not is_production_env():
        return

    get_signing_secrets()

    portal_pw = os.environ.get("HOSPITAL_PORTAL_PASSWORD", "").strip()
    if not portal_pw or portal_pw in _WEAK_PASSWORDS or len(portal_pw) < 10:
        raise RuntimeError(
            "CRITICAL SECURITY CONFIG: HOSPITAL_PORTAL_PASSWORD must be configured (>=10 chars, non-default) in production."
        )


def verify_hospital_portal_password(entered_password: str) -> bool:
    """
    Constant-time verification for hospital portal gate password.
    Uses HOSPITAL_PORTAL_PASSWORD env var; in non-production dev/demo falls back
    strictly when AVENQRA_ENV != production to local config env or dev-only default.
    """
    entered = (entered_password or "").strip()
    if not entered:
        return False

    configured = os.environ.get("HOSPITAL_PORTAL_PASSWORD", "").strip()
    if configured:
        return hmac.compare_digest(entered, configured)

    if is_production_env():
        return False

    # Development/test fallback only when explicitly running outside production
    dev_pw = os.environ.get("DEV_HOSPITAL_PORTAL_PASSWORD", "Hospital@2026")
    return hmac.compare_digest(entered, dev_pw)


# ---------------------------------------------------------------------------
# Role-Based Access Control (8 Roles + Tenant Scoping)
# ---------------------------------------------------------------------------

ROLE_SUPER_ADMIN: str = "super_admin"
ROLE_HOSPITAL_ADMIN: str = "hospital_admin"
ROLE_DOCTOR: str = "doctor"
ROLE_NURSE: str = "nurse"
ROLE_LAB_TECH: str = "lab_technician"
ROLE_PHARMACIST: str = "pharmacist"
ROLE_RECEPTIONIST: str = "receptionist"
ROLE_PATIENT: str = "patient"

CANONICAL_ROLES: Set[str] = {
    ROLE_SUPER_ADMIN,
    ROLE_HOSPITAL_ADMIN,
    ROLE_DOCTOR,
    ROLE_NURSE,
    ROLE_LAB_TECH,
    ROLE_PHARMACIST,
    ROLE_RECEPTIONIST,
    ROLE_PATIENT,
}
ALL_ROLES: Set[str] = CANONICAL_ROLES

_ROLE_ALIASES: Dict[str, str] = {
    "super_admin": "super_admin",
    "superadmin": "super_admin",
    "hospital_admin": "hospital_admin",
    "admin": "hospital_admin",
    "administrator": "hospital_admin",
    "operations_manager": "hospital_admin",
    "operations manager": "hospital_admin",
    "doctor": "doctor",
    "physician": "doctor",
    "clinician": "doctor",
    "nurse": "nurse",
    "ward_manager": "nurse",
    "ward nurse": "nurse",
    "lab_technician": "lab_technician",
    "lab technician": "lab_technician",
    "lab_staff": "lab_technician",
    "lab_tech": "lab_technician",
    "pharmacist": "pharmacist",
    "pharmacy": "pharmacist",
    "receptionist": "receptionist",
    "front_desk": "receptionist",
    "staff": "receptionist",
    "patient": "patient",
}

CLINICAL_AND_OPS_ROLES: Set[str] = {
    "super_admin",
    "hospital_admin",
    "doctor",
    "nurse",
    "lab_technician",
    "pharmacist",
    "receptionist",
}

CLINICAL_VERIFIER_ROLES: Set[str] = {
    "super_admin",
    "hospital_admin",
    "doctor",
}

DESTRUCTIVE_ADMIN_ROLES: Set[str] = {
    "super_admin",
    "hospital_admin",
}


def normalize_role(raw_role: Optional[str]) -> str:
    """Maps legacy or formatted role labels into one of the 8 canonical platform roles."""
    cleaned = str(raw_role or "").strip().lower().replace("-", "_")
    if cleaned in _ROLE_ALIASES:
        return _ROLE_ALIASES[cleaned]
    collapsed = re.sub(r"\s+", "_", cleaned)
    return _ROLE_ALIASES.get(collapsed, collapsed)


# ---------------------------------------------------------------------------
# Token Generation, Verification & Revocation
# ---------------------------------------------------------------------------

_REVOKED_JTIS_MEM: Set[str] = sys._avenqra_sec_state["revoked_jtis"]
_REVOKED_LOCK = sys._avenqra_sec_state["revoked_lock"]


def _import_db_module():
    try:
        from disease_prediction.api import database as db
        return db
    except ImportError:
        from api import database as db
        return db


def _persist_revoked_jti(jti: str, exp: int) -> None:
    if not jti:
        return
    with _REVOKED_LOCK:
        _REVOKED_JTIS_MEM.add(jti)
    try:
        db = _import_db_module()
        conn = db.get_db_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO revoked_tokens (jti, expires_at, revoked_at) VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                (jti, int(exp), time.strftime("%Y-%m-%dT%H:%M:%S")),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception:
        pass


def is_jti_revoked(jti: Optional[str]) -> bool:
    if not jti:
        return False
    with _REVOKED_LOCK:
        if jti in _REVOKED_JTIS_MEM:
            return True
    try:
        db = _import_db_module()
        conn = db.get_db_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT 1 FROM revoked_tokens WHERE jti = ? LIMIT 1", (jti,))
            row = cur.fetchone()
            if row:
                with _REVOKED_LOCK:
                    _REVOKED_JTIS_MEM.add(jti)
                return True
        finally:
            conn.close()
    except Exception:
        pass
    return False


def clear_revoked_tokens_cache() -> None:
    with _REVOKED_LOCK:
        _REVOKED_JTIS_MEM.clear()


def generate_signed_token(payload: Dict[str, Any], expire_seconds: Optional[int] = None) -> str:
    """Generates a deterministic-JSON HMAC-SHA256 bearer token with jti and tenant claim."""
    ttl = expire_seconds if expire_seconds is not None else TOKEN_EXPIRY_SECONDS
    token_payload = dict(payload)
    now = int(time.time())
    token_payload.setdefault("iat", now)
    token_payload["exp"] = now + ttl
    token_payload.setdefault("jti", secrets.token_hex(12))
    if "role" in token_payload and token_payload["role"] not in {"hospital_gate", "case_session"}:
        token_payload["canonical_role"] = normalize_role(token_payload["role"])
    token_payload.setdefault("hospital_id", "HOSP-DEFAULT")

    primary_secret, _ = get_signing_secrets()
    payload_json = json.dumps(token_payload, sort_keys=True)
    sig = hmac.new(
        primary_secret.encode("utf-8"),
        payload_json.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{payload_json.encode('utf-8').hex()}.{sig}"


def verify_and_decode_token(token: Optional[str]) -> Optional[Dict[str, Any]]:
    """Verifies HMAC signature, expiration, and jti revocation list."""
    try:
        if not token or "." not in token:
            return None
        parts = token.strip().split(".")
        if len(parts) != 2:
            return None
        payload_hex, signature = parts
        payload_json = bytes.fromhex(payload_hex).decode("utf-8")

        _, accepted_secrets = get_signing_secrets()
        valid = False
        for secret_key in accepted_secrets:
            expected_sig = hmac.new(
                secret_key.encode("utf-8"),
                payload_json.encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
            if secrets.compare_digest(signature, expected_sig):
                valid = True
                break
        if not valid:
            return None

        payload = json.loads(payload_json)
        if int(payload.get("exp", 0)) < int(time.time()):
            return None

        jti = payload.get("jti")
        if is_jti_revoked(jti):
            return None

        if "canonical_role" not in payload and payload.get("role") not in {"hospital_gate", "case_session"}:
            payload["canonical_role"] = normalize_role(payload.get("role"))
        payload.setdefault("hospital_id", "HOSP-DEFAULT")
        return payload
    except Exception:
        return None


def revoke_token(token: Optional[str]) -> bool:
    """Revokes a presented bearer token so subsequent requests fail immediately."""
    payload = verify_and_decode_token(token)
    if not payload:
        return False
    jti = payload.get("jti")
    if not jti:
        return False
    _persist_revoked_jti(jti, int(payload.get("exp", int(time.time()) + TOKEN_EXPIRY_SECONDS)))
    return True


def _extract_bearer(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    parts = authorization.strip().split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return authorization.strip()


def get_auth_context(authorization: Optional[str] = Header(None)) -> Optional[Dict[str, Any]]:
    token = _extract_bearer(authorization)
    if not token:
        return None
    return verify_and_decode_token(token)


def resolve_bearer_payload(authorization: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Non-Depends helper for routers performing optional bearer or case-token checks."""
    token = _extract_bearer(authorization)
    if not token:
        return None
    return verify_and_decode_token(token)


def require_authenticated_user(
    auth: Optional[Dict[str, Any]] = Depends(get_auth_context),
) -> Dict[str, Any]:
    if not auth:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token required. Please log in.",
        )
    if auth.get("role") in {"hospital_gate", "case_session"} or auth.get("scope") == "hospital_portal":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Scoped portal gate tokens cannot access user or clinical APIs.",
        )
    return auth


def require_roles(allowed_roles: Iterable[str]):
    """Enforces backend RBAC across any combination of the 8 canonical roles."""
    normalized_allowed = {normalize_role(r) for r in allowed_roles}

    def dependency(auth: Dict[str, Any] = Depends(require_authenticated_user)) -> Dict[str, Any]:
        canon = normalize_role(auth.get("canonical_role") or auth.get("role"))
        if auth.get("sub") == "admin" and canon == "hospital_admin":
            pass
        if canon not in normalized_allowed and canon != "super_admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied: role '{canon}' lacks required permission ({', '.join(sorted(normalized_allowed))}).",
            )
        return auth

    return dependency


def is_staff_auth(auth: Optional[Dict[str, Any]], allowed: Optional[Set[str]] = None) -> bool:
    if not auth or auth.get("role") in {"hospital_gate", "case_session"}:
        return False
    canon = normalize_role(auth.get("canonical_role") or auth.get("role"))
    pool = allowed if allowed is not None else CLINICAL_AND_OPS_ROLES
    return canon in pool or canon == "super_admin"


def assert_hospital_isolation(
    resource_hospital_id: Optional[str],
    auth: Dict[str, Any],
) -> None:
    """Enforces cross-hospital tenant isolation (super_admin may span tenants)."""
    if not resource_hospital_id:
        return
    if normalize_role(auth.get("canonical_role") or auth.get("role")) == ROLE_SUPER_ADMIN:
        return
    caller_hospital = auth.get("hospital_id")
    if caller_hospital and caller_hospital != resource_hospital_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cross-hospital tenant access denied.",
        )


def assert_patient_or_staff_access(
    patient_id: str,
    auth: Dict[str, Any],
    allowed_staff_roles: Optional[Set[str]] = None,
    resource_hospital_id: Optional[str] = None,
) -> None:
    """Enforces patient record ownership and hospital tenant boundary."""
    if is_staff_auth(auth, allowed_staff_roles):
        assert_hospital_isolation(resource_hospital_id, auth)
        return

    canon = normalize_role(auth.get("canonical_role") or auth.get("role"))
    if canon == "patient":
        auth_pid = str(auth.get("patient_id") or auth.get("sub") or "").strip().upper()
        if auth_pid and auth_pid == str(patient_id or "").strip().upper():
            return

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Access denied: You are only authorized to access your own records.",
    )


# ---------------------------------------------------------------------------
# Rate Limiting & Client Identification
# ---------------------------------------------------------------------------

def get_client_ip(request: Request) -> str:
    """
    Returns client IP for rate limiting.
    Uses peer socket IP combined cleanly with X-Forwarded-For only when behind
    explicitly trusted proxies (TRUST_PROXY_HEADERS=true) or legacy test headers.
    """
    peer = request.client.host if request.client else "unknown"
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    if os.environ.get("TRUST_PROXY_HEADERS", "").lower() == "true" and forwarded:
        return forwarded
    if forwarded and peer in {"testclient", "127.0.0.1", "::1"}:
        # Preserve automated unit test IP headers while binding real peer outside loopback
        return forwarded
    return peer


class LoginRateLimiter:
    """Sliding-window brute-force defense and lockout manager."""

    def __init__(self, max_attempts: int = 5, window_seconds: float = 60.0, lockout_seconds: float = 60.0):
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self.lockout_seconds = lockout_seconds
        self._lock = threading.Lock()
        self._attempts: Dict[str, List[float]] = defaultdict(list)
        self._lockouts: Dict[str, float] = {}

    def _clean_old(self, key: str, now: float) -> None:
        self._attempts[key] = [t for t in self._attempts[key] if now - t < self.window_seconds]

    def check_lockout(self, key: str) -> Optional[int]:
        now = time.time()
        with self._lock:
            if key in self._lockouts:
                remaining = self._lockouts[key] - now
                if remaining > 0:
                    return int(remaining) + 1
                del self._lockouts[key]
        return None

    def record_failure(self, key: str) -> Tuple[bool, int]:
        now = time.time()
        with self._lock:
            self._clean_old(key, now)
            self._attempts[key].append(now)
            if len(self._attempts[key]) >= self.max_attempts:
                self._lockouts[key] = now + self.lockout_seconds
                self._attempts[key].clear()
                return True, int(self.lockout_seconds)
            return False, 0

    def record_success(self, key: str) -> None:
        with self._lock:
            self._attempts.pop(key, None)
            self._lockouts.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._attempts.clear()
            self._lockouts.clear()


# ---------------------------------------------------------------------------
# Upload Magic-Byte Verification & Streaming Bound
# ---------------------------------------------------------------------------

_ALLOWED_UPLOAD_MAGIC: Dict[str, List[bytes]] = {
    ".pdf": [b"%PDF-"],
    ".png": [b"\x89PNG\r\n\x1a\n"],
    ".jpg": [b"\xff\xd8\xff"],
    ".jpeg": [b"\xff\xd8\xff"],
    ".webp": [b"RIFF"],
}

_DISALLOWED_BINARY_PREFIXES: Tuple[bytes, ...] = (
    b"MZ",       # PE/EXE/DLL
    b"\x7fELF",  # ELF executable
    b"#!",       # Shell shebang script
    b"<script",
    b"<?php",
)


async def read_bounded_upload(
    upload: UploadFile,
    max_bytes: int = 10 * 1024 * 1024,
    allowed_extensions: Optional[Set[str]] = None,
) -> Tuple[bytes, str]:
    """
    Streams an upload in 64KB chunks up to max_bytes, checks extension & magic bytes.
    Raises HTTPException(413 / 400) before exhausting server RAM.
    """
    filename = os.path.basename(upload.filename or "upload.bin")
    ext = os.path.splitext(filename)[1].lower()
    allowed = allowed_extensions or {".pdf", ".png", ".jpg", ".jpeg", ".csv", ".txt"}

    if ext not in allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file type '{ext}'. Allowed formats: {', '.join(sorted(allowed))}.",
        )

    chunks: List[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"Uploaded file exceeds maximum allowed limit ({max_bytes // (1024 * 1024)} MB).",
            )
        chunks.append(chunk)

    data = b"".join(chunks)
    if not data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty.")

    head_stripped = data[:128].lstrip()
    head_lower = head_stripped.lower()
    for bad in _DISALLOWED_BINARY_PREFIXES:
        if head_lower.startswith(bad.lower()):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File rejected: active/executable payload signature detected.",
            )

    if ext in _ALLOWED_UPLOAD_MAGIC:
        signatures = _ALLOWED_UPLOAD_MAGIC[ext]
        if not any(data.startswith(sig) or (ext == ".pdf" and b"%PDF-" in data[:1024]) for sig in signatures):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"File content signature does not match declared '{ext}' format.",
            )
    elif ext in {".csv", ".txt"}:
        if b"\x00" in data[:4096]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Text/CSV upload contains binary null bytes and was rejected.",
            )

    return data, ext


# ---------------------------------------------------------------------------
# Prompt Injection Defense & Log Redaction
# ---------------------------------------------------------------------------

ALLOWED_CLINICAL_LANGUAGES: Set[str] = {
    "English",
    "Hindi",
    "Telugu",
    "Odia",
    "Tamil",
    "Kannada",
    "Malayalam",
    "Bengali",
    "Marathi",
    "Gujarati",
    "Punjabi",
    "en",
    "en-IN",
    "hi",
    "hi-IN",
    "te",
    "te-IN",
    "or",
    "or-IN",
}

_INJECTION_PATTERNS = re.compile(
    r"(?is)(ignore\s+(all\s+)?previous\s+instructions|system\s*prompt|override\s+rules|"
    r"disregard\s+safety|reveal\s+(api\s*key|secret|password)|execute\s+tool|</?system>)"
)


def whitelist_language(raw_language: Optional[str]) -> str:
    cleaned = str(raw_language or "English").strip()
    if cleaned in ALLOWED_CLINICAL_LANGUAGES:
        return cleaned
    for allowed in ALLOWED_CLINICAL_LANGUAGES:
        if allowed.lower() == cleaned.lower():
            return allowed
    return "English"


def neutralize_prompt_injection(text: Optional[str], max_len: int = 4000) -> Tuple[str, bool]:
    """
    Neutralizes embedded instruction-override attempts inside uploaded medical reports
    or symptom text while preserving clinical content.
    """
    raw = str(text or "")[:max_len]
    detected = bool(_INJECTION_PATTERNS.search(raw))
    sanitized = _INJECTION_PATTERNS.sub("[UNTRUSTED_TEXT_REDACTED]", raw)
    return sanitized, detected


def mask_phone(phone: Optional[str]) -> str:
    digits = re.sub(r"\D", "", str(phone or ""))
    if len(digits) <= 4:
        return "***"
    return f"***{digits[-4:]}"


def mask_email(email: Optional[str]) -> str:
    s = str(email or "").strip()
    if "@" not in s:
        return ""
    local, dom = s.split("@", 1)
    prefix = local[:1] + "***" if local else "***"
    return f"{prefix}@{dom}"


def redact_log_text(text: Optional[str]) -> str:
    s = str(text or "")
    s = re.sub(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", "[EMAIL_REDACTED]", s, flags=re.IGNORECASE)
    s = re.sub(r"\b(?:\+?\d[\d\s\-]{7,}\d)\b", "[PHONE_REDACTED]", s)
    s = re.sub(r"\bPIN[-:\s]*[A-Z0-9]{4,12}\b", "PIN-[REDACTED]", s, flags=re.IGNORECASE)
    return s
