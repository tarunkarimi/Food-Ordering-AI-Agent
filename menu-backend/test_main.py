from fastapi.testclient import TestClient
import pytest
import main as menu_main
import hashlib
import json
from pathlib import Path
from unittest.mock import MagicMock
from sqlalchemy.engine import make_url

from main import app
from catalog_storage import get_catalog_repository
from order_storage import (
    IdempotencyConflict,
    OrderStorageUnavailable,
    PostgresOrderRepository,
    get_order_repository,
    normalize_database_url,
    redact_database_url,
    _SUPABASE_CA_CERT_PATH,
    _validate_supabase_ca_certificate,
    request_fingerprint,
)
from migration_config import MENU_VERSION_TABLE, configure_migration_context


TEST_MENU_SERVICE_KEY = "synthetic-menu-service-key-minimum-32-characters"


def test_supabase_database_url_requires_verify_full_and_pinned_ca():
    normalized = make_url(normalize_database_url(
        "postgresql://test_user:test_password@aws-0.pooler.supabase.com:5432/postgres"
    ))

    assert normalized.drivername == "postgresql+psycopg"
    assert normalized.query["sslmode"] == "verify-full"
    assert normalized.query["sslrootcert"] == str(_SUPABASE_CA_CERT_PATH.resolve())


def test_supabase_database_url_keeps_explicit_verify_full_and_pins_ca():
    normalized = make_url(normalize_database_url(
        "postgres://test_user:test_password@db.example.supabase.co/postgres?sslmode=verify-full"
    ))

    assert normalized.query["sslmode"] == "verify-full"
    assert normalized.query["sslrootcert"] == str(_SUPABASE_CA_CERT_PATH.resolve())


@pytest.mark.parametrize("sslmode", ["disable", "allow", "prefer", "require", "verify-ca"])
def test_supabase_database_url_overrides_non_strict_ssl_modes(sslmode):
    normalized = make_url(normalize_database_url(
        f"postgresql://test_user:test_password@db.example.supabase.co/postgres?sslmode={sslmode}"
    ))

    assert normalized.query["sslmode"] == "verify-full"
    assert normalized.query["sslrootcert"] == str(_SUPABASE_CA_CERT_PATH.resolve())


def test_supabase_ca_file_is_fingerprint_validated():
    assert _validate_supabase_ca_certificate() == _SUPABASE_CA_CERT_PATH.resolve()


def test_local_database_url_keeps_local_ssl_defaults():
    normalized = make_url(normalize_database_url(
        "postgresql://test_user:test_password@localhost:5432/food_ordering_ci"
    ))

    assert normalized.drivername == "postgresql+psycopg"
    assert "sslmode" not in normalized.query
    assert "sslrootcert" not in normalized.query


def test_normalized_url_redacts_credentials_when_rendered_for_diagnostics():
    safe = redact_database_url(
        "postgresql://private-user:private-password@db.example.supabase.co/postgres"
    )

    assert "private-password" not in safe
    assert "private-user" not in safe
    assert "%5Bredacted%5D" in safe


def test_menu_migrations_use_an_independent_version_table():
    migration_context = MagicMock()

    configure_migration_context(
        migration_context,
        url="postgresql+psycopg://synthetic/unused",
        target_metadata=None,
    )

    assert MENU_VERSION_TABLE == "menu_backend_alembic_version"
    assert MENU_VERSION_TABLE != "alembic_version"
    assert migration_context.configure.call_args.kwargs["version_table"] == MENU_VERSION_TABLE


class MemoryOrderRepository:
    """Deterministic API-test double; persistence integration tests use PostgreSQL."""

    def __init__(self):
        self.orders = {}
        self.keys = {}
        self.lifecycle_events = {}

    def health(self):
        return True

    def create_order(self, order):
        scope = (order["user_id"], order["subdomain"], order["idempotency_key"])
        fingerprint = order["request_fingerprint"]
        existing = self.keys.get(scope)
        if existing:
            order_id = existing
            stored, stored_fingerprint = self.orders[order_id]
            if stored_fingerprint != fingerprint:
                raise IdempotencyConflict
            return dict(stored), True
        order_id = f"ORD-{len(self.orders) + 1:032X}"
        stored = {
            "order_id": order_id,
            "restaurant_name": order["restaurant_name"],
            "subdomain": order["subdomain"],
            "items": order["items"],
            "subtotal": order["subtotal"],
            "discount_amount": order.get("discount_amount", 0),
            "loyalty_discount_amount": order.get("loyalty_discount_amount", 0),
            "loyalty_points_redeemed": order.get("loyalty_points_redeemed", 0),
            "final_total": order.get("final_total", order["subtotal"]),
            "coupon_code": order.get("coupon_code"),
            "status": "confirmed",
            "delivery_partner_user_id": None,
            "_user_id": order["user_id"],
        }
        self.orders[order_id] = (stored, fingerprint)
        self.keys[scope] = order_id
        return {key: value for key, value in stored.items() if not key.startswith("_")}, False

    def get_idempotent_order(self, *, user_id, subdomain, idempotency_key, fingerprint):
        order_id = self.keys.get((user_id, subdomain, idempotency_key))
        if not order_id:
            return None
        stored, stored_fingerprint = self.orders[order_id]
        if stored_fingerprint != fingerprint:
            raise IdempotencyConflict
        return {key: value for key, value in stored.items() if not key.startswith("_")}

    def get_order(self, order_id, *, user_id, subdomain):
        entry = self.orders.get(order_id)
        if not entry:
            return None
        order = entry[0]
        if order["_user_id"] != user_id or order["subdomain"] != subdomain:
            return None
        return {key: value for key, value in order.items() if not key.startswith("_")}

    def cancel_order(self, order_id, *, user_id, subdomain):
        order = self.get_order(order_id, user_id=user_id, subdomain=subdomain)
        if order is None:
            return None
        stored = self.orders[order_id][0]
        stored["status"] = "cancelled"
        return self.get_order(order_id, user_id=user_id, subdomain=subdomain)

    def transition_order(
        self, order_id, *, user_id, subdomain, expected_status,
        target_status, actor_user_id, actor_role, idempotency_key,
    ):
        existing = self.lifecycle_events.get((order_id, idempotency_key))
        if existing:
            if existing != (expected_status, target_status, actor_user_id, actor_role):
                raise IdempotencyConflict
            return self.get_order(order_id, user_id=user_id, subdomain=subdomain)
        order = self.get_order(order_id, user_id=user_id, subdomain=subdomain)
        if order is None:
            return None
        if order["status"] != expected_status:
            raise IdempotencyConflict
        allowed = {
            "restaurant_partner": {
                "confirmed": {"preparing", "rejected"},
                "preparing": {"ready_for_pickup"},
            },
            "delivery_partner": {
                "ready_for_pickup": {"assigned_to_delivery"},
                "assigned_to_delivery": {"delivery_accepted"},
                "delivery_accepted": {"picked_up"},
                "picked_up": {"out_for_delivery"},
                "out_for_delivery": {"delivered"},
            },
        }
        if target_status not in allowed.get(actor_role, {}).get(expected_status, set()):
            raise IdempotencyConflict
        stored = self.orders[order_id][0]
        if actor_role == "delivery_partner":
            if target_status == "assigned_to_delivery":
                if stored["delivery_partner_user_id"] is not None:
                    raise IdempotencyConflict
                stored["delivery_partner_user_id"] = actor_user_id
            elif stored["delivery_partner_user_id"] != actor_user_id:
                raise IdempotencyConflict
        stored["status"] = target_status
        self.lifecycle_events[(order_id, idempotency_key)] = (
            expected_status, target_status, actor_user_id, actor_role,
        )
        return self.get_order(order_id, user_id=user_id, subdomain=subdomain)


