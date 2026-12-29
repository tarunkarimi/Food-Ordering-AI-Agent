"""Authentication routes."""

import logging
from datetime import datetime, timedelta, timezone

import phonenumbers
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import (
    BaseModel,
    Field,
    model_validator,
)
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from src.db.database import get_db
from src.db.models import User, UserSession, UserVerificationCode
from src.security.account_email import AccountEmail
from src.security.otp import generate_otp, hash_otp, verify_otp
from src.security.passwords import DUMMY_PASSWORD_HASH, hash_password, verify_password
from src.security.otp_policy import (
    OTPRateLimitError,
    enforce_otp_request_limits,
)
from src.security.password_policy import validate_password
from src.security.jwt import create_access_token
from src.services.operations import active_roles_for_user
from src.api.dependencies import get_current_session, get_current_user
from src.services.sessions import create_user_session, revoke_session
from src.services.login_throttle import (
    is_login_locked,
    record_failed_login,
    reset_login_failures,
)
from src.services.verification import deliver_verification_code, validate_delivery_configuration
from src.observability.logging import log_event


logger = logging.getLogger(__name__)

router = APIRouter()

OTP_EXPIRY_MINUTES = 10
MAX_OTP_ATTEMPTS = 5


def _lock_user_for_update(db: Session, user_id: int) -> User | None:
    """Serialize security-sensitive operations for one user account."""
    return db.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def normalize_email(email: str) -> str:
    """Normalize an email address."""
    return email.strip().lower()


def normalize_phone(phone: str) -> str:
    """Normalize a phone number to E.164 format."""
    value = phone.strip()

    if not value:
        raise ValueError("Phone number cannot be empty.")

    try:
        parsed = phonenumbers.parse(value, None)
    except phonenumbers.NumberParseException as exc:
        raise ValueError("Invalid phone number.") from exc

    if not phonenumbers.is_valid_number(parsed):
        raise ValueError("Invalid phone number.")

    return phonenumbers.format_number(
        parsed,
        phonenumbers.PhoneNumberFormat.E164,
    )


def _deliver_otp_or_expire(
    db: Session,
    *,
    verification_code: UserVerificationCode,
    channel: str,
    destination: str,
    code: str,
    purpose: str,
    commit_failed_challenge: bool = True,
) -> None:
    """Keep a failed challenge unusable, or leave rollback to signup's transaction."""
    try:
        deliver_verification_code(
            channel=channel,
            destination=destination,
            code=code,
            purpose=purpose,
        )
    except Exception as exc:
        if commit_failed_challenge:
            verification_code.verified_at = datetime.now(timezone.utc)
            try:
                db.commit()
            except Exception as commit_exc:
                try:
                    db.rollback()
                except Exception as rollback_exc:
                    log_event(
                        logger,
                        "otp_failure_marker_rollback_failed",
                        level=logging.ERROR,
                        error_type=type(rollback_exc).__name__,
                    )
                log_event(
                    logger,
                    "otp_failure_marker_commit_failed",
                    level=logging.ERROR,
                    purpose=purpose,
                    error_type=type(commit_exc).__name__,
                )
        log_event(
            logger,
            "otp_delivery_failed",
            level=logging.WARNING,
            channel=channel,
            purpose=purpose,
            error_type=type(exc).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to deliver verification code. Please try again.",
        ) from exc


def _rollback_signup_transaction(db: Session, *, stage: str) -> bool:
    """Roll back uncommitted signup rows and record rollback failures safely."""
    try:
        db.rollback()
    except Exception as exc:
        log_event(
            logger,
            "signup_rollback_failed",
            level=logging.ERROR,
            stage=stage,
            error_type=type(exc).__name__,
        )
        return False
    return True


class SignupRequest(BaseModel):
    """Signup request."""

    email: AccountEmail | None = None

    phone: str | None = Field(
        default=None,
        min_length=7,
        max_length=32,
    )

    password: str = Field(
        ...,
        min_length=12,
        max_length=128,
    )

    @model_validator(mode="after")
    def validate_identity(self) -> "SignupRequest":
        if self.email is None and not self.phone:
            raise ValueError("Either email or phone is required.")

        if self.email is not None and self.phone:
            raise ValueError("Provide either email or phone, not both.")

        return self


