"""Persistence and authorization tests for restaurant favorites and reviews."""

from datetime import datetime, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from src.db.database import SessionLocal
from src.db.models import OrderHistory
from src.main import app
from tests.test_authenticated_cart import auth_headers, signup_and_login


client = TestClient(app)


def _verified_restaurant_response(subdomain: str):
    class Response:
        status_code = 200
        ok = True

        @staticmethod
        def json():
            return {"subdomain": subdomain, "name": "Test Restaurant"}

    return Response()


def _create_order(*, user_id: int, status: str, subdomain: str = "test") -> str:
    order_id = f"ENGAGEMENT-{uuid4().hex}"
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        db.add(
            OrderHistory(
                user_id=user_id,
                order_id=order_id,
                restaurant_name="Test Restaurant",
                subdomain=subdomain,
                status=status,
                subtotal=100,
                total_items=1,
                items_json="[]",
                created_at=now,
                updated_at=now,
            )
        )
        db.commit()
    return order_id


def test_favorites_are_persistent_idempotent_and_user_scoped(monkeypatch):
    _, token = signup_and_login()
    _, other_token = signup_and_login()
    monkeypatch.setattr(
        "src.api.routes.customer_engagement.requests.get",
        lambda url, **_kwargs: _verified_restaurant_response(str(url).rsplit("/", 1)[-1]),
    )
    headers = auth_headers(token)

    saved = client.put("/api/restaurants/favorites/test", headers=headers)
    assert saved.status_code == 200
    assert saved.json()["favorite"]["subdomain"] == "test"
    assert saved.json()["favorite"]["name"] == "Test Restaurant"

    repeated = client.put("/api/restaurants/favorites/test", headers=headers)
    assert repeated.status_code == 200
    assert repeated.json()["favorite"]["subdomain"] == "test"

    own = client.get("/api/restaurants/favorites", headers=headers)
    assert [item["subdomain"] for item in own.json()["favorites"]] == ["test"]
    other = client.get(
        "/api/restaurants/favorites",
        headers=auth_headers(other_token),
    )
    assert other.json()["favorites"] == []

    removed = client.delete(
        "/api/restaurants/favorites/test",
        headers=headers,
    )
    assert removed.status_code == 204
    assert client.get("/api/restaurants/favorites", headers=headers).json()["favorites"] == []


def test_reviews_require_owned_completed_order_and_reject_duplicates(monkeypatch):
    user_id, token = signup_and_login()
    _, other_token = signup_and_login()
    subdomain = f"engagement-{uuid4().hex[:12]}"
    monkeypatch.setattr(
        "src.api.routes.customer_engagement.requests.get",
        lambda url, **_kwargs: _verified_restaurant_response(str(url).rsplit("/", 1)[-1]),
    )
    headers = auth_headers(token)
    order_id = _create_order(user_id=user_id, status="confirmed", subdomain=subdomain)
    endpoint = f"/api/restaurants/{subdomain}/reviews"
    body = {"order_id": order_id, "rating": 5, "review_text": "Great meal."}

    pending = client.get(endpoint, headers=headers)
    assert pending.status_code == 200
    assert pending.json()["eligible_orders"] == []
    assert client.post(endpoint, headers=headers, json=body).status_code == 409

    with SessionLocal() as db:
        order = db.query(OrderHistory).filter_by(order_id=order_id).one()
        order.status = "completed"
        db.commit()

    eligible = client.get(endpoint, headers=headers)
    assert [order["order_id"] for order in eligible.json()["eligible_orders"]] == [order_id]

    created = client.post(endpoint, headers=headers, json=body)
    assert created.status_code == 201
    assert created.json()["review"]["verified_purchase"] is True
    assert created.json()["review"]["rating"] == 5

    duplicate = client.post(endpoint, headers=headers, json=body)
    assert duplicate.status_code == 409
    listed = client.get(endpoint, headers=headers).json()
    assert listed["total"] == 1
    assert listed["average_rating"] == 5.0
    assert listed["eligible_orders"] == []

    not_owner = client.post(
        endpoint,
        headers=auth_headers(other_token),
        json=body,
    )
    assert not_owner.status_code == 404
    wrong_tenant = client.post(
        f"/api/restaurants/other-{subdomain}/reviews",
        headers=headers,
        json=body,
    )
    assert wrong_tenant.status_code == 404


def test_favorites_and_reviews_require_authentication():
    assert client.get("/api/restaurants/favorites").status_code == 401
    assert client.get("/api/restaurants/test/reviews").status_code == 401


def test_favorites_reject_non_restaurant_business_types(monkeypatch):
    _, token = signup_and_login()

    class GroceryResponse:
        status_code = 200
        ok = True

        @staticmethod
        def json():
            return {
                "subdomain": "manual-grocery",
                "name": "Manual Test Grocer",
                "business_type": "grocery",
            }

    monkeypatch.setattr(
        "src.api.routes.customer_engagement.requests.get",
        lambda url, **_kwargs: GroceryResponse(),
    )
    rejected = client.put(
        "/api/restaurants/favorites/manual-grocery",
        headers=auth_headers(token),
    )
    assert rejected.status_code == 400
    assert "restaurants" in rejected.json()["detail"].casefold()
    assert (
        client.get("/api/restaurants/favorites", headers=auth_headers(token)).json()[
            "favorites"
        ]
        == []
    )