repository = MemoryOrderRepository()
app.dependency_overrides[get_order_repository] = lambda: repository


class MemoryCatalogRepository:
    def health(self):
        return True

    def list_restaurants(self):
        return [self.get_restaurant(slug) for slug in sorted(menu_main.MENUS)]

    def get_restaurant(self, subdomain):
        menu = menu_main.MENUS.get(subdomain)
        if menu is None:
            return None
        metadata = dict(menu.get("metadata") or {})
        # Mirror PostgreSQL server defaults so unit fixtures exercise the same
        # eligibility path as real catalog rows unless a test overrides them.
        metadata.setdefault("is_active", True)
        metadata.setdefault("operational_status", "active")
        metadata.setdefault("verification_status", "approved")
        metadata.setdefault("accepting_orders", True)
        return {
            "subdomain": subdomain,
            "restaurant_name": menu["restaurant_name"],
            "business_type": menu.get("business_type") or metadata.get("business_type") or "restaurant",
            "items": menu["items"],
            **metadata,
        }


app.dependency_overrides[get_catalog_repository] = MemoryCatalogRepository


@pytest.fixture(autouse=True)
def reset_repository(monkeypatch):
    # API tests use a deliberately synthetic key. They must not depend on a
    # developer's local secret file or an exported environment variable.
    monkeypatch.setattr(menu_main, "MENU_SERVICE_API_KEY", TEST_MENU_SERVICE_KEY)
    repository.orders.clear()
    repository.keys.clear()
    repository.lifecycle_events.clear()
    yield
    repository.orders.clear()
    repository.keys.clear()
    repository.lifecycle_events.clear()


client = TestClient(
    app,
    headers={
        "X-Menu-Service-Key": TEST_MENU_SERVICE_KEY,
        "Idempotency-Key": "synthetic-checkout-key-0001",
    },
)


def test_storage_health_requires_migrated_menu_schema():
    repository = PostgresOrderRepository.__new__(PostgresOrderRepository)
    connection = MagicMock()
    repository.engine = MagicMock()
    repository.engine.connect.return_value.__enter__.return_value = connection
    # Readiness accepts later migrations while validating the tables this
    # service needs, so a future schema revision does not strand deployments.
    connection.scalar.return_value = "0002_future_menu_migration"

    assert repository.health() is True
    assert connection.execute.call_count == 4
    assert connection.scalar.call_args.args[0].text == (
        "SELECT version_num FROM menu_backend_alembic_version"
    )

    connection.scalar.return_value = None
    with pytest.raises(OrderStorageUnavailable):
        repository.health()


def valid_order():
    return {
        "restaurant_name": "Test Restaurant",
        "subdomain": "test",
        "user_id": "synthetic-user-001",
        "delivery_address": {
            "recipient_name": "Synthetic Test Recipient",
            "phone": "+919876543210",
            "house_building": "12 Test House",
            "street_locality": "Example Road",
            "landmark": None,
            "city": "Hyderabad",
            "state": "Telangana",
            "postal_code": "500001",
            "delivery_instructions": None,
        },
        "items": [
            {
                "item_id": "item-001",
                "title": "Chicken Biryani",
                "quantity": 2,
                "base_price": 220.0,
                "variation": {
                    "id": "regular",
                    "name": "Regular",
                    "price": "220",
                },
            }
        ],
    }


def test_health_endpoint():
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "menu-backend"}


def test_health_endpoint_stays_live_when_storage_is_unavailable(monkeypatch):
    def unavailable_repository():
        raise RuntimeError("private storage configuration")

    monkeypatch.setattr(menu_main, "get_order_repository", unavailable_repository)

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "menu-backend"}


def test_readiness_endpoint_checks_order_and_catalog_dependencies(monkeypatch):
    monkeypatch.setattr(menu_main, "get_order_repository", lambda: repository)
    monkeypatch.setattr(menu_main, "get_catalog_repository", lambda: MemoryCatalogRepository())

    response = client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {"orders": "ok", "catalog": "ok"}}


def test_readiness_endpoint_fails_closed_without_exposing_storage_error(monkeypatch):
    def unavailable_repository():
        raise RuntimeError("private database credentials and host")

    monkeypatch.setattr(menu_main, "get_order_repository", unavailable_repository)

    response = client.get("/ready")

    assert response.status_code == 503
    assert response.json() == {"detail": "Menu service dependencies are unavailable."}
    assert "private database" not in response.text