class SignupResponse(BaseModel):
    """Signup response."""

    id: int
    email: AccountEmail | None
    phone: str | None
    email_verified: bool
    phone_verified: bool
    is_active: bool


class LoginRequest(BaseModel):
    """Password login request."""

    email: AccountEmail | None = None

    phone: str | None = Field(
        default=None,
        min_length=7,
        max_length=32,
    )

    password: str = Field(
        ...,
        min_length=1,
        max_length=128,
    )

    @model_validator(mode="after")
    def validate_identity(self) -> "LoginRequest":
        if self.email is None and not self.phone:
            raise ValueError("Either email or phone is required.")

        if self.email is not None and self.phone:
            raise ValueError("Provide either email or phone, not both.")

        return self


class AuthUserResponse(BaseModel):
    """Authenticated user information."""

    id: int
    email: AccountEmail | None
    phone: str | None
    email_verified: bool
    phone_verified: bool
    is_active: bool
    roles: list[dict[str, str | None]] = Field(default_factory=list)


class LoginResponse(BaseModel):
    """Password login response."""

    access_token: str
    token_type: str
    user: AuthUserResponse


class VerifyLoginOTPResponse(BaseModel):
    """Successful OTP login response."""

    access_token: str
    token_type: str
    user: AuthUserResponse


class LoginOTPRequest(BaseModel):
    """Request to generate a login OTP."""

    email: AccountEmail | None = None

    phone: str | None = Field(
        default=None,
        min_length=7,
        max_length=32,
    )

    @model_validator(mode="after")
    def validate_identity(self) -> "LoginOTPRequest":
        if self.email is None and not self.phone:
            raise ValueError("Either email or phone is required.")

        if self.email is not None and self.phone:
            raise ValueError("Provide either email or phone, not both.")

        return self


class LoginOTPResponse(BaseModel):
    """Login OTP request response."""

    message: str


class VerifyLoginOTPRequest(BaseModel):
    """Verify a login OTP."""

    email: AccountEmail | None = None

    phone: str | None = Field(
        default=None,
        min_length=7,
        max_length=32,
    )

    code: str = Field(
        ...,
        min_length=6,
        max_length=6,
        pattern=r"^\d{6}$",
    )

    @model_validator(mode="after")
    def validate_identity(self) -> "VerifyLoginOTPRequest":
        if self.email is None and not self.phone:
            raise ValueError("Either email or phone is required.")

        if self.email is not None and self.phone:
            raise ValueError("Provide either email or phone, not both.")

        return self

class PasswordResetRequest(BaseModel):
    """Request a password-reset OTP."""

    email: AccountEmail | None = None
    phone: str | None = Field(default=None, min_length=7, max_length=32)

    @model_validator(mode="after")
    def validate_identity(self) -> "PasswordResetRequest":
        if self.email is None and not self.phone:
            raise ValueError("Either email or phone is required.")
        if self.email is not None and self.phone:
            raise ValueError("Provide either email or phone, not both.")
        return self


class PasswordResetVerifyRequest(BaseModel):
    """Verify a password-reset OTP before allowing password replacement."""

    email: AccountEmail | None = None
    phone: str | None = Field(default=None, min_length=7, max_length=32)
    code: str = Field(
        ...,
        min_length=6,
        max_length=6,
        pattern=r"^\d{6}$",
    )

    @model_validator(mode="after")
    def validate_identity(self) -> "PasswordResetVerifyRequest":
        if self.email is None and not self.phone:
            raise ValueError("Either email or phone is required.")
        if self.email is not None and self.phone:
            raise ValueError("Provide either email or phone, not both.")
        return self


class PasswordResetVerifyResponse(BaseModel):
    """Successful password-reset OTP verification response."""

    message: str
    verified: bool


