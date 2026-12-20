from decimal import Decimal

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from src.db.base import Base
from src.db.models import (
    LoyaltyConfiguration,
    LoyaltyTransaction,
    OrderLifecycleOutbox,
    User,
    UserRoleAssignment,
)
from src.services.operations import (
    OperationsError,
    order_timeline,
    promotion_admin_principal,
    transition_order,
    dispatch_lifecycle_outbox,
)
from src.services.order_history import create_order_history


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        yield session
    Base.metadata.drop_all(engine)
    engine.dispose()


def _user(db, email):
    user = User(email=email, password_hash="not-a-real-password-hash")
    db.add(user)
    db.flush()
    return user


def _order(db, user, order_id="ops-order-1"):
    return create_order_history(
        db,
        user_id=user.id,
        order_id=order_id,
        restaurant_name="Test Restaurant",
        subdomain="test-shop",
        status="confirmed",
        subtotal=Decimal("100.00"),
        total_items=2,
        items=[{"item_id": "meal", "title": "Meal", "quantity": 2, "base_price": 50}],
        final_total=Decimal("100.00"),
    )


def _role(db, user_id, role, subdomain=None):
    db.add(
        UserRoleAssignment(
            user_id=user_id,
            role=role,
            restaurant_subdomain=subdomain,
            is_active=True,
        )
    )
    db.flush()


def test_restaurant_transition_is_scoped_and_idempotent(db, monkeypatch):
    customer = _user(db, "ops-customer@example.test")
    partner = _user(db, "ops-partner@example.test")
    unrelated = _user(db, "ops-unrelated@example.test")
    order = _order(db, customer)
    _role(db, partner.id, "restaurant_partner", "test-shop")
    _role(db, unrelated.id, "restaurant_partner", "other-shop")
    db.commit()
    menu_calls = []
    monkeypatch.setattr(
        "src.services.operations._menu_transition",
        lambda **kwargs: menu_calls.append(kwargs) or {
            "order_id": kwargs["order"].order_id,
            "status": kwargs["target_status"],
        },
    )

    updated, replayed = transition_order(
        db,
        order_id=order.order_id,
        actor_user_id=partner.id,
        actor_role="restaurant_partner",
        target_status="preparing",
        idempotency_key="restaurant-start-001",
        restaurant_subdomain="test-shop",
    )
    replay, was_replayed = transition_order(
        db,
        order_id=order.order_id,
        actor_user_id=partner.id,
        actor_role="restaurant_partner",
        target_status="preparing",
        idempotency_key="restaurant-start-001",
        restaurant_subdomain="test-shop",
    )

    assert updated.status == replay.status == "preparing"
    assert replayed is False and was_replayed is True
    assert len(menu_calls) == 1
    assert [event["status"] for event in order_timeline(db, order_id=order.order_id)] == [
        "confirmed",
        "preparing",
    ]

    with pytest.raises(OperationsError, match="not authorized"):
        transition_order(
            db,
            order_id=order.order_id,
            actor_user_id=unrelated.id,
            actor_role="restaurant_partner",
            target_status="ready_for_pickup",
            idempotency_key="wrong-restaurant-001",
            restaurant_subdomain="other-shop",
        )
    assert len(menu_calls) == 1


def test_loyalty_is_awarded_once_only_when_delivery_is_confirmed(db, monkeypatch):
    customer = _user(db, "delivery-customer@example.test")
    restaurant = _user(db, "delivery-restaurant@example.test")
    courier = _user(db, "delivery-courier@example.test")
    order = _order(db, customer, order_id="delivered-order-1")
    _role(db, restaurant.id, "restaurant_partner", "test-shop")
    _role(db, courier.id, "delivery_partner")
    db.add(
        LoyaltyConfiguration(
            id=1,
            is_enabled=True,
            earning_points_per_currency=Decimal("1"),
            redemption_currency_per_point=Decimal("0.01"),
            minimum_redemption_points=1,
            max_redemption_points_per_order=1000,
            max_redemption_percent=Decimal("50"),
        )
    )
    db.commit()
    monkeypatch.setattr(
        "src.services.operations._menu_transition",
        lambda **kwargs: {
            "order_id": kwargs["order"].order_id,
            "status": kwargs["target_status"],
        },
    )

    def transition(actor, role, target, key, subdomain=None):
        return transition_order(
            db,
            order_id=order.order_id,
            actor_user_id=actor.id,
            actor_role=role,
            target_status=target,
            idempotency_key=key,
            restaurant_subdomain=subdomain,
        )

    assert db.scalars(select(LoyaltyTransaction)).all() == []
    transition(restaurant, "restaurant_partner", "preparing", "restaurant-prepare-1", "test-shop")
    transition(restaurant, "restaurant_partner", "ready_for_pickup", "restaurant-ready-001", "test-shop")
    transition(courier, "delivery_partner", "assigned_to_delivery", "delivery-claim-001")
    transition(courier, "delivery_partner", "delivery_accepted", "delivery-accept-01")
    transition(courier, "delivery_partner", "picked_up", "delivery-pickup-001")
    transition(courier, "delivery_partner", "out_for_delivery", "delivery-outbound-01")
    transition(courier, "delivery_partner", "delivered", "delivery-complete-1")
    transition(courier, "delivery_partner", "delivered", "delivery-complete-1")

    earned = db.scalars(
        select(LoyaltyTransaction).where(LoyaltyTransaction.transaction_type == "earn")
    ).all()
    assert len(earned) == 1
    assert earned[0].points == 100


