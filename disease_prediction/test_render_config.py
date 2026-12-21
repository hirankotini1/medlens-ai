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
