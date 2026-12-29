import pytest
from pydantic import ValidationError
import os
import subprocess
import sys

from src.configs.config import Config


def _settings(**overrides):
    values = {
        "APP_ENV": "production",
        "MENU_BACKEND_URL": "https://menu.example.test",
        "MENU_SERVICE_API_KEY": "m" * 48,
        "PORT": 8000,
        "GOOGLE_API_KEY": "g" * 48,
        "DATABASE_URL": "postgresql+psycopg://app:secret@db.example.test:5432/orders?sslmode=verify-full",
        "JWT_SECRET_KEY": "j" * 48,
        "FRONTEND_ORIGINS": "https://shop.example.test",
        "OTP_LOCAL_DELIVERY": False,
        "LOCAL_OTP_LOGGING": False,
    }
    values.update(overrides)
    return Config(_env_file=None, **values)


def test_production_configuration_accepts_secure_endpoints():
    assert _settings().APP_ENV == "production"


@pytest.mark.parametrize(
    "overrides",
    [
        {"JWT_SECRET_KEY": "change-me" * 5},
        {"DATABASE_URL": "postgresql://app:secret@db.example.test/orders"},
        {"DATABASE_URL": "postgresql://app:secret@127.0.0.1/orders?sslmode=require"},
        {"DATABASE_URL": "postgresql://db.example.test/orders?sslmode=require"},
        {"MENU_BACKEND_URL": "http://menu.example.test"},
        {"FRONTEND_ORIGINS": "*"},
        {"FRONTEND_ORIGINS": "http://shop.example.test"},
        {"FRONTEND_ORIGINS": "https://shop.example.test/path"},
    ],
)
def test_production_configuration_rejects_unsafe_values(overrides):
    with pytest.raises(ValidationError):
        _settings(**overrides)


@pytest.mark.parametrize(
    "overrides",
    [
        {"OTP_LOCAL_DELIVERY": True},
        {"LOCAL_OTP_LOGGING": True},
    ],
)
def test_production_configuration_rejects_local_otp_controls(overrides):
    with pytest.raises(ValidationError):
        _settings(**overrides)


def test_development_configuration_keeps_local_endpoints_supported():
    settings = Config(
        _env_file=None,
        APP_ENV="development",
        MENU_BACKEND_URL="http://localhost:8001",
        MENU_SERVICE_API_KEY="m" * 40,
        PORT=8000,
        GOOGLE_API_KEY="local-development-placeholder",
        DATABASE_URL="postgresql+psycopg://local:local@127.0.0.1:5432/dev",
        JWT_SECRET_KEY="j" * 40,
    )
    assert settings.APP_ENV == "development"


def test_startup_configuration_error_does_not_echo_submitted_values():
    marker = "synthetic-private-startup-marker-123"
    environment = os.environ.copy()
    for name in (
        "APP_ENV", "MENU_BACKEND_URL", "MENU_SERVICE_API_KEY", "PORT",
        "GOOGLE_API_KEY", "DATABASE_URL", "MIGRATION_DATABASE_URL",
        "JWT_SECRET_KEY", "FRONTEND_ORIGINS",
    ):
        environment.pop(name, None)
    environment.update({
        "APP_ENV": "production",
        "MENU_BACKEND_URL": "https://menu.example.test",
        "MENU_SERVICE_API_KEY": "m" * 48,
        "PORT": "8000",
        "GOOGLE_API_KEY": "g" * 48,
        "DATABASE_URL": "postgresql://app:secret@db.example.test/orders?sslmode=require",
        "JWT_SECRET_KEY": marker,
        "FRONTEND_ORIGINS": "http://unsafe.example.test",
    })
    result = subprocess.run(
        [sys.executable, "-c", "import src.configs.config"],
        cwd=Config.model_config["env_file"].parent,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "Application configuration is invalid" in result.stderr
    assert marker not in result.stdout + result.stderr
