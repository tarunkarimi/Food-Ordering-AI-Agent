import pytest
from sqlalchemy.engine import make_url

from src.db.connection_url import (
    _validate_supabase_ca_certificate,
    normalize_database_url,
)


def test_supabase_postgres_url_requires_ssl_and_psycopg():
    normalized = make_url(normalize_database_url(
        "postgresql://test_user:test_password@aws-0.pooler.supabase.com:5432/postgres"
    ))

    assert normalized.drivername == "postgresql+psycopg"
    assert normalized.query["sslmode"] == "verify-full"
    assert normalized.query["sslrootcert"].endswith(
        "backend\\certs\\supabase-root-ca-2021.crt"
    )


def test_supabase_url_preserves_stricter_ssl_mode():
    normalized = make_url(normalize_database_url(
        "postgres://test_user:test_password@db.example.supabase.co/postgres?sslmode=verify-full"
    ))

    assert normalized.query["sslmode"] == "verify-full"
    assert normalized.query["sslrootcert"].endswith(
        "backend\\certs\\supabase-root-ca-2021.crt"
    )


def test_local_postgres_url_does_not_require_tls():
    normalized = make_url(normalize_database_url(
        "postgresql://test_user:test_password@localhost:5432/food_ordering_ci"
    ))

    assert normalized.drivername == "postgresql+psycopg"
    assert "sslmode" not in normalized.query


def test_supabase_url_does_not_allow_disabled_tls():
    normalized = make_url(normalize_database_url(
        "postgresql://test_user:test_password@aws-0.pooler.supabase.com/postgres?sslmode=disable"
    ))

    assert normalized.query["sslmode"] == "verify-full"


def test_reserved_raw_credential_characters_do_not_corrupt_hostname():
    normalized = make_url(normalize_database_url(
        "postgresql://food%40user:p@ss:word/path?query#fragment@db.example.supabase.co:5432/postgres?sslmode=verify-full"
    ))

    assert normalized.username == "food@user"
    assert normalized.password == "p@ss:word/path?query#fragment"
    assert normalized.host == "db.example.supabase.co"
    assert normalized.port == 5432
    assert normalized.database == "postgres"
    assert normalized.query["sslmode"] == "verify-full"


def test_percent_encoded_credentials_are_not_double_encoded():
    normalized = make_url(normalize_database_url(
        "postgresql://food%40user:p%40ss%3Aword%2Fpart%3Fquery%23fragment%25@db.example.supabase.co/postgres?sslmode=require"
    ))

    assert normalized.username == "food@user"
    assert normalized.password == "p@ss:word/part?query#fragment%"
    assert normalized.host == "db.example.supabase.co"
    assert normalized.query["sslmode"] == "verify-full"


def test_malformed_url_errors_do_not_echo_supplied_value():
    malformed = "postgresql://sensitive-user:sensitive-password@"

    try:
        normalize_database_url(malformed)
    except ValueError as exc:
        assert "sensitive-user" not in str(exc)
        assert "sensitive-password" not in str(exc)
        assert malformed not in str(exc)
    else:
        raise AssertionError("Malformed database URL should be rejected.")


def test_missing_supabase_ca_fails_closed(tmp_path):
    with pytest.raises(RuntimeError, match="missing or unreadable"):
        _validate_supabase_ca_certificate(tmp_path / "missing.crt")


def test_unverified_supabase_ca_fails_closed(tmp_path):
    invalid_certificate = tmp_path / "invalid.crt"
    invalid_certificate.write_text(
        "-----BEGIN CERTIFICATE-----\nAQID\n-----END CERTIFICATE-----\n",
        encoding="ascii",
    )

    with pytest.raises(RuntimeError, match="does not match the verified certificate"):
        _validate_supabase_ca_certificate(invalid_certificate)