def test_readiness_endpoint_fails_when_order_repository_reports_unready(monkeypatch):
    class UnreadyOrderRepository:
        def health(self):
            return False

    monkeypatch.setattr(menu_main, "get_order_repository", lambda: UnreadyOrderRepository())
    monkeypatch.setattr(menu_main, "get_catalog_repository", lambda: MemoryCatalogRepository())

    response = client.get("/ready")

    assert response.status_code == 503


def test_order_endpoints_reject_unauthenticated_service_calls():
    headers = {"X-Menu-Service-Key": "wrong-service-key"}

    create_response = client.post(
        "/orders",
        json=valid_order(),
        headers=headers,
    )
    assert create_response.status_code == 401
    assert repository.orders == {}

    assert client.get(
        "/orders/ORD-UNKNOWN",
        params={"subdomain": "test", "user_id": "synthetic-user-001"},
        headers=headers,
    ).status_code == 401
    assert client.delete(
        "/orders/ORD-UNKNOWN",
        params={"subdomain": "test", "user_id": "synthetic-user-001"},
        headers=headers,
    ).status_code == 401


def test_order_endpoints_fail_closed_when_service_key_is_not_configured(monkeypatch):
    import main

    monkeypatch.setattr(main, "MENU_SERVICE_API_KEY", "")

    response = client.post("/orders", json=valid_order())

    assert response.status_code == 503
    assert "MENU_SERVICE_API_KEY" in response.json()["detail"]
    assert "at least 32 characters" in response.json()["detail"]


def test_missing_menu_database_url_returns_unready_response(monkeypatch):
    monkeypatch.delenv("MENU_DATABASE_URL", raising=False)
    get_order_repository.cache_clear()
    try:
        response = client.get("/ready")
    finally:
        get_order_repository.cache_clear()

    assert response.status_code == 503
    assert response.json()["detail"] == "Menu service dependencies are unavailable."


