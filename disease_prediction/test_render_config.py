"""No live connections or credentials needed."""
import pytest

from disease_prediction.api.postgres import DatabaseConfigError, connection_options
from disease_prediction.hospital_operations.supabase_client import SupabaseHospitalClient


@pytest.fixture(autouse=True)
def clear_config(monkeypatch):
    for key in ("HOST", "USER", "PASSWORD", "NAME", "PORT", "URL"):
        monkeypatch.delenv("SUPABASE_DB_" + key, raising=False)
    for key in ("DATABASE_URL", "POSTGRES_URL"):
        monkeypatch.delenv(key, raising=False)


def test_missing_render_host(monkeypatch):
    monkeypatch.setenv("SUPABASE_DB_PASSWORD", "private-value")
    with pytest.raises(DatabaseConfigError, match="SUPABASE_DB_HOST") as error:
        connection_options()
    assert "private-value" not in str(error.value)
    assert not SupabaseHospitalClient.is_configured()


@pytest.mark.parametrize("key", ["SUPABASE_DB_URL", "DATABASE_URL", "POSTGRES_URL"])
def test_render_url(monkeypatch, key):
    monkeypatch.setenv("SUPABASE_DB_USER", "partial")
    monkeypatch.setenv(key, "postgresql://postgres.test:p%40ss@pooler.supabase.com:6543/postgres?sslmode=disable")
    options = connection_options()
    assert options["user"] == "postgres.test"
    assert options["password"] == "p@ss"
    assert options["sslmode"] == "require"
    assert options["port"] == "6543"
    assert SupabaseHospitalClient.is_configured()


@pytest.mark.parametrize("url", ["https://example.test", "postgres://user:private-value@host:bad/db",
                                "postgres://user:private-value@other.example/db"])
def test_invalid_url(monkeypatch, url):
    monkeypatch.setenv("DATABASE_URL", url)
    with pytest.raises(DatabaseConfigError) as error:
        connection_options()
    assert "private-value" not in str(error.value)


def test_existing_settings_win(monkeypatch):
    monkeypatch.setenv("SUPABASE_DB_HOST", "example.test")
    monkeypatch.setenv("SUPABASE_DB_USER", "existing")
    monkeypatch.setenv("SUPABASE_DB_PASSWORD", "example")
    monkeypatch.setenv("DATABASE_URL", "unrelated")
    assert connection_options()["port"] == "6543"
    assert connection_options()["user"] == "existing"
    monkeypatch.setenv("SUPABASE_DB_PORT", "70000")
    assert not SupabaseHospitalClient.is_configured()


def test_render_secret_file(tmp_path, monkeypatch):
    from disease_prediction.api.postgres import load_render_settings
    path = tmp_path / "medlens.env"
    path.write_text("SUPABASE_DB_HOST=pooler.test\nSUPABASE_DB_USER=file\nSUPABASE_DB_PASSWORD=abc$123\n")
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("SUPABASE_DB_USER", "dashboard")
    load_render_settings(path)
    assert connection_options()["host"] == "pooler.test"
    assert connection_options()["user"] == "dashboard"
    assert connection_options()["password"] == "abc$123"


@pytest.mark.parametrize("rows, error", [(2, None), (1, "incomplete")])
def test_readonly_database_check(monkeypatch, rows, error):
    from unittest.mock import MagicMock
    from disease_prediction.api import postgres
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = ("medlens", rows)
    monkeypatch.setenv("MEDLENS_SCHEMA", "medlens")
    monkeypatch.setattr(postgres, "connect_raw", lambda: conn)
    if error:
        with pytest.raises(DatabaseConfigError, match=error):
            postgres.check_database()
    else:
        postgres.check_database()
    conn.set_session.assert_called_once_with(readonly=True)
    conn.close.assert_called_once()
    conn.commit.assert_not_called()


@pytest.mark.parametrize("failure", ["UndefinedTable", "InsufficientPrivilege", "OperationalError"])
def test_database_failure_is_redacted(monkeypatch, failure):
    import psycopg2
    from disease_prediction.api import postgres
    def fail():
        raise getattr(psycopg2.errors, failure)("private-value")
    monkeypatch.setattr(postgres, "connect_raw", fail)
    with pytest.raises(DatabaseConfigError) as error:
        postgres.check_database()
    assert "private-value" not in str(error.value)


def test_readiness_is_unavailable_on_database_failure(monkeypatch):
    from disease_prediction.api import main
    monkeypatch.setattr(main.db, "test_sqlite", lambda: False)
    def fail():
        raise DatabaseConfigError("private-value")
    monkeypatch.setattr(main.db, "check_database", fail)
    result = main.readiness()
    assert result.status_code == 503
    assert b"private-value" not in result.body
