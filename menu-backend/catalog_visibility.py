"""Central customer-facing marketplace catalog visibility policy.

Customers should only discover genuine, intentionally onboarded, eligible
businesses. Demo, seed, synthetic manual-test, and acceptance fixtures remain
available only through authenticated internal access.

Classification uses persisted catalog fields — not display-name heuristics:

- ``listing_type=demo`` — sample / discovery listings.
- ``cuisine_types`` containing ``synthetic`` — manual-test seed convention
  (``seed_manual_testing.py``).
- Exact fixture descriptions authored by seed/acceptance scripts.
- ``local_fixture`` rows with no owner and no commercial metadata — automated
  catalog fixtures such as the seeded ``test`` restaurant (ambiguous/fixture).
- Partner-created businesses keep ``listing_type=local_fixture`` in the current
  schema; after ``verification_status=approved`` and ``operational_status=active``
  they remain customer-visible when they are not tagged as fixtures above.

Ambiguous records are withheld from customer discovery until eligibility is
established. Historical order/payment/support APIs are out of scope.
"""

from __future__ import annotations

from typing import Any, Mapping


DEMO_LISTING_TYPE = "demo"
LOCAL_FIXTURE_LISTING_TYPE = "local_fixture"

# Exact description strings written by seed / acceptance fixture creators.
INTERNAL_FIXTURE_DESCRIPTIONS = frozenset(
    {
        "synthetic local manual-testing business.",
        "disposable grocery acceptance store",
        "disposable",
    }
)


def normalize_listing_type(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip().casefold()
    return text or None


def normalize_status(value: Any, *, default: str) -> str:
    text = str(value if value is not None else default).strip().casefold()
    return text or default.casefold()


def is_demo_listing(row: Mapping[str, Any] | None) -> bool:
    if not isinstance(row, Mapping):
        return False
    return normalize_listing_type(row.get("listing_type")) == DEMO_LISTING_TYPE


def is_local_fixture_listing(row: Mapping[str, Any] | None) -> bool:
    if not isinstance(row, Mapping):
        return False
    return normalize_listing_type(row.get("listing_type")) == LOCAL_FIXTURE_LISTING_TYPE


def _cuisine_tokens(row: Mapping[str, Any]) -> list[str]:
    raw = row.get("cuisine_types") or []
    if not isinstance(raw, (list, tuple)):
        return []
    return [str(item).strip().casefold() for item in raw if str(item).strip()]


def is_synthetic_manual_fixture(row: Mapping[str, Any]) -> bool:
    """True when cuisine metadata uses the synthetic manual-test seed tag."""
    return "synthetic" in _cuisine_tokens(row)


def is_acceptance_or_seed_description_fixture(row: Mapping[str, Any]) -> bool:
    description = str(row.get("description") or "").strip().casefold()
    return description in INTERNAL_FIXTURE_DESCRIPTIONS


def is_unowned_empty_local_fixture(row: Mapping[str, Any]) -> bool:
    """Automated catalog fixtures without commercial onboarding metadata."""
    if not is_local_fixture_listing(row):
        return False
    if row.get("owner_user_id") is not None:
        return False
    if _cuisine_tokens(row):
        return False
    if str(row.get("description") or "").strip():
        return False
    return True


def classify_business(row: Mapping[str, Any] | None) -> str:
    """Return a stable classification label for docs/tests."""
    if not isinstance(row, Mapping):
        return "invalid"
    if is_demo_listing(row):
        return "demo"
    if is_synthetic_manual_fixture(row):
        return "manual_test_fixture"
    if is_acceptance_or_seed_description_fixture(row):
        return "acceptance_test_fixture"
    if is_unowned_empty_local_fixture(row):
        return "automated_catalog_fixture"
    operational = normalize_status(row.get("operational_status"), default="active")
    verification = normalize_status(row.get("verification_status"), default="pending")
    if not row.get("is_active", True):
        return "inactive"
    if operational != "active" or verification != "approved":
        return "not_yet_eligible"
    if is_local_fixture_listing(row) or normalize_listing_type(row.get("listing_type")) is None:
        # Partner-created rows currently remain listing_type=local_fixture after approval.
        return "genuine_eligible"
    return "ambiguous"


def is_internal_fixture(row: Mapping[str, Any] | None) -> bool:
    if not isinstance(row, Mapping):
        return False
    return classify_business(row) in {
        "demo",
        "manual_test_fixture",
        "acceptance_test_fixture",
        "automated_catalog_fixture",
    }


def is_marketplace_eligible(row: Mapping[str, Any] | None) -> bool:
    """True when a business may appear on ordinary customer discovery surfaces."""
    if not isinstance(row, Mapping):
        return False
    if not row.get("is_active", True):
        return False
    if normalize_status(row.get("operational_status"), default="active") != "active":
        return False
    if normalize_status(row.get("verification_status"), default="pending") != "approved":
        return False
    if is_internal_fixture(row):
        return False
    if classify_business(row) == "ambiguous":
        return False
    return True


def customer_discovery_allowed(
    row: Mapping[str, Any] | None,
    *,
    include_demo: bool = False,
    include_internal: bool = False,
) -> bool:
    """Return whether a catalog row may appear in customer discovery surfaces."""
    if row is None:
        return False
    allow_internal = bool(include_internal or include_demo)
    if allow_internal:
        return True
    return is_marketplace_eligible(row)


def filter_customer_discovery_rows(
    rows: list[Mapping[str, Any]],
    *,
    include_demo: bool = False,
    include_internal: bool = False,
) -> list[Mapping[str, Any]]:
    return [
        row
        for row in rows
        if customer_discovery_allowed(
            row,
            include_demo=include_demo,
            include_internal=include_internal,
        )
    ]


def demo_access_denied_detail(subdomain: str) -> str:
    return (
        f"Restaurant '{subdomain}' is not available for customer discovery. "
        "Internal demo and test fixtures are reserved for authorized access."
    )


# Backwards-compatible alias used by older call sites/docs.
access_denied_detail = demo_access_denied_detail
