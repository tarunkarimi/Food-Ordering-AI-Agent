from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from src.main import app
import src.observability.health as health


def setup_function():
    health.reset_readiness_cache()


def teardown_function():
    health.reset_readiness_cache()


def test_database_check_returns_ok():
    session = MagicMock()

    with patch("src.observability.health.SessionLocal", return_value=session):
        result = health.check_database()

    assert result == {"status": "ok"}
    assert session.execute.call_count == 2
    assert "order_operations" in session.execute.call_args_list[1].args[0].text
    session.close.assert_called_once()


def test_database_check_hides_raw_database_error():
    session = MagicMock()
    session.execute.side_effect = RuntimeError("secret database details")

    with patch("src.observability.health.SessionLocal", return_value=session):
        result = health.check_database()

    assert result == {
        "status": "error",
        "error_type": "RuntimeError",
    }
    assert "secret database details" not in str(result)
    session.close.assert_called_once()


def test_readiness_returns_ready_when_database_is_available():
    with patch(
        "src.observability.health.check_database",
        return_value={"status": "ok"},
    ) as check, patch(
        "src.observability.health.check_menu_backend",
        return_value={"status": "ok"},
    ) as menu_check:
        result = health.get_readiness()
        second = health.get_readiness()

    assert result == {
        "status": "ready",
        "checks": {
            "database": {
                "status": "ok",
            },
            "menu_backend": {"status": "ok"},
        },
    }
    assert second == result
    check.assert_called_once()
    menu_check.assert_called_once()


def test_readiness_returns_not_ready_when_database_fails():
    with patch(
        "src.observability.health.check_database",
        return_value={
            "status": "error",
            "error_type": "OperationalError",
        },
    ), patch(
        "src.observability.health.check_menu_backend",
        return_value={"status": "ok"},
    ):
        result = health.get_readiness()

    assert result == {
        "status": "not_ready",
        "checks": {
            "database": {
                "status": "error",
                "error_type": "OperationalError",
            },
            "menu_backend": {"status": "ok"},
        },
    }


def test_readiness_cache_expires():
    current_time = [0.0]

    def fake_monotonic():
        return current_time[0]

    with (
        patch(
            "src.observability.health.check_database",
            side_effect=[
                {"status": "ok"},
                {"status": "error", "error_type": "OperationalError"},
            ],
        ) as check,
        patch(
            "src.observability.health.check_menu_backend",
            return_value={"status": "ok"},
        ) as menu_check,
        patch(
            "src.observability.health.time.monotonic",
            side_effect=fake_monotonic,
        ),
    ):
        first = health.get_readiness()

        current_time[0] = 2.0
        cached = health.get_readiness()

        current_time[0] = 6.0
        expired = health.get_readiness()

    assert first["status"] == "ready"
    assert cached["status"] == "ready"
    assert expired["status"] == "not_ready"
    assert check.call_count == 2
    assert menu_check.call_count == 2


def test_menu_backend_failure_blocks_readiness():
    with (
        patch("src.observability.health.check_database", return_value={"status": "ok"}),
        patch(
            "src.observability.health.check_menu_backend",
            return_value={"status": "error", "error_type": "Timeout"},
        ),
    ):
        result = health.get_readiness()

    assert result == {
        "status": "not_ready",
        "checks": {
            "database": {"status": "ok"},
            "menu_backend": {"status": "error", "error_type": "Timeout"},
        },
    }


def test_menu_backend_health_probe_validates_identity_and_uses_bounded_timeout():
    response = MagicMock(status_code=200)
    response.json.return_value = {"status": "ready", "checks": {"orders": "ok", "catalog": "ok"}}
    with patch("src.observability.health.requests.get", return_value=response) as get:
        result = health.check_menu_backend()

    assert result == {"status": "ok"}
    assert get.call_args.kwargs["timeout"] == health.config.READINESS_REQUEST_TIMEOUT_SECONDS
    assert get.call_args.args[0].endswith("/ready")


def test_menu_backend_health_probe_hides_downstream_response_details():
    response = MagicMock(status_code=503)
    with patch("src.observability.health.requests.get", return_value=response):
        result = health.check_menu_backend()

    assert result == {"status": "error", "error_type": "HTTPStatusError"}
    assert "details" not in str(result)


def test_readiness_endpoint_returns_service_unavailable_until_migrations_are_ready():
    client = TestClient(app)
    with patch(
        "src.main.get_readiness",
        return_value={"status": "not_ready", "checks": {"database": {"status": "error"}, "menu_backend": {"status": "ok"}}},
    ):
        response = client.get("/ready")

    assert response.status_code == 503
    assert response.json()["status"] == "not_ready"


def test_readiness_endpoint_returns_service_unavailable_when_menu_backend_is_down():
    with patch(
        "src.main.get_readiness",
        return_value={
            "status": "not_ready",
            "checks": {
                "database": {"status": "ok"},
                "menu_backend": {"status": "error", "error_type": "Timeout"},
            },
        },
    ):
        response = TestClient(app).get("/ready")

    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "checks": {
            "database": {"status": "ok"},
            "menu_backend": {"status": "error"},
        },
    }
    assert "Timeout" not in response.text
