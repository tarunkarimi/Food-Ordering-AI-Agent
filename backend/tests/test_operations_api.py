import json
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.api.dependencies import AuthenticatedSession, get_current_session
from src.db.base import Base
from src.db.database import get_db
from src.db.models import User, UserRoleAssignment
from src.main import app
from src.services.order_history import create_order_history


@pytest.fixture
def api_context():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    seed_db = factory()

    def override_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    client = TestClient(app)
    yield seed_db, client
    app.dependency_overrides.pop(get_current_session, None)
    app.dependency_overrides.pop(get_db, None)
    seed_db.close()
    Base.metadata.drop_all(engine)
    engine.dispose()


def _user(db, label):
    user = User(
        email=f"{label}-{uuid4().hex}@example.test",
        password_hash="not-a-real-password-hash",
    )
    db.add(user)
    db.flush()
    return user


def _sign_in(client, user):
    app.dependency_overrides[get_current_session] = lambda: AuthenticatedSession(
        user=user,
        session=SimpleNamespace(id="test-session"),
    )


def test_restaurant_operations_are_tenant_scoped_and_customer_tracking_is_persistent(
    api_context, monkeypatch
):
    db, client = api_context
    customer = _user(db, "ops-api-customer")
    partner = _user(db, "ops-api-partner")
    other_partner = _user(db, "ops-api-other")
    db.add_all(
        [
            UserRoleAssignment(
                user_id=partner.id,
                role="restaurant_partner",
                restaurant_subdomain="shop-a",
            ),
            UserRoleAssignment(
                user_id=other_partner.id,
                role="restaurant_partner",
                restaurant_subdomain="shop-b",
            ),
        ]
    )
    order = create_order_history(
        db,
        user_id=customer.id,
        order_id=f"OPS-{uuid4().hex}",
        restaurant_name="Shop A",
        subdomain="shop-a",
        status="confirmed",
        subtotal=Decimal("45.00"),
        total_items=1,
        items=[{"item_id": "meal", "title": "Meal", "quantity": 1, "base_price": 45}],
    )
    db.commit()
    monkeypatch.setattr(
        "src.services.operations._menu_transition",
        lambda **kwargs: {
            "order_id": kwargs["order"].order_id,
            "status": kwargs["target_status"],
        },
    )

    _sign_in(client, customer)
    assert client.get("/api/operations/restaurant/orders").status_code == 403
    assert client.get("/api/operations/admin/campaigns").status_code == 403

    _sign_in(client, partner)
    own_orders = client.get(
        "/api/operations/restaurant/orders",
        params={"subdomain": "shop-a"},
    )
    assert own_orders.status_code == 200
    assert [item["order_id"] for item in own_orders.json()["orders"]] == [order.order_id]
    assert client.get(
        "/api/operations/restaurant/orders",
        params={"subdomain": "shop-b"},
    ).status_code == 403

    transitioned = client.post(
        f"/api/operations/restaurant/orders/{order.order_id}/transition",
        params={"subdomain": "shop-a"},
        headers={"Idempotency-Key": "restaurant-transition-api-1"},
        json={"status": "preparing", "note": "Kitchen started"},
    )
    assert transitioned.status_code == 200
    assert transitioned.json()["order"]["status"] == "preparing"

    _sign_in(client, customer)
    tracked = client.get(f"/api/orders/{order.order_id}")
    assert tracked.status_code == 200
    assert [event["status"] for event in tracked.json()["timeline"]] == [
        "confirmed",
        "preparing",
    ]


def test_campaign_endpoints_require_trusted_role_and_audit_changes(api_context):
    db, client = api_context
    customer = _user(db, "ops-api-untrusted")
    administrator = _user(db, "ops-api-admin")
    db.add(
        UserRoleAssignment(
            user_id=administrator.id,
            role="administrator",
            is_active=True,
        )
    )
    db.commit()

    _sign_in(client, customer)
    assert client.post(
        "/api/operations/admin/campaigns",
        json={
            "code": "SAFE10",
            "description": "10 off",
            "promotion_type": "flat",
            "amount": "10",
            "owner_type": "platform",
        },
    ).status_code == 403

    _sign_in(client, administrator)
    created = client.post(
        "/api/operations/admin/campaigns",
        json={
            "code": f"SAFE-{uuid4().hex[:8]}",
            "description": "Platform launch offer",
            "promotion_type": "percentage",
            "amount": "10",
            "owner_type": "platform",
            "min_order_value": "50",
            "max_discount": "100",
            "max_redemptions": 20,
            "per_customer_limit": 1,
            "first_order_only": False,
        },
    )
    assert created.status_code == 201
    campaign_id = created.json()["id"]
    assert created.json()["is_active"] is False

    updated = client.patch(
        f"/api/operations/admin/campaigns/{campaign_id}",
        json={"description": "Updated platform launch offer"},
    )
    assert updated.status_code == 200
    activated = client.patch(
        f"/api/operations/admin/campaigns/{campaign_id}/activation",
        json={"is_active": True},
    )
    assert activated.status_code == 200
    assert activated.json()["is_active"] is True

    dashboard = client.get("/api/operations/admin/campaigns")
    assert dashboard.status_code == 200
    assert len(dashboard.json()["audit"]) == 3


