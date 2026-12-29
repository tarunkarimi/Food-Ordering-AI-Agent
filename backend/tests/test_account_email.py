import pytest

from src.security.account_email import normalize_account_email


def test_normalize_account_email_allows_example_test_outside_production(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    assert (
        normalize_account_email("Manual-Customer@example.test")
        == "manual-customer@example.test"
    )


def test_normalize_account_email_rejects_example_test_in_production(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(ValueError, match="special-use|reserved"):
        normalize_account_email("manual-customer@example.test")


def test_normalize_account_email_accepts_ordinary_domains(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    assert normalize_account_email("Customer@Example.com") == "customer@example.com"
