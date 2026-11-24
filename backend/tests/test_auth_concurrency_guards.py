"""Database-independent checks for authentication row-lock requirements."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

from src.api.routes import auth


class StatementCapture:
    def __init__(self, values):
        self.values = iter(values)
        self.statements = []

    def scalar(self, statement):
        self.statements.append(statement)
        return next(self.values)

    def commit(self):
        pass


def _compiled_postgresql(statement):
    return str(statement.compile(dialect=postgresql.dialect())).upper()


def test_password_login_locks_user_before_throttle_mutation(monkeypatch):
    user = SimpleNamespace(
        id=42,
        email="lock@example.com",
        phone=None,
        email_verified=True,
        phone_verified=False,
        is_active=True,
        password_hash="unused",
    )
    db = StatementCapture([user, user])
    monkeypatch.setattr(auth, "is_login_locked", lambda *_a, **_k: False)
    monkeypatch.setattr(auth, "verify_password", lambda *_a, **_k: False)
    monkeypatch.setattr(auth, "record_failed_login", lambda *_a, **_k: False)

    with pytest.raises(HTTPException) as raised:
        auth.login(
            auth.LoginRequest(email="lock@example.com", password="wrong"),
            db,
        )

    assert raised.value.status_code == 401
    assert len(db.statements) == 2
    assert "FOR UPDATE" in _compiled_postgresql(db.statements[1])


def test_signup_otp_attempt_update_locks_user_and_challenge(monkeypatch):
    user = SimpleNamespace(id=51, is_active=True)
    challenge = SimpleNamespace(
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        attempts=0,
        code_hash="hashed",
        verified_at=None,
    )
    db = StatementCapture([user, challenge])
    monkeypatch.setattr(auth, "verify_otp", lambda *_a, **_k: False)

    with pytest.raises(HTTPException) as raised:
        auth.verify_verification_code(
            auth.VerifyOTPRequest(
                user_id=user.id,
                channel="email",
                purpose="signup",
                code="000000",
            ),
            db,
        )

    assert raised.value.status_code == 400
    assert len(db.statements) == 2
    assert all("FOR UPDATE" in _compiled_postgresql(stmt) for stmt in db.statements)
    assert challenge.attempts == 1
