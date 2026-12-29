"""Unit coverage for customer catalog visibility policy."""

from catalog_visibility import (
    DEMO_LISTING_TYPE,
    LOCAL_FIXTURE_LISTING_TYPE,
    classify_business,
    customer_discovery_allowed,
    filter_customer_discovery_rows,
    is_demo_listing,
    is_internal_fixture,
    is_local_fixture_listing,
    is_marketplace_eligible,
    normalize_listing_type,
)


def _genuine(**overrides):
    row = {
        "subdomain": "partner-kitchen",
        "listing_type": "local_fixture",
        "is_active": True,
        "operational_status": "active",
        "verification_status": "approved",
        "owner_user_id": 42,
        "cuisine_types": ["Indian"],
        "description": "Neighborhood thali kitchen.",
    }
    row.update(overrides)
    return row


def test_listing_type_normalization_and_classification():
    assert normalize_listing_type(" Demo ") == DEMO_LISTING_TYPE
    assert normalize_listing_type("LOCAL_FIXTURE") == LOCAL_FIXTURE_LISTING_TYPE
    assert normalize_listing_type(None) is None
    assert normalize_listing_type("  ") is None
    assert is_demo_listing({"listing_type": "demo"}) is True
    assert is_local_fixture_listing({"listing_type": "local_fixture"}) is True
    assert is_demo_listing({"listing_type": "local_fixture"}) is False
    assert is_demo_listing({"listing_type": None}) is False
    assert is_demo_listing({}) is False


def test_classify_demo_manual_acceptance_and_automated_fixtures():
    assert classify_business({"listing_type": "demo"}) == "demo"
    assert (
        classify_business(
            {
                "listing_type": "local_fixture",
                "cuisine_types": ["synthetic", "Indian"],
                "description": "Synthetic local manual-testing business.",
            }
        )
        == "manual_test_fixture"
    )
    assert (
        classify_business(
            {
                "listing_type": "local_fixture",
                "description": "Disposable grocery acceptance store",
                "cuisine_types": ["grocery"],
            }
        )
        == "acceptance_test_fixture"
    )
    assert (
        classify_business(
            {
                "listing_type": "local_fixture",
                "owner_user_id": None,
                "cuisine_types": [],
                "description": None,
            }
        )
        == "automated_catalog_fixture"
    )
    assert classify_business(_genuine()) == "genuine_eligible"
    assert (
        classify_business(_genuine(verification_status="pending"))
        == "not_yet_eligible"
    )
    assert classify_business(_genuine(is_active=False)) == "inactive"
    assert (
        classify_business(
            {
                "listing_type": "partner",
                "operational_status": "active",
                "verification_status": "approved",
                "is_active": True,
            }
        )
        == "ambiguous"
    )


def test_customer_discovery_hides_fixtures_and_ambiguous_rows():
    demo = {"subdomain": "hotel-shadab-charminar", "listing_type": "demo"}
    manual = {
        "subdomain": "manual-restaurant",
        "listing_type": "local_fixture",
        "cuisine_types": ["synthetic"],
        "description": "Synthetic local manual-testing business.",
        "operational_status": "active",
        "verification_status": "approved",
    }
    acceptance = {
        "subdomain": "grocery-027eb3c8dc",
        "listing_type": "local_fixture",
        "description": "Disposable grocery acceptance store",
        "operational_status": "active",
        "verification_status": "approved",
    }
    automated = {
        "subdomain": "test",
        "listing_type": "local_fixture",
        "owner_user_id": None,
        "cuisine_types": [],
        "description": None,
        "operational_status": "active",
        "verification_status": "approved",
    }
    ambiguous = {
        "subdomain": "legacy-partner",
        "listing_type": "partner",
        "operational_status": "active",
        "verification_status": "approved",
        "is_active": True,
    }
    genuine = _genuine(subdomain="partner-kitchen")

    assert customer_discovery_allowed(demo) is False
    assert customer_discovery_allowed(manual) is False
    assert customer_discovery_allowed(acceptance) is False
    assert customer_discovery_allowed(automated) is False
    assert customer_discovery_allowed(ambiguous) is False
    assert customer_discovery_allowed(genuine) is True
    assert is_marketplace_eligible(genuine) is True
    assert is_internal_fixture(acceptance) is True

    assert customer_discovery_allowed(demo, include_demo=True) is True
    assert customer_discovery_allowed(acceptance, include_internal=True) is True

    filtered = filter_customer_discovery_rows(
        [demo, manual, acceptance, automated, ambiguous, genuine],
        include_demo=False,
    )
    assert [row["subdomain"] for row in filtered] == ["partner-kitchen"]

    internal = filter_customer_discovery_rows(
        [demo, acceptance, genuine],
        include_internal=True,
    )
    assert [row["subdomain"] for row in internal] == [
        "hotel-shadab-charminar",
        "grocery-027eb3c8dc",
        "partner-kitchen",
    ]


def test_missing_metadata_does_not_silently_promote_fixtures():
    # Incomplete local_fixture without commercial onboarding evidence stays internal.
    incomplete = {
        "subdomain": "blank-fixture",
        "listing_type": "local_fixture",
    }
    assert classify_business(incomplete) == "automated_catalog_fixture"
    assert customer_discovery_allowed(incomplete) is False