class PasswordResetCompleteRequest(BaseModel):
    """Complete a password reset with an OTP."""

    email: AccountEmail | None = None
    phone: str | None = Field(default=None, min_length=7, max_length=32)
    code: str = Field(..., min_length=6, max_length=6, pattern=r"^\d{6}$")
    new_password: str = Field(..., min_length=12, max_length=128)

    @model_validator(mode="after")
    def validate_identity(self) -> "PasswordResetCompleteRequest":
        if self.email is None and not self.phone:
            raise ValueError("Either email or phone is required.")
        if self.email is not None and self.phone:
            raise ValueError("Provide either email or phone, not both.")
        return self


class PasswordResetResponse(BaseModel):
    """Password reset response."""

    message: str


class VerificationRequest(BaseModel):
    """Request to generate a signup verification code."""

    user_id: int = Field(gt=0)

    channel: str = Field(
        ...,
        pattern="^(email|phone)$",
    )

    purpose: str = Field(
        default="signup",
        pattern="^signup$",
    )


class VerificationResponse(BaseModel):
    """Verification request response."""

    message: str


class VerifyOTPRequest(BaseModel):
    """Signup OTP verification request."""

    user_id: int = Field(gt=0)

    channel: str = Field(
        ...,
        pattern="^(email|phone)$",
    )

    purpose: str = Field(
        default="signup",
        pattern="^signup$",
    )

    code: str = Field(
        ...,
        min_length=6,
        max_length=6,
        pattern=r"^\d{6}$",
    )


class VerifyOTPResponse(BaseModel):
    """Signup OTP verification response."""

    message: str
    verified: bool


@router.post(
    "/signup",
    response_model=SignupResponse,
    status_code=status.HTTP_201_CREATED,
)
def signup(
    request: SignupRequest,
    db: Session = Depends(get_db),
) -> SignupResponse:
    """Create an unverified user account."""

    try:
        validate_password(request.password)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    email = (
        normalize_email(str(request.email))
        if request.email
        else None
    )

    phone = None

    if request.phone:
        try:
            phone = normalize_phone(request.phone)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc

    identity_filters = []

    if email is not None:
        identity_filters.append(User.email == email)

    if phone is not None:
        identity_filters.append(User.phone == phone)

    existing_user = db.scalar(
        select(User).where(or_(*identity_filters))
    )

    if existing_user is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "An account with this email or phone "
                "already exists."
            ),
        )

    verification_channel = "email" if email is not None else "phone"
    try:
        validate_delivery_configuration(verification_channel)
    except Exception as exc:
        log_event(
            logger,
            "otp_delivery_failed",
            level=logging.WARNING,
            stage="configuration",
            channel=verification_channel,
            error_type=type(exc).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to deliver verification code. Please try again.",
        ) from exc

    user = User(
        email=email,
        phone=phone,
        password_hash=hash_password(request.password),
        email_verified=False,
        phone_verified=False,
        is_active=True,
    )

    verification_destination = user.email or user.phone
    verification_now = datetime.now(timezone.utc)
    verification_otp = generate_otp()

    smtp_delivery_returned = False
    try:
        # Keep both rows in one uncommitted transaction while the initial
        # delivery runs. A delivery error can then roll back the new identity
        # and challenge together instead of relying on compensating deletes.
        db.add(user)
        db.flush()
        verification_code = UserVerificationCode(
            user_id=user.id,
            channel=verification_channel,
            purpose="signup",
            code_hash=hash_otp(verification_otp),
            expires_at=verification_now + timedelta(minutes=OTP_EXPIRY_MINUTES),
            attempts=0,
        )
        db.add(verification_code)
        db.flush()

        _deliver_otp_or_expire(
            db,
            verification_code=verification_code,
            channel=verification_channel,
            destination=verification_destination,
            code=verification_otp,
            purpose="signup",
            commit_failed_challenge=False,
        )
        smtp_delivery_returned = True
        db.commit()
    except HTTPException:
        if not _rollback_signup_transaction(db, stage="delivery"):
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Unable to complete signup. Please try again.",
            ) from None
        raise
    except Exception as exc:
        stage = "commit_after_delivery" if smtp_delivery_returned else "signup_transaction"
        rollback_succeeded = _rollback_signup_transaction(db, stage=stage)
        log_event(
            logger,
            "signup_persistence_failed",
            level=logging.ERROR,
            stage=stage,
            smtp_delivery_returned=smtp_delivery_returned,
            error_type=type(exc).__name__,
        )
        if not rollback_succeeded:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Unable to complete signup. Please try again.",
            ) from None
        raise

    logger.info(
        "Created user account with id=%s and signup verification challenge",
        user.id,
    )

    return SignupResponse(
        id=user.id,
        email=user.email,
        phone=user.phone,
        email_verified=user.email_verified,
        phone_verified=user.phone_verified,
        is_active=user.is_active,
    )


