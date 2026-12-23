"""Role-scoped order lifecycle and operations services."""

from __future__ import annotations

from datetime import datetime, timezone, timedelta
import json
from uuid import uuid4
from typing import Any

import requests
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.configs.config import config
from src.db.models import (
    DeliveryAssignment,
    DeliveryAssignmentEvent,
    OrderHistory,
    OrderLifecycleEvent,
    OrderLifecycleOutbox,
    User,
    UserRoleAssignment,
)
from src.services.menu_backend import menu_service_headers
from src.services.notifications import queue_order_notification
from src.services.promotions import (
    PromotionAdminPrincipal,
    award_completed_order_points,
)


class OperationsError(Exception):
    """A lifecycle or role-scoped operation could not be completed."""

    def __init__(self, code: str, message: str, status_code: int = 409):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


TRANSITIONS: dict[str, dict[str, set[str]]] = {
    "customer": {"confirmed": {"cancelled"}},
    "restaurant_partner": {
        "confirmed": {"preparing", "rejected"},
        "preparing": {"ready_for_pickup"},
    },
    "delivery_partner": {
        "ready_for_pickup": {"assigned_to_delivery"},
        "assigned_to_delivery": {"delivery_accepted"},
        "delivery_accepted": {"picked_up"},
        "picked_up": {"out_for_delivery"},
        "out_for_delivery": {"delivered", "failed_delivery"},
    },
    "administrator": {
        "failed_delivery": {"assigned_to_delivery"},
    },
}

DELIVERY_ASSIGNMENT_STATUS = {
    "assigned_to_delivery": "assigned",
    "delivery_accepted": "accepted",
    "picked_up": "picked_up",
    "out_for_delivery": "out_for_delivery",
    "delivered": "delivered",
    "failed_delivery": "failed",
}


def active_roles_for_user(db: Session, *, user_id: int) -> list[dict[str, Any]]:
    assignments = db.scalars(
        select(UserRoleAssignment)
        .where(
            UserRoleAssignment.user_id == user_id,
            UserRoleAssignment.is_active.is_(True),
        )
        .order_by(UserRoleAssignment.role, UserRoleAssignment.restaurant_subdomain)
    ).all()
    return [
        {
            "role": assignment.role,
            "restaurant_subdomain": assignment.restaurant_subdomain,
        }
        for assignment in assignments
    ]


def has_role(
    db: Session,
    *,
    user_id: int,
    role: str,
    restaurant_subdomain: str | None = None,
) -> bool:
    conditions = [
        UserRoleAssignment.user_id == user_id,
        UserRoleAssignment.role == role,
        UserRoleAssignment.is_active.is_(True),
    ]
    if role == "restaurant_partner":
        conditions[-2] = UserRoleAssignment.role.in_(
            {"restaurant_partner", "restaurant_owner", "restaurant_manager"}
        )
        conditions.append(
            UserRoleAssignment.restaurant_subdomain == restaurant_subdomain
        )
    return db.scalar(select(UserRoleAssignment.id).where(*conditions)) is not None


def promotion_admin_principal(db: Session, *, user_id: int) -> PromotionAdminPrincipal:
    if not has_role(db, user_id=user_id, role="administrator"):
        raise OperationsError(
            "forbidden",
            "A trusted administrator role is required.",
            403,
        )
    return PromotionAdminPrincipal(
        user_id=user_id,
        permissions=frozenset({"promotion:manage"}),
    )


