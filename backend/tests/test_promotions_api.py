from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

import pytest
import requests
from fastapi.testclient import TestClient
from sqlalchemy import delete

from src.db.database import SessionLocal
from src.db.models import (
    LoyaltyConfiguration,
    LoyaltyRedemptionReservation,
    LoyaltyTransaction,
    OrderHistory,
    Promotion,
    PromotionRedemption,
    User,
)
from src.main import app
from src.services.promotions import PromotionError, reserve_loyalty_redemption
from tests.test_authenticated_cart import signup_and_login


client = TestClient(app)
TEST_MENU = [
    {
        "id": "offer-item-1",
        "title": "Offer Test Biryani",
        "base_price": 220.0,
        "variations": [],
    }
]
TEST_ADDRESS = {
    "recipient_name": "Offers Test Customer",
    "phone": "+919876543210",
    "house_building": "1 Test House",
    "street_locality": "Test Road",
    "landmark": None,
    "city": "Hyderabad",
    "state": "Telangana",
    "postal_code": "500001",
    "delivery_instructions": None,
}
REDEEMABLE_CONFIGURATION = {
    "is_enabled": True,
    "earning_points_per_currency": Decimal("0"),
    "redemption_currency_per_point": Decimal("0.50"),
    "minimum_redemption_points": 10,
    "max_redemption_points_per_order": 100,
    "max_redemption_percent": Decimal("25"),
}


@pytest.fixture
def customer_and_coupon():
    user_id, token = signup_and_login()
    code = f"B8{uuid4().hex[:12]}".upper()
    with SessionLocal() as db:
        db.add(Promotion(
            code=code,
            description="Batch 8 test offer",
            promotion_type="percentage",
            amount=Decimal("10.00"),
            min_order_value=Decimal("100.00"),
            max_discount=Decimal("50.00"),
            owner_type="restaurant",
            restaurant_subdomain="test",
            is_active=True,
            max_redemptions=5,
            per_customer_limit=1,
        ))
        db.commit()
    try:
        yield user_id, token, code
    finally:
        with SessionLocal() as db:
            db.execute(delete(User).where(User.id == user_id))
            db.execute(delete(Promotion).where(Promotion.code == code))
            db.commit()


@pytest.fixture
def redeemable_loyalty():
    with SessionLocal() as db:
        configuration = db.get(LoyaltyConfiguration, 1)
        previous = None
        if configuration is None:
            configuration = LoyaltyConfiguration(id=1, **REDEEMABLE_CONFIGURATION)
            db.add(configuration)
        else:
            previous = {
                field: getattr(configuration, field)
                for field in REDEEMABLE_CONFIGURATION
            }
            for field, value in REDEEMABLE_CONFIGURATION.items():
                setattr(configuration, field, value)
        db.commit()
    try:
        yield
    finally:
        with SessionLocal() as db:
            configuration = db.get(LoyaltyConfiguration, 1)
            if previous is None:
                if configuration is not None:
                    db.delete(configuration)
            elif configuration is not None:
                for field, value in previous.items():
                    setattr(configuration, field, value)
            db.commit()


def _award_points(user_id: int, points: int = 40) -> None:
    with SessionLocal() as db:
        db.add(LoyaltyTransaction(
            user_id=user_id,
            reference_key=f"batch8-test-balance-{user_id}",
            transaction_type="adjustment",
            points=points,
            status="posted",
            description="Test loyalty balance.",
        ))
        db.commit()


def _add_cart_item(token: str) -> None:
    response = client.post(
        "/api/cart/items",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "restaurant_name": "Test Restaurant",
            "subdomain": "test",
            "item_id": "offer-item-1",
            "title": "Offer Test Biryani",
            "quantity": 1,
            "variation_id": None,
        },
    )
    assert response.status_code == 200


@patch("src.api.routes.promotions._fetch_menu_items", return_value=(TEST_MENU, None))
@patch("src.api.routes.cart._fetch_menu_items", return_value=(TEST_MENU, None))
def test_offers_api_requires_auth_and_checks_live_cart_scope(
    _mock_cart_menu,
    mock_menu,
    customer_and_coupon,
):
    user_id, token, code = customer_and_coupon
    assert client.get("/api/offers").status_code == 401
    _add_cart_item(token)

    offers = client.get("/api/offers", headers={"Authorization": f"Bearer {token}"})
    assert offers.status_code == 200
    assert code in {offer["code"] for offer in offers.json()["offers"]}

    response = client.post(
        "/api/offers/validate",
        headers={"Authorization": f"Bearer {token}"},
        json={"coupon_code": code.lower()},
    )
    assert response.status_code == 200
    assert response.json()["price_breakdown"] == {
        "item_subtotal": "220.00",
        "eligible_subtotal": "198.00",
        "promotion_discount": "22.00",
        "loyalty_discount": "0.00",
        "loyalty_points_redeemed": 0,
        "final_total": "198.00",
        "currency": "INR",
    }

    mock_menu.assert_called()
    assert user_id > 0


