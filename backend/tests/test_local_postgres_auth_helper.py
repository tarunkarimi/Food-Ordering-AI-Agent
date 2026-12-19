import json
from pathlib import Path
import sys
from types import SimpleNamespace

import psycopg
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import verify_local_test_postgres as helper


PASSWORD = "a" * 64
URL = (
    "postgresql+psycopg://food_ordering_test_user:"
    f"{PASSWORD}@127.0.0.1:55432/food_ordering_ci"
)


def configure_target(monkeypatch):
    monkeypatch.setenv("TEST_DATABASE_URL", URL)
    monkeypatch.setenv("POSTGRES_TEST_PASSWORD", PASSWORD)


def test_helper_url_is_pinned_to_disposable_local_target(monkeypatch):
    configure_target(monkeypatch)

    url, password = helper._validated_url()

    assert url.startswith("postgresql://")
    assert "127.0.0.1:55432/food_ordering_ci" in url
    assert password == PASSWORD


def test_helper_rejects_wrong_host_without_connection(monkeypatch, capsys):
    configure_target(monkeypatch)
    monkeypatch.setenv("TEST_DATABASE_URL", URL.replace("127.0.0.1", "remote.example"))
    monkeypatch.setattr(helper.psycopg, "connect", lambda *args, **kwargs: pytest.fail("unexpected connect"))

    assert helper.verify_tcp() == 4
    assert capsys.readouterr().out.strip() == "TEST_DATABASE_CONFIGURATION_INVALID"


def test_password_failure_is_sanitized_and_classified(monkeypatch, capsys):
    configure_target(monkeypatch)

    def reject(*args, **kwargs):
        raise psycopg.OperationalError("password authentication failed for user food_ordering_test_user")

    monkeypatch.setattr(helper.psycopg, "connect", reject)
    assert helper.verify_tcp() == 2
    output = capsys.readouterr().out
    assert output.strip() == "TCP_AUTHENTICATION_PASSWORD_MISMATCH"
    assert PASSWORD not in output


def test_reconcile_is_pinned_and_sends_password_only_on_stdin(monkeypatch, capsys):
    configure_target(monkeypatch)
    labels = {
        "com.docker.compose.project": "food-ordering-test-db",
        "com.docker.compose.service": "postgres",
        "com.food-ordering-ai.purpose": "disposable-test-database",
    }
    bindings = {"5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": "55432"}]}
    identity_output = f'{json.dumps(labels)}|/food-ordering-test-postgres|healthy|{json.dumps(bindings)}'
    calls = []

    def fake_run(arguments, **kwargs):
        calls.append((arguments, kwargs))
        if arguments[1] == "inspect":
            return SimpleNamespace(returncode=0, stdout=identity_output, stderr="")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(helper.subprocess, "run", fake_run)
    assert helper.reconcile_password() == 0
    output = capsys.readouterr().out
    assert output.strip() == "TEST_ROLE_PASSWORD_RECONCILED"
    docker_call, docker_kwargs = calls[1]
    assert PASSWORD not in " ".join(docker_call)
    assert PASSWORD not in docker_kwargs["env"].get("POSTGRES_TEST_PASSWORD", "")
    assert PASSWORD in docker_kwargs["input"]


def container_identity(labels=None, bindings=None, health="healthy", name=None):
    labels = labels or {
        "com.docker.compose.project": "food-ordering-test-db",
        "com.docker.compose.service": "postgres",
        "com.food-ordering-ai.purpose": "disposable-test-database",
    }
    bindings = bindings or {"5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": "55432"}]}
    return SimpleNamespace(
        returncode=0,
        stdout=(f'{json.dumps(labels)}|{name or "/food-ordering-test-postgres"}|'
                f'{health}|{json.dumps(bindings)}'),
        stderr="",
    )


@pytest.mark.parametrize("labels", [
    {"com.docker.compose.project": "some-other-project",
     "com.docker.compose.service": "postgres",
     "com.food-ordering-ai.purpose": "disposable-test-database"},
    {"com.docker.compose.project": "food-ordering-test-db",
     "com.docker.compose.service": "some-other-service",
     "com.food-ordering-ai.purpose": "disposable-test-database"},
])
def test_reconcile_rejects_invalid_project_or_service_label(monkeypatch, capsys, labels):
    configure_target(monkeypatch)
    calls = []
    monkeypatch.setattr(helper.subprocess, "run", lambda args, **kwargs: calls.append(args) or container_identity(labels=labels))

    assert helper.reconcile_password() == 6
    assert capsys.readouterr().out.strip() == "TEST_CONTAINER_IDENTITY_INVALID"
    assert len(calls) == 1


