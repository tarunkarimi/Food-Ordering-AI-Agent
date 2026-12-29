"""Email/SMS verification-code delivery."""

import logging
import smtplib
import ssl
import urllib.parse
import urllib.request
from email.message import EmailMessage

from src.configs.config import config
from src.observability.logging import log_event
from src.services.local_otp_mailbox import store_local_otp


logger = logging.getLogger(__name__)


def _email_provider_configured() -> bool:
    return all((config.SMTP_HOST, config.SMTP_USERNAME, config.SMTP_PASSWORD))


def _sms_provider_configured() -> bool:
    return all(
        (
            config.TWILIO_ACCOUNT_SID,
            config.TWILIO_AUTH_TOKEN,
            config.TWILIO_FROM_NUMBER,
        )
    )


def _local_otp_delivery_allowed() -> bool:
    """Local mailbox delivery is opt-in and never available in production."""
    return (
        config.OTP_LOCAL_DELIVERY
        and config.APP_ENV in {"development", "test"}
    )


def _smtp_response_code(exc: Exception) -> int | None:
    """Return only numeric SMTP response codes; never expose server text or recipients."""
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        codes = {
            response[0]
            for response in exc.recipients.values()
            if isinstance(response, tuple)
            and response
            and isinstance(response[0], int)
        }
        return next(iter(codes)) if len(codes) == 1 else None

    code = getattr(exc, "smtp_code", None)
    return code if isinstance(code, int) else None


def _log_smtp_stage(stage: str, outcome: str, exc: Exception | None = None) -> None:
    """Emit stage metadata without destination, message, OTP, credentials, or response text."""
    fields = {"stage": stage, "outcome": outcome}
    if exc is not None:
        fields["error_type"] = type(exc).__name__
        response_code = _smtp_response_code(exc)
        if response_code is not None:
            fields["smtp_response_code"] = response_code

    log_event(
        logger,
        "smtp_delivery_failed" if outcome == "failed" else "smtp_delivery_stage",
        level=logging.WARNING if outcome == "failed" else logging.INFO,
        **fields,
    )


def validate_delivery_configuration(channel: str) -> None:
    """Fail before persisting signup state when its delivery channel is absent."""
    if channel == "email":
        if _email_provider_configured() or _local_otp_delivery_allowed():
            return
        raise RuntimeError(
            "SMTP is not configured. Set SMTP_HOST, SMTP_USERNAME and SMTP_PASSWORD."
        )
    if channel == "phone":
        if _sms_provider_configured() or _local_otp_delivery_allowed():
            return
        raise RuntimeError(
            "Twilio is not configured. Set TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and TWILIO_FROM_NUMBER."
        )
    raise ValueError("Unsupported OTP channel.")

def _send_email(destination: str, code: str, purpose: str) -> None:
    stage = "configuration"
    try:
        validate_delivery_configuration("email")
        host = config.SMTP_HOST
        port = config.SMTP_PORT
        username = config.SMTP_USERNAME
        password = config.SMTP_PASSWORD
        sender = config.SMTP_FROM or username

        stage = "message_preparation"
        subject = {
            "signup": "FoodAI verification code",
            "login": "FoodAI login code",
            "password_reset": "FoodAI password reset code",
        }.get(purpose, "FoodAI verification code")
        msg = EmailMessage()
        msg["From"] = sender
        msg["To"] = destination
        msg["Subject"] = subject
        msg.set_content(
            f"Your FoodAI verification code is {code}. It expires in 10 minutes. "
            "If you did not request this, ignore this email."
        )
    except Exception as exc:
        _log_smtp_stage(stage, "failed", exc)
        raise

    stage = "tls_context"
    try:
        context = ssl.create_default_context()
    except Exception as exc:
        _log_smtp_stage(stage, "failed", exc)
        raise

    server = None
    _log_smtp_stage("connection", "started")
    try:
        stage = "connection"
        try:
            # SMTP_SSL retains implicit TLS. Its constructor performs the TCP
            # connection and TLS handshake before returning.
            server = smtplib.SMTP_SSL(host, port, context=context, timeout=20)
        except ssl.SSLError as exc:
            _log_smtp_stage("tls", "failed", exc)
            raise
        except Exception as exc:
            _log_smtp_stage("connection", "failed", exc)
            raise

        _log_smtp_stage("connection", "succeeded")
        _log_smtp_stage("tls", "succeeded")

        stage = "ehlo"
        _log_smtp_stage(stage, "started")
        try:
            response_code, response_text = server.ehlo()
            if not 200 <= response_code < 300:
                raise smtplib.SMTPHeloError(response_code, response_text)
        except Exception as exc:
            _log_smtp_stage(stage, "failed", exc)
            raise
        _log_smtp_stage(stage, "succeeded")

        stage = "authentication"
        _log_smtp_stage(stage, "started")
        try:
            server.login(username, password)
        except Exception as exc:
            _log_smtp_stage(stage, "failed", exc)
            raise
        _log_smtp_stage(stage, "succeeded")

        stage = "submission"
        _log_smtp_stage(stage, "started")
        try:
            refused = server.send_message(msg)
            if refused:
                raise smtplib.SMTPRecipientsRefused(refused)
        except Exception as exc:
            _log_smtp_stage(stage, "failed", exc)
            raise
        _log_smtp_stage(stage, "succeeded")
    finally:
        if server is not None:
            try:
                server.quit()
            except Exception as exc:
                _log_smtp_stage(
                    "disconnect",
                    "failed",
                    exc,
                )
                # A QUIT failure after the server accepted DATA must not turn
                # an accepted message into a reported delivery failure.
                try:
                    server.close()
                except Exception as close_exc:
                    _log_smtp_stage("disconnect_close", "failed", close_exc)


