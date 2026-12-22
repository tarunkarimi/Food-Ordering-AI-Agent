"""Back up and restore only the repository's verified disposable PostgreSQL database."""

from __future__ import annotations

import json
import subprocess
import uuid


CONTAINER = "food-ordering-test-postgres"
DATABASE = "food_ordering_ci"
USER = "food_ordering_test_user"


def run(args: list[str], *, capture: bool = False) -> tuple[int, str]:
    try:
        result = subprocess.run(
            args,
            stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            check=False,
        )
    except OSError:
        return 127, ""
    return result.returncode, result.stdout.strip() if capture and result.stdout else ""


def main() -> int:
    code, output = run(
        [
            "docker", "inspect", "--format",
            "{{json .Config.Labels}}|{{.Name}}|{{.State.Health.Status}}|{{json .HostConfig.PortBindings}}",
            CONTAINER,
        ],
        capture=True,
    )
    try:
        labels_text, name, health, bindings_text = output.split("|", 3)
        labels = json.loads(labels_text)
        bindings = json.loads(bindings_text)["5432/tcp"]
        valid = (
            code == 0
            and name == f"/{CONTAINER}"
            and health == "healthy"
            and labels.get("com.docker.compose.project") == "food-ordering-test-db"
            and labels.get("com.docker.compose.service") == "postgres"
            and labels.get("com.food-ordering-ai.purpose") == "disposable-test-database"
            and len(bindings) == 1
            and bindings[0].get("HostIp") == "127.0.0.1"
            and bindings[0].get("HostPort") == "55432"
        )
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        valid = False
    if not valid:
        print("DISPOSABLE_DATABASE_IDENTITY_REJECTED")
        return 4

    suffix = uuid.uuid4().hex[:12]
    target = f"batch14_restore_{suffix}"
    archive = f"/tmp/{target}.dump"
    created = False
    result_code = 0
    result_message = "DISPOSABLE_BACKUP_RESTORE_VERIFIED"
    cleanup_ok = True
    try:
        code, _ = run(["docker", "exec", CONTAINER, "pg_dump", "-U", USER, "-d", DATABASE, "-Fc", "-f", archive])
        if code != 0:
            result_code, result_message = 5, "DISPOSABLE_BACKUP_FAILED"
        else:
            code, _ = run(["docker", "exec", CONTAINER, "createdb", "-U", USER, target])
            if code != 0:
                result_code, result_message = 6, "DISPOSABLE_RESTORE_TARGET_CREATE_FAILED"
            else:
                created = True
                code, _ = run(["docker", "exec", CONTAINER, "pg_restore", "-U", USER, "-d", target, archive])
                if code != 0:
                    result_code, result_message = 7, "DISPOSABLE_RESTORE_FAILED"
                else:
                    checks = (
                        "SELECT (SELECT count(*) FROM public.users)::text || '|' || "
                        "(SELECT count(*) FROM public.order_history)::text || '|' || "
                        "(SELECT count(*) FROM menu_backend.orders)::text || '|' || "
                        "(SELECT count(*) FROM menu_backend.order_items)::text"
                    )
                    source_code, source_counts = run(["docker", "exec", CONTAINER, "psql", "-XAt", "-U", USER, "-d", DATABASE, "-c", checks], capture=True)
                    restored_code, restored_counts = run(["docker", "exec", CONTAINER, "psql", "-XAt", "-U", USER, "-d", target, "-c", checks], capture=True)
                    if source_code != 0 or restored_code != 0 or not source_counts or source_counts != restored_counts:
                        result_code, result_message = 8, "DISPOSABLE_RESTORE_DATA_CHECK_FAILED"
    finally:
        if created:
            cleanup_ok = run(["docker", "exec", CONTAINER, "dropdb", "--if-exists", "-U", USER, target])[0] == 0 and cleanup_ok
        cleanup_ok = run(["docker", "exec", CONTAINER, "rm", "-f", archive])[0] == 0 and cleanup_ok
    if not cleanup_ok:
        print("DISPOSABLE_BACKUP_CLEANUP_FAILED")
        return 9
    print(result_message)
    return result_code


if __name__ == "__main__":
    raise SystemExit(main())