def _menu_transition(
    *,
    order: OrderHistory,
    target_status: str,
    actor_user_id: int,
    actor_role: str,
    idempotency_key: str,
    expected_status: str | None = None,
) -> dict[str, Any]:
    url = (
        f"{config.MENU_BACKEND_URL.rstrip('/')}"
        f"/orders/{requests.utils.quote(order.order_id, safe='')}/lifecycle"
    )
    try:
        response = requests.post(
            url,
            params={"subdomain": order.subdomain},
            json={
                "user_id": str(order.user_id),
                "subdomain": order.subdomain,
                "expected_status": expected_status or order.status,
                "target_status": target_status,
                "actor_user_id": str(actor_user_id),
                "actor_role": actor_role,
            },
            headers={
                **menu_service_headers(),
                "Idempotency-Key": idempotency_key,
            },
            timeout=10,
        )
        if response.status_code == 404:
            raise OperationsError("order_not_found", "The menu order was not found.", 404)
        if response.status_code == 409:
            raise OperationsError(
                "upstream_conflict",
                "The menu order changed; refresh its current status before retrying.",
                409,
            )
        response.raise_for_status()
        payload = response.json()
    except OperationsError:
        raise
    except requests.Timeout as exc:
        raise OperationsError(
            "menu_timeout",
            "The ordering service timed out. Retry with the same idempotency key.",
            503,
        ) from exc
    except requests.RequestException as exc:
        raise OperationsError(
            "menu_unavailable",
            "The ordering service is unavailable. Retry with the same idempotency key.",
            503,
        ) from exc
    except (ValueError, TypeError) as exc:
        raise OperationsError(
            "menu_invalid_response",
            "The ordering service returned an invalid lifecycle response.",
            502,
        ) from exc
    if (
        not isinstance(payload, dict)
        or payload.get("order_id") != order.order_id
        or payload.get("status") != target_status
    ):
        raise OperationsError(
            "menu_invalid_response",
            "The ordering service did not confirm the requested status.",
            502,
        )
    return payload