def _send_sms(destination: str, code: str, purpose: str) -> None:
    validate_delivery_configuration("phone")
    sid = config.TWILIO_ACCOUNT_SID
    token = config.TWILIO_AUTH_TOKEN
    sender = config.TWILIO_FROM_NUMBER

    label = {
        "signup": "verification",
        "login": "login",
        "password_reset": "password reset",
    }.get(purpose, "verification")
    body = urllib.parse.urlencode({
        "To": destination,
        "From": sender,
        "Body": f"FoodAI {label} code: {code}. Expires in 10 minutes.",
    }).encode()
    request = urllib.request.Request(
        f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
        data=body,
        method="POST",
    )
    credentials = (f"{sid}:{token}").encode("ascii")
    import base64
    request.add_header("Authorization", "Basic " + base64.b64encode(credentials).decode("ascii"))
    request.add_header("Content-Type", "application/x-www-form-urlencoded")
    with urllib.request.urlopen(request, timeout=20) as response:
        if response.status >= 300:
            raise RuntimeError(f"Twilio delivery failed with HTTP {response.status}.")


def deliver_verification_code(*, channel: str, destination: str, code: str, purpose: str) -> None:
    """Deliver an OTP through configured providers or the local mailbox.

    Production always requires SMTP/Twilio. Local mailbox delivery requires an
    explicit OTP_LOCAL_DELIVERY opt-in under development/test and never logs the
    code. LOCAL_OTP_LOGGING remains a no-op for code values.
    """
    if channel not in {"email", "phone"}:
        raise ValueError("Unsupported OTP channel.")
    if not isinstance(destination, str) or not destination.strip():
        raise ValueError("A verification destination is required.")
    if not isinstance(code, str) or len(code) != 6 or not code.isdigit():
        raise ValueError("Verification code must contain six digits.")

    # Explicit local delivery wins over developer .env SMTP/Twilio so manual
    # testing never sends real messages without a separate authorized config.
    if _local_otp_delivery_allowed():
        store_local_otp(
            channel=channel,
            destination=destination,
            purpose=purpose,
            code=code,
        )
        log_event(
            logger,
            "otp_local_mailbox_stored",
            level=logging.INFO,
            channel=channel,
            purpose=purpose,
        )
        return

    if channel == "email":
        if _email_provider_configured():
            _send_email(destination, code, purpose)
            return
        validate_delivery_configuration("email")
        raise RuntimeError("Email OTP delivery is not configured.")

    if channel == "phone":
        if _sms_provider_configured():
            _send_sms(destination, code, purpose)
            return
        validate_delivery_configuration("phone")
        raise RuntimeError("SMS OTP delivery is not configured.")

    raise ValueError(f"Unsupported OTP channel: {channel}")
