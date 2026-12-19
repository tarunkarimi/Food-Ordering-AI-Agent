import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.db_test_safety import DatabaseSafetyConfigurationError


@pytest.fixture(autouse=True)
def prevent_real_otp_delivery(monkeypatch):
    """Keep synthetic tests from sending email or SMS by default."""
    try:
        from src.api.routes import auth
    except DatabaseSafetyConfigurationError:
        # Database-independent unit tests need not configure a real test DB.
        # Database-backed modules still fail closed when they import the DB.
        return

    monkeypatch.setattr(
        auth,
        "deliver_verification_code",
        lambda **_kwargs: None,
    )
    # Signup validates that a delivery channel is configured before writing
    # account state. These synthetic settings satisfy that preflight while
    # keeping all test delivery mocked above.
    from src.configs.config import config

    monkeypatch.setattr(config, "SMTP_HOST", "smtp.synthetic.invalid")
    monkeypatch.setattr(config, "SMTP_PORT", 465)
    monkeypatch.setattr(config, "SMTP_USERNAME", "synthetic-user")
    monkeypatch.setattr(config, "SMTP_PASSWORD", "synthetic-password")
    monkeypatch.setattr(config, "SMTP_FROM", "noreply@example.test")
    monkeypatch.setattr(config, "TWILIO_ACCOUNT_SID", "ACsynthetic-test-account")
    monkeypatch.setattr(config, "TWILIO_AUTH_TOKEN", "synthetic-test-token")
    monkeypatch.setattr(config, "TWILIO_FROM_NUMBER", "+15555550100")
