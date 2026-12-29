import base64
import logging
import smtplib
import ssl
import urllib.parse
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from fastapi import HTTPException

from src.api.routes import auth
from src.api.routes.auth import SignupRequest
from src.configs.config import config
from src.db.models import User, UserVerificationCode
from src.services.local_otp_mailbox import peek_local_otp
from src.services.verification import deliver_verification_code


@pytest.fixture(autouse=True)
def disable_real_delivery(monkeypatch):
    monkeypatch.setattr(config, "LOCAL_OTP_LOGGING", False)
    monkeypatch.setattr(config, "OTP_LOCAL_DELIVERY", False)
    monkeypatch.setattr(config, "APP_ENV", "development")
    for name in (
        "SMTP_HOST",
        "SMTP_USERNAME",
        "SMTP_PASSWORD",
        "SMTP_FROM",
        "TWILIO_ACCOUNT_SID",
        "TWILIO_AUTH_TOKEN",
        "TWILIO_FROM_NUMBER",
    ):
        monkeypatch.setattr(config, name, None)
    monkeypatch.setattr(config, "SMTP_PORT", 465)
    monkeypatch.delenv("OTP_DEV_FALLBACK", raising=False)
    monkeypatch.delenv("LOCAL_OTP_LOGGING", raising=False)
    monkeypatch.delenv("OTP_LOCAL_DELIVERY", raising=False)
    from src.services.local_otp_mailbox import clear_local_otp_mailbox

    clear_local_otp_mailbox()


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
    with pytest.raises(RuntimeError, match="not configured"):
        deliver_verification_code(
            channel=channel,
            destination="synthetic@example.test" if channel == "email" else "+15555550123",
            code="654321",
            purpose="signup",
        )
    captured = capsys.readouterr()
    assert "654321" not in captured.out
    assert "654321" not in captured.err


@pytest.mark.parametrize(
    ("channel", "destination"),
    [
        ("email", "synthetic@example.test"),
        ("phone", "+15555550123"),
    ],
)
def test_local_otp_mailbox_stores_code_without_logging(
    channel, destination, monkeypatch, capsys, caplog
):
    import logging

    caplog.set_level(logging.INFO)
    monkeypatch.setattr(config, "OTP_LOCAL_DELIVERY", True)
    monkeypatch.setattr(config, "APP_ENV", "development")
    deliver_verification_code(
        channel=channel,
        destination=destination,
        code="654321",
        purpose="signup",
    )
    stored = peek_local_otp(channel=channel, destination=destination)
    assert stored is not None
    assert stored.code == "654321"
    assert stored.purpose == "signup"
    captured = capsys.readouterr()
    assert "654321" not in captured.out
    assert "654321" not in captured.err
    assert "654321" not in caplog.text
    assert "otp_local_mailbox_stored" in caplog.text


def test_local_otp_mailbox_disabled_in_production_env(monkeypatch):
    monkeypatch.setattr(config, "OTP_LOCAL_DELIVERY", True)
    monkeypatch.setattr(config, "APP_ENV", "production")
    with pytest.raises(RuntimeError, match="not configured"):
        deliver_verification_code(
            channel="email",
            destination="synthetic@example.test",
            code="654321",
            purpose="signup",
        )
    assert peek_local_otp(channel="email", destination="synthetic@example.test") is None


def test_local_otp_delivery_is_preferred_over_configured_smtp(monkeypatch):
    monkeypatch.setattr(config, "OTP_LOCAL_DELIVERY", True)
    monkeypatch.setattr(config, "APP_ENV", "development")
    _configure_synthetic_smtp(monkeypatch)
    server = Mock()
    server.ehlo.return_value = (250, b"synthetic greeting")
    server.send_message.return_value = {}

    with patch("src.services.verification.smtplib.SMTP_SSL", return_value=server):
        deliver_verification_code(
            channel="email",
            destination="customer@example.test",
            code="123456",
            purpose="signup",
        )

    server.send_message.assert_not_called()
    stored = peek_local_otp(channel="email", destination="customer@example.test")
    assert stored is not None
    assert stored.code == "123456"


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


