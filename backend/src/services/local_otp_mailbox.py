"""Development-only local OTP mailbox for deterministic verification testing.

Codes are never written to application logs. The mailbox is available only when
OTP_LOCAL_DELIVERY is explicitly enabled and APP_ENV is development or test.
"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass(frozen=True)
class LocalOtpMessage:
    channel: str
    destination: str
    purpose: str
    code: str
    created_at: str


_lock = threading.Lock()
_messages: dict[str, LocalOtpMessage] = {}


def _default_mailbox_path() -> Path:
    override = os.environ.get("FOODAI_OTP_MAILBOX_PATH", "").strip()
    if override:
        return Path(override)
    local_app = os.environ.get("LOCALAPPDATA") or os.environ.get("TMPDIR") or os.environ.get("TMP") or "/tmp"
    return Path(local_app) / "Temp" / "foodai-manual-test" / "otp-mailbox.json"


def clear_local_otp_mailbox() -> None:
    """Clear in-memory and on-disk mailbox contents (tests / restart)."""
    with _lock:
        _messages.clear()
        path = _default_mailbox_path()
        if path.exists():
            path.unlink()


def store_local_otp(
    *,
    channel: str,
    destination: str,
    purpose: str,
    code: str,
) -> LocalOtpMessage:
    """Persist an OTP for local retrieval without logging the code."""
    key = f"{channel}:{destination.strip().casefold()}"
    message = LocalOtpMessage(
        channel=channel,
        destination=destination.strip(),
        purpose=purpose,
        code=code,
        created_at=datetime.now(timezone.utc).isoformat(),
    )
    with _lock:
        _messages[key] = message
        path = _default_mailbox_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            key: asdict(entry) for key, entry in _messages.items()
        }
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(path)
    return message


def peek_local_otp(*, channel: str, destination: str) -> LocalOtpMessage | None:
    """Return the latest stored OTP for a destination without consuming it."""
    key = f"{channel}:{destination.strip().casefold()}"
    with _lock:
        message = _messages.get(key)
        if message is not None:
            return message
        path = _default_mailbox_path()
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        raw = payload.get(key)
        if not isinstance(raw, dict):
            return None
        try:
            return LocalOtpMessage(
                channel=str(raw["channel"]),
                destination=str(raw["destination"]),
                purpose=str(raw["purpose"]),
                code=str(raw["code"]),
                created_at=str(raw["created_at"]),
            )
        except KeyError:
            return None