@router.post(
    "/login",
    response_model=LoginResponse,
)
def login(
    request: LoginRequest,
    db: Session = Depends(get_db),
) -> LoginResponse:
    """Authenticate a user with email or phone and password."""

    email = (
        normalize_email(str(request.email))
        if request.email
        else None
    )

    phone = None

    if request.phone:
        try:
            phone = normalize_phone(request.phone)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc

    if email is not None:
        user = db.scalar(
            select(User).where(User.email == email)
        )
        identity_verified = (
            user is not None and user.email_verified
        )
    else:
        user = db.scalar(
            select(User).where(User.phone == phone)
        )
        identity_verified = (
            user is not None and user.phone_verified
        )

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials.",
        )

    # Serialize throttle checks and updates so concurrent failures cannot
    # overwrite the per-user counter or race its initial insert.
    user = _lock_user_for_update(db, user.id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials.",
        )
    identity_verified = (
        user.email_verified if email is not None else user.phone_verified
    )

    if is_login_locked(db, user_id=user.id):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed login attempts. Please try again later.",
        )

    if not verify_password(
        request.password,
        user.password_hash,
    ):
        record_failed_login(db, user_id=user.id)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials.",
        )

    reset_login_failures(db, user_id=user.id)

    if not user.is_active or not identity_verified:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials.",
        )

    logger.info(
        "Successful password login for user_id=%s",
        user.id,
    )

    access_token = create_user_session(db, user.id)

    return LoginResponse(
        access_token=access_token,
        token_type="bearer",
        user=AuthUserResponse(
        id=user.id,
        email=user.email,
        phone=user.phone,
        email_verified=user.email_verified,
        phone_verified=user.phone_verified,
        is_active=user.is_active,
        roles=active_roles_for_user(db, user_id=user.id),
        ),
    )


@router.post(
    "/login/otp/request",
    response_model=LoginOTPResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def request_login_otp(
    request: LoginOTPRequest,
    db: Session = Depends(get_db),
) -> LoginOTPResponse:
    """Generate a login OTP for a verified email or phone."""

    email = (
        normalize_email(str(request.email))
        if request.email
        else None
    )

    phone = None

    if request.phone:
        try:
            phone = normalize_phone(request.phone)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc

    if email is not None:
        user = db.scalar(
            select(User).where(User.email == email)
        )
        channel = "email"
    else:
        user = db.scalar(
            select(User).where(User.phone == phone)
        )
        channel = "phone"

    if (
        user is None
        or not user.is_active
        or (
            channel == "email"
            and not user.email_verified
        )
        or (
            channel == "phone"
            and not user.phone_verified
        )
    ):
        return LoginOTPResponse(
            message=(
                "If the account is eligible, a login "
                "verification code has been requested."
            ),
        )

    # Serialize OTP requests per user so concurrent requests cannot
    # bypass the resend cooldown or hourly request limit.
    db.scalar(
        select(User)
        .where(User.id == user.id)
        .with_for_update()
    )

    now = datetime.now(timezone.utc)

    try:
        enforce_otp_request_limits(
            db,
            user_id=user.id,
            channel=channel,
            purpose="login",
            now=now,
        )
    except OTPRateLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
        ) from exc

    previous_codes = db.scalars(
        select(UserVerificationCode).where(
            UserVerificationCode.user_id == user.id,
            UserVerificationCode.channel == channel,
            UserVerificationCode.purpose == "login",
            UserVerificationCode.verified_at.is_(None),
        )
    ).all()

    for previous_code in previous_codes:
        previous_code.verified_at = now

    otp = generate_otp()

    verification_code = UserVerificationCode(
        user_id=user.id,
        channel=channel,
        purpose="login",
        code_hash=hash_otp(otp),
        expires_at=now + timedelta(
            minutes=OTP_EXPIRY_MINUTES
        ),
        attempts=0,
    )

    db.add(verification_code)
    db.commit()

    destination = user.email if channel == "email" else user.phone
    _deliver_otp_or_expire(
        db,
        verification_code=verification_code,
        channel=channel,
        destination=destination,
        code=otp,
        purpose="login",
    )

    logger.info("Created login verification challenge for user_id=%s via %s", user.id, channel)

    return LoginOTPResponse(
        message="Login verification code sent.",
    )


