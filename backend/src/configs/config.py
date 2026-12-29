from pathlib import Path

from pydantic import Field, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parents[2]


class Config(BaseSettings):
    APP_ENV: str = "development"
    MENU_BACKEND_URL: str
    MENU_SERVICE_API_KEY: str = Field(min_length=32)
    PORT: int
    GOOGLE_API_KEY: str
    DATABASE_URL: str
    MIGRATION_DATABASE_URL: str = ""

    # Authentication.
    JWT_SECRET_KEY: str = Field(min_length=32)
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=30, gt=0)

    # AI reliability.
    AI_REQUEST_TIMEOUT_SECONDS: float = Field(default=60.0, gt=0)
    AI_MAX_CONCURRENT_REQUESTS: int = Field(default=8, gt=0)

    # Downstream HTTP reliability.
    DOWNSTREAM_REQUEST_TIMEOUT_SECONDS: float = Field(default=10.0, gt=0)
    DOWNSTREAM_READ_RETRIES: int = Field(default=1, ge=0)
    READINESS_REQUEST_TIMEOUT_SECONDS: float = Field(default=2.0, gt=0, le=10)

    # Database resource limits.
    DB_POOL_SIZE: int = Field(default=5, gt=0)
    DB_MAX_OVERFLOW: int = Field(default=10, ge=0)
    DB_POOL_TIMEOUT_SECONDS: float = Field(default=30.0, gt=0)
    DB_POOL_RECYCLE_SECONDS: int = Field(default=1800, gt=0)

    # Local manual-testing controls. Both default false; production rejects true.
    LOCAL_OTP_LOGGING: bool = False
    OTP_LOCAL_DELIVERY: bool = False

    # Email verification delivery. SMTP_SSL (implicit TLS) is used by the
    # verification service; credentials remain optional until email is used.
    SMTP_HOST: str | None = None
    SMTP_PORT: int = Field(default=465, gt=0, le=65535)
    SMTP_USERNAME: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_FROM: str | None = None
    TWILIO_ACCOUNT_SID: str | None = None
    TWILIO_AUTH_TOKEN: str | None = None
    TWILIO_FROM_NUMBER: str | None = None
    NOTIFICATION_EXTERNAL_DELIVERY_ENABLED: bool = False

    # Comma-separated frontend origins.
    FRONTEND_ORIGINS: str = "http://localhost:5173"

    @field_validator("APP_ENV")
    @classmethod
    def validate_app_env(cls, value: str) -> str:
        if value not in {"development", "test", "production"}:
            raise ValueError("APP_ENV must be development, test, or production")
        return value

    @model_validator(mode="after")
    def validate_production_configuration(self):
        if self.APP_ENV == "production":
            if self.OTP_LOCAL_DELIVERY:
                raise ValueError("OTP_LOCAL_DELIVERY cannot be enabled in production")
            if self.LOCAL_OTP_LOGGING:
                raise ValueError("LOCAL_OTP_LOGGING cannot be enabled in production")
        if self.APP_ENV != "production":
            return self
        from urllib.parse import parse_qs, urlparse

        placeholders = {"", "changeme", "change-me", "replace-me", "your-key", "ci-test-key"}
        for name, value in (("JWT_SECRET_KEY", self.JWT_SECRET_KEY),
                            ("MENU_SERVICE_API_KEY", self.MENU_SERVICE_API_KEY),
                            ("GOOGLE_API_KEY", self.GOOGLE_API_KEY)):
            normalized = value.strip().casefold()
            if any(marker in normalized for marker in placeholders if marker) or len(normalized) < 32:
                raise ValueError(f"{name} must be configured with a production secret")
        database = urlparse(self.DATABASE_URL)
        if (database.scheme not in {"postgres", "postgresql", "postgresql+psycopg"}
                or not database.hostname or not database.username or not database.password):
            raise ValueError("DATABASE_URL must be a PostgreSQL URL")
        if database.hostname in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("DATABASE_URL must not target a local database in production")
        if parse_qs(database.query).get("sslmode", [""])[0].casefold() not in {"require", "verify-ca", "verify-full"}:
            raise ValueError("DATABASE_URL must require TLS in production")
        downstream = urlparse(self.MENU_BACKEND_URL)
        if downstream.scheme != "https" or not downstream.hostname:
            raise ValueError("MENU_BACKEND_URL must use HTTPS in production")
        origins = [item.strip() for item in self.FRONTEND_ORIGINS.split(",") if item.strip()]
        if not origins or any(
            urlparse(item).scheme != "https"
            or not urlparse(item).hostname
            or urlparse(item).username
            or urlparse(item).password
            or urlparse(item).path not in {"", "/"}
            or urlparse(item).query
            or urlparse(item).fragment
            for item in origins
        ):
            raise ValueError("FRONTEND_ORIGINS must contain HTTPS origins in production")
        if any("*" in item for item in origins):
            raise ValueError("FRONTEND_ORIGINS cannot contain wildcards in production")
        return self

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        case_sensitive=True,
    )


try:
    config = Config()
except ValidationError:
    # Pydantic's default error rendering includes submitted values. Keep the
    # startup diagnostic generic so database URLs and credentials stay private.
    raise RuntimeError("Application configuration is invalid; verify required settings.") from None
