"""Verify or reconcile the disposable local PostgreSQL test-role password.

This helper is intentionally pinned to the repository's loopback test target.
It emits only status categories; it never prints URLs, passwords, or database
exception text.
"""

from __future__ import annotations

import os
import json
import re
import subprocess
import sys

import psycopg
from sqlalchemy.engine import make_url


DATABASE = "food_ordering_ci"
USERNAME = "food_ordering_test_user"
HOST = "127.0.0.1"
PORT = 55432
CONTAINER = "food-ordering-test-postgres"
PASSWORD_PATTERN = re.compile(r"[0-9a-f]{64}\Z")


def _validated_url():
    raw_url = os.environ.get("TEST_DATABASE_URL", "")
    expected_password = os.environ.get("POSTGRES_TEST_PASSWORD", "")
    try:
        url = make_url(raw_url)
    except Exception:
        raise ValueError("invalid test target") from None
    if (url.get_backend_name() not in {"postgres", "postgresql"}
            or url.username != USERNAME
            or url.host != HOST
            or url.port != PORT
            or url.database != DATABASE
            or url.password != expected_password
            or not PASSWORD_PATTERN.fullmatch(expected_password)):
        raise ValueError("invalid test target")
    # psycopg.connect accepts PostgreSQL's native URL scheme, while SQLAlchemy
    # environment URLs can include the `+psycopg` driver annotation.
    return url.set(drivername="postgresql").render_as_string(hide_password=False), expected_password


def verify_tcp() -> int:
    try:
        url, _ = _validated_url()
    except ValueError:
        print("TEST_DATABASE_CONFIGURATION_INVALID")
        return 4
    try:
        with psycopg.connect(url, connect_timeout=5) as connection:
            identity = connection.execute(
                "SELECT current_database(), current_user"
            ).fetchone()
    except psycopg.errors.InvalidPassword:
        print("TCP_AUTHENTICATION_PASSWORD_MISMATCH")
        return 2
    except psycopg.OperationalError as exc:
        # psycopg currently surfaces connect-time FATAL responses as
        # OperationalError without sqlstate; classify the server's standard
        # rejection text, but never echo that text or the exception.
        if "password authentication failed" in str(exc).casefold():
            print("TCP_AUTHENTICATION_PASSWORD_MISMATCH")
            return 2
        print("TCP_AUTHENTICATION_CONNECTION_FAILED")
        return 3
    except psycopg.Error:
        print("TCP_AUTHENTICATION_CONNECTION_FAILED")
        return 3
    if identity != (DATABASE, USERNAME):
        print("TCP_AUTHENTICATION_IDENTITY_MISMATCH")
        return 4
    print("TCP_AUTHENTICATION_PASSED")
    return 0


def reconcile_password() -> int:
    try:
        _, password = _validated_url()
    except ValueError:
        print("TEST_DATABASE_CONFIGURATION_INVALID")
        return 4

    try:
        inspect = subprocess.run(
            [
                "docker", "inspect", "--format",
                "{{json .Config.Labels}}|{{.Name}}|{{.State.Health.Status}}|{{json .HostConfig.PortBindings}}",
                CONTAINER,
            ],
            text=True,
            encoding="utf-8",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
    except OSError:
        print("TEST_CONTAINER_IDENTITY_INVALID")
        return 6
    try:
        labels_text, container_name, health, bindings_text = inspect.stdout.strip().split("|", 3)
        labels = json.loads(labels_text)
        bindings = json.loads(bindings_text)
        postgres_bindings = bindings["5432/tcp"]
        owned_target = (
            inspect.returncode == 0
            and container_name == f"/{CONTAINER}"
            and health == "healthy"
            and labels.get("com.docker.compose.project") == "food-ordering-test-db"
            and labels.get("com.docker.compose.service") == "postgres"
            and labels.get("com.food-ordering-ai.purpose") == "disposable-test-database"
            and len(postgres_bindings) == 1
            and postgres_bindings[0].get("HostIp") == HOST
            and postgres_bindings[0].get("HostPort") == str(PORT)
        )
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        owned_target = False
    if not owned_target:
        print("TEST_CONTAINER_IDENTITY_INVALID")
        return 6

    # Passwords are generated as 64 lowercase hex characters. SQL is sent on
    # docker exec stdin, never in a process argument or diagnostic output.
    statement = (
        f'ALTER ROLE "{USERNAME}" WITH PASSWORD \'{password}\';\n'
    )
    child_environment = os.environ.copy()
    child_environment.pop("POSTGRES_TEST_PASSWORD", None)
    child_environment.pop("TEST_DATABASE_URL", None)
    try:
        result = subprocess.run(
            [
                "docker", "exec", "--interactive", CONTAINER,
                "psql", "-X", "-q", "-v", "ON_ERROR_STOP=1",
                "-U", USERNAME, "-d", DATABASE,
            ],
            input=statement,
            text=True,
            encoding="utf-8",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=child_environment,
            check=False,
        )
    except OSError:
        print("TEST_ROLE_PASSWORD_RECONCILIATION_FAILED")
        return 5
    if result.returncode != 0:
        print("TEST_ROLE_PASSWORD_RECONCILIATION_FAILED")
        return 5
    print("TEST_ROLE_PASSWORD_RECONCILED")
    return 0


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in {"verify", "reconcile"}:
        print("Expected verify or reconcile mode.")
        return 64
    return verify_tcp() if sys.argv[1] == "verify" else reconcile_password()


if __name__ == "__main__":
    raise SystemExit(main())