@router.post(
    "/login/otp/verify",
    response_model=VerifyLoginOTPResponse,
)
def verify_login_otp(
    request: VerifyLoginOTPRequest,
    db: Session = Depends(get_db),
) -> VerifyLoginOTPResponse:
    """Verify a login OTP."""

    email = (
        normalize_email(str(request.email))
        if request.email
        else None
    )

    phone = None

    if request.phone:
        try:
            phone = normalize_phone(request.phone)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc

    if email is not None:
        user = db.scalar(
            select(User).where(User.email == email)
        )
        channel = "email"
        identity_verified = (
            user is not None and user.email_verified
        )
    else:
        user = db.scalar(
            select(User).where(User.phone == phone)
        )
        channel = "phone"
        identity_verified = (
            user is not None and user.phone_verified
        )

    if (
        user is None
        or not user.is_active
        or not identity_verified
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid OTP login request.",
        )

    verification_code = db.scalar(
        select(UserVerificationCode)
        .where(
            UserVerificationCode.user_id == user.id,
            UserVerificationCode.channel == channel,
            UserVerificationCode.purpose == "login",
            UserVerificationCode.verified_at.is_(None),
        )
        .order_by(
            UserVerificationCode.created_at.desc(),
            UserVerificationCode.id.desc(),
        )
        .with_for_update()
    )

    if verification_code is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active login verification code found.",
        )

    now = datetime.now(timezone.utc)

    if verification_code.expires_at <= now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Verification code has expired.",
        )

    if verification_code.attempts >= MAX_OTP_ATTEMPTS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Maximum verification attempts exceeded.",
        )

    verification_code.attempts += 1

    if not verify_otp(
        request.code,
        verification_code.code_hash,
    ):
        db.commit()

        remaining_attempts = (
            MAX_OTP_ATTEMPTS
            - verification_code.attempts
        )

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Invalid verification code. "
                f"{remaining_attempts} attempt(s) remaining."
            ),
        )

    verification_code.verified_at = now
    db.commit()

    logger.info(
        "Successful OTP login for user_id=%s",
        user.id,
    )

    access_token = create_user_session(db, user.id)

    return VerifyLoginOTPResponse(
        access_token=access_token,
        token_type="bearer",
        user=AuthUserResponse(
        id=user.id,
        email=user.email,
        phone=user.phone,
        email_verified=user.email_verified,
        phone_verified=user.phone_verified,
        is_active=user.is_active,
        roles=active_roles_for_user(db, user_id=user.id),
        ),
    )


