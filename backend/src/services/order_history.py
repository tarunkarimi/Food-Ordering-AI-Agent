"""Persistent authenticated order-history services."""

import json
from hashlib import sha256
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.db.models import OrderHistory, OrderLifecycleEvent
from decimal import Decimal


def create_order_history(
    db: Session,
    *,
    user_id: int,
    order_id: str,
    restaurant_name: str,
    subdomain: str,
    status: str,
    subtotal: float,
    total_items: int,
    items: list[dict[str, Any]],
    delivery_address: dict[str, Any] | None = None,
    discount_amount: Decimal | float = Decimal("0.00"),
    loyalty_discount_amount: Decimal | float = Decimal("0.00"),
    loyalty_points_redeemed: int = 0,
    final_total: Decimal | float | None = None,
    coupon_code: str | None = None,
    substitution_preference: str = "ask_customer",
    payment_method: str = "cash_on_delivery",
    payment_status: str = "cod_due",
    currency: str = "INR",
) -> OrderHistory:
    existing = db.scalar(
        select(OrderHistory).where(
            OrderHistory.order_id == order_id,
        )
    )

    if existing is not None:
        if existing.user_id != user_id:
            raise ValueError("Order history belongs to another user.")
        return existing

    order = OrderHistory(
        user_id=user_id,
        order_id=order_id,
        restaurant_name=restaurant_name,
        subdomain=subdomain,
        status=status,
        payment_method=payment_method,
        payment_status=payment_status,
        currency=currency,
        subtotal=subtotal,
        discount_amount=discount_amount,
        loyalty_discount_amount=loyalty_discount_amount,
        loyalty_points_redeemed=loyalty_points_redeemed,
        final_total=(
            final_total
            if final_total is not None
            else Decimal(str(subtotal)) - Decimal(str(discount_amount))
        ),
        coupon_code=coupon_code,
        substitution_preference=substitution_preference,
        total_items=total_items,
        items_json=json.dumps(items),
        delivery_address_json=(
            json.dumps(delivery_address, sort_keys=True, separators=(",", ":"))
            if delivery_address is not None else None
        ),
    )

    db.add(order)
    db.flush()
    db.add(
        OrderLifecycleEvent(
            user_id=user_id,
            order_id=order_id,
            from_status=None,
            to_status=status,
            actor_user_id=user_id,
            actor_role="customer",
            restaurant_subdomain=subdomain,
            idempotency_key=f"initial:{sha256(order_id.encode('utf-8')).hexdigest()}",
        )
    )
    db.flush()
    return order


def list_order_history(
    db: Session,
    *,
    user_id: int,
    limit: int = 50,
    offset: int = 0,
    subdomain: str | None = None,
    restaurant_name: str | None = None,
) -> list[OrderHistory]:
    query = select(OrderHistory).where(OrderHistory.user_id == user_id)
    if subdomain and subdomain.strip():
        query = query.where(OrderHistory.subdomain == subdomain.strip())
    if restaurant_name and restaurant_name.strip():
        query = query.where(OrderHistory.restaurant_name == restaurant_name.strip())
    return list(
        db.scalars(
            query.order_by(
                OrderHistory.created_at.desc(),
                OrderHistory.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )
    )


def resolve_unique_order_subdomain(
    db: Session,
    *,
    user_id: int | str,
) -> str | None:
    """Resolve a tenant only when this user's history has exactly one.

    Restaurant display names are deliberately not used as tenant identity.
    Null, blank, or multiple subdomains fail closed.
    """
    values = db.scalars(
        select(OrderHistory.subdomain)
        .where(
            OrderHistory.user_id == user_id,
            OrderHistory.subdomain.is_not(None),
            OrderHistory.subdomain != "",
        )
        .distinct()
        .limit(2)
    ).all()
    if (
        len(values) != 1
        or not isinstance(values[0], str)
        or not values[0].strip()
        or values[0] != values[0].strip()
    ):
        return None
    return values[0]


def get_order_history(
    db: Session,
    *,
    user_id: int,
    order_id: str,
) -> OrderHistory | None:
    return db.scalar(
        select(OrderHistory).where(
            OrderHistory.user_id == user_id,
            OrderHistory.order_id == order_id,
        )
    )


def update_order_history_status(
    db: Session,
    *,
    user_id: int,
    order_id: str,
    status: str,
    commit: bool = True,
) -> OrderHistory | None:
    order = get_order_history(
        db,
        user_id=user_id,
        order_id=order_id,
    )

    if order is None:
        return None

    previous_status = order.status
    order.status = status
    if (
        previous_status in {"confirmed", "payment_pending"}
        and status == "cancelled"
        and previous_status != status
    ):
        db.add(
            OrderLifecycleEvent(
                user_id=user_id,
                order_id=order_id,
                from_status=previous_status,
                to_status=status,
                actor_user_id=user_id,
                actor_role="customer",
                restaurant_subdomain=order.subdomain,
                idempotency_key=(
                    "legacy-cancel:"
                    + sha256(f"{user_id}:{order_id}".encode("utf-8")).hexdigest()
                ),
            )
        )
    if commit:
        db.commit()
        db.refresh(order)
    else:
        db.flush()
    return order
