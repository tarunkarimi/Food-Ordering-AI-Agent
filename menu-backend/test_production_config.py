import main
from fastapi.testclient import TestClient


def test_production_configuration_accepts_tls_and_https(monkeypatch):
    monkeypatch.setattr(main, "APP_ENV", "production")
    monkeypatch.setattr(main, "MENU_SERVICE_API_KEY", "m" * 48)
    monkeypatch.setenv("MENU_DATABASE_URL", "postgresql+psycopg://app:secret@db.example.test/orders?sslmode=verify-full")
    monkeypatch.setenv("FRONTEND_ORIGINS", "https://shop.example.test")
    monkeypatch.setenv("PAYMENT_PROVIDER", "razorpay")
    monkeypatch.setenv("PAYMENT_MODE", "test")
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_synthetic")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "synthetic-sandbox-secret")
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "synthetic-webhook-secret")
    main.validate_runtime_configuration()


def test_production_configuration_rejects_live_payment_credentials(monkeypatch):
    monkeypatch.setattr(main, "APP_ENV", "production")
    monkeypatch.setattr(main, "MENU_SERVICE_API_KEY", "m" * 48)
    monkeypatch.setenv("MENU_DATABASE_URL", "postgresql+psycopg://app:secret@db.example.test/orders?sslmode=verify-full")
    monkeypatch.setenv("FRONTEND_ORIGINS", "https://shop.example.test")
    monkeypatch.setenv("PAYMENT_PROVIDER", "razorpay")
    monkeypatch.setenv("PAYMENT_MODE", "live")
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_live_never_allowed")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "synthetic-secret")
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "synthetic-webhook-secret")
    try:
        main.validate_runtime_configuration()
    except RuntimeError as error:
        assert "sandbox" in str(error)
        assert "never_allowed" not in str(error)
    else:
        raise AssertionError("live payment credentials were accepted")


def test_production_configuration_rejects_insecure_database(monkeypatch):
    monkeypatch.setattr(main, "APP_ENV", "production")
    monkeypatch.setattr(main, "MENU_SERVICE_API_KEY", "m" * 48)
    monkeypatch.setenv("MENU_DATABASE_URL", "postgresql://app:secret@db.example.test/orders")
    monkeypatch.setenv("FRONTEND_ORIGINS", "https://shop.example.test")
    try:
        main.validate_runtime_configuration()
    except RuntimeError as error:
        assert "TLS" in str(error)
        assert "secret" not in str(error)
    else:
        raise AssertionError("insecure database configuration was accepted")


def test_production_configuration_rejects_origin_paths(monkeypatch):
    monkeypatch.setattr(main, "APP_ENV", "production")
    monkeypatch.setattr(main, "MENU_SERVICE_API_KEY", "m" * 48)
    monkeypatch.setenv("MENU_DATABASE_URL", "postgresql+psycopg://app:secret@db.example.test/orders?sslmode=require")
    monkeypatch.setenv("FRONTEND_ORIGINS", "https://shop.example.test/path")
    try:
        main.validate_runtime_configuration()
    except RuntimeError as error:
        assert "FRONTEND_ORIGINS" in str(error)
        assert "secret" not in str(error)
    else:
        raise AssertionError("origin with a path was accepted")


def test_health_responses_return_safe_request_correlation_ids():
    with TestClient(main.app) as client:
        response = client.get("/health", headers={"X-Request-ID": "smoke.42"})
        assert response.status_code == 200
        assert response.headers["X-Request-ID"] == "smoke.42"
        assert response.json() == {"status": "ok", "service": "menu-backend"}


def test_invalid_request_correlation_id_is_replaced():
    with TestClient(main.app) as client:
        response = client.get("/health", headers={"X-Request-ID": "bad\r\nid"})
        assert response.status_code == 200
        assert response.headers["X-Request-ID"] != "bad\r\nid"
        assert len(response.headers["X-Request-ID"]) == 32
