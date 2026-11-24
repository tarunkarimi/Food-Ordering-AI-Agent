"""Email/SMS verification-code delivery."""

import os
import smtplib
import ssl
import urllib.parse
import urllib.request
from email.message import EmailMessage

def _send_email(destination: str, code: str, purpose: str) -> None:
    host = os.getenv("SMTP_HOST")
    port = int(os.getenv("SMTP_PORT", "465"))
    username = os.getenv("SMTP_USERNAME")
    password = os.getenv("SMTP_PASSWORD")
    sender = os.getenv("SMTP_FROM") or username
    if not all([host, username, password, sender]):
        raise RuntimeError("SMTP is not configured. Set SMTP_HOST, SMTP_PORT, SMTP_USERNAME, SMTP_PASSWORD and SMTP_FROM.")

    subject = {
        "signup": "FoodAI verification code",
        "login": "FoodAI login code",
        "password_reset": "FoodAI password reset code",
    }.get(purpose, "FoodAI verification code")
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = destination
    msg["Subject"] = subject
    msg.set_content(f"Your FoodAI verification code is {code}. It expires in 10 minutes. If you did not request this, ignore this email.")

    context = ssl.create_default_context()
    with smtplib.SMTP_SSL(host, port, context=context, timeout=20) as server:
        server.login(username, password)
        server.send_message(msg)


def _send_sms(destination: str, code: str, purpose: str) -> None:
    sid = os.getenv("TWILIO_ACCOUNT_SID")
    token = os.getenv("TWILIO_AUTH_TOKEN")
    sender = os.getenv("TWILIO_FROM_NUMBER")
    if not all([sid, token, sender]):
        raise RuntimeError("Twilio is not configured. Set TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and TWILIO_FROM_NUMBER.")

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
    """Deliver an OTP; local logging requires explicit opt-in."""
    if channel not in {"email", "phone"}:
        raise ValueError("Unsupported OTP channel.")
    if not isinstance(destination, str) or not destination.strip():
        raise ValueError("A verification destination is required.")
    if not isinstance(code, str) or len(code) != 6 or not code.isdigit():
        raise ValueError("Verification code must contain six digits.")

    if channel == "email":
        if os.getenv("SMTP_HOST"):
            _send_email(destination, code, purpose)
        else:
            raise RuntimeError("Email OTP delivery is not configured; OTP codes are never written to logs.")
        return

    if channel == "phone":
        if os.getenv("TWILIO_ACCOUNT_SID"):
            _send_sms(destination, code, purpose)
        else:
            raise RuntimeError("SMS OTP delivery is not configured; OTP codes are never written to logs.")
        return

    raise ValueError(f"Unsupported OTP channel: {channel}")
