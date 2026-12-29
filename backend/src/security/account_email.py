"""Account email validation that supports synthetic local identities.

email-validator 2.x rejects special-use domains such as `.test` by default.
Manual-testing and disposable environments intentionally use `@example.test`
identities, so non-production validation opts into test_environment mode.
Production keeps the stricter globally-deliverable rules.
"""

from __future__ import annotations

import os
from typing import Annotated

from email_validator import EmailNotValidError, validate_email
from pydantic import AfterValidator


def _non_production_environment() -> bool:
    return os.environ.get("APP_ENV", "development").strip().casefold() in {
        "development",
        "test",
    }


def normalize_account_email(value: str) -> str:
    """Normalize an account email, allowing reserved domains outside production."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("A valid email address is required.")
    try:
        result = validate_email(
            value.strip(),
            check_deliverability=False,
            test_environment=_non_production_environment(),
        )
    except EmailNotValidError as exc:
        raise ValueError(str(exc)) from exc
    # Store a stable casefolded identity so login lookups match signup.
    return result.normalized.casefold()


AccountEmail = Annotated[str, AfterValidator(normalize_account_email)]