def test_campaign_admin_requires_trusted_database_role(db):
    customer = _user(db, "campaign-customer@example.test")
    with pytest.raises(OperationsError) as error:
        promotion_admin_principal(db, user_id=customer.id)
    assert error.value.status_code == 403

    _role(db, customer.id, "administrator")
    principal = promotion_admin_principal(db, user_id=customer.id)
    assert principal.permissions == frozenset({"promotion:manage"})


def test_menu_failure_keeps_committed_transition_and_retryable_outbox(db, monkeypatch):
    customer = _user(db, "outbox-customer@example.test")
    restaurant = _user(db, "outbox-restaurant@example.test")
    order = _order(db, customer, "outbox-retry-order")
    _role(db, restaurant.id, "restaurant_partner", "test-shop")
    db.commit()
    monkeypatch.setattr(
        "src.services.operations._menu_transition",
        lambda **kwargs: (_ for _ in ()).throw(TimeoutError("simulated timeout")),
    )

    transitioned, replayed = transition_order(
        db, order_id=order.order_id, actor_user_id=restaurant.id,
        actor_role="restaurant_partner", target_status="preparing",
        idempotency_key="outbox-timeout-001", restaurant_subdomain="test-shop",
    )

    event = db.scalar(select(OrderLifecycleOutbox).where(OrderLifecycleOutbox.order_id == order.order_id))
    assert transitioned.status == "preparing" and replayed is False
    assert event is not None and event.status == "pending" and event.attempts == 1


def test_outbox_dispatch_respects_batch_limit_and_keeps_order_sequence(db, monkeypatch):
    customer = _user(db, "outbox-batch-customer@example.test")
    restaurant = _user(db, "outbox-batch-restaurant@example.test")
    orders = [
        _order(db, customer, "outbox-batch-order-a"),
        _order(db, customer, "outbox-batch-order-b"),
        _order(db, customer, "outbox-batch-order-c"),
    ]
    _role(db, restaurant.id, "restaurant_partner", "test-shop")
    db.commit()
    monkeypatch.setattr(
        "src.services.operations._menu_transition",
        lambda **kwargs: {
            "order_id": kwargs["order"].order_id,
            "status": kwargs["target_status"],
        },
    )

    with monkeypatch.context() as context:
        context.setattr(
            "src.services.operations.dispatch_lifecycle_outbox",
            lambda *_args, **_kwargs: 0,
        )
        for index, order in enumerate(orders):
            transition_order(
                db,
                order_id=order.order_id,
                actor_user_id=restaurant.id,
                actor_role="restaurant_partner",
                target_status="preparing",
                idempotency_key=f"outbox-batch-key-{index:02d}",
                restaurant_subdomain="test-shop",
            )

    assert dispatch_lifecycle_outbox(db, limit=2) == 2
    assert db.scalar(
        select(func.count()).select_from(OrderLifecycleOutbox).where(
            OrderLifecycleOutbox.status == "pending"
        )
    ) == 1
    assert dispatch_lifecycle_outbox(db, limit=2) == 1


def test_expired_processing_lease_is_recovered_and_retry_exhaustion_is_visible(db, monkeypatch):
    from datetime import datetime, timedelta, timezone

    customer = _user(db, "outbox-recovery-customer@example.test")
    restaurant = _user(db, "outbox-recovery-restaurant@example.test")
    order = _order(db, customer, "outbox-recovery-order")
    _role(db, restaurant.id, "restaurant_partner", "test-shop")
    db.commit()
    monkeypatch.setattr("src.services.operations._menu_transition", lambda **kwargs: (_ for _ in ()).throw(TimeoutError()))
    transition_order(db, order_id=order.order_id, actor_user_id=restaurant.id,
        actor_role="restaurant_partner", target_status="preparing",
        idempotency_key="outbox-recovery-001", restaurant_subdomain="test-shop")
    event = db.scalar(select(OrderLifecycleOutbox).where(OrderLifecycleOutbox.order_id == order.order_id))
    event.status = "processing"
    event.attempts = 11
    event.next_attempt_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.commit()

    dispatch_lifecycle_outbox(db)

    db.refresh(event)
    assert event.status == "failed"
    assert event.attempts == 12
    assert event.last_error == "TimeoutError"