@router.post(
    "/password-reset/request",
    response_model=PasswordResetResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def request_password_reset(
    request: PasswordResetRequest,
    db: Session = Depends(get_db),
) -> PasswordResetResponse:
    """Request a password-reset OTP without revealing account existence."""

    email = normalize_email(str(request.email)) if request.email else None
    phone = None
    if request.phone:
        try:
            phone = normalize_phone(request.phone)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    if email is not None:
        user = db.scalar(select(User).where(User.email == email))
        channel = "email"
    else:
        user = db.scalar(select(User).where(User.phone == phone))
        channel = "phone"

    if user is None or not user.is_active:
        return PasswordResetResponse(message="If the account exists, a password-reset code has been sent.")

    db.scalar(select(User).where(User.id == user.id).with_for_update())
    now = datetime.now(timezone.utc)
    try:
        enforce_otp_request_limits(db, user_id=user.id, channel=channel, purpose="password_reset", now=now)
    except OTPRateLimitError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc

    previous_codes = db.scalars(
        select(UserVerificationCode).where(
            UserVerificationCode.user_id == user.id,
            UserVerificationCode.channel == channel,
            UserVerificationCode.purpose == "password_reset",
            UserVerificationCode.verified_at.is_(None),
        )
    ).all()
    for previous_code in previous_codes:
        previous_code.verified_at = now

    otp = generate_otp()
    verification_code = UserVerificationCode(
        user_id=user.id,
        channel=channel,
        purpose="password_reset",
        code_hash=hash_otp(otp),
        expires_at=now + timedelta(minutes=OTP_EXPIRY_MINUTES),
        attempts=0,
    )
    db.add(verification_code)
    db.commit()

    try:
        deliver_verification_code(
            channel=channel,
            destination=user.email if channel == "email" else user.phone,
            code=otp,
            purpose="password_reset",
        )
    except Exception as exc:
        verification_code.verified_at = datetime.now(timezone.utc)
        db.commit()
        logger.warning("Password-reset OTP delivery failed for user_id=%s", user.id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to deliver verification code. Please try again.",
        ) from exc

    return PasswordResetResponse(message="If the account exists, a password-reset code has been sent.")


@router.post(
    "/password-reset/verify",
    response_model=PasswordResetVerifyResponse,
)
def verify_password_reset_otp(
    request: PasswordResetVerifyRequest,
    db: Session = Depends(get_db),
) -> PasswordResetVerifyResponse:
    """Verify the password-reset OTP without changing the password."""

    email = normalize_email(str(request.email)) if request.email else None
    phone = None

    if request.phone:
        try:
            phone = normalize_phone(request.phone)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc

    if email is not None:
        user = db.scalar(
            select(User).where(User.email == email)
        )
        channel = "email"
    else:
        user = db.scalar(
            select(User).where(User.phone == phone)
        )
        channel = "phone"

    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid password reset request.",
        )

    verification_code = db.scalar(
        select(UserVerificationCode)
        .where(
            UserVerificationCode.user_id == user.id,
            UserVerificationCode.channel == channel,
            UserVerificationCode.purpose == "password_reset",
            UserVerificationCode.verified_at.is_(None),
        )
        .order_by(
            UserVerificationCode.created_at.desc(),
            UserVerificationCode.id.desc(),
        )
        .with_for_update()
    )

    if verification_code is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active password-reset code found.",
        )

    now = datetime.now(timezone.utc)

    if verification_code.expires_at <= now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Verification code has expired.",
        )

    if verification_code.attempts >= MAX_OTP_ATTEMPTS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Maximum verification attempts exceeded.",
        )

    if not verify_otp(
        request.code,
        verification_code.code_hash,
    ):
        verification_code.attempts += 1
        db.commit()

        remaining = (
            MAX_OTP_ATTEMPTS
            - verification_code.attempts
        )

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Invalid verification code. "
                f"{remaining} attempt(s) remaining."
            ),
        )

    # Intentionally keep the code active here.
    # /password-reset/complete consumes it after the user sets
    # the new password.
    db.commit()

    logger.info(
        "Verified password-reset OTP for user_id=%s via %s",
        user.id,
        channel,
    )

    return PasswordResetVerifyResponse(
        message="OTP verified. You can now create a new password.",
        verified=True,
    )


