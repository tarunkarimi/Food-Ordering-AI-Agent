"""Saved delivery address and postal serviceability helpers."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.api.schemas.delivery_address import DeliveryAddress
from src.db.models import DeliveryZone, UserDeliveryAddress


def evaluate_postal_serviceability(db: Session, *, postal_code: str) -> dict[str, Any]:
    """Return whether a PIN is covered by configured active delivery zones.

    When no active zones exist, delivery coverage is not configured and
    checkout must not pretend the address is validated against a radius.
    """

    normalized = str(postal_code or "").strip()
    active_zones = list(
        db.scalars(select(DeliveryZone).where(DeliveryZone.is_active.is_(True)))
    )
    if not active_zones:
        return {
            "postal_code": normalized or None,
            "zones_configured": False,
            "serviceable": None,
            "matched_zone": None,
            "message": (
                "Delivery coverage zones are not configured. "
                "FoodAI cannot confirm serviceability for this PIN yet."
            ),
        }

    if not normalized:
        return {
            "postal_code": None,
            "zones_configured": True,
            "serviceable": False,
            "matched_zone": None,
            "message": "Enter a PIN code to check delivery coverage.",
        }

    for zone in active_zones:
        codes = set(json.loads(zone.postal_codes or "[]"))
        if normalized in codes:
            return {
                "postal_code": normalized,
                "zones_configured": True,
                "serviceable": True,
                "matched_zone": {"id": zone.id, "name": zone.name},
                "message": f"Deliveries are available in the {zone.name} zone.",
            }

    return {
        "postal_code": normalized,
        "zones_configured": True,
        "serviceable": False,
        "matched_zone": None,
        "message": "This PIN is outside the currently configured delivery zones.",
    }


def _serialize(row: UserDeliveryAddress) -> dict[str, Any]:
    return {
        "id": row.id,
        "label": row.label,
        "recipient_name": row.recipient_name,
        "phone": row.phone,
        "house_building": row.house_building,
        "street_locality": row.street_locality,
        "landmark": row.landmark,
        "city": row.city,
        "state": row.state,
        "postal_code": row.postal_code,
        "delivery_instructions": row.delivery_instructions,
        "is_default": row.is_default,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def list_user_addresses(db: Session, *, user_id: int) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(UserDeliveryAddress)
        .where(UserDeliveryAddress.user_id == user_id)
        .order_by(
            UserDeliveryAddress.is_default.desc(),
            UserDeliveryAddress.updated_at.desc(),
            UserDeliveryAddress.id.desc(),
        )
    ).all()
    return [_serialize(row) for row in rows]


def get_user_address(
    db: Session,
    *,
    user_id: int,
    address_id: int,
) -> UserDeliveryAddress | None:
    return db.scalar(
        select(UserDeliveryAddress).where(
            UserDeliveryAddress.id == address_id,
            UserDeliveryAddress.user_id == user_id,
        )
    )


def create_user_address(
    db: Session,
    *,
    user_id: int,
    label: str,
    address: DeliveryAddress,
    is_default: bool = False,
) -> UserDeliveryAddress:
    normalized_label = (label or "Home").strip()[:40] or "Home"
    existing_count = len(
        list(
            db.scalars(
                select(UserDeliveryAddress).where(UserDeliveryAddress.user_id == user_id)
            )
        )
    )
    if existing_count >= 10:
        raise ValueError("You can save at most 10 delivery addresses.")

    clash = db.scalar(
        select(UserDeliveryAddress).where(
            UserDeliveryAddress.user_id == user_id,
            UserDeliveryAddress.label == normalized_label,
        )
    )
    if clash is not None:
        raise ValueError("An address with this label already exists.")

    make_default = is_default or existing_count == 0
    if make_default:
        for row in db.scalars(
            select(UserDeliveryAddress).where(UserDeliveryAddress.user_id == user_id)
        ):
            row.is_default = False

    payload = address.model_dump(mode="json")
    row = UserDeliveryAddress(
        user_id=user_id,
        label=normalized_label,
        is_default=make_default,
        **payload,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def update_user_address(
    db: Session,
    *,
    user_id: int,
    address_id: int,
    label: str | None,
    address: DeliveryAddress | None,
    is_default: bool | None,
) -> UserDeliveryAddress:
    row = get_user_address(db, user_id=user_id, address_id=address_id)
    if row is None:
        raise LookupError("Address was not found.")

    if label is not None:
        normalized_label = label.strip()[:40] or "Home"
        clash = db.scalar(
            select(UserDeliveryAddress).where(
                UserDeliveryAddress.user_id == user_id,
                UserDeliveryAddress.label == normalized_label,
                UserDeliveryAddress.id != address_id,
            )
        )
        if clash is not None:
            raise ValueError("An address with this label already exists.")
        row.label = normalized_label

    if address is not None:
        for key, value in address.model_dump(mode="json").items():
            setattr(row, key, value)

    if is_default is True:
        for other in db.scalars(
            select(UserDeliveryAddress).where(UserDeliveryAddress.user_id == user_id)
        ):
            other.is_default = other.id == row.id
    elif is_default is False and row.is_default:
        raise ValueError("Choose another default address before unsetting this one.")

    db.commit()
    db.refresh(row)
    return row


def delete_user_address(db: Session, *, user_id: int, address_id: int) -> None:
    row = get_user_address(db, user_id=user_id, address_id=address_id)
    if row is None:
        raise LookupError("Address was not found.")
    was_default = row.is_default
    db.delete(row)
    db.flush()
    if was_default:
        replacement = db.scalar(
            select(UserDeliveryAddress)
            .where(UserDeliveryAddress.user_id == user_id)
            .order_by(UserDeliveryAddress.updated_at.desc())
        )
        if replacement is not None:
            replacement.is_default = True
    db.commit()


def serialize_address(row: UserDeliveryAddress) -> dict[str, Any]:
    return _serialize(row)
