"""Supabase connections scoped to one migrated schema, including transaction poolers."""
import os
import re
import sys
from pathlib import Path

import psycopg2
from psycopg2 import extensions, sql
from psycopg2.extras import DictCursor
from dotenv import load_dotenv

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


def connect_raw():
    if "pytest" in sys.modules:
        raise RuntimeError("Unit tests require MEDLENS_TEST_SQLITE=1 and an isolated test directory")

    return psycopg2.connect(
        host=os.environ["SUPABASE_DB_HOST"], port=os.getenv("SUPABASE_DB_PORT") or 6543,
        dbname=os.getenv("SUPABASE_DB_NAME") or "postgres", user=os.environ["SUPABASE_DB_USER"],
        password=os.environ["SUPABASE_DB_PASSWORD"], sslmode="require", connect_timeout=10,
        application_name="medlens",
    )


def scope(conn):
    # SET LOCAL expires at commit, even on a pooled connection.
    with conn.cursor() as cur:
        cur.execute(sql.SQL("SET LOCAL search_path TO {}, pg_catalog").format(sql.Identifier(schema_name())))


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
