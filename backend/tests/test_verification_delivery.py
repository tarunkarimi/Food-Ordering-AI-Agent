from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from fastapi import HTTPException

from src.api.routes import auth
from src.configs.config import config
from src.services.verification import deliver_verification_code


@pytest.fixture(autouse=True)
def disable_real_delivery(monkeypatch):
    monkeypatch.setattr(config, "LOCAL_OTP_LOGGING", False)
    for name in (
        "SMTP_HOST",
        "SMTP_PORT",
        "SMTP_USERNAME",
        "SMTP_PASSWORD",
        "SMTP_FROM",
        "TWILIO_ACCOUNT_SID",
        "TWILIO_AUTH_TOKEN",
        "TWILIO_FROM_NUMBER",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("OTP_DEV_FALLBACK", raising=False)
    monkeypatch.delenv("LOCAL_OTP_LOGGING", raising=False)


@pytest.mark.parametrize("channel", ["email", "phone"])
def test_otp_is_not_logged_without_explicit_local_opt_in(channel, capsys):
    with pytest.raises(RuntimeError, match="not configured"):
        deliver_verification_code(
            channel=channel,
            destination="synthetic@example.test" if channel == "email" else "+15555550123",
            code="654321",
            purpose="signup",
        )

    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("channel", ["email", "phone"])
def test_local_otp_opt_in_never_logs_the_code(channel, monkeypatch, capsys):
    monkeypatch.setenv("LOCAL_OTP_LOGGING", "true")
    with pytest.raises(RuntimeError, match="never written to logs"):
        deliver_verification_code(
            channel=channel,
            destination="synthetic@example.test" if channel == "email" else "+15555550123",
            code="654321",
            purpose="signup",
        )
    assert "654321" not in capsys.readouterr().out


@pytest.mark.parametrize(
    ("channel", "destination", "code"),
    [
        ("fax", "synthetic@example.test", "654321"),
        ("email", "", "654321"),
        ("phone", "+15555550123", "123"),
        ("email", "synthetic@example.test", "12x456"),
    ],
)
def test_invalid_delivery_input_is_rejected(channel, destination, code):
    with pytest.raises(ValueError):
        deliver_verification_code(
            channel=channel,
            destination=destination,
            code=code,
            purpose="signup",
        )


def test_auth_delivery_failure_expires_code_and_returns_safe_error(caplog):
    verification_code = SimpleNamespace(verified_at=None)
    db = Mock()

    with patch.object(
        auth,
        "deliver_verification_code",
        side_effect=RuntimeError("synthetic provider detail"),
    ):
        with pytest.raises(HTTPException) as raised:
            auth._deliver_otp_or_expire(
                db,
                verification_code=verification_code,
                user_id=424242,
                channel="email",
                destination="synthetic@example.test",
                code="654321",
                purpose="signup",
            )

    assert raised.value.status_code == 503
    assert raised.value.detail == "Unable to deliver verification code. Please try again."
    assert verification_code.verified_at is not None
    db.commit.assert_called_once()
    assert "synthetic provider detail" not in caplog.text