@pytest.mark.parametrize("bindings", [
    {"5432/tcp": [{"HostIp": "0.0.0.0", "HostPort": "55432"}]},
    {"5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": "55433"}]},
])
def test_reconcile_rejects_incorrect_loopback_binding(monkeypatch, capsys, bindings):
    configure_target(monkeypatch)
    calls = []
    monkeypatch.setattr(helper.subprocess, "run", lambda args, **kwargs: calls.append(args) or container_identity(bindings=bindings))

    assert helper.reconcile_password() == 6
    assert capsys.readouterr().out.strip() == "TEST_CONTAINER_IDENTITY_INVALID"
    assert len(calls) == 1


def test_reconcile_rejects_unhealthy_container(monkeypatch, capsys):
    configure_target(monkeypatch)
    calls = []
    monkeypatch.setattr(helper.subprocess, "run", lambda args, **kwargs: calls.append(args) or container_identity(health="unhealthy"))

    assert helper.reconcile_password() == 6
    assert capsys.readouterr().out.strip() == "TEST_CONTAINER_IDENTITY_INVALID"
    assert len(calls) == 1


def test_reconcile_sanitizes_docker_inspection_failure(monkeypatch, capsys):
    configure_target(monkeypatch)
    secret_error = f"docker unavailable: {PASSWORD} postgresql://private"

    def fail(*args, **kwargs):
        raise OSError(secret_error)

    monkeypatch.setattr(helper.subprocess, "run", fail)
    assert helper.reconcile_password() == 6
    output = capsys.readouterr().out
    assert output.strip() == "TEST_CONTAINER_IDENTITY_INVALID"
    assert PASSWORD not in output and "private" not in output


def test_reconcile_sanitizes_docker_nonzero_inspection(monkeypatch, capsys):
    configure_target(monkeypatch)
    monkeypatch.setattr(helper.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(
        returncode=1, stdout="", stderr=f"failure {PASSWORD} postgresql://private"
    ))
    assert helper.reconcile_password() == 6
    output = capsys.readouterr().out
    assert output.strip() == "TEST_CONTAINER_IDENTITY_INVALID"
    assert PASSWORD not in output and "private" not in output


def test_reconciliation_failure_is_sanitized(monkeypatch, capsys):
    configure_target(monkeypatch)
    calls = []

    def fake_run(arguments, **kwargs):
        calls.append(arguments)
        if arguments[1] == "inspect":
            return container_identity()
        return SimpleNamespace(returncode=1, stdout="", stderr=f"failed {PASSWORD} postgresql://private")

    monkeypatch.setattr(helper.subprocess, "run", fake_run)
    assert helper.reconcile_password() == 5
    output = capsys.readouterr().out
    assert output.strip() == "TEST_ROLE_PASSWORD_RECONCILIATION_FAILED"
    assert PASSWORD not in output and "private" not in output
    assert len(calls) == 2

def test_successful_reconciliation_then_tcp_verification(monkeypatch, capsys):
    configure_target(monkeypatch)
    calls = []

    def fake_run(arguments, **kwargs):
        calls.append(arguments)
        if arguments[1] == "inspect":
            return container_identity()
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        @staticmethod
        def execute(query):
            return SimpleNamespace(fetchone=lambda: ("food_ordering_ci", "food_ordering_test_user"))

    monkeypatch.setattr(helper.subprocess, "run", fake_run)
    monkeypatch.setattr(helper.psycopg, "connect", lambda *args, **kwargs: Connection())

    assert helper.reconcile_password() == 0
    assert helper.verify_tcp() == 0
    output = capsys.readouterr().out.splitlines()
    assert output == ["TEST_ROLE_PASSWORD_RECONCILED", "TCP_AUTHENTICATION_PASSED"]
    assert PASSWORD not in "\n".join(output)
    assert len(calls) == 2