def dispatch_lifecycle_outbox(db: Session, *, limit: int = 25, retry_failed: bool = False) -> int:
    """Deliver committed lifecycle events; safe to call on startup or periodically."""
    if limit < 1:
        return 0
    now = datetime.now(timezone.utc)
    db.query(OrderLifecycleOutbox).filter(
        OrderLifecycleOutbox.status == "processing",
        OrderLifecycleOutbox.next_attempt_at <= now,
    ).update({OrderLifecycleOutbox.status: "pending", OrderLifecycleOutbox.processing_token: None}, synchronize_session=False)
    db.commit()
    processed = 0
    for _ in range(limit):
        item = db.scalar(
            select(OrderLifecycleOutbox)
            .where(
                OrderLifecycleOutbox.status.in_(("pending", "failed") if retry_failed else ("pending",)),
                OrderLifecycleOutbox.next_attempt_at <= now,
            )
            .order_by(OrderLifecycleOutbox.order_id, OrderLifecycleOutbox.sequence)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if item is None:
            break
        # Never dispatch a later event while an earlier event for the order is pending.
        earlier = db.scalar(select(OrderLifecycleOutbox.id).where(
            OrderLifecycleOutbox.order_id == item.order_id,
            OrderLifecycleOutbox.sequence < item.sequence,
            OrderLifecycleOutbox.status != "processed",
        ).limit(1))
        if earlier:
            item.next_attempt_at = now + timedelta(seconds=5)
            db.commit()
            continue
        # Claim and commit one record at a time. A bounded processing lease
        # makes a worker crash recoverable without holding a DB lock in HTTP.
        claim_token = str(uuid4())
        item.status = "processing"
        item.processing_token = claim_token
        item.attempts += 1
        item.last_attempt_at = now
        item.next_attempt_at = now + timedelta(minutes=2)
        db.commit()
        try:
            order = db.scalar(select(OrderHistory).where(OrderHistory.order_id == item.order_id))
            if order is None:
                raise OperationsError("order_not_found", "Order unavailable for synchronization.", 404)
            _menu_transition(
                order=order,
                target_status=item.to_status,
                actor_user_id=item.actor_user_id,
                actor_role=item.actor_role,
                idempotency_key=item.idempotency_key,
                expected_status=item.from_status,
            )
            current = db.scalar(select(OrderLifecycleOutbox).where(OrderLifecycleOutbox.id == item.id).with_for_update())
            if current is not None and current.status == "processing" and current.processing_token == claim_token:
                current.status = "processed"
                current.processed_at = datetime.now(timezone.utc)
                current.last_error = None
                current.processing_token = None
                processed += 1
        except Exception as exc:
            current = db.scalar(select(OrderLifecycleOutbox).where(OrderLifecycleOutbox.id == item.id).with_for_update())
            if current is not None and current.status == "processing" and current.processing_token == claim_token:
                current.status = "failed" if current.attempts >= 12 else "pending"
                current.last_error = type(exc).__name__[:500]
                current.processing_token = None
                current.next_attempt_at = now + timedelta(seconds=min(3600, 2 ** min(current.attempts, 11)))
        db.commit()
    # Reclaim processing records whose worker lease expired.
    db.query(OrderLifecycleOutbox).filter(
        OrderLifecycleOutbox.status == "processing",
        OrderLifecycleOutbox.next_attempt_at <= now,
    ).update({OrderLifecycleOutbox.status: "pending", OrderLifecycleOutbox.processing_token: None}, synchronize_session=False)
    db.commit()
    return processed


def transition_order(
    db: Session,
    *,
    order_id: str,
    actor_user_id: int,
    actor_role: str,
    target_status: str,
    idempotency_key: str,
    restaurant_subdomain: str | None = None,
    note: str | None = None,
) -> tuple[OrderHistory, bool]:
    """Synchronize one lifecycle transition with the menu service and audit it."""
    if not idempotency_key or not 8 <= len(idempotency_key) <= 128:
        raise OperationsError(
            "invalid_idempotency_key",
            "A valid Idempotency-Key between 8 and 128 characters is required.",
            422,
        )
    if len(note or "") > 500:
        raise OperationsError("invalid_note", "Transition note is too long.", 422)

    order_snapshot = db.scalar(
        select(OrderHistory).where(OrderHistory.order_id == order_id)
    )
    if order_snapshot is None:
        raise OperationsError("order_not_found", "The order was not found.", 404)
    owner_id = order_snapshot.user_id

    # Checkout redemption and delivered-order earning both lock the customer
    # before the order; keep the same lock order to avoid deadlocks.
    if db.scalar(select(User.id).where(User.id == owner_id).with_for_update()) is None:
        raise OperationsError("order_not_found", "The order owner was not found.", 404)
    order = db.scalar(
        select(OrderHistory)
        .where(OrderHistory.order_id == order_id, OrderHistory.user_id == owner_id)
        .with_for_update()
    )
    if order is None:
        raise OperationsError("order_not_found", "The order was not found.", 404)

    replay = db.scalar(
        select(OrderLifecycleEvent).where(
            OrderLifecycleEvent.order_id == order_id,
            OrderLifecycleEvent.idempotency_key == idempotency_key,
        )
    )
    if replay is not None:
        if (
            replay.to_status != target_status
            or replay.actor_user_id != actor_user_id
            or replay.actor_role != actor_role
        ):
            raise OperationsError(
                "idempotency_conflict",
                "This idempotency key was already used for a different transition.",
                409,
            )
        db.commit()
        db.refresh(order)
        return order, True

    if target_status not in TRANSITIONS.get(actor_role, {}).get(order.status, set()):
        raise OperationsError(
            "invalid_transition",
            f"Transition from '{order.status}' to '{target_status}' is not allowed.",
            409,
        )
    if actor_role == "restaurant_partner":
        if restaurant_subdomain != order.subdomain or not has_role(
            db,
            user_id=actor_user_id,
            role="restaurant_partner",
            restaurant_subdomain=order.subdomain,
        ):
            raise OperationsError(
                "forbidden",
                "This account is not authorized for the order's restaurant.",
                403,
            )
    elif actor_role == "delivery_partner":
        if not has_role(db, user_id=actor_user_id, role="delivery_partner"):
            raise OperationsError(
                "forbidden",
                "A trusted delivery-partner role is required.",
                403,
            )
    elif actor_role == "administrator":
        if not has_role(db, user_id=actor_user_id, role="administrator"):
            raise OperationsError("forbidden", "An administrator role is required.", 403)
    elif actor_role == "customer" and actor_user_id != owner_id:
        raise OperationsError("forbidden", "The order belongs to another customer.", 403)

    previous_status = order.status
    order.status = target_status
    order.updated_at = datetime.now(timezone.utc)
    event = OrderLifecycleEvent(
        user_id=owner_id,
        order_id=order.order_id,
        from_status=previous_status,
        to_status=target_status,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        restaurant_subdomain=order.subdomain,
        idempotency_key=idempotency_key,
        note=note,
    )
    db.add(event)
    sequence = int(db.scalar(select(func.count()).select_from(OrderLifecycleEvent).where(
        OrderLifecycleEvent.order_id == order.order_id
    )) or 0) + 1
    db.add(OrderLifecycleOutbox(
        id=str(uuid4()), order_id=order.order_id, sequence=sequence,
        from_status=previous_status, to_status=target_status,
        actor_user_id=actor_user_id, actor_role=actor_role,
        idempotency_key=idempotency_key, status="pending", attempts=0,
    ))
    notification_types = {
        "rejected": "restaurant_rejected",
        "preparing": "preparing",
        "ready_for_pickup": "ready_for_pickup",
        "assigned_to_delivery": "delivery_assigned",
        "delivery_accepted": "delivery_accepted",
        "picked_up": "picked_up",
        "out_for_delivery": "out_for_delivery",
        "delivered": "delivered",
        "failed_delivery": "failed_delivery",
        "cancelled": "cancelled",
    }
    notification_type = notification_types.get(target_status)
    if notification_type:
        queue_order_notification(
            db, user_id=owner_id, order_id=order.order_id, event_type=notification_type,
            event_key=f"lifecycle:{idempotency_key}",
        )
    if target_status == "assigned_to_delivery" and actor_role == "delivery_partner":
        queue_order_notification(
            db, user_id=actor_user_id, order_id=order.order_id, event_type="order_changed",
            event_key=f"delivery-assigned:{idempotency_key}", title="Delivery assigned",
            body=f"Order {order.order_id} is now assigned to you.",
        )

    if target_status in DELIVERY_ASSIGNMENT_STATUS:
        assignment = db.scalar(
            select(DeliveryAssignment)
            .where(DeliveryAssignment.order_id == order.order_id)
            .with_for_update()
        )
        if target_status == "assigned_to_delivery" and actor_role != "administrator":
            if assignment is not None and not (
                assignment.delivery_partner_user_id is None
                and assignment.status == "assigned"
            ):
                raise OperationsError(
                    "delivery_already_assigned",
                    "Another delivery partner has already claimed this order.",
                    409,
                )
            if assignment is None:
                assignment = DeliveryAssignment(
                    user_id=owner_id,
                    order_id=order.order_id,
                    delivery_partner_user_id=actor_user_id,
                    status="assigned",
                )
                db.add(assignment)
            else:
                assignment.delivery_partner_user_id = actor_user_id
                assignment.updated_at = datetime.now(timezone.utc)
            action = "claimed"
        else:
            if target_status == "assigned_to_delivery" and actor_role == "administrator":
                if assignment is None:
                    raise OperationsError("delivery_not_assigned", "There is no failed delivery assignment to recover.", 409)
                assignment.status = "assigned"
                assignment.delivery_partner_user_id = None
                assignment.updated_at = datetime.now(timezone.utc)
                action = "retry_requested"
            else:
                if assignment is None or (
                    assignment.delivery_partner_user_id != actor_user_id
                    and actor_role != "administrator"
                ):
                    raise OperationsError(
                        "forbidden",
                        "This delivery is assigned to another partner.",
                        403,
                    )
                assignment.status = DELIVERY_ASSIGNMENT_STATUS[target_status]
                assignment.updated_at = datetime.now(timezone.utc)
                if target_status == "delivery_accepted":
                    assignment.accepted_at = datetime.now(timezone.utc)
                elif target_status == "picked_up":
                    assignment.picked_up_at = datetime.now(timezone.utc)
                elif target_status == "delivered":
                    assignment.delivered_at = datetime.now(timezone.utc)
                action = target_status
        db.add(
            DeliveryAssignmentEvent(
                order_id=order.order_id,
                actor_user_id=actor_user_id,
                action=action,
                from_status=previous_status,
                to_status=target_status,
                idempotency_key=idempotency_key,
            )
        )

    if target_status == "delivered":
        award_completed_order_points(
            db,
            user_id=owner_id,
            order_id=order.order_id,
            order_status=target_status,
        )

    try:
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(order)
    try:
        dispatch_lifecycle_outbox(db, limit=1)
    except Exception:
        # The committed outbox event remains available to the periodic dispatcher.
        db.rollback()
    return order, False


def order_timeline(db: Session, *, order_id: str) -> list[dict[str, Any]]:
    events = db.scalars(
        select(OrderLifecycleEvent)
        .where(OrderLifecycleEvent.order_id == order_id)
        .order_by(OrderLifecycleEvent.created_at, OrderLifecycleEvent.id)
    ).all()
    return [
        {
            "status": event.to_status,
            "at": event.created_at,
            "note": event.note,
        }
        for event in events
    ]


def promotion_admin_audit(
    db: Session,
    *,
    actor_user_id: int,
    promotion_id: int | None,
    action: str,
    changes: dict[str, Any],
) -> None:
    from src.db.models import PromotionAdminAuditEvent

    db.add(
        PromotionAdminAuditEvent(
            actor_user_id=actor_user_id,
            promotion_id=promotion_id,
            action=action,
            changes_json=json.dumps(changes, sort_keys=True, default=str),
        )
    )