@router.post(
    "/password-reset/complete",
    response_model=PasswordResetResponse,
)
def complete_password_reset(
    request: PasswordResetCompleteRequest,
    db: Session = Depends(get_db),
) -> PasswordResetResponse:
    """Verify the reset OTP and replace the password atomically."""

    try:
        validate_password(request.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    email = normalize_email(str(request.email)) if request.email else None
    phone = None
    if request.phone:
        try:
            phone = normalize_phone(request.phone)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    if email is not None:
        user = db.scalar(select(User).where(User.email == email))
        channel = "email"
    else:
        user = db.scalar(select(User).where(User.phone == phone))
        channel = "phone"

    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid password reset request.")

    verification_code = db.scalar(
        select(UserVerificationCode)
        .where(
            UserVerificationCode.user_id == user.id,
            UserVerificationCode.channel == channel,
            UserVerificationCode.purpose == "password_reset",
            UserVerificationCode.verified_at.is_(None),
        )
        .order_by(UserVerificationCode.created_at.desc(), UserVerificationCode.id.desc())
        .with_for_update()
    )
    if verification_code is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No active password-reset code found.")

    now = datetime.now(timezone.utc)
    if verification_code.expires_at <= now:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Verification code has expired.")
    if verification_code.attempts >= MAX_OTP_ATTEMPTS:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Maximum verification attempts exceeded.")

    if not verify_otp(request.code, verification_code.code_hash):
        verification_code.attempts += 1
        db.commit()
        remaining = MAX_OTP_ATTEMPTS - verification_code.attempts
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid verification code. {remaining} attempt(s) remaining.")

    verification_code.verified_at = now
    user.password_hash = hash_password(request.new_password)
    # A valid reset OTP proves control of the requested identity channel. Keep
    # the channel's verified state in the same transaction as the password
    # replacement so a successful reset can authenticate through that channel.
    if channel == "email":
        user.email_verified = True
    else:
        user.phone_verified = True

    db.query(UserSession).filter(
        UserSession.user_id == user.id,
        UserSession.revoked_at.is_(None),
    ).update({UserSession.revoked_at: now}, synchronize_session=False)
    try:
        db.commit()
    except Exception as exc:
        try:
            db.rollback()
        except Exception as rollback_exc:
            log_event(
                logger,
                "password_reset_rollback_failed",
                level=logging.ERROR,
                error_type=type(rollback_exc).__name__,
            )
        log_event(
            logger,
            "password_reset_persistence_failed",
            level=logging.ERROR,
            error_type=type(exc).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to reset password. Please try again.",
        ) from None

    logger.info("Password reset completed for user_id=%s via %s", user.id, channel)
    return PasswordResetResponse(message="Password reset successful. Please sign in with your new password.")


@router.post(
    "/verification/request",
    response_model=VerificationResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def request_verification_code(
    request: VerificationRequest,
    db: Session = Depends(get_db),
) -> VerificationResponse:
    """Generate a new signup verification code."""

    user = db.get(User, request.user_id)

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive.",
        )

    if request.channel == "email":
        if user.email is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="User does not have an email address.",
            )

        if user.email_verified:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Email is already verified.",
            )

    else:
        if user.phone is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="User does not have a phone number.",
            )

        if user.phone_verified:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Phone number is already verified.",
            )

    # Serialize OTP requests per user so concurrent requests cannot
    # bypass the resend cooldown or hourly request limit.
    db.scalar(
        select(User)
        .where(User.id == user.id)
        .with_for_update()
    )

    now = datetime.now(timezone.utc)

    try:
        enforce_otp_request_limits(
            db,
            user_id=user.id,
            channel=request.channel,
            purpose=request.purpose,
            now=now,
        )
    except OTPRateLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
        ) from exc


    previous_codes = db.scalars(
        select(UserVerificationCode).where(
            UserVerificationCode.user_id == user.id,
            UserVerificationCode.channel == request.channel,
            UserVerificationCode.purpose == request.purpose,
            UserVerificationCode.verified_at.is_(None),
        )
    ).all()

    for previous_code in previous_codes:
        previous_code.verified_at = now

    otp = generate_otp()

    verification_code = UserVerificationCode(
        user_id=user.id,
        channel=request.channel,
        purpose=request.purpose,
        code_hash=hash_otp(otp),
        expires_at=now + timedelta(
            minutes=OTP_EXPIRY_MINUTES
        ),
        attempts=0,
    )

    db.add(verification_code)
    db.commit()

    destination = user.email if request.channel == "email" else user.phone
    _deliver_otp_or_expire(
        db,
        verification_code=verification_code,
        channel=request.channel,
        destination=destination,
        code=otp,
        purpose=request.purpose,
    )

    logger.info(
        "Created %s verification code for user_id=%s",
        request.channel,
        user.id,
    )

    return VerificationResponse(
        message="Verification code sent.",
    )


