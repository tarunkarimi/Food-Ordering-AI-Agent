from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.db.base import Base
from src.db.models import (
    LoyaltyConfiguration,
    LoyaltyRedemptionReservation,
    OrderHistory,
    Promotion,
    PromotionRedemption,
    User,
)
from src.services.promotions import (
    PromotionError,
    award_completed_order_points,
    create_promotion_campaign,
    finalize_promotion_redemption,
    finalize_loyalty_redemption,
    loyalty_summary,
    normalize_coupon_code,
    PromotionAdminPrincipal,
    quote_loyalty_redemption,
    reserve_promotion,
    reserve_loyalty_redemption,
    release_loyalty_redemption,
    reverse_order_points,
    set_promotion_active,
    update_promotion_campaign,
    validate_promotion,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        yield session
    Base.metadata.drop_all(engine)
    engine.dispose()


def _user(db: Session, email: str) -> User:
    user = User(email=email, password_hash="not-a-real-password-hash")
    db.add(user)
    db.flush()
    return user


def _promotion(db: Session, **overrides) -> Promotion:
    values = {
        "code": "SAVE20",
        "description": "20 percent off",
        "promotion_type": "percentage",
        "amount": Decimal("20"),
        "min_order_value": Decimal("0"),
        "owner_type": "platform",
        "is_active": True,
    }
    values.update(overrides)
    promotion = Promotion(**values)
    db.add(promotion)
    db.flush()
    return promotion


def test_percentage_and_flat_discount_use_decimal_caps_and_subtotal(db):
    user = _user(db, "promo-one@example.test")
    percentage = _promotion(
        db,
        max_discount=Decimal("15.00"),
    )
    selected, discount = validate_promotion(
        db,
        user_id=user.id,
        coupon_code=" save20 ",
        restaurant_subdomain="shop-a",
        subtotal=Decimal("100.01"),
    )
    assert selected.id == percentage.id
    assert discount == Decimal("15.00")
    assert normalize_coupon_code("  save20 ") == "SAVE20"

    flat = _promotion(
        db,
        code="FLAT50",
        description="Flat discount",
        promotion_type="flat",
        amount=Decimal("50"),
        max_discount=None,
    )
    _, flat_discount = validate_promotion(
        db,
        user_id=user.id,
        coupon_code=flat.code,
        restaurant_subdomain="shop-a",
        subtotal=Decimal("20.00"),
    )
    assert flat_discount == Decimal("20.00")


@pytest.mark.parametrize(
    ("overrides", "subtotal", "subdomain", "error_code"),
    [
        ({"is_active": False}, "100", "shop-a", "inactive"),
        (
            {"starts_at": datetime.now(timezone.utc) + timedelta(days=1)},
            "100",
            "shop-a",
            "not_yet_active",
        ),
        (
            {"ends_at": datetime.now(timezone.utc) - timedelta(seconds=1)},
            "100",
            "shop-a",
            "expired",
        ),
        (
            {"min_order_value": Decimal("150")},
            "100",
            "shop-a",
            "minimum_not_met",
        ),
        (
            {
                "owner_type": "restaurant",
                "restaurant_subdomain": "shop-b",
            },
            "100",
            "shop-a",
            "restaurant_not_eligible",
        ),
    ],
)
def test_coupon_validation_reports_ineligible_campaigns(
    db, overrides, subtotal, subdomain, error_code
):
    user = _user(db, f"{error_code}@example.test")
    promotion = _promotion(db, **overrides)
    with pytest.raises(PromotionError) as error:
        validate_promotion(
            db,
            user_id=user.id,
            coupon_code=promotion.code,
            restaurant_subdomain=subdomain,
            subtotal=subtotal,
        )
    assert error.value.code == error_code


def test_first_order_and_free_delivery_fail_closed(db):
    user = _user(db, "first-order@example.test")
    first_order = _promotion(db, first_order_only=True)
    db.add(OrderHistory(
        user_id=user.id,
        order_id="previous-confirmed",
        restaurant_name="Test Restaurant",
        subdomain="shop-a",
        status="confirmed",
        subtotal=Decimal("200"),
        total_items=1,
        items_json="[]",
        final_total=Decimal("200"),
    ))
    db.flush()
    with pytest.raises(PromotionError) as error:
        validate_promotion(
            db,
            user_id=user.id,
            coupon_code=first_order.code,
            restaurant_subdomain="shop-a",
            subtotal="100",
        )
    assert error.value.code == "customer_not_eligible"

    delivery = _promotion(
        db,
        code="FREEDEL",
        promotion_type="free_delivery",
        amount=Decimal("0"),
    )
    with pytest.raises(PromotionError) as error:
        validate_promotion(
            db,
            user_id=user.id,
            coupon_code=delivery.code,
            restaurant_subdomain="shop-a",
            subtotal="100",
        )
    assert error.value.code == "delivery_pricing_unavailable"


def test_reservations_enforce_limits_and_finalize_idempotently(db):
    first_user = _user(db, "redemption-a@example.test")
    second_user = _user(db, "redemption-b@example.test")
    promotion = _promotion(db, max_redemptions=1, per_customer_limit=1)
    _, discount, first_redemption = reserve_promotion(
        db,
        user_id=first_user.id,
        coupon_code=promotion.code,
        restaurant_subdomain="shop-a",
        subtotal="100",
        idempotency_key="checkout-key-first",
    )
    _, repeated_discount, repeated_redemption = reserve_promotion(
        db,
        user_id=first_user.id,
        coupon_code=promotion.code,
        restaurant_subdomain="shop-a",
        subtotal="100",
        idempotency_key="checkout-key-first",
    )
    assert repeated_redemption.id == first_redemption.id
    assert repeated_discount == discount

    with pytest.raises(PromotionError) as error:
        reserve_promotion(
            db,
            user_id=second_user.id,
            coupon_code=promotion.code,
            restaurant_subdomain="shop-a",
            subtotal="100",
            idempotency_key="checkout-key-first",
        )
    assert error.value.code == "usage_limit_exhausted"

    history = OrderHistory(
        user_id=first_user.id,
        order_id="order-promo-first",
        restaurant_name="Test Restaurant",
        subdomain="shop-a",
        status="confirmed",
        subtotal=Decimal("100"),
        total_items=1,
        items_json="[]",
        discount_amount=discount,
        final_total=Decimal("80"),
        coupon_code=promotion.code,
    )
    db.add(history)
    db.flush()
    finalize_promotion_redemption(
        db,
        user_id=first_user.id,
        idempotency_key="checkout-key-first",
        order_id=history.order_id,
    )
    db.commit()
    finalize_promotion_redemption(
        db,
        user_id=first_user.id,
        idempotency_key="checkout-key-first",
        order_id=history.order_id,
    )
    assert db.query(PromotionRedemption).filter_by(
        user_id=first_user.id,
        status="redeemed",
    ).count() == 1


def test_reserved_coupon_retry_keeps_checkout_price_after_campaign_changes(db):
    user = _user(db, "coupon-retry@example.test")
    promotion = _promotion(db, amount=Decimal("20.00"))
    _, original_discount, reservation = reserve_promotion(
        db,
        user_id=user.id,
        coupon_code=promotion.code,
        restaurant_subdomain="shop-a",
        subtotal=Decimal("100.00"),
        idempotency_key="coupon-retry-key",
    )

    promotion.is_active = False
    promotion.amount = Decimal("50.00")
    db.flush()
    _, preview_discount = validate_promotion(
        db,
        user_id=user.id,
        coupon_code=promotion.code,
        restaurant_subdomain="shop-a",
        subtotal=Decimal("100.00"),
        idempotency_key="coupon-retry-key",
    )
    _, retry_discount, retry_reservation = reserve_promotion(
        db,
        user_id=user.id,
        coupon_code=promotion.code,
        restaurant_subdomain="shop-a",
        subtotal=Decimal("100.00"),
        idempotency_key="coupon-retry-key",
    )

    assert preview_discount == original_discount == Decimal("20.00")
    assert retry_discount == original_discount
    assert retry_reservation.id == reservation.id


def test_loyalty_uses_completed_order_ledger_and_idempotent_reversal(db):
    user = _user(db, "loyalty-member@example.test")
    db.add(LoyaltyConfiguration(
        id=1,
        is_enabled=True,
        earning_points_per_currency=Decimal("0.20"),
        redemption_currency_per_point=Decimal("0"),
        minimum_redemption_points=0,
        max_redemption_points_per_order=0,
        max_redemption_percent=Decimal("0"),
    ))
    order = OrderHistory(
        user_id=user.id,
        order_id="loyalty-order",
        restaurant_name="Test Restaurant",
        subdomain="shop-a",
        status="confirmed",
        subtotal=Decimal("150"),
        total_items=1,
        items_json="[]",
        discount_amount=Decimal("50"),
        final_total=Decimal("100"),
    )
    db.add(order)
    db.flush()
    assert award_completed_order_points(
        db,
        user_id=user.id,
        order_id=order.order_id,
        order_status="confirmed",
    ) is None
    with pytest.raises(PromotionError) as error:
        award_completed_order_points(
            db,
            user_id=user.id,
            order_id=order.order_id,
            order_status="delivered",
        )
    assert error.value.code == "order_not_eligible"

    order.status = "delivered"
    earned = award_completed_order_points(
        db,
        user_id=user.id,
        order_id=order.order_id,
        order_status="delivered",
    )
    duplicate = award_completed_order_points(
        db,
        user_id=user.id,
        order_id=order.order_id,
        order_status="delivered",
    )
    assert earned is not None
    assert earned.points == 20
    assert duplicate.id == earned.id
    db.commit()

    order.status = "cancelled"
    reversal = reverse_order_points(
        db,
        user_id=user.id,
        order_id=order.order_id,
        lifecycle_status="cancelled",
    )
    duplicate_reversal = reverse_order_points(
        db,
        user_id=user.id,
        order_id=order.order_id,
        lifecycle_status="cancelled",
    )
    db.commit()
    assert reversal.points == -20
    assert duplicate_reversal.id == reversal.id
    summary = loyalty_summary(db, user_id=user.id)
    assert summary["available_points"] == 0
    assert summary["lifetime_earned_points"] == 20


def _configure_redeemable_loyalty(db: Session) -> None:
    db.add(LoyaltyConfiguration(
        id=1,
        is_enabled=True,
        earning_points_per_currency=Decimal("0"),
        redemption_currency_per_point=Decimal("0.50"),
        minimum_redemption_points=10,
        max_redemption_points_per_order=100,
        max_redemption_percent=Decimal("25"),
    ))


def _award_test_points(db: Session, *, user_id: int, points: int) -> None:
    from src.db.models import LoyaltyTransaction

    db.add(LoyaltyTransaction(
        user_id=user_id,
        reference_key=f"test-award:{user_id}",
        transaction_type="adjustment",
        points=points,
        status="posted",
        description="Synthetic service test balance.",
    ))


def test_loyalty_redemption_validates_limits_balance_and_tenant_safe_user_scope(db):
    user = _user(db, "redeem-one@example.test")
    other_user = _user(db, "redeem-two@example.test")
    _configure_redeemable_loyalty(db)
    _award_test_points(db, user_id=user.id, points=40)
    _award_test_points(db, user_id=other_user.id, points=100)
    db.flush()

    assert quote_loyalty_redemption(
        db,
        user_id=user.id,
        points=20,
        eligible_subtotal=Decimal("100.00"),
    ) == Decimal("10.00")

    for points, code in ((9, "minimum_points"), (101, "maximum_points"), (41, "insufficient_points")):
        with pytest.raises(PromotionError) as error:
            quote_loyalty_redemption(
                db,
                user_id=user.id,
                points=points,
                eligible_subtotal=Decimal("100.00"),
            )
        assert error.value.code == code

    assert quote_loyalty_redemption(
        db,
        user_id=other_user.id,
        points=50,
        eligible_subtotal=Decimal("100.00"),
    ) == Decimal("25.00")
    with pytest.raises(PromotionError) as error:
        quote_loyalty_redemption(
            db,
            user_id=other_user.id,
            points=80,
            eligible_subtotal=Decimal("100.00"),
        )
    assert error.value.code == "maximum_discount"


def test_loyalty_preview_reuses_only_matching_active_reservation(db):
    user = _user(db, "redeem-preview@example.test")
    _configure_redeemable_loyalty(db)
    _award_test_points(db, user_id=user.id, points=40)
    db.flush()
    reservation = reserve_loyalty_redemption(
        db,
        user_id=user.id,
        points=20,
        subtotal=Decimal("100.00"),
        coupon_discount=Decimal("10.00"),
        idempotency_key="retry-preview-key",
    )

    assert quote_loyalty_redemption(
        db,
        user_id=user.id,
        points=20,
        eligible_subtotal=Decimal("90.00"),
        idempotency_key="retry-preview-key",
    ) == Decimal("10.00")
    with pytest.raises(PromotionError) as error:
        quote_loyalty_redemption(
            db,
            user_id=user.id,
            points=30,
            eligible_subtotal=Decimal("90.01"),
            idempotency_key="retry-preview-key",
        )
    assert error.value.code == "insufficient_points"
    assert reservation.status == "reserved"


def test_loyalty_reservation_is_idempotent_releasable_and_finalized_once(db):
    user = _user(db, "redeem-lifecycle@example.test")
    _configure_redeemable_loyalty(db)
    _award_test_points(db, user_id=user.id, points=40)
    db.flush()

    reservation = reserve_loyalty_redemption(
        db,
        user_id=user.id,
        points=20,
        subtotal=Decimal("100.00"),
        coupon_discount=Decimal("10.00"),
        idempotency_key="loyalty-checkout-001",
    )
    duplicate = reserve_loyalty_redemption(
        db,
        user_id=user.id,
        points=20,
        subtotal=Decimal("100.00"),
        coupon_discount=Decimal("10.00"),
        idempotency_key="loyalty-checkout-001",
    )
    assert duplicate.id == reservation.id
    assert Decimal(str(reservation.discount_amount)) == Decimal("10.00")
    assert loyalty_summary(db, user_id=user.id)["available_points"] == 20

    with pytest.raises(PromotionError) as error:
        reserve_loyalty_redemption(
            db,
            user_id=user.id,
            points=30,
            subtotal=Decimal("100.00"),
            coupon_discount=Decimal("10.00"),
            idempotency_key="loyalty-checkout-002",
        )
    assert error.value.code == "insufficient_points"

    release_loyalty_redemption(
        db,
        user_id=user.id,
        idempotency_key="loyalty-checkout-001",
    )
    assert loyalty_summary(db, user_id=user.id)["available_points"] == 40
    reservation = reserve_loyalty_redemption(
        db,
        user_id=user.id,
        points=20,
        subtotal=Decimal("100.00"),
        coupon_discount=Decimal("10.00"),
        idempotency_key="loyalty-checkout-001",
    )
    order = OrderHistory(
        user_id=user.id,
        order_id="loyalty-redeem-order",
        restaurant_name="Test Restaurant",
        subdomain="shop-a",
        status="confirmed",
        subtotal=Decimal("100.00"),
        discount_amount=Decimal("10.00"),
        loyalty_discount_amount=Decimal("10.00"),
        loyalty_points_redeemed=20,
        final_total=Decimal("80.00"),
        total_items=1,
        items_json="[]",
    )
    db.add(order)
    db.flush()

    redeemed = finalize_loyalty_redemption(
        db,
        user_id=user.id,
        idempotency_key="loyalty-checkout-001",
        order_id=order.order_id,
    )
    duplicate_redeem = finalize_loyalty_redemption(
        db,
        user_id=user.id,
        idempotency_key="loyalty-checkout-001",
        order_id=order.order_id,
    )
    db.commit()
    assert redeemed is not None
    assert duplicate_redeem.id == redeemed.id
    assert redeemed.points == -20
    assert db.query(LoyaltyRedemptionReservation).filter_by(
        user_id=user.id,
        status="redeemed",
    ).count() == 1
    assert loyalty_summary(db, user_id=user.id)["available_points"] == 20


def test_campaign_service_requires_permission_and_supports_create_edit_and_toggle(db):
    admin = PromotionAdminPrincipal(
        user_id=7,
        permissions=frozenset({"promotion:manage"}),
    )
    customer = PromotionAdminPrincipal(user_id=8, permissions=frozenset())

    with pytest.raises(PromotionError) as error:
        create_promotion_campaign(
            db,
            principal=customer,
            code="ADMIN10",
            description="Ten percent off",
            promotion_type="percentage",
            amount=Decimal("10"),
            owner_type="platform",
        )
    assert error.value.code == "forbidden"

    campaign = create_promotion_campaign(
        db,
        principal=admin,
        code="admin10",
        description="Ten percent off",
        promotion_type="percentage",
        amount=Decimal("10"),
        owner_type="platform",
        starts_at=datetime.now(timezone.utc),
        ends_at=datetime.now(timezone.utc) + timedelta(days=2),
        min_order_value=Decimal("50"),
        max_discount=Decimal("20"),
        max_redemptions=25,
        per_customer_limit=1,
    )
    assert campaign.code == "ADMIN10"
    assert campaign.is_active is False

    updated = update_promotion_campaign(
        db,
        principal=admin,
        promotion_id=campaign.id,
        changes={"amount": Decimal("15"), "description": "Updated discount"},
    )
    assert updated.amount == Decimal("15")
    assert updated.description == "Updated discount"
    assert set_promotion_active(
        db,
        principal=admin,
        promotion_id=campaign.id,
        is_active=True,
    ).is_active is True
    assert set_promotion_active(
        db,
        principal=admin,
        promotion_id=campaign.id,
        is_active=False,
    ).is_active is False
