"""Read-only deployment smoke checks. Configure targets explicitly; no URLs are defaulted."""

from __future__ import annotations

import os
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


TIMEOUT = 8


def request(label: str, url: str, allowed: set[int]) -> bool:
    try:
        with urlopen(Request(url, headers={"User-Agent": "food-ordering-readiness-check/1"}), timeout=TIMEOUT) as response:
            status = response.status
    except HTTPError as error:
        status = error.code
    except (URLError, TimeoutError, OSError):
        print(f"{label}: connection failed")
        return False
    ok = status in allowed
    print(f"{label}: HTTP {status} ({'passed' if ok else 'failed'})")
    return ok


def main() -> int:
    frontend = os.getenv("FOODAI_SMOKE_FRONTEND_URL", "").rstrip("/")
    backend = os.getenv("FOODAI_SMOKE_BACKEND_URL", "").rstrip("/")
    menu = os.getenv("FOODAI_SMOKE_MENU_URL", "").rstrip("/")
    if not all((frontend, backend, menu)):
        print("Set FOODAI_SMOKE_FRONTEND_URL, FOODAI_SMOKE_BACKEND_URL, and FOODAI_SMOKE_MENU_URL.")
        return 64
    checks = [
        request("frontend", frontend + "/", {200}),
        request("backend health", backend + "/health", {200}),
        request("backend readiness", backend + "/ready", {200}),
        request("menu health", menu + "/health", {200}),
        request("menu readiness", menu + "/ready", {200}),
        request("anonymous authentication boundary", backend + "/api/auth/me", {401, 403}),
    ]
    return 0 if all(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