def test_signup_missing_smtp_fails_before_database_write(caplog):
    db = Mock()
    db.scalar.return_value = None

    with pytest.raises(HTTPException) as raised:
        auth.signup(
            SignupRequest(email="retry@example.com", password="StrongPassword123!"),
            db=db,
        )

    assert raised.value.status_code == 503
    db.add.assert_not_called()
    db.commit.assert_not_called()
    assert '"stage":"configuration"' in caplog.text
    assert '"error_type":"RuntimeError"' in caplog.text
    assert "retry@example.com" not in caplog.text


def _configure_synthetic_smtp(monkeypatch):
    monkeypatch.setattr(config, "SMTP_HOST", "smtp.synthetic.invalid")
    monkeypatch.setattr(config, "SMTP_USERNAME", "synthetic-user")
    monkeypatch.setattr(config, "SMTP_PASSWORD", "synthetic-password")
    monkeypatch.setattr(config, "SMTP_FROM", "noreply@example.test")


def test_signup_smtp_failure_rolls_back_new_account_and_challenge(monkeypatch):
    _configure_synthetic_smtp(monkeypatch)
    db = Mock()
    db.scalar.return_value = None

    def flush_assigns_user_id():
        added = db.add.call_args.args[0]
        if isinstance(added, User):
            added.id = 424242

    db.flush.side_effect = flush_assigns_user_id
    monkeypatch.setattr(
        auth,
        "deliver_verification_code",
        Mock(side_effect=RuntimeError("synthetic SMTP rejection")),
    )

    with pytest.raises(HTTPException) as raised:
        auth.signup(
            SignupRequest(email="retry@example.com", password="StrongPassword123!"),
            db=db,
        )

    assert raised.value.status_code == 503
    created = [call.args[0] for call in db.add.call_args_list]
    assert len(created) == 2
    assert isinstance(created[0], User)
    assert isinstance(created[1], UserVerificationCode)
    db.commit.assert_not_called()
    db.delete.assert_not_called()
    db.rollback.assert_called_once()


def test_signup_rollback_failure_is_recorded_without_sensitive_values(
    monkeypatch, caplog
):
    _configure_synthetic_smtp(monkeypatch)
    db = Mock()
    db.scalar.return_value = None
    db.flush.side_effect = lambda: setattr(db.add.call_args.args[0], "id", 424242)
    db.rollback.side_effect = RuntimeError(
        "database error mentions private@example.test and synthetic-password"
    )
    monkeypatch.setattr(
        auth,
        "deliver_verification_code",
        Mock(side_effect=RuntimeError("synthetic provider failure")),
    )

    with pytest.raises(HTTPException) as raised:
        auth.signup(
            SignupRequest(email="retry@example.com", password="StrongPassword123!"),
            db=db,
        )

    assert raised.value.status_code == 500
    assert '"event":"signup_rollback_failed"' in caplog.text
    assert '"error_type":"RuntimeError"' in caplog.text
    assert "private@example.test" not in caplog.text
    assert "synthetic-password" not in caplog.text


def test_signup_commits_only_after_mocked_delivery(monkeypatch):
    _configure_synthetic_smtp(monkeypatch)
    db = Mock()
    db.scalar.return_value = None
    steps = []

    def flush_assigns_user_id():
        steps.append("flush")
        added = db.add.call_args.args[0]
        if isinstance(added, User):
            added.id = 424242

    db.flush.side_effect = flush_assigns_user_id
    db.commit.side_effect = lambda: steps.append("commit")

    def delivered(**_kwargs):
        steps.append("delivery")

    with patch.object(auth, "deliver_verification_code", side_effect=delivered):
        response = auth.signup(
            SignupRequest(email="retry@example.com", password="StrongPassword123!"),
            db=db,
        )

    assert response.email_verified is False
    assert steps == ["flush", "flush", "delivery", "commit"]