def test_valid_menu_request():
    response = client.get(
        "/",
        params={"subdomain": "test"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["restaurant_name"] == "Test Restaurant"
    assert body["subdomain"] == "test"
    assert body["business_type"] == "restaurant"
    assert "listing_type" in body
    assert body["item_count"] == len(body["items"])
    assert isinstance(body["categories"], list)
    assert body["available_item_count"] == sum(
        1 for item in body["items"] if item.get("available") is not False
    )


def test_get_menu_exposes_demo_listing_type_for_empty_catalogs(monkeypatch):
    monkeypatch.setitem(
        menu_main.MENUS,
        "hotel-shadab-charminar",
        {
            "restaurant_name": "Hotel Shadab",
            "business_type": "restaurant",
            "items": [],
            "metadata": {
                "listing_type": "demo",
                "description": "Discovery listing",
                "cuisine_types": ["Hyderabadi"],
                "address": "Charminar",
                "locality": "Charminar",
                "city": "Hyderabad",
                "delivery_available": False,
            },
        },
    )

    hidden = client.get("/", params={"subdomain": "hotel-shadab-charminar"})
    assert hidden.status_code == 404

    response = client.get(
        "/",
        params={"subdomain": "hotel-shadab-charminar", "include_demo": True},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["listing_type"] == "demo"
    assert body["item_count"] == 0
    assert body["items"] == []
    assert body["categories"] == []
    assert body["restaurant_name"] == "Hotel Shadab"
    assert body["subdomain"] == "hotel-shadab-charminar"
    assert body["business_type"] == "restaurant"


def test_customer_discovery_hides_acceptance_and_manual_fixtures(monkeypatch):
    monkeypatch.delitem(menu_main.MENUS, "test", raising=False)
    monkeypatch.setitem(
        menu_main.MENUS,
        "manual-restaurant",
        {
            "restaurant_name": "Manual Test Kitchen",
            "business_type": "restaurant",
            "items": [{"id": "m1", "title": "Thali", "base_price": 120, "available": True}],
            "metadata": {
                "listing_type": "local_fixture",
                "cuisine_types": ["synthetic", "Indian"],
                "description": "Synthetic local manual-testing business.",
                "verification_status": "approved",
                "operational_status": "active",
            },
        },
    )
    monkeypatch.setitem(
        menu_main.MENUS,
        "grocery-027eb3c8dc",
        {
            "restaurant_name": "Acceptance Grocery",
            "business_type": "grocery",
            "items": [{"id": "g1", "title": "Organic Pears", "base_price": 40, "available": True}],
            "metadata": {
                "listing_type": "local_fixture",
                "cuisine_types": ["grocery"],
                "description": "Disposable grocery acceptance store",
                "verification_status": "approved",
                "operational_status": "active",
            },
        },
    )
    monkeypatch.setitem(
        menu_main.MENUS,
        "partner-kitchen",
        {
            "restaurant_name": "Partner Kitchen",
            "business_type": "restaurant",
            "items": [{"id": "p1", "title": "Rice Bowl", "base_price": 90, "available": True}],
            "metadata": {
                "listing_type": "local_fixture",
                "owner_user_id": 99,
                "cuisine_types": ["Indian"],
                "description": "Approved partner restaurant.",
                "verification_status": "approved",
                "operational_status": "active",
            },
        },
    )

    public = client.get("/restaurants").json()
    assert [row["subdomain"] for row in public["restaurants"]] == ["partner-kitchen"]
    assert public["total"] == 1
    assert client.get("/restaurants/manual-restaurant").status_code == 404
    assert client.get("/restaurants/grocery-027eb3c8dc").status_code == 404
    assert client.get("/restaurants/partner-kitchen").status_code == 200

    internal = client.get(
        "/restaurants",
        params={"include_internal": True, "business_type": "grocery"},
    ).json()
    assert [row["subdomain"] for row in internal["restaurants"]] == ["grocery-027eb3c8dc"]
    assert client.get(
        "/restaurants/grocery-027eb3c8dc",
        params={"include_internal": True},
    ).status_code == 200
    assert client.get(
        "/products",
        params={"subdomain": "grocery-027eb3c8dc", "q": "Pears"},
    ).json()["products"] == []
    assert client.get(
        "/products",
        params={
            "subdomain": "grocery-027eb3c8dc",
            "q": "Pears",
            "include_internal": True,
        },
    ).json()["products"][0]["id"] == "g1"


def test_restaurant_discovery_lists_configured_service_catalogs():
    response = client.get("/restaurants")

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert (body["offset"], body["limit"]) == (0, 50)
    assert body["restaurants"] == [{
        "subdomain": "test", "name": "Test Restaurant", "business_type": "restaurant",
        "item_count": 197,
        "available_item_count": 197, "description": None, "cuisine_types": [],
        "address": None, "locality": None, "city": None, "state": None,
        "country": None, "postal_code": None, "latitude": None, "longitude": None,
        "source_url": None, "coordinate_source_url": None, "listing_type": None,
        "average_rating": None, "delivery_estimate_minutes": None,
        "minimum_order_value": None, "delivery_available": None,
        "menu_price_min": min(float(item["base_price"]) for item in menu_main.MENUS["test"]["items"]),
        "menu_price_max": max(float(item["base_price"]) for item in menu_main.MENUS["test"]["items"]),
        "vegetarian_available": any(item.get("is_vegetarian") is True for item in menu_main.MENUS["test"]["items"]),
        "non_vegetarian_available": any(item.get("is_vegetarian") is False for item in menu_main.MENUS["test"]["items"]),
        "searchable_dishes": [item["title"] for item in menu_main.MENUS["test"]["items"]],
        "searchable_menu_terms": list(dict.fromkeys(
            str(item[field]).strip()
            for item in menu_main.MENUS["test"]["items"]
            for field in ("category", "ingredients")
            if item.get(field)
        )),
    }]
    assert body["facets"] == {"cities": [], "cuisines": [], "localities": []}


def test_restaurant_list_can_filter_by_business_type(monkeypatch):
    restaurant = {
        "restaurant_name": "Filter Kitchen",
        "business_type": "restaurant",
        "items": [{"id": "r1", "title": "Rice", "base_price": 120, "available": True, "is_vegetarian": True}],
        "metadata": {"cuisine_types": ["Indian"], "city": "Hyderabad", "listing_type": "local_fixture"},
    }
    grocery = {
        "restaurant_name": "Filter Grocer",
        "business_type": "grocery",
        "items": [{"id": "g1", "title": "Milk", "base_price": 40, "available": True, "is_vegetarian": True}],
        "metadata": {"cuisine_types": ["grocery"], "listing_type": "local_fixture"},
    }
    monkeypatch.setitem(menu_main.MENUS, "filter-kitchen", restaurant)
    monkeypatch.setitem(menu_main.MENUS, "filter-grocer", grocery)
    monkeypatch.delitem(menu_main.MENUS, "test", raising=False)

    restaurants_only = client.get("/restaurants", params={"business_type": "restaurant"}).json()
    groceries_only = client.get("/restaurants", params={"business_type": "grocery"}).json()
    assert [row["subdomain"] for row in restaurants_only["restaurants"]] == ["filter-kitchen"]
    assert restaurants_only["restaurants"][0]["business_type"] == "restaurant"
    assert [row["subdomain"] for row in groceries_only["restaurants"]] == ["filter-grocer"]
    assert groceries_only["restaurants"][0]["business_type"] == "grocery"
    assert "grocery" not in [facet["name"].casefold() for facet in restaurants_only["facets"]["cuisines"]]
    assert "synthetic" not in [facet["name"].casefold() for facet in restaurants_only["facets"]["cuisines"]]


def test_restaurant_locality_facets_scope_to_selected_city(monkeypatch):
    hyd = {
        "restaurant_name": "Hyd Local Cafe",
        "business_type": "restaurant",
        "items": [{"id": "h1", "title": "Tea", "base_price": 40, "available": True, "is_vegetarian": True}],
        "metadata": {
            "cuisine_types": ["Cafe"],
            "city": "Hyderabad",
            "locality": "Banjara Hills",
            "listing_type": "local_fixture",
        },
    }
    blr = {
        "restaurant_name": "Blr Local Cafe",
        "business_type": "restaurant",
        "items": [{"id": "b1", "title": "Coffee", "base_price": 50, "available": True, "is_vegetarian": True}],
        "metadata": {
            "cuisine_types": ["Cafe"],
            "city": "Bengaluru",
            "locality": "Indiranagar",
            "listing_type": "local_fixture",
        },
    }
    monkeypatch.setitem(menu_main.MENUS, "hyd-local-cafe", hyd)
    monkeypatch.setitem(menu_main.MENUS, "blr-local-cafe", blr)
    monkeypatch.delitem(menu_main.MENUS, "test", raising=False)

    all_localities = {
        facet["name"]
        for facet in client.get("/restaurants", params={"business_type": "restaurant"}).json()["facets"]["localities"]
    }
    hyd_localities = {
        facet["name"]
        for facet in client.get(
            "/restaurants",
            params={"business_type": "restaurant", "city": "Hyderabad"},
        ).json()["facets"]["localities"]
    }
    assert "Banjara Hills" in all_localities
    assert "Indiranagar" in all_localities
    assert "Banjara Hills" in hyd_localities
    assert "Indiranagar" not in hyd_localities


def test_product_search_scopes_to_store_and_query(monkeypatch):
    grocery = {
        "restaurant_name": "Produce Market",
        "business_type": "grocery",
        "items": [
            {"id": "apple-1", "title": "Organic Apples", "category": "Produce", "base_price": 120, "available": True},
            {"id": "milk-1", "title": "Farm Milk", "category": "Dairy", "base_price": 40, "available": True},
        ],
        "metadata": {
            "listing_type": "local_fixture",
            "owner_user_id": 7,
            "cuisine_types": ["grocery"],
            "description": "Neighborhood produce market.",
            "verification_status": "approved",
            "operational_status": "active",
        },
    }
    monkeypatch.setitem(menu_main.MENUS, "produce-market", grocery)
    monkeypatch.delitem(menu_main.MENUS, "test", raising=False)

    produce = client.get("/products", params={"q": "apple", "subdomain": "produce-market"}).json()
    assert [item["id"] for item in produce["products"]] == ["apple-1"]
    assert produce["products"][0]["category"] == "Produce"
    assert produce["products"][0]["store_name"] == "Produce Market"


def test_restaurant_details_include_real_menu_categories_and_items():
    response = client.get("/restaurants/test")

    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "Test Restaurant"
    assert body["subdomain"] == "test"
    assert body["item_count"] == len(body["items"]) == 197
    assert body["available_item_count"] == 197
    assert len(body["categories"]) == 18
    assert body["items"][0]["title"] == "Chicken Biryani"
    assert body["items"][0]["base_price"] == 220.0
    assert body["items"][0]["available"] is True


def test_restaurant_category_and_dish_search_are_scoped_to_that_restaurant():
    filtered = client.get("/restaurants/test", params={"category":"Biryani"})
    assert filtered.status_code == 200
    body = filtered.json()
    assert body["total_item_count"] == 197
    assert body["categories"] == ["Biryani"]
    assert body["items"] and all(item["category"] == "Biryani" for item in body["items"])
    searched = client.get("/restaurants/test", params={"q":"Chicken Biryani"})
    assert searched.status_code == 200
    assert all("chicken biryani" in item["title"].casefold() or "chicken biryani" in item["description"].casefold()
               for item in searched.json()["items"])
    category_search = client.get("/restaurants/test", params={"q":"Indian Vegetarian Mains"})
    assert category_search.status_code == 200
    assert category_search.json()["items"]
    assert all(item["category"] == "Indian Vegetarian Mains" for item in category_search.json()["items"])


def test_unknown_restaurant_details_return_not_found():
    response = client.get("/restaurants/not-configured")

    assert response.status_code == 404


def test_restaurant_search_filters_city_cuisine_locality_and_dish(monkeypatch):
    original = menu_main.MENUS["test"]
    other = {
        "restaurant_name": "Demo Cafe",
        "items": [{"id":"cafe-1","title":"Cardamom Tea","category":"Drinks","base_price":80,"available":True,"is_vegetarian":True}],
        "metadata": {"cuisine_types":["Cafe"],"city":"Hyderabad","locality":"Red Hills","listing_type":"demo","average_rating":3.8,"delivery_estimate_minutes":35,"minimum_order_value":100,"delivery_available":False},
    }
    local = {**original, "metadata": {"cuisine_types":["Hyderabadi"],"city":"Hyderabad","locality":"Chikkadpally","listing_type":"local_fixture","average_rating":4.6,"delivery_estimate_minutes":25,"minimum_order_value":50,"delivery_available":True}}
    monkeypatch.setitem(menu_main.MENUS, "test", local)
    monkeypatch.setitem(menu_main.MENUS, "demo-cafe", other)

    # Customer discovery excludes demos before totals/facets/pagination.
    assert client.get("/restaurants", params={"city":"Hyderabad","cuisine":"Cafe","locality":"Red Hills"}).json()["total"] == 0
    assert client.get("/restaurants", params={"q":"Cardamom Tea"}).json()["total"] == 0
    assert client.get("/restaurants", params={"q":"Hyderabadi"}).json()["total"] == 1
    assert client.get("/restaurants", params={"offset":0,"limit":1}).json()["total"] == 1
    available = client.get("/restaurants", params={"delivery":"available","sort":"rating","limit":1}).json()
    assert [row["subdomain"] for row in available["restaurants"]] == ["test"]
    assert available["facets"] == {
        "cities": [{"name": "Hyderabad", "count": 1}],
        "cuisines": [{"name": "Hyderabadi", "count": 1}],
        "localities": [{"name": "Chikkadpally", "count": 1}],
    }
    sorted_by_eta = client.get("/restaurants", params={"sort":"delivery-time"}).json()
    assert [row["subdomain"] for row in sorted_by_eta["restaurants"]] == ["test"]
    assert client.get("/restaurants", params={"delivery":"unavailable"}).json()["total"] == 0
    assert client.get("/restaurants", params={"diet":"vegetarian"}).json()["total"] == 1
    assert client.get("/restaurants", params={"menu_price":"under-200"}).json()["total"] == 1
    assert client.get("/restaurants", params={"min_rating":4.5}).json()["restaurants"][0]["subdomain"] == "test"

    # Authorized internal callers can still inspect demos with include_demo
    # or include_internal (service key required).
    internal = client.get(
        "/restaurants",
        params={"include_demo": True, "q": "Cardamom Tea"},
    ).json()
    assert [row["subdomain"] for row in internal["restaurants"]] == ["demo-cafe"]
    assert client.get(
        "/restaurants/demo-cafe",
        params={"include_demo": True},
    ).status_code == 200
    assert client.get(
        "/restaurants/demo-cafe",
        params={"include_internal": True},
    ).status_code == 200
    assert client.get("/restaurants/demo-cafe").status_code == 404

    # include_demo / include_internal without a valid service key must not bypass.
    public_client = TestClient(app)
    assert public_client.get(
        "/restaurants",
        params={"include_demo": True},
    ).json()["total"] == 1
    assert public_client.get(
        "/restaurants",
        params={"include_internal": True},
    ).json()["total"] == 1
    assert public_client.get(
        "/restaurants/demo-cafe",
        params={"include_demo": True},
    ).status_code == 404
    assert public_client.get(
        "/restaurants/demo-cafe",
        params={"include_internal": True},
    ).status_code == 404


def test_cities_endpoint_lists_only_configured_cities(monkeypatch):
    monkeypatch.setitem(menu_main.MENUS["test"], "metadata", {"city":"Hyderabad","state":"Telangana","country":"India"})
    assert client.get("/cities").json() == {"cities":[{"name":"Hyderabad","state":"Telangana","country":"India"}]}


def test_dish_image_registry_has_unique_files_hashes_and_source_metadata():
    repo_root = Path(__file__).resolve().parents[1]
    manifest = json.loads((repo_root / "frontend/public/images/food/asset-registry.json").read_text(encoding="utf-8"))
    urls = [entry["url"] for entry in manifest]
    hashes = [entry["sha256"] for entry in manifest]
    dish_ids = [entry["dishId"] for entry in manifest]
    assert len(urls) == len(set(urls))
    assert len(hashes) == len(set(hashes))
    assert len(dish_ids) == len(set(dish_ids))
    for entry in manifest:
        asset_path = repo_root / "frontend/public" / entry["url"].lstrip("/")
        assert asset_path.is_file()
        assert hashlib.sha256(asset_path.read_bytes()).hexdigest() == entry["sha256"]
        assert entry["source"].startswith("https://") and entry["license"] and entry["alt"]


def test_restaurant_menu_has_a_complete_structured_catalog():
    response = client.get("/", params={"subdomain": "test"})

    assert response.status_code == 200
    body = response.json()
    items = body["items"]
    categories = {item["category"] for item in items}
    expected_categories = {
        "Soups", "Vegetarian Starters", "Non-Vegetarian Starters",
        "Tandoor and Grilled", "Indian Vegetarian Mains", "Indian Non-Vegetarian Mains",
        "Dal and Lentils", "Biryani", "Rice and Pulao", "Chinese and Indo-Chinese",
        "Breads and Rotis", "Salads and Accompaniments", "Burgers, Sandwiches and Wraps",
        "Pizza and Pasta", "Breakfast", "Kids Menu", "Desserts", "Beverages",
    }

    assert len(items) >= 150
    assert categories == expected_categories
    assert len({item["id"] for item in items}) == len(items)
    assert len({item["title"].casefold() for item in items}) == len(items)
    assert all(isinstance(item["base_price"], (int, float)) and item["base_price"] > 0 for item in items)
    assert all(isinstance(item["is_vegetarian"], bool) for item in items)
    assert all(item["available"] is True and isinstance(item["tags"], list) for item in items)
    original_items = {item["id"]: item for item in items if item["id"].startswith("item-00")}
    assert set(original_items) == {"item-001", "item-002", "item-003", "item-004", "item-005"}
    assert [variation["id"] for variation in original_items["item-001"]["variations"]] == ["regular", "large"]
    assert [variation["price"] for variation in original_items["item-001"]["variations"]] == ["220", "280"]


def test_valid_order_creation_and_total_calculation():
    response = client.post(
        "/orders",
        json=valid_order(),
    )

    assert response.status_code == 201

    body = response.json()

    assert body["order_id"].startswith("ORD-")
    assert len(body["order_id"]) == len("ORD-") + 32
    assert body["subtotal"] == 440.0
    assert body["status"] == "confirmed"

    assert body["items"][0]["variation"]["id"] == "regular"
    assert body["items"][0]["variation"]["name"] == "Regular"
    assert body["items"][0]["base_price"] == 220.0


def test_order_pricing_adjustment_is_bounded_by_authoritative_subtotal():
    payload = valid_order()
    payload["pricing_adjustment"] = {
        "coupon_code": " SAVE20 ",
        "discount_amount": "40.00",
    }

    response = client.post(
        "/orders",
        json=payload,
        headers={"Idempotency-Key": "pricing-adjustment-valid-01"},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["subtotal"] == 440.0
    assert body["discount_amount"] == 40.0
    assert body["coupon_code"] == "SAVE20"
    assert body["final_total"] == 400.0

    payload = valid_order()
    payload["pricing_adjustment"] = {
        "coupon_code": "SAVE20",
        "discount_amount": "440.01",
    }
    rejected = client.post(
        "/orders",
        json=payload,
        headers={"Idempotency-Key": "pricing-adjustment-too-large-01"},
    )
    assert rejected.status_code == 422


def test_combined_coupon_and_loyalty_adjustments_are_bounded_by_subtotal():
    payload = valid_order()
    payload["pricing_adjustment"] = {
        "coupon_code": "SAVE20",
        "discount_amount": "40.00",
        "loyalty_discount_amount": "20.00",
        "loyalty_points_redeemed": 40,
    }
    response = client.post(
        "/orders",
        json=payload,
        headers={"Idempotency-Key": "coupon-loyalty-total-001"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["discount_amount"] == 40
    assert body["loyalty_discount_amount"] == 20
    assert body["loyalty_points_redeemed"] == 40
    assert body["final_total"] == 380

    payload = valid_order()
    payload["pricing_adjustment"] = {
        "coupon_code": "SAVE20",
        "discount_amount": "300.00",
        "loyalty_discount_amount": "200.00",
        "loyalty_points_redeemed": 400,
    }
    rejected = client.post(
        "/orders",
        json=payload,
        headers={"Idempotency-Key": "coupon-loyalty-over-total-001"},
    )
    assert rejected.status_code == 422
    assert "combined discounts exceed" in rejected.json()["detail"].lower()


def test_large_variation_uses_authoritative_price():
    payload = valid_order()

    payload["items"][0]["quantity"] = 1
    payload["items"][0]["base_price"] = 280.0
    payload["items"][0]["variation"] = {
        "id": "large",
        "name": "Large",
        "price": "280",
    }

    response = client.post(
        "/orders",
        json=payload,
    )

    assert response.status_code == 201

    body = response.json()

    assert body["subtotal"] == 280.0
    assert body["items"][0]["variation"]["id"] == "large"
    assert body["items"][0]["base_price"] == 280.0


def test_large_variation_rejects_wrong_submitted_price():
    payload = valid_order()

    payload["items"][0]["base_price"] = 220.0
    payload["items"][0]["variation"] = {
        "id": "large",
        "name": "Large",
        "price": "280",
    }

    assert (
        client.post(
            "/orders",
            json=payload,
        ).status_code
        == 400
    )


def test_no_variation_item_accepts_order_without_variation():
    payload = valid_order()

    payload["items"][0] = {
        "item_id": "item-003",
        "title": "Masala Dosa",
        "quantity": 2,
        "base_price": 100.0,
        "variation": None,
    }

    response = client.post(
        "/orders",
        json=payload,
    )

    assert response.status_code == 201

    body = response.json()

    assert body["subtotal"] == 200.0
    assert body["items"][0]["variation"] is None
    assert body["items"][0]["base_price"] == 100.0


def test_no_variation_item_rejects_submitted_variation():
    payload = valid_order()

    payload["items"][0] = {
        "item_id": "item-003",
        "title": "Masala Dosa",
        "quantity": 1,
        "base_price": 100.0,
        "variation": {
            "id": "large",
            "name": "Large",
            "price": "100",
        },
    }

    assert (
        client.post(
            "/orders",
            json=payload,
        ).status_code
        == 400
    )


def test_invalid_restaurant():
    payload = valid_order()
    payload["restaurant_name"] = "Wrong Restaurant"

    assert (
        client.post(
            "/orders",
            json=payload,
        ).status_code
        == 400
    )


def test_invalid_item():
    payload = valid_order()
    payload["items"][0]["item_id"] = "item-999"

    assert (
        client.post(
            "/orders",
            json=payload,
        ).status_code
        == 400
    )


def test_invalid_quantity():
    payload = valid_order()
    payload["items"][0]["quantity"] = 0

    assert (
        client.post(
            "/orders",
            json=payload,
        ).status_code
        == 422
    )


def test_negative_quantity_is_rejected():
    payload = valid_order()
    payload["items"][0]["quantity"] = -1

    assert client.post("/orders", json=payload).status_code == 422


def test_explicitly_unavailable_item_cannot_be_ordered(monkeypatch):
    from main import MENUS

    original_items = MENUS["test"]["items"]
    monkeypatch.setitem(
        MENUS["test"],
        "items",
        [{**original_items[0], "available": False}],
    )

    response = client.post("/orders", json=valid_order())

    assert response.status_code == 409
    assert response.json()["detail"] == "Menu item is not currently available"


def test_invalid_price():
    payload = valid_order()
    payload["items"][0]["base_price"] = 1.0

    assert (
        client.post(
            "/orders",
            json=payload,
        ).status_code
        == 400
    )


def test_non_finite_authoritative_menu_price_fails_closed(monkeypatch):
    menu_item = menu_main.MENUS["test"]["items"][2]
    monkeypatch.setitem(menu_item, "base_price", float("nan"))
    payload = valid_order()
    payload["items"] = [{
        "item_id": "item-003",
        "title": "Masala Dosa",
        "quantity": 1,
        "base_price": 100.0,
        "variation": None,
    }]

    response = client.post(
        "/orders",
        json=payload,
        headers={"Idempotency-Key": "nan-menu-price-test-001"},
    )

    assert response.status_code == 409
    assert "invalid pricing" in response.json()["detail"].lower()
    assert repository.orders == {}


def test_invalid_variation():
    payload = valid_order()

    payload["items"][0]["variation"] = {
        "id": "medium",
        "name": "Medium",
        "price": "250",
    }

    assert (
        client.post(
            "/orders",
            json=payload,
        ).status_code
        == 400
    )


def test_missing_variation_for_item_with_variations():
    payload = valid_order()
    payload["items"][0]["variation"] = None

    assert (
        client.post(
            "/orders",
            json=payload,
        ).status_code
        == 400
    )


def test_empty_order():
    payload = valid_order()
    payload["items"] = []

    assert (
        client.post(
            "/orders",
            json=payload,
        ).status_code
        == 422
    )


@pytest.mark.parametrize("field,value", [("phone", "123"), ("postal_code", "000000"), ("recipient_name", "  "), ("delivery_instructions", "x" * 501)])
def test_order_rejects_invalid_delivery_address(field, value):
    payload = valid_order()
    payload["delivery_address"][field] = value
    response = client.post("/orders", json=payload, headers={"Idempotency-Key": "invalid-address-001"})
    assert response.status_code == 422


def test_order_lookup_and_missing_order_lookup():
    created_response = client.post(
        "/orders",
        json=valid_order(),
    )

    assert created_response.status_code == 201
    created = created_response.json()

    assert client.get(
        f"/orders/{created['order_id']}",
        params={"subdomain": "test", "user_id": "synthetic-user-001"},
    ).json() == created
    assert client.get(
        "/orders/ORD-MISSING",
        params={"subdomain": "test", "user_id": "synthetic-user-001"},
    ).status_code == 404


def test_internal_order_lifecycle_transition_is_idempotent_and_tenant_scoped():
    created = client.post(
        "/orders",
        json=valid_order(),
        headers={"Idempotency-Key": "lifecycle-create-key-01"},
    ).json()
    order_id = created["order_id"]
    transition_headers = {"Idempotency-Key": "lifecycle-restaurant-key-01"}
    body = {
        "user_id": "synthetic-user-001",
        "subdomain": "test",
        "expected_status": "confirmed",
        "target_status": "preparing",
        "actor_user_id": "synthetic-restaurant-user",
        "actor_role": "restaurant_partner",
    }

    first = client.post(
        f"/orders/{order_id}/lifecycle",
        params={"subdomain": "test"},
        json=body,
        headers=transition_headers,
    )
    retry = client.post(
        f"/orders/{order_id}/lifecycle",
        params={"subdomain": "test"},
        json=body,
        headers=transition_headers,
    )

    assert first.status_code == retry.status_code == 200
    assert first.json()["status"] == retry.json()["status"] == "preparing"
    assert len(repository.lifecycle_events) == 1
    assert client.post(
        f"/orders/{order_id}/lifecycle",
        params={"subdomain": "other-tenant"},
        json={**body, "subdomain": "other-tenant"},
        headers={"Idempotency-Key": "lifecycle-wrong-tenant"},
    ).status_code == 404


def test_internal_order_lifecycle_rejects_invalid_transitions_and_keys():
    created = client.post(
        "/orders",
        json=valid_order(),
        headers={"Idempotency-Key": "lifecycle-create-key-02"},
    ).json()
    body = {
        "user_id": "synthetic-user-001",
        "subdomain": "test",
        "expected_status": "confirmed",
        "target_status": "delivered",
        "actor_user_id": "synthetic-delivery-user",
        "actor_role": "delivery_partner",
    }
    assert client.post(
        f"/orders/{created['order_id']}/lifecycle",
        params={"subdomain": "test"},
        json=body,
        headers={"Idempotency-Key": "lifecycle-invalid-transition"},
    ).status_code == 409
    assert client.post(
        f"/orders/{created['order_id']}/lifecycle",
        params={"subdomain": "test"},
        json=body,
        headers={"Idempotency-Key": "short"},
    ).status_code == 400


def test_idempotency_replays_same_order_and_conflicts_on_changed_payload():
    key = "stable-checkout-intent-001"
    first = client.post("/orders", json=valid_order(), headers={"Idempotency-Key": key})
    retry = client.post("/orders", json=valid_order(), headers={"Idempotency-Key": key})

    assert first.status_code == retry.status_code == 201
    assert retry.json() == first.json()
    assert len(repository.orders) == 1

    changed = valid_order()
    changed["items"][0]["quantity"] += 1
    conflict = client.post("/orders", json=changed, headers={"Idempotency-Key": key})
    assert conflict.status_code == 409
    assert len(repository.orders) == 1


def test_idempotency_scope_isolated_by_user_and_order_ownership():
    key = "user-scoped-checkout-01"
    owner = client.post("/orders", json=valid_order(), headers={"Idempotency-Key": key})
    other_payload = valid_order()
    other_payload["user_id"] = "synthetic-user-002"
    other = client.post("/orders", json=other_payload, headers={"Idempotency-Key": key})

    assert owner.status_code == other.status_code == 201
    assert owner.json()["order_id"] != other.json()["order_id"]
    assert client.get(
        f"/orders/{owner.json()['order_id']}",
        params={"subdomain": "test", "user_id": "synthetic-user-002"},
    ).status_code == 404


@pytest.mark.parametrize("key", [None, "", "   ", "x" * 129])
def test_substitution_decision_rejects_missing_or_invalid_idempotency_key(key):
    headers = {"Idempotency-Key": "" if key is None else key}
    response = client.post(
        "/orders/nonexistent/substitutions/1/decision",
        params={"subdomain": "test"},
        json={"user_id": "synthetic-user-001", "approved": True},
        headers=headers,
    )
    assert response.status_code == 422


@pytest.mark.parametrize("payload", [
    '{"order_id":"ORD-1","item_id":1,"status":"approved"}',
    '{',
    '{"version":1,"request":{},"result":{}}',
    '{"version":2,"request":{"user_id":"u","approved":true,"note":null},"result":{"order_id":"ORD-1","item_id":1,"status":"approved"}}',
    '{"version":1,"request":{"user_id":"u","approved":true,"note":null},"result":{"order_id":"ORD-1","item_id":1,"status":"approved"}}',
    '{"version":1,"request":{"user_id":"u","approved":true,"note":null},"result":{"order_id":"ORD-1","item_id":1,"status":"rejected","unexpected":true}}',
])
def test_substitution_replay_rejects_legacy_or_malformed_records(payload):
    request = {"user_id": "u", "approved": True, "note": None}
    with pytest.raises(menu_main.HTTPException) as exc:
        menu_main._substitution_decision_replay(payload, "u", request)
    assert exc.value.status_code == 409


def test_substitution_replay_accepts_matching_versioned_record_and_conflicts_on_payload_change():
    request = {"user_id": "u", "approved": True, "note": None}
    result = {
        "order_id": "ORD-1", "item_id": 1, "status": "approved",
        "price_delta": 2.0, "subtotal": 12.0, "final_total": 12.0,
        "original_item_id": "a", "original_title": "A", "original_quantity": 1,
        "substitute_item_id": "b", "substitute_title": "B",
        "substitute_quantity": 1, "substitute_unit_price": 12.0,
    }
    record = json.dumps({"version": 1, "request": request, "result": result})
    assert menu_main._substitution_decision_replay(
        record, "u", request, expected_order_id="ORD-1", expected_item_id=1
    ) == result
    with pytest.raises(menu_main.HTTPException) as exc:
        menu_main._substitution_decision_replay(record, "u", {**request, "approved": False})
    assert exc.value.status_code == 409
    with pytest.raises(menu_main.HTTPException) as exc:
        menu_main._substitution_decision_replay(
            record, "u", request, expected_order_id="ORD-2", expected_item_id=1
        )
    assert exc.value.status_code == 409


def test_substitution_replay_accepts_a_complete_rejected_record():
    request = {"user_id": "u", "approved": False, "note": "Unavailable"}
    result = {"order_id": "ORD-1", "item_id": 1, "status": "rejected"}
    record = json.dumps({"version": 1, "request": request, "result": result})
    assert menu_main._substitution_decision_replay(record, "u", request) == result

def test_successful_cancellation_and_lookup_remains_available():
    created_response = client.post(
        "/orders",
        json=valid_order(),
    )

    assert created_response.status_code == 201

    created = created_response.json()

    cancelled = client.delete(
        f"/orders/{created['order_id']}",
        params={"subdomain": "test", "user_id": "synthetic-user-001"},
    )

    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    assert (
        client.get(
            f"/orders/{created['order_id']}",
            params={"subdomain": "test", "user_id": "synthetic-user-001"},
        ).json()["status"]
        == "cancelled"
    )


def test_cancel_missing_or_already_cancelled_order():
    assert (
        client.delete(
            "/orders/ORD-MISSING",
            params={"subdomain": "test", "user_id": "synthetic-user-001"},
        ).status_code
        == 404
    )

    created_response = client.post(
        "/orders",
        json=valid_order(),
    )

    assert created_response.status_code == 201

    created = created_response.json()

    assert (
        client.delete(
            f"/orders/{created['order_id']}",
            params={"subdomain": "test", "user_id": "synthetic-user-001"},
        ).status_code
        == 200
    )

    assert (
        client.delete(
            f"/orders/{created['order_id']}",
            params={"subdomain": "test", "user_id": "synthetic-user-001"},
        ).status_code
        == 200
    )


def test_order_lookup_and_cancellation_reject_wrong_tenant_before_mutation():
    try:
        created_response = client.post(
            "/orders", json=valid_order(),
            headers={"Idempotency-Key": "tenant-check-key-01"},
        )
        assert created_response.status_code == 201
        order_id = created_response.json()["order_id"]

        assert client.get(
            f"/orders/{order_id}",
            params={"subdomain": "another-tenant", "user_id": "synthetic-user-001"},
        ).status_code == 404

        rejected_cancel = client.delete(
            f"/orders/{order_id}",
            params={"subdomain": "another-tenant", "user_id": "synthetic-user-001"},
        )
        assert rejected_cancel.status_code == 404

        still_confirmed = client.get(
            f"/orders/{order_id}",
            params={"subdomain": "test", "user_id": "synthetic-user-001"},
        )
        assert still_confirmed.status_code == 200
        assert still_confirmed.json()["status"] == "confirmed"
    finally:
        repository.orders.clear()
        repository.keys.clear()