@patch("src.api.routes.cart._fetch_menu_items", return_value=(TEST_MENU, None))
@patch("src.api.routes.cart.requests.post")
def test_coupon_checkout_persists_one_redemption_and_replays_idempotently(
    mock_post,
    _mock_menu,
    customer_and_coupon,
):
    user_id, token, code = customer_and_coupon
    _add_cart_item(token)
    order_id = f"batch8-order-{uuid4().hex}"
    mock_post.return_value.status_code = 201
    mock_post.return_value.json.return_value = {
        "order_id": order_id,
        "status": "confirmed",
        "subtotal": 220.0,
        "discount_amount": 22.0,
        "final_total": 198.0,
        "coupon_code": code,
    }
    key = f"batch8-checkout-{uuid4().hex}"
    request = {
        "confirm": True,
        "delivery_address": TEST_ADDRESS,
        "coupon_code": code,
    }
    headers = {
        "Authorization": f"Bearer {token}",
        "Idempotency-Key": key,
    }

    response = client.post("/api/cart/checkout", headers=headers, json=request)
    assert response.status_code == 200
    body = response.json()
    assert body["discount_amount"] == 22.0
    assert body["final_total"] == 198.0
    assert body["coupon_code"] == code
    assert mock_post.call_args.kwargs["json"]["pricing_adjustment"] == {
        "coupon_code": code,
        "discount_amount": "22.00",
    }

    replay = client.post("/api/cart/checkout", headers=headers, json=request)
    assert replay.status_code == 200
    assert replay.json()["order_id"] == order_id
    assert mock_post.call_count == 1

    with SessionLocal() as db:
        history = db.query(OrderHistory).filter_by(
            user_id=user_id,
            order_id=order_id,
        ).one()
        redemptions = db.query(PromotionRedemption).filter_by(
            user_id=user_id,
            order_id=order_id,
            status="redeemed",
        ).all()
        assert history.coupon_code == code
        assert Decimal(str(history.discount_amount)) == Decimal("22.00")
        assert Decimal(str(history.final_total)) == Decimal("198.00")
        assert len(redemptions) == 1


@patch("src.api.routes.cart._fetch_menu_items", return_value=(TEST_MENU, None))
@patch("src.api.routes.promotions._fetch_menu_items", return_value=(TEST_MENU, None))
def test_combined_coupon_and_loyalty_preview_uses_coupon_eligible_subtotal(
    _mock_promotions_menu,
    _mock_cart_menu,
    customer_and_coupon,
    redeemable_loyalty,
):
    user_id, token, code = customer_and_coupon
    _award_points(user_id)
    _add_cart_item(token)

    response = client.post(
        "/api/offers/validate",
        headers={"Authorization": f"Bearer {token}"},
        json={"coupon_code": code, "loyalty_points": 20},
    )

    assert response.status_code == 200
    assert response.json()["price_breakdown"] == {
        "item_subtotal": "220.00",
        "eligible_subtotal": "198.00",
        "promotion_discount": "22.00",
        "loyalty_discount": "10.00",
        "loyalty_points_redeemed": 20,
        "final_total": "188.00",
        "currency": "INR",
    }