def test_email_delivery_uses_tls_and_sends_message_without_network(
    monkeypatch, caplog
):
    caplog.set_level(logging.INFO)
    _configure_synthetic_smtp(monkeypatch)
    monkeypatch.setattr(config, "SMTP_PORT", 465)
    server = Mock()
    server.ehlo.return_value = (250, b"synthetic greeting")
    server.send_message.return_value = {}

    with patch("src.services.verification.smtplib.SMTP_SSL", return_value=server) as smtp_ssl:
        deliver_verification_code(
            channel="email",
            destination="customer@example.test",
            code="123456",
            purpose="signup",
        )

    smtp_ssl.assert_called_once()
    assert smtp_ssl.call_args.args == ("smtp.synthetic.invalid", 465)
    assert smtp_ssl.call_args.kwargs["timeout"] == 20
    assert smtp_ssl.call_args.kwargs["context"].verify_mode == ssl.CERT_REQUIRED
    assert smtp_ssl.call_args.kwargs["context"].check_hostname is True
    server.ehlo.assert_called_once()
    server.login.assert_called_once_with("synthetic-user", "synthetic-password")
    message = server.send_message.call_args.args[0]
    assert message["To"] == "customer@example.test"
    assert "123456" in message.get_content()
    server.quit.assert_called_once()
    for stage, outcome in (
        ("connection", "started"),
        ("connection", "succeeded"),
        ("tls", "succeeded"),
        ("ehlo", "succeeded"),
        ("authentication", "succeeded"),
        ("submission", "started"),
        ("submission", "succeeded"),
    ):
        assert f'"stage":"{stage}","outcome":"{outcome}"' in caplog.text
    assert "customer@example.test" not in caplog.text
    assert "123456" not in caplog.text
    assert "synthetic-password" not in caplog.text


def test_smtp_tls_context_failure_is_logged_without_sensitive_data(
    monkeypatch, caplog
):
    _configure_synthetic_smtp(monkeypatch)
    with patch(
        "src.services.verification.ssl.create_default_context",
        side_effect=ssl.SSLError("private@example.test OTP 481516"),
    ), pytest.raises(ssl.SSLError):
        deliver_verification_code(
            channel="email",
            destination="private@example.test",
            code="481516",
            purpose="signup",
        )

    assert '"stage":"tls_context"' in caplog.text
    assert '"error_type":"SSLError"' in caplog.text
    assert "private@example.test" not in caplog.text
    assert "481516" not in caplog.text


def test_message_preparation_failure_is_logged_without_sensitive_data(
    monkeypatch, caplog
):
    _configure_synthetic_smtp(monkeypatch)
    monkeypatch.setattr(config, "SMTP_FROM", "invalid\nsender@example.test")
    with patch("src.services.verification.smtplib.SMTP_SSL") as smtp_ssl:
        with pytest.raises(ValueError):
            deliver_verification_code(
                channel="email",
                destination="private@example.test",
                code="481516",
                purpose="signup",
            )

    smtp_ssl.assert_not_called()
    assert '"stage":"message_preparation"' in caplog.text
    assert '"error_type":"ValueError"' in caplog.text
    assert "private@example.test" not in caplog.text
    assert "481516" not in caplog.text