@router.post(
    "/verification/verify",
    response_model=VerifyOTPResponse,
)
def verify_verification_code(
    request: VerifyOTPRequest,
    db: Session = Depends(get_db),
) -> VerifyOTPResponse:
    """Verify a signup OTP."""

    user = _lock_user_for_update(db, request.user_id)

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive.",
        )

    verification_code = db.scalar(
        select(UserVerificationCode)
        .where(
            UserVerificationCode.user_id == user.id,
            UserVerificationCode.channel == request.channel,
            UserVerificationCode.purpose == request.purpose,
            UserVerificationCode.verified_at.is_(None),
        )
        .order_by(
            UserVerificationCode.created_at.desc(),
            UserVerificationCode.id.desc(),
        )
        .with_for_update()
    )

    if verification_code is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active verification code found.",
        )

    now = datetime.now(timezone.utc)

    if verification_code.expires_at <= now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Verification code has expired.",
        )

    if verification_code.attempts >= MAX_OTP_ATTEMPTS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Maximum verification attempts exceeded.",
        )

    verification_code.attempts += 1

    if not verify_otp(
        request.code,
        verification_code.code_hash,
    ):
        db.commit()

        remaining_attempts = (
            MAX_OTP_ATTEMPTS
            - verification_code.attempts
        )

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Invalid verification code. "
                f"{remaining_attempts} attempt(s) remaining."
            ),
        )

    verification_code.verified_at = now

    if request.channel == "email":
        user.email_verified = True
    else:
        user.phone_verified = True

    db.commit()

    logger.info(
        "Verified %s for user_id=%s",
        request.channel,
        user.id,
    )

    return VerifyOTPResponse(
        message="Verification successful.",
        verified=True,
    )

@router.get(
    "/me",
    response_model=AuthUserResponse,
)
def get_authenticated_user(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AuthUserResponse:
    """Return the currently authenticated user."""
    return AuthUserResponse(
        id=user.id,
        email=user.email,
        phone=user.phone,
        email_verified=user.email_verified,
        phone_verified=user.phone_verified,
        is_active=user.is_active,
        roles=active_roles_for_user(db, user_id=user.id),
    )

@router.get("/sessions")
def list_sessions(
    authenticated_session=Depends(get_current_session),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    """List persistent sessions belonging only to the current user."""

    sessions = list(
        db.scalars(
            select(UserSession)
            .where(UserSession.user_id == authenticated_session.user.id)
            .order_by(UserSession.created_at.desc())
        )
    )

    return [
        {
            "id": session.id,
            "created_at": session.created_at,
            "expires_at": session.expires_at,
            "revoked_at": session.revoked_at,
            "is_current": session.id == authenticated_session.session.id,
        }
        for session in sessions
    ]


@router.delete("/sessions/{session_id}")
def revoke_user_session(
    session_id: str,
    authenticated_session=Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Revoke one session belonging to the current user."""

    session = db.scalar(
        select(UserSession).where(
            UserSession.id == session_id,
            UserSession.user_id == authenticated_session.user.id,
        )
    )

    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found.",
        )

    revoke_session(db, session)

    return {
        "message": "Session revoked successfully.",
    }


@router.post("/logout")
def logout(
    authenticated_session=Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Revoke the current persistent authentication session."""

    revoke_session(db, authenticated_session.session)

    return {"message": "Logged out successfully."}
