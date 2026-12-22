"""Supabase connections scoped to one migrated schema, including transaction poolers."""
import os
import re
import sys
from pathlib import Path

import psycopg2
from psycopg2 import extensions, sql
from psycopg2.extras import DictCursor
from dotenv import load_dotenv

def load_render_settings(path=Path("/etc/secrets/medlens.env")):
    if os.getenv("RENDER") == "true" and path.is_file():
        load_dotenv(path, override=False, interpolate=False)


load_render_settings()
load_dotenv(Path(__file__).resolve().parents[2] / ".env")
load_dotenv(Path(__file__).resolve().parents[1] / ".env")


def test_sqlite():
    return os.getenv("MEDLENS_TEST_SQLITE") == "1" and "pytest" in sys.modules


def schema_name():
    name = os.environ.get("MEDLENS_SCHEMA", "medlens")
    if not re.fullmatch(r"medlens(?:_[a-z0-9_]{1,48})?", name):
        raise ValueError("Invalid MEDLENS_SCHEMA")
    return name


def staging():
    return not test_sqlite() and schema_name().startswith("medlens_stage_")


class DatabaseConfigError(RuntimeError):
    """Deployment configuration error safe to display in startup logs."""


def connection_options():
    """Use one complete source for both clinical and hospital connections."""
    fields = ("SUPABASE_DB_HOST", "SUPABASE_DB_USER", "SUPABASE_DB_PASSWORD")
    missing = [key for key in fields if not os.getenv(key, "").strip()]
    if not missing:
        options = dict(host=os.environ["SUPABASE_DB_HOST"].strip(),
                       user=os.environ["SUPABASE_DB_USER"].strip(),
                       password=os.environ["SUPABASE_DB_PASSWORD"],
                       port=os.getenv("SUPABASE_DB_PORT", "").strip() or "6543",
                       dbname=os.getenv("SUPABASE_DB_NAME", "").strip() or "postgres")
    else:
        for key in ("SUPABASE_DB_URL", "DATABASE_URL", "POSTGRES_URL"):
            url = os.getenv(key, "").strip()
            if url:
                break
        else:
            raise DatabaseConfigError(
                "Missing " + ", ".join(missing) + ". In Render > Environment set the missing "
                "variables or SUPABASE_DB_URL (Supabase PostgreSQL connection URI). "
                "Set MEDLENS_SCHEMA to the verified migrated schema and redeploy."
            )
        message = f"{key} must be a Supabase PostgreSQL URI with host, user and password."
        if not url.startswith(("postgres://", "postgresql://")):
            raise DatabaseConfigError(message)
        try:
            options = extensions.parse_dsn(url)
        except psycopg2.Error:
            raise DatabaseConfigError(message) from None
        if not all(options.get(field) for field in ("host", "user", "password")):
            raise DatabaseConfigError(message)
        if key != "SUPABASE_DB_URL" and not options["host"].lower().endswith((".supabase.com", ".supabase.co")):
            raise DatabaseConfigError(f"{key} is not a Supabase host. Set SUPABASE_DB_URL explicitly.")
        options.setdefault("dbname", "postgres")

    port = options.get("port", "5432")
    if not re.fullmatch(r"[0-9]{1,5}", port) or not 1 <= int(port) <= 65535:
        raise DatabaseConfigError("Invalid Supabase PostgreSQL port. Check Render > Environment.")
    if options.get("sslmode") not in ("verify-ca", "verify-full"):
        options["sslmode"] = "require"
    options.update(connect_timeout=10, application_name="medlens")
    return options


def connect_raw():
    if "pytest" in sys.modules:
        raise RuntimeError("Unit tests require MEDLENS_TEST_SQLITE=1 and an isolated test directory")
    return psycopg2.connect(**connection_options())


def scope(conn):
    # SET LOCAL expires at commit, even on a pooled connection.
    with conn.cursor() as cur:
        cur.execute(sql.SQL("SET LOCAL search_path TO {}, pg_catalog").format(sql.Identifier(schema_name())))


def check_database():
    """Validate the actual runtime connection without inserting or updating records."""
    from contextlib import closing

    try:
        with closing(connect_raw()) as conn:
            conn.set_session(readonly=True)
            scope(conn)
            with conn.cursor() as cur:
                # Batch existence and read-permission checks in one round trip.
                cur.execute("""SET LOCAL statement_timeout = '5s';
                    SELECT * FROM patients LIMIT 0;
                    SELECT * FROM patient_appointments LIMIT 0;
                    SELECT * FROM lab_reports LIMIT 0;
                    SELECT * FROM staff_users LIMIT 0;
                    SELECT * FROM hospital_beds LIMIT 0;
                    SELECT current_schema(), count(DISTINCT source_table)
                    FROM migration_manifest
                    WHERE source_table IN ('sqlite.patients', 'public.staff_users')""")
                current, entries = cur.fetchone()
                if current != schema_name():
                    raise DatabaseConfigError("MEDLENS_SCHEMA is missing or the database user lacks USAGE.")
                if entries != 2:
                    raise DatabaseConfigError("Supabase migration is incomplete. Verify the migration manifest.")
    except psycopg2.errors.UndefinedTable:
        raise DatabaseConfigError("Missing Supabase tables. Verify MEDLENS_SCHEMA and the migration.") from None
    except psycopg2.errors.InsufficientPrivilege:
        raise DatabaseConfigError("The configured Supabase role cannot read the migrated schema.") from None
    except psycopg2.Error:
        raise DatabaseConfigError(
            "Supabase connection or query failed. Check the pooler URL, credentials and network access."
        ) from None


def erp_connection():
    conn = connect_raw()
    scope(conn)
    return conn


class ClinicalCursor(DictCursor):
    """Keep named and positional access for the existing parameterized clinical queries."""
    def execute(self, query, vars=None):
        if self.connection.get_transaction_status() == extensions.TRANSACTION_STATUS_IDLE:
            scope(self.connection)
        if query.strip().upper() == "BEGIN IMMEDIATE":
            # Serialize queue, consent and verification read-modify-write transactions.
            query = "SELECT pg_advisory_xact_lock(481720615)"
        if vars is not None:
            query = query.replace("%", "%%").replace("?", "%s")
            vars = tuple(int(v) if isinstance(v, bool) else v for v in vars)
        super().execute(query, vars)
        return self


class ClinicalConnection:
    def __init__(self):
        self.raw = erp_connection()

    def cursor(self):
        return self.raw.cursor(cursor_factory=ClinicalCursor)

    def execute(self, query, params=None):
        return self.cursor().execute(query, params)

    def commit(self):
        self.raw.commit()

    def rollback(self):
        self.raw.rollback()

    def close(self):
        self.raw.close()


if __name__ == "__main__":
    try:
        check_database()
    except (DatabaseConfigError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
    print("Supabase read-only startup checks passed for", schema_name())
