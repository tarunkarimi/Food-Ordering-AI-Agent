"""Small, testable lifecycle helpers for the real menu-backend test server."""

from __future__ import annotations

import time

import requests


class MenuBackendReadinessError(RuntimeError):
    """Sanitized readiness failure; never includes response or exception text."""


def wait_for_menu_backend(server, thread, base_url, server_errors, *, timeout=30.0):
    last_status = None
    last_request_error = None
    retry_delay = 0.05
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        if not thread.is_alive():
            break
        # `started` means Uvicorn bound its listener and completed lifespan.
        # The DB engines are lazy, so `/health` separately proves DB readiness.
        if not server.started:
            time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))
            continue
        try:
            response = requests.get(
                f"{base_url}/health",
                timeout=(0.5, 2.0),
            )
            try:
                last_status = response.status_code
                if last_status == 200 and time.monotonic() <= deadline:
                    return
            finally:
                response.close()
        except (requests.ConnectionError, requests.Timeout) as exc:
            # ReadTimeout differs from connection refusal and usually means the
            # synchronous DB readiness query outlasted the HTTP read budget.
            last_request_error = type(exc).__name__

        time.sleep(min(retry_delay, max(0.0, deadline - time.monotonic())))
        retry_delay = min(retry_delay * 1.5, 0.5)

    raise MenuBackendReadinessError(
        "Menu backend readiness failed: "
        f"started={server.started}, thread_alive={thread.is_alive()}, "
        f"thread_error={server_errors[-1] if server_errors else 'none'}, "
        f"last_health_status={last_status if last_status is not None else 'none'}, "
        f"last_request_error={last_request_error or 'none'}."
    )


def stop_menu_backend(server, thread, *, join_timeout=5.0, force_join_timeout=2.0):
    """Ask Uvicorn to stop, force loop shutdown if needed, and report thread exit."""
    server.should_exit = True
    thread.join(timeout=join_timeout)
    if thread.is_alive():
        server.force_exit = True
        thread.join(timeout=force_join_timeout)
    return not thread.is_alive()
