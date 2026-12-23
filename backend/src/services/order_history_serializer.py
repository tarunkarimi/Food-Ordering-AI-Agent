"""Serialization helpers for persistent order history."""

import json
from typing import Any

from src.db.models import OrderHistory


def serialize_order_history(order: OrderHistory) -> dict[str, Any]:
    """Convert a persistent order-history record into an API-safe payload."""

    try:
        items = json.loads(order.items_json)
    except (TypeError, ValueError):
        items = []

    try:
        delivery_address = json.loads(order.delivery_address_json) if order.delivery_address_json else None
    except (TypeError, ValueError):
        delivery_address = None

    return {
        "id": order.id,
        "order_id": order.order_id,
        "restaurant_name": order.restaurant_name,
        "subdomain": order.subdomain,
        "status": order.status,
        "payment_method": order.payment_method,
        "payment_status": order.payment_status,
        "currency": order.currency,
        "subtotal": float(order.subtotal),
        "discount_amount": float(order.discount_amount or 0),
        "loyalty_discount_amount": float(order.loyalty_discount_amount or 0),
        "loyalty_points_redeemed": order.loyalty_points_redeemed or 0,
        "final_total": float(
            order.final_total if order.final_total is not None else order.subtotal
        ),
        "coupon_code": order.coupon_code,
        "substitution_preference": order.substitution_preference,
        "total_items": order.total_items,
        "items": items,
        "delivery_address": delivery_address,
        "created_at": (
            order.created_at.isoformat()
            if order.created_at is not None
            else None
        ),
        "updated_at": (
            order.updated_at.isoformat()
            if order.updated_at is not None
            else None
        ),
    }