def test_substitution_customer_scope_price_reconciliation_and_partner_tenant_authorization(
    api_context, monkeypatch
):
    db, client = api_context
    customer = _user(db, "substitution-customer")
    other_customer = _user(db, "substitution-other-customer")
    partner = _user(db, "substitution-partner")
    other_partner = _user(db, "substitution-other-partner")
    db.add_all(
        [
            UserRoleAssignment(user_id=partner.id, role="restaurant_partner", restaurant_subdomain="shop-a"),
            UserRoleAssignment(user_id=other_partner.id, role="restaurant_partner", restaurant_subdomain="shop-b"),
        ]
    )
    order = create_order_history(
        db,
        user_id=customer.id,
        order_id=f"SUB-{uuid4().hex}",
        restaurant_name="Shop A",
        subdomain="shop-a",
        status="confirmed",
        subtotal=Decimal("20.00"),
        total_items=1,
        items=[{"item_id": "original", "title": "Original", "quantity": 2, "base_price": 10}],
        final_total=Decimal("20.00"),
    )
    db.commit()
    upstream_calls = []
    approved_result = {
        "order_id": order.order_id,
        "item_id": 17,
        "status": "approved",
        "price_delta": 5,
        "subtotal": 25,
        "final_total": 25,
        "original_item_id": "original",
        "original_title": "Original",
        "original_quantity": 2,
        "substitute_item_id": "replacement",
        "substitute_title": "Replacement",
        "substitute_quantity": 2,
        "substitute_unit_price": 12.5,
    }

    def fake_upstream(method, path, **kwargs):
        upstream_calls.append((method, path, kwargs))
        if method == "GET":
            return {"order_id": order.order_id, "items": []}
        if path.endswith("/propose"):
            return {"order_id": order.order_id, "item_id": 17, "status": "proposed"}
        return approved_result

    monkeypatch.setattr("src.api.routes.operations._substitution_upstream", fake_upstream)

    _sign_in(client, other_customer)
    assert client.get(f"/api/operations/orders/{order.order_id}/substitutions").status_code == 404

    _sign_in(client, customer)
    assert client.post(
        f"/api/operations/orders/{order.order_id}/substitutions/17/decision",
        json={"approved": True},
    ).status_code == 422
    first = client.post(
        f"/api/operations/orders/{order.order_id}/substitutions/17/decision",
        headers={"Idempotency-Key": "customer-decision-001"},
        json={"approved": True, "note": "Approved"},
    )
    replay = client.post(
        f"/api/operations/orders/{order.order_id}/substitutions/17/decision",
        headers={"Idempotency-Key": "customer-decision-001"},
        json={"approved": True, "note": "Approved"},
    )
    assert first.status_code == replay.status_code == 200
    db.refresh(order)
    assert order.subtotal == Decimal("25.00")
    assert order.final_total == Decimal("25.00")
    saved_items = json.loads(order.items_json)
    assert saved_items[0]["item_id"] == "replacement"
    assert saved_items[0]["substitution_status"] == "approved"

    _sign_in(client, other_partner)
    assert client.get(
        f"/api/operations/restaurant/orders/{order.order_id}/substitutions",
        params={"subdomain": "shop-a"},
    ).status_code == 403

    _sign_in(client, partner)
    proposal = client.post(
        f"/api/operations/restaurant/orders/{order.order_id}/substitutions/17/propose",
        params={"subdomain": "shop-a"},
        headers={"Idempotency-Key": "store-proposal-001"},
        json={"substitute_item_id": "replacement", "quantity": 2},
    )
    assert proposal.status_code == 200
    method, path, kwargs = upstream_calls[-1]
    assert method == "POST" and path.endswith("/propose")
    assert kwargs["payload"]["actor_role"] == "restaurant_partner"
    assert kwargs["payload"]["actor_user_id"] == str(partner.id)
    assert kwargs["idempotency_key"] == "store-proposal-001"
