from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select

from src.api.routes import auth
from src.db.database import SessionLocal
from src.db.models import User, UserVerificationCode
from src.main import app


client = TestClient(app)
OLD_PASSWORD = "StrongPassword123!"
NEW_PASSWORD = "NewStrongPassword456!"
OTP = "123456"


def _create_verified_user() -> tuple[int, str]:
    email = f"reset-regression-{uuid4().hex}@example.com"
    response = client.post(
        "/api/auth/signup",
        json={"email": email, "password": OLD_PASSWORD},
    )
    assert response.status_code == 201
    user_id = response.json()["id"]

    with SessionLocal() as db:
        user = db.get(User, user_id)
        assert user is not None
        user.email_verified = True
        db.commit()

    return user_id, email


def _request_reset(monkeypatch, email: str):
    monkeypatch.setattr(auth, "generate_otp", lambda: OTP)
    monkeypatch.setattr(auth, "deliver_verification_code", lambda **kwargs: None)

    response = client.post(
        "/api/auth/password-reset/request",
        json={"email": email},
    )
    assert response.status_code == 202
    return response


def _get_reset_code(user_id: int):
    with SessionLocal() as db:
        return db.scalar(
            select(UserVerificationCode)
            .where(
                UserVerificationCode.user_id == user_id,
                UserVerificationCode.channel == "email",
                UserVerificationCode.purpose == "password_reset",
            )
            .order_by(UserVerificationCode.id.desc())
        )


def test_correct_otp_succeeds_at_attempt_limit_boundary(monkeypatch):
    user_id, email = _create_verified_user()
    _request_reset(monkeypatch, email)

    with SessionLocal() as db:
        code = db.scalar(
            select(UserVerificationCode)
            .where(
                UserVerificationCode.user_id == user_id,
                UserVerificationCode.purpose == "password_reset",
            )
            .order_by(UserVerificationCode.id.desc())
        )
        assert code is not None
        code.attempts = auth.MAX_OTP_ATTEMPTS - 1
        db.commit()

    verified = client.post(
        "/api/auth/password-reset/verify",
        json={"email": email, "code": OTP},
    )
    assert verified.status_code == 200
    assert verified.json()["verified"] is True

    code = _get_reset_code(user_id)
    assert code is not None
    assert code.attempts == auth.MAX_OTP_ATTEMPTS - 1

    completed = client.post(
        "/api/auth/password-reset/complete",
        json={
            "email": email,
            "code": OTP,
            "new_password": NEW_PASSWORD,
        },
    )
    assert completed.status_code == 200

    code = _get_reset_code(user_id)
    assert code is not None
    assert code.verified_at is not None


def test_incorrect_password_reset_otp_increments_attempts(monkeypatch):
    user_id, email = _create_verified_user()
    _request_reset(monkeypatch, email)

    response = client.post(
        "/api/auth/password-reset/verify",
        json={"email": email, "code": "999999"},
    )
    assert response.status_code == 400
    assert "attempt(s) remaining" in response.json()["detail"]

    code = _get_reset_code(user_id)
    assert code is not None
    assert code.attempts == 1
    assert code.verified_at is None


def test_delivery_failure_invalidates_password_reset_otp(monkeypatch):
    user_id, email = _create_verified_user()
    monkeypatch.setattr(auth, "generate_otp", lambda: OTP)

    def fail_delivery(**kwargs):
        raise RuntimeError("Simulated provider failure")

    monkeypatch.setattr(auth, "deliver_verification_code", fail_delivery)

    response = client.post(
        "/api/auth/password-reset/request",
        json={"email": email},
    )
    assert response.status_code == 503

    code = _get_reset_code(user_id)
    assert code is not None
    assert code.verified_at is not None

    verify_response = client.post(
        "/api/auth/password-reset/verify",
        json={"email": email, "code": OTP},
    )
    assert verify_response.status_code == 400
    assert verify_response.json()["detail"] == "No active password-reset code found."


def test_password_reset_revokes_existing_sessions(monkeypatch):
    user_id, email = _create_verified_user()

    login = client.post(
        "/api/auth/login",
        json={"email": email, "password": OLD_PASSWORD},
    )
    assert login.status_code == 200
    old_token = login.json()["access_token"]

    _request_reset(monkeypatch, email)

    completed = client.post(
        "/api/auth/password-reset/complete",
        json={
            "email": email,
            "code": OTP,
            "new_password": NEW_PASSWORD,
        },
    )
    assert completed.status_code == 200

    old_session_response = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {old_token}"},
    )
    assert old_session_response.status_code == 401

    old_password_login = client.post(
        "/api/auth/login",
        json={"email": email, "password": OLD_PASSWORD},
    )
    assert old_password_login.status_code == 401

    new_password_login = client.post(
        "/api/auth/login",
        json={"email": email, "password": NEW_PASSWORD},
    )
    assert new_password_login.status_code == 200
    assert new_password_login.json()["user"]["id"] == user_id