@patch("src.api.routes.promotions._fetch_menu_items", return_value=(TEST_MENU, None))
@patch("src.api.routes.cart._fetch_menu_items", return_value=(TEST_MENU, None))
@patch("src.api.routes.cart.requests.post")
def test_loyalty_checkout_retry_reuses_reservation_and_posts_one_debit(
    mock_post,
    _mock_menu,
    _mock_promotions_menu,
    customer_and_coupon,
    redeemable_loyalty,
):
    user_id, token, code = customer_and_coupon
    _award_points(user_id)
    _add_cart_item(token)
    order_id = f"batch8-loyalty-order-{uuid4().hex}"
    key = f"batch8-loyalty-checkout-{uuid4().hex}"
    request = {
        "confirm": True,
        "delivery_address": TEST_ADDRESS,
        "coupon_code": code,
        "loyalty_points": 20,
    }
    headers = {
        "Authorization": f"Bearer {token}",
        "Idempotency-Key": key,
    }
    mock_post.side_effect = requests.ConnectionError("temporary network failure")

    first_attempt = client.post("/api/cart/checkout", headers=headers, json=request)
    assert first_attempt.status_code == 503
    assert client.get(
        "/api/offers/loyalty",
        headers={"Authorization": f"Bearer {token}"},
    ).json()["available_points"] == 20

    with SessionLocal() as db:
        promotion = db.query(Promotion).filter_by(code=code).one()
        promotion.is_active = False
        promotion.amount = Decimal("50.00")
        db.commit()

    retry_preview = client.post(
        "/api/offers/validate",
        headers={**headers},
        json={"coupon_code": code, "loyalty_points": 20},
    )
    assert retry_preview.status_code == 200
    assert retry_preview.json()["price_breakdown"]["final_total"] == "188.00"

    mock_post.side_effect = None
    mock_post.return_value.status_code = 201
    mock_post.return_value.json.return_value = {
        "order_id": order_id,
        "status": "confirmed",
        "subtotal": 220.0,
        "discount_amount": 22.0,
        "loyalty_discount_amount": 10.0,
        "loyalty_points_redeemed": 20,
        "final_total": 188.0,
        "coupon_code": code,
    }
    completed = client.post("/api/cart/checkout", headers=headers, json=request)

    assert completed.status_code == 200
    assert completed.json()["price_breakdown"] == {
        "item_subtotal": "220.00",
        "eligible_subtotal": "198.00",
        "promotion_discount": "22.00",
        "loyalty_discount": "10.00",
        "loyalty_points_redeemed": 20,
        "final_total": "188.00",
        "currency": "INR",
    }
    assert mock_post.call_count == 2
    assert mock_post.call_args.kwargs["headers"]["Idempotency-Key"] == key

    with SessionLocal() as db:
        history = db.query(OrderHistory).filter_by(
            user_id=user_id,
            order_id=order_id,
        ).one()
        entries = db.query(LoyaltyTransaction).filter_by(
            user_id=user_id,
            reference_key=f"checkout-redeem:{key}",
        ).all()
        reservations = db.query(LoyaltyRedemptionReservation).filter_by(
            user_id=user_id,
            idempotency_key=key,
            status="redeemed",
        ).all()
        assert Decimal(str(history.discount_amount)) == Decimal("22.00")
        assert Decimal(str(history.loyalty_discount_amount)) == Decimal("10.00")
        assert history.loyalty_points_redeemed == 20
        assert Decimal(str(history.final_total)) == Decimal("188.00")
        assert len(entries) == 1
        assert entries[0].points == -20
        assert len(reservations) == 1

    replay = client.post("/api/cart/checkout", headers=headers, json=request)
    assert replay.status_code == 200
    assert replay.json()["order_id"] == order_id
    assert mock_post.call_count == 2


@patch("src.api.routes.cart._fetch_menu_items", return_value=(TEST_MENU, None))
@patch("src.api.routes.cart.requests.post")
def test_definite_checkout_rejection_releases_points_without_debit(
    mock_post,
    _mock_menu,
    customer_and_coupon,
    redeemable_loyalty,
):
    user_id, token, _code = customer_and_coupon
    _award_points(user_id)
    _add_cart_item(token)
    key = f"batch8-reject-checkout-{uuid4().hex}"
    error = requests.HTTPError("invalid order")
    error.response = requests.Response()
    error.response.status_code = 422
    mock_post.side_effect = error

    response = client.post(
        "/api/cart/checkout",
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": key,
        },
        json={
            "confirm": True,
            "delivery_address": TEST_ADDRESS,
            "loyalty_points": 20,
        },
    )

    assert response.status_code == 502
    balance = client.get(
        "/api/offers/loyalty",
        headers={"Authorization": f"Bearer {token}"},
    ).json()
    assert balance["available_points"] == 40
    with SessionLocal() as db:
        reservation = db.query(LoyaltyRedemptionReservation).filter_by(
            user_id=user_id,
            idempotency_key=key,
        ).one()
        entries = db.query(LoyaltyTransaction).filter_by(
            user_id=user_id,
            reference_key=f"checkout-redeem:{key}",
        ).all()
        assert reservation.status == "released"
        assert entries == []


def test_concurrent_loyalty_reservations_cannot_overspend(
    customer_and_coupon,
    redeemable_loyalty,
):
    user_id, _token, _code = customer_and_coupon
    _award_points(user_id)
    with SessionLocal() as db:
        if db.get_bind().dialect.name != "postgresql":
            pytest.skip("Concurrent row-lock validation requires the guarded PostgreSQL database.")

    start = Barrier(2)

    def attempt_reservation(index: int) -> str:
        with SessionLocal() as db:
            start.wait(timeout=10)
            try:
                reserve_loyalty_redemption(
                    db,
                    user_id=user_id,
                    points=30,
                    subtotal=Decimal("100.00"),
                    coupon_discount=Decimal("0.00"),
                    idempotency_key=f"batch8-concurrent-{uuid4().hex}-{index}",
                )
                return "reserved"
            except PromotionError as error:
                return error.code

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(attempt_reservation, (1, 2)))

    assert results.count("reserved") == 1
    assert results.count("insufficient_points") == 1
    with SessionLocal() as db:
        active = db.query(LoyaltyRedemptionReservation).filter_by(
            user_id=user_id,
            status="reserved",
        ).all()
        assert sum(reservation.points for reservation in active) == 30