@pytest.mark.parametrize(
    ("failure_stage", "failure"),
    [
        ("connection", OSError("private@example.test OTP 481516 synthetic-password")),
        ("tls", ssl.SSLError("private@example.test OTP 481516 synthetic-password")),
        ("ehlo", smtplib.SMTPHeloError(421, b"private@example.test")),
        ("authentication", smtplib.SMTPAuthenticationError(535, b"synthetic-password")),
        ("submission", smtplib.SMTPDataError(554, b"OTP 481516 private@example.test")),
    ],
)
def test_smtp_failure_stages_are_logged_without_sensitive_data(
    monkeypatch, caplog, failure_stage, failure
):
    _configure_synthetic_smtp(monkeypatch)
    server = Mock()
    server.ehlo.return_value = (250, b"synthetic greeting")
    server.send_message.return_value = {}

    if failure_stage in {"connection", "tls"}:
        smtp_ssl = patch(
            "src.services.verification.smtplib.SMTP_SSL",
            side_effect=failure,
        )
    else:
        if failure_stage == "ehlo":
            server.ehlo.side_effect = failure
        elif failure_stage == "authentication":
            server.login.side_effect = failure
        else:
            server.send_message.side_effect = failure
        smtp_ssl = patch(
            "src.services.verification.smtplib.SMTP_SSL",
            return_value=server,
        )

    with smtp_ssl, pytest.raises(type(failure)):
        deliver_verification_code(
            channel="email",
            destination="private@example.test",
            code="481516",
            purpose="signup",
        )

    assert f'"stage":"{failure_stage}"' in caplog.text
    assert '"outcome":"failed"' in caplog.text
    assert f'"error_type":"{type(failure).__name__}"' in caplog.text
    if isinstance(failure, smtplib.SMTPResponseException):
        assert f'"smtp_response_code":{failure.smtp_code}' in caplog.text
    assert "private@example.test" not in caplog.text
    assert "481516" not in caplog.text
    assert "synthetic-password" not in caplog.text
    if failure_stage in {"connection", "tls", "ehlo", "authentication"}:
        server.send_message.assert_not_called()


def test_smtp_recipient_refusal_logs_only_numeric_code(monkeypatch, caplog):
    _configure_synthetic_smtp(monkeypatch)
    server = Mock()
    server.ehlo.return_value = (250, b"synthetic greeting")
    server.send_message.side_effect = smtplib.SMTPRecipientsRefused(
        {"private@example.test": (550, b"private@example.test refused")}
    )

    with patch("src.services.verification.smtplib.SMTP_SSL", return_value=server):
        with pytest.raises(smtplib.SMTPRecipientsRefused):
            deliver_verification_code(
                channel="email",
                destination="private@example.test",
                code="481516",
                purpose="signup",
            )

    assert '"stage":"submission"' in caplog.text
    assert '"smtp_response_code":550' in caplog.text
    assert "private@example.test" not in caplog.text
    assert "private@example.test refused" not in caplog.text
    assert "481516" not in caplog.text


def test_smtp_quit_failure_does_not_undo_accepted_submission(monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    _configure_synthetic_smtp(monkeypatch)
    server = Mock()
    server.ehlo.return_value = (250, b"synthetic greeting")
    server.send_message.return_value = {}
    server.quit.side_effect = smtplib.SMTPServerDisconnected("synthetic disconnect")

    with patch("src.services.verification.smtplib.SMTP_SSL", return_value=server):
        deliver_verification_code(
            channel="email",
            destination="private@example.test",
            code="481516",
            purpose="signup",
        )

    assert '"stage":"submission","outcome":"succeeded"' in caplog.text
    assert '"stage":"disconnect","outcome":"failed"' in caplog.text
    assert "private@example.test" not in caplog.text
    assert "481516" not in caplog.text


def test_sms_delivery_uses_mocked_twilio_https_request(monkeypatch):
    monkeypatch.setattr(config, "TWILIO_ACCOUNT_SID", "ACsynthetic-test-account")
    monkeypatch.setattr(config, "TWILIO_AUTH_TOKEN", "synthetic-test-token")
    monkeypatch.setattr(config, "TWILIO_FROM_NUMBER", "+15555550100")
    response = Mock(status=201)
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)

    with patch(
        "src.services.verification.urllib.request.urlopen",
        return_value=response,
    ) as urlopen:
        deliver_verification_code(
            channel="phone",
            destination="+15555550123",
            code="654321",
            purpose="login",
        )

    urlopen.assert_called_once()
    request = urlopen.call_args.args[0]
    assert request.full_url.endswith(
        "/Accounts/ACsynthetic-test-account/Messages.json"
    )
    assert urlopen.call_args.kwargs["timeout"] == 20
    authorization = request.headers["Authorization"]
    assert base64.b64decode(authorization.removeprefix("Basic ")).decode() == (
        "ACsynthetic-test-account:synthetic-test-token"
    )
    body = urllib.parse.parse_qs(request.data.decode())
    assert body["To"] == ["+15555550123"]
    assert body["From"] == ["+15555550100"]
    assert "654321" in body["Body"][0]
