"""Authenticated role-scoped fulfilment and campaign administration APIs."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import secrets
from typing import Any, Literal
from urllib.parse import quote

import requests

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.api.dependencies import AuthenticatedSession, get_current_session
from src.configs.config import config
from src.db.database import get_db
from src.db.models import (
    DeliveryAssignment,
    DeliveryAssignmentEvent,
    DeliveryLocation,
    DeliveryPartnerProfile,
    DeliveryPartnerZone,
    DeliveryProof,
    DeliveryZone,
    OrderLifecycleEvent,
    UserRoleAssignment,
    OrderHistory,
    OrderLifecycleOutbox,
    Promotion,
    PromotionAdminAuditEvent,
    PromotionRedemption,
)
from src.services.operations import (
    OperationsError,
    active_roles_for_user,
    has_role,
    promotion_admin_audit,
    promotion_admin_principal,
    transition_order,
    dispatch_lifecycle_outbox,
)
from src.services.order_history_serializer import serialize_order_history
from src.services.promotions import (
    PromotionError,
    create_promotion_campaign,
    set_promotion_active,
    update_promotion_campaign,
)
from src.services.menu_backend import menu_service_headers
from src.services.notifications import queue_order_notification, notification_delivery_health


router = APIRouter()


@router.get("/admin/lifecycle-outbox")
def lifecycle_outbox_status(
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        promotion_admin_principal(db, user_id=auth.user.id)
    except OperationsError as exc:
        _raise_operation_error(exc)
    rows = db.scalars(select(OrderLifecycleOutbox).order_by(OrderLifecycleOutbox.created_at.desc()).limit(100)).all()
    return {"events": [{"id": row.id, "order_id": row.order_id, "sequence": row.sequence,
        "status": row.status, "attempts": row.attempts, "last_attempt_at": row.last_attempt_at,
        "processed_at": row.processed_at, "last_error": row.last_error} for row in rows]}


@router.post("/admin/lifecycle-outbox/{event_id}/retry")
def retry_lifecycle_outbox(
    event_id: str,
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        promotion_admin_principal(db, user_id=auth.user.id)
    except OperationsError as exc:
        _raise_operation_error(exc)
    event = db.scalar(select(OrderLifecycleOutbox).where(OrderLifecycleOutbox.id == event_id).with_for_update())
    if event is None:
        raise HTTPException(status_code=404, detail="Outbox event not found.")
    if event.status != "failed":
        raise HTTPException(status_code=409, detail="Only failed events can be manually retried.")
    event.status = "pending"
    event.next_attempt_at = datetime.now().astimezone()
    db.commit()
    dispatch_lifecycle_outbox(db, limit=1)
    return {"event_id": event_id, "status": event.status, "attempts": event.attempts}

_ORDER_STATUSES = {
    "confirmed",
    "preparing",
    "ready_for_pickup",
    "assigned_to_delivery",
    "delivery_accepted",
    "picked_up",
    "out_for_delivery",
    "delivered",
    "failed_delivery",
    "rejected",
    "cancelled",
}


def _require_role(
    db: Session,
    *,
    user_id: int,
    role: str,
    subdomain: str | None = None,
) -> None:
    if not has_role(
        db,
        user_id=user_id,
        role=role,
        restaurant_subdomain=subdomain,
    ):
        raise HTTPException(
            status_code=403,
            detail=f"A trusted {role.replace('_', ' ')} role is required.",
        )


def _promotion_payload(promotion: Promotion) -> dict[str, Any]:
    return {
        "id": promotion.id,
        "code": promotion.code,
        "description": promotion.description,
        "promotion_type": promotion.promotion_type,
        "amount": str(promotion.amount),
        "owner_type": promotion.owner_type,
        "restaurant_subdomain": promotion.restaurant_subdomain,
        "starts_at": promotion.starts_at,
        "ends_at": promotion.ends_at,
        "min_order_value": str(promotion.min_order_value),
        "max_discount": str(promotion.max_discount) if promotion.max_discount is not None else None,
        "max_redemptions": promotion.max_redemptions,
        "per_customer_limit": promotion.per_customer_limit,
        "first_order_only": promotion.first_order_only,
        "is_active": promotion.is_active,
        "created_at": promotion.created_at,
        "updated_at": promotion.updated_at,
    }


def _raise_operation_error(exc: OperationsError) -> None:
    raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc)}) from exc


def _raise_promotion_error(exc: PromotionError) -> None:
    status_code = 404 if exc.code == "campaign_not_found" else 422
    raise HTTPException(
        status_code=status_code,
        detail={"code": exc.code, "message": exc.message},
    ) from exc


class TransitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal[
        "preparing",
        "ready_for_pickup",
        "rejected",
        "picked_up",
        "out_for_delivery",
        "delivered",
        "failed_delivery",
    ]
    note: str | None = Field(default=None, max_length=500)


class CampaignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=3, max_length=64)
    description: str = Field(min_length=1, max_length=2000)
    promotion_type: Literal["percentage", "flat", "free_delivery"]
    amount: Decimal = Field(ge=0)
    owner_type: Literal["platform", "restaurant"]
    restaurant_subdomain: str | None = Field(default=None, max_length=255)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    min_order_value: Decimal = Field(default=Decimal("0.00"), ge=0)
    max_discount: Decimal | None = Field(default=None, ge=0)
    max_redemptions: int | None = Field(default=None, gt=0)
    per_customer_limit: int | None = Field(default=None, gt=0)
    first_order_only: bool = False
    is_active: bool = False


class CampaignUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str | None = Field(default=None, min_length=3, max_length=64)
    description: str | None = Field(default=None, min_length=1, max_length=2000)
    promotion_type: Literal["percentage", "flat", "free_delivery"] | None = None
    amount: Decimal | None = Field(default=None, ge=0)
    owner_type: Literal["platform", "restaurant"] | None = None
    restaurant_subdomain: str | None = Field(default=None, max_length=255)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    min_order_value: Decimal | None = Field(default=None, ge=0)
    max_discount: Decimal | None = Field(default=None, ge=0)
    max_redemptions: int | None = Field(default=None, gt=0)
    per_customer_limit: int | None = Field(default=None, gt=0)
    first_order_only: bool | None = None


class CampaignActivationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: bool


class DeliveryProfileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    phone: str | None = Field(default=None, max_length=32)
    vehicle_type: Literal["bike", "scooter", "car", "cycle", "other"] | None = None


class DeliveryVerificationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approved: bool
    note: str | None = Field(default=None, max_length=500)


class DeliveryZoneRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=120)
    postal_codes: list[str] = Field(default_factory=list, max_length=500)
    is_active: bool = True


class DeliveryZoneUpdateRequest(DeliveryZoneRequest):
    pass


class LocationUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class ProofVerificationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    otp: str = Field(pattern=r"^\d{6}$")


class DeliveryReassignmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(default="operational_reassignment", min_length=3, max_length=120)


class SubstitutionProposalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    substitute_item_id: str = Field(min_length=1, max_length=255)
    quantity: int = Field(gt=0, le=100)
    note: str | None = Field(default=None, max_length=500)


class SubstitutionDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approved: bool
    note: str | None = Field(default=None, max_length=500)


def _substitution_upstream(
    method: str,
    path: str,
    *,
    params: dict[str, str],
    payload: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    url = f"{config.MENU_BACKEND_URL.rstrip('/')}{path}"
    headers = menu_service_headers()
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    try:
        response = requests.request(method, url, params=params, json=payload, headers=headers, timeout=10)
    except requests.RequestException as exc:
        raise HTTPException(status_code=503, detail="Substitution service is temporarily unavailable.") from exc
    try:
        body = response.json()
    except ValueError:
        body = {"detail": "Substitution service returned an invalid response."}
    if not response.ok:
        detail = body.get("detail", "Substitution request was rejected.") if isinstance(body, dict) else str(body)
        raise HTTPException(status_code=response.status_code, detail=detail)
    if not isinstance(body, dict):
        raise HTTPException(status_code=502, detail="Substitution service returned an invalid response.")
    return body


def _owned_order_for_substitution(db: Session, *, order_id: str, user_id: int, subdomain: str | None = None) -> OrderHistory:
    query = select(OrderHistory).where(OrderHistory.order_id == order_id)
    if subdomain is not None:
        query = query.where(OrderHistory.subdomain == subdomain)
    order = db.scalar(query)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    if subdomain is None and order.user_id != user_id:
        raise HTTPException(status_code=404, detail="Order not found.")
    return order


@router.get("/restaurant/orders/{order_id}/substitutions")
def restaurant_substitutions(
    order_id: str,
    subdomain: str = Query(..., min_length=1, max_length=255),
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _require_role(db, user_id=auth.user.id, role="restaurant_partner", subdomain=subdomain)
    order = _owned_order_for_substitution(db, order_id=order_id, user_id=auth.user.id, subdomain=subdomain)
    return _substitution_upstream(
        "GET", f"/orders/{quote(order_id, safe='')}/substitutions",
        params={"subdomain": subdomain, "user_id": str(order.user_id)},
    )


@router.post("/restaurant/orders/{order_id}/substitutions/{item_id}/propose")
def restaurant_propose_substitution(
    order_id: str,
    item_id: int,
    request: SubstitutionProposalRequest,
    subdomain: str = Query(..., min_length=1, max_length=255),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _require_role(db, user_id=auth.user.id, role="restaurant_partner", subdomain=subdomain)
    if not idempotency_key:
        raise HTTPException(status_code=422, detail="Idempotency-Key is required.")
    order = _owned_order_for_substitution(db, order_id=order_id, user_id=auth.user.id, subdomain=subdomain)
    result = _substitution_upstream(
        "POST", f"/orders/{quote(order_id, safe='')}/substitutions/{item_id}/propose",
        params={"subdomain": subdomain},
        payload={
            "user_id": str(order.user_id), "actor_user_id": str(auth.user.id),
            "actor_role": "restaurant_partner", **request.model_dump(),
        },
        idempotency_key=idempotency_key,
    )
    queue_order_notification(db, user_id=order.user_id, order_id=order.order_id,
                             event_type="substitution_proposed", event_key=f"substitution:{idempotency_key}:proposed")
    db.commit()
    return result


@router.get("/orders/{order_id}/substitutions")
def customer_substitutions(
    order_id: str,
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    order = _owned_order_for_substitution(db, order_id=order_id, user_id=auth.user.id)
    return _substitution_upstream(
        "GET", f"/orders/{quote(order_id, safe='')}/substitutions",
        params={"subdomain": order.subdomain, "user_id": str(auth.user.id)},
    )


@router.post("/orders/{order_id}/substitutions/{item_id}/decision")
def customer_decide_substitution(
    order_id: str,
    item_id: int,
    request: SubstitutionDecisionRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if not idempotency_key:
        raise HTTPException(status_code=422, detail="Idempotency-Key is required.")
    order = _owned_order_for_substitution(db, order_id=order_id, user_id=auth.user.id)
    result = _substitution_upstream(
        "POST", f"/orders/{quote(order_id, safe='')}/substitutions/{item_id}/decision",
        params={"subdomain": order.subdomain},
        payload={"user_id": str(auth.user.id), **request.model_dump()},
        idempotency_key=idempotency_key,
    )
    decision_type = "substitution_approved" if result.get("status") == "approved" else "substitution_rejected"
    queue_order_notification(db, user_id=order.user_id, order_id=order.order_id,
                             event_type=decision_type, event_key=f"substitution:{idempotency_key}:{result.get('status')}")
    if result.get("status") == "approved" and result.get("price_delta") is not None:
        delta = Decimal(str(result["price_delta"]))
        try:
            items = json.loads(order.items_json)
            already_applied = any(
                item.get("substitution_status") == "approved"
                and str(item.get("original_item_id")) == str(result.get("original_item_id"))
                for item in items
            )
            if not already_applied:
                order.subtotal = (Decimal(str(order.subtotal)) + delta).quantize(Decimal("0.01"))
                order.final_total = (Decimal(str(order.final_total)) + delta).quantize(Decimal("0.01"))
                for item in items:
                    if str(item.get("item_id")) == str(result.get("original_item_id")):
                        item.update({
                            "item_id": result.get("substitute_item_id"),
                            "title": result.get("substitute_title"),
                            "quantity": result.get("substitute_quantity"),
                            "base_price": result.get("substitute_unit_price"),
                            "original_item_id": result.get("original_item_id"),
                            "substitution_status": "approved",
                        })
                        break
                order.items_json = json.dumps(items)
        except (TypeError, ValueError):
            pass
    db.commit()
    return result


@router.get("/restaurant/orders")
def restaurant_orders(
    subdomain: str | None = Query(default=None, min_length=1, max_length=255),
    order_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    roles = [
        item["restaurant_subdomain"]
        for item in active_roles_for_user(db, user_id=auth.user.id)
        if item["role"] == "restaurant_partner"
    ]
    if subdomain:
        _require_role(db, user_id=auth.user.id, role="restaurant_partner", subdomain=subdomain)
        roles = [subdomain]
    if not roles:
        raise HTTPException(status_code=403, detail="A trusted restaurant-partner role is required.")
    if order_status and order_status not in _ORDER_STATUSES:
        raise HTTPException(status_code=422, detail="Order status is invalid.")
    query = select(OrderHistory).where(OrderHistory.subdomain.in_(roles))
    if order_status:
        query = query.where(OrderHistory.status == order_status)
    orders = db.scalars(
        query.order_by(OrderHistory.created_at.desc(), OrderHistory.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return {
        "orders": [serialize_order_history(order) for order in orders],
        "limit": limit,
        "offset": offset,
    }


@router.get("/restaurant/stats")
def restaurant_stats(
    subdomain: str = Query(..., min_length=1, max_length=255),
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _require_role(db, user_id=auth.user.id, role="restaurant_partner", subdomain=subdomain)
    rows = db.execute(
        select(OrderHistory.status, func.count())
        .where(OrderHistory.subdomain == subdomain)
        .group_by(OrderHistory.status)
    ).all()
    by_status = {row[0]: int(row[1]) for row in rows}
    return {"subdomain": subdomain, "total_orders": sum(by_status.values()), "by_status": by_status}


@router.get("/restaurant/report")
def restaurant_business_report(
    subdomain: str = Query(..., min_length=1, max_length=255),
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Scoped sales, product and Batch 15 ledger report for one business."""
    _require_role(db, user_id=auth.user.id, role="restaurant_partner", subdomain=subdomain)
    start = from_date.replace(tzinfo=timezone.utc) if from_date and from_date.tzinfo is None else from_date
    end = to_date.replace(tzinfo=timezone.utc) if to_date and to_date.tzinfo is None else to_date
    if start and end and start > end:
        raise HTTPException(status_code=422, detail="The report date range is invalid.")
    orders_query = select(OrderHistory).where(OrderHistory.subdomain == subdomain)
    if start:
        orders_query = orders_query.where(OrderHistory.created_at >= start)
    if end:
        orders_query = orders_query.where(OrderHistory.created_at <= end)
    orders = db.scalars(orders_query.order_by(OrderHistory.created_at.desc(), OrderHistory.id.desc()).limit(10000)).all()
    by_status: dict[str, int] = {}
    completed_revenue = Decimal("0.00")
    products: dict[str, dict[str, Any]] = {}
    substitution_counts: dict[str, int] = {}
    for order in orders:
        by_status[order.status] = by_status.get(order.status, 0) + 1
        if order.status in {"delivered", "completed"}:
            completed_revenue += Decimal(str(order.final_total or 0))
        try:
            items = json.loads(order.items_json)
        except (TypeError, ValueError):
            items = []
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "Unknown item")[:160]
            quantity = max(0, int(item.get("quantity") or 0))
            entry = products.setdefault(title, {"title": title, "units_sold": 0, "orders": 0, "gross_sales": Decimal("0.00")})
            if quantity:
                entry["units_sold"] += quantity
                entry["orders"] += 1
                entry["gross_sales"] += Decimal(str(item.get("base_price") or 0)) * quantity
            substitution = str(item.get("substitution_status") or "none")
            substitution_counts[substitution] = substitution_counts.get(substitution, 0) + 1
    try:
        catalog_response = requests.get(
            f"{config.MENU_BACKEND_URL.rstrip('/')}/restaurants/{quote(subdomain, safe='')}",
            params={"include_demo": "true", "include_internal": "true"},
            headers=menu_service_headers(),
            timeout=config.DOWNSTREAM_REQUEST_TIMEOUT_SECONDS,
        )
        catalog_response.raise_for_status()
        catalog = catalog_response.json()
        if not isinstance(catalog, dict) or catalog.get("subdomain") != subdomain:
            raise ValueError("invalid store catalog")
    except (requests.RequestException, ValueError, TypeError):
        raise HTTPException(status_code=503, detail="Business catalog reporting is temporarily unavailable.") from None
    financial_params: dict[str, str] = {"recipient_type": "restaurant", "recipient_id": subdomain}
    if start:
        financial_params["from_date"] = start.isoformat()
    if end:
        financial_params["to_date"] = end.isoformat()
    try:
        response = requests.get(f"{config.MENU_BACKEND_URL.rstrip('/')}/financials", params=financial_params,
                                headers=menu_service_headers(), timeout=config.DOWNSTREAM_REQUEST_TIMEOUT_SECONDS)
        response.raise_for_status()
        finance = response.json()
        if not isinstance(finance, dict):
            raise ValueError("invalid financial report")
    except (requests.RequestException, ValueError, TypeError):
        raise HTTPException(status_code=503, detail="Financial reporting is temporarily unavailable.") from None
    net_earnings = sum((Decimal(str(row.get("amount", "0"))) for row in finance.get("entries", [])), Decimal("0.00"))
    commission = sum((Decimal(str(row.get("amount", "0"))) for row in finance.get("commissions", [])), Decimal("0.00"))
    return {
        "subdomain": subdomain,
        "business_type": catalog.get("business_type", "restaurant"),
        "period": {"from": start.isoformat() if start else None, "to": end.isoformat() if end else None},
        "orders": {"total": len(orders), "by_status": by_status,
                   "completed": by_status.get("delivered", 0) + by_status.get("completed", 0),
                   "cancelled": by_status.get("cancelled", 0), "rejected": by_status.get("rejected", 0)},
        "sales": {"completed_gross": str(completed_revenue), "currency": "INR"},
        "financials": {"net_earnings": str(net_earnings), "commission": str(commission),
                       "currency": "INR", "settlements": finance.get("settlements", [])},
        "products": sorted(({**row, "gross_sales": str(row["gross_sales"])} for row in products.values()),
                           key=lambda row: (-row["units_sold"], row["title"]))[:25],
        "inventory": {"total_products": int(catalog.get("total_item_count", 0)),
                      "available_products": int(catalog.get("available_item_count", 0))},
        "substitutions": substitution_counts,
    }


@router.post("/restaurant/orders/{order_id}/transition")
def restaurant_transition(
    order_id: str,
    request: TransitionRequest,
    subdomain: str = Query(..., min_length=1, max_length=255),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _require_role(db, user_id=auth.user.id, role="restaurant_partner", subdomain=subdomain)
    if idempotency_key is None:
        raise HTTPException(status_code=422, detail="Idempotency-Key is required.")
    try:
        order, replayed = transition_order(
            db,
            order_id=order_id,
            actor_user_id=auth.user.id,
            actor_role="restaurant_partner",
            target_status=request.status,
            idempotency_key=idempotency_key,
            restaurant_subdomain=subdomain,
            note=request.note,
        )
    except OperationsError as exc:
        _raise_operation_error(exc)
    return {"order": serialize_order_history(order), "replayed": replayed}


@router.get("/delivery/orders")
def delivery_orders(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    profile = db.get(DeliveryPartnerProfile, auth.user.id)
    if profile is None or profile.status != "approved" or not has_role(db, user_id=auth.user.id, role="delivery_partner"):
        return {"orders": [], "limit": limit, "offset": offset, "profile_status": profile.status if profile else "not_registered"}
    available_candidates = db.scalars(
        select(OrderHistory)
        .where(
            OrderHistory.status == "ready_for_pickup",
            ~select(DeliveryAssignment.id)
            .where(DeliveryAssignment.order_id == OrderHistory.order_id,
                   DeliveryAssignment.delivery_partner_user_id.is_not(None),
                   DeliveryAssignment.status != "cancelled")
            .exists(),
        )
        .order_by(OrderHistory.created_at)
        .limit(limit)
        .offset(offset)
    ).all()
    active_zones = db.scalars(select(DeliveryZone).where(DeliveryZone.is_active.is_(True))).all()
    assigned_zone_ids = set(db.scalars(
        select(DeliveryPartnerZone.zone_id).where(DeliveryPartnerZone.delivery_partner_user_id == auth.user.id)
    ).all())
    available = []
    if profile.is_online:
        for candidate in available_candidates:
            zone = _zone_for_order(candidate, db) if active_zones else None
            if active_zones and (zone is None or zone.id not in assigned_zone_ids):
                continue
            available.append(candidate)
    assigned = db.scalars(
        select(OrderHistory)
        .join(DeliveryAssignment, DeliveryAssignment.order_id == OrderHistory.order_id)
        .where(DeliveryAssignment.delivery_partner_user_id == auth.user.id)
        .order_by(OrderHistory.updated_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    payloads = []
    for order in available:
        payload = serialize_order_history(order)
        payload["delivery_address"] = None
        payload["available_to_claim"] = True
        payloads.append(payload)
    for order in assigned:
        payload = serialize_order_history(order)
        payload["available_to_claim"] = False
        payloads.append(payload)
    return {"orders": payloads, "limit": limit, "offset": offset}


@router.get("/delivery/history")
def delivery_history(
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _require_role(db, user_id=auth.user.id, role="delivery_partner")
    assignments = db.scalars(
        select(DeliveryAssignment)
        .where(DeliveryAssignment.delivery_partner_user_id == auth.user.id)
        .order_by(DeliveryAssignment.assigned_at.desc())
    ).all()
    orders = []
    for assignment in assignments:
        order = db.scalar(
            select(OrderHistory).where(OrderHistory.order_id == assignment.order_id)
        )
        if order is not None:
            payload = serialize_order_history(order)
            payload["delivery_assignment_status"] = assignment.status
            orders.append(payload)
    return {"orders": orders}


@router.get("/delivery/stats")
def delivery_stats(
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    profile = db.get(DeliveryPartnerProfile, auth.user.id)
    if profile is None or profile.status != "approved" or not has_role(db, user_id=auth.user.id, role="delivery_partner"):
        return {"active": 0, "delivered": 0, "total": 0}
    rows = db.execute(
        select(DeliveryAssignment.status, func.count())
        .where(DeliveryAssignment.delivery_partner_user_id == auth.user.id)
        .group_by(DeliveryAssignment.status)
    ).all()
    by_status = {row[0]: int(row[1]) for row in rows}
    return {
        "active": sum(by_status.get(value, 0) for value in ("assigned", "accepted", "picked_up", "out_for_delivery")),
        "delivered": by_status.get("delivered", 0),
        "total": sum(by_status.values()),
    }


def _delivery_profile(db: Session, user_id: int) -> DeliveryPartnerProfile:
    profile = db.get(DeliveryPartnerProfile, user_id)
    if profile is None or profile.status != "approved" or not has_role(db, user_id=user_id, role="delivery_partner"):
        raise HTTPException(status_code=403, detail="An approved delivery-partner profile is required.")
    return profile


def _admin_required(db: Session, user_id: int) -> None:
    try:
        promotion_admin_principal(db, user_id=user_id)
    except OperationsError as exc:
        _raise_operation_error(exc)


def _zone_for_order(order: OrderHistory, db: Session) -> DeliveryZone | None:
    try:
        address = json.loads(order.delivery_address_json or "{}")
    except (TypeError, ValueError):
        return None
    postal = str(address.get("postal_code") or "").strip()
    if not postal:
        return None
    zones = db.scalars(select(DeliveryZone).where(DeliveryZone.is_active.is_(True))).all()
    for zone in zones:
        if postal in set(json.loads(zone.postal_codes or "[]")):
            return zone
    return None


def _eligible_delivery_partner_ids(order: OrderHistory, db: Session, *, exclude: set[int] | None = None) -> list[int]:
    excluded = exclude or set()
    active_zones = db.scalars(select(DeliveryZone).where(DeliveryZone.is_active.is_(True))).all()
    zone = _zone_for_order(order, db) if active_zones else None
    if active_zones and zone is None:
        return []
    profiles = db.scalars(
        select(DeliveryPartnerProfile)
        .where(DeliveryPartnerProfile.status == "approved", DeliveryPartnerProfile.is_online.is_(True))
        .order_by(DeliveryPartnerProfile.updated_at, DeliveryPartnerProfile.user_id)
    ).all()
    result = []
    for profile in profiles:
        if profile.user_id in excluded or not has_role(db, user_id=profile.user_id, role="delivery_partner"):
            continue
        if zone is not None and db.scalar(select(DeliveryPartnerZone.id).where(
            DeliveryPartnerZone.delivery_partner_user_id == profile.user_id,
            DeliveryPartnerZone.zone_id == zone.id,
        )) is None:
            continue
        result.append(profile.user_id)
    return result


def _reassign_delivery_order(db: Session, *, order: OrderHistory, actor_user_id: int, reason: str, exclude: set[int] | None = None) -> int | None:
    assignment = db.scalar(select(DeliveryAssignment).where(DeliveryAssignment.order_id == order.order_id).with_for_update())
    if assignment is None or assignment.status in {"picked_up", "out_for_delivery", "delivered"}:
        return None
    excluded = set(exclude or set())
    if assignment.delivery_partner_user_id is not None:
        excluded.add(assignment.delivery_partner_user_id)
    candidate_ids = _eligible_delivery_partner_ids(order, db, exclude=excluded)
    assignment.status = "assigned"
    assignment.delivery_partner_user_id = candidate_ids[0] if candidate_ids else None
    assignment.updated_at = datetime.now(timezone.utc)
    db.add(DeliveryAssignmentEvent(
        order_id=order.order_id, actor_user_id=actor_user_id,
        action="reassigned" if candidate_ids else "unassigned",
        from_status="assigned", to_status="assigned",
        idempotency_key=f"{reason}:{order.order_id}:{datetime.now(timezone.utc).timestamp()}",
    ))
    return assignment.delivery_partner_user_id


def _reassign_partner_orders(db: Session, *, partner_id: int, actor_user_id: int, reason: str) -> None:
    assignments = db.scalars(select(DeliveryAssignment).where(
        DeliveryAssignment.delivery_partner_user_id == partner_id,
        DeliveryAssignment.status.in_(("assigned", "accepted")),
    ).with_for_update()).all()
    for assignment in assignments:
        order = db.scalar(select(OrderHistory).where(OrderHistory.order_id == assignment.order_id).with_for_update())
        if order is not None:
            _reassign_delivery_order(db, order=order, actor_user_id=actor_user_id, reason=reason, exclude={partner_id})
    db.commit()


@router.get("/delivery/profile")
def delivery_profile(
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    profile = db.get(DeliveryPartnerProfile, auth.user.id)
    return {"profile": None if profile is None else {"user_id": profile.user_id, "phone": profile.phone,
        "vehicle_type": profile.vehicle_type, "status": profile.status, "is_online": profile.is_online,
        "verification_note": profile.verification_note, "verified_at": profile.verified_at}}


@router.put("/delivery/profile")
def update_delivery_profile(
    request: DeliveryProfileRequest,
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    profile = db.get(DeliveryPartnerProfile, auth.user.id)
    if profile is None:
        profile = DeliveryPartnerProfile(user_id=auth.user.id, phone=request.phone, vehicle_type=request.vehicle_type)
        db.add(profile)
    else:
        profile.phone = request.phone
        profile.vehicle_type = request.vehicle_type
    db.commit()
    return {"profile": {"user_id": profile.user_id, "phone": profile.phone, "vehicle_type": profile.vehicle_type,
        "status": profile.status, "is_online": profile.is_online}}


@router.post("/delivery/profile/online")
def set_delivery_online(
    online: bool = Query(...),
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    profile = _delivery_profile(db, auth.user.id)
    profile.is_online = online
    db.commit()
    return {"is_online": profile.is_online}


@router.get("/admin/delivery/partners")
def admin_delivery_partners(
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _admin_required(db, auth.user.id)
    profiles = db.scalars(select(DeliveryPartnerProfile).order_by(DeliveryPartnerProfile.updated_at.desc())).all()
    return {"partners": [{"user_id": item.user_id, "phone": item.phone, "vehicle_type": item.vehicle_type,
        "status": item.status, "is_online": item.is_online, "verification_note": item.verification_note,
        "zone_ids": db.scalars(select(DeliveryPartnerZone.zone_id).where(DeliveryPartnerZone.delivery_partner_user_id == item.user_id)).all()} for item in profiles]}


@router.post("/admin/delivery/partners/{partner_id}/verify")
def verify_delivery_partner(
    partner_id: int,
    request: DeliveryVerificationRequest,
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _admin_required(db, auth.user.id)
    profile = db.get(DeliveryPartnerProfile, partner_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Delivery partner profile not found.")
    profile.status = "approved" if request.approved else "deactivated"
    profile.verification_note = request.note
    profile.verified_at = datetime.now(timezone.utc) if request.approved else None
    if request.approved and not has_role(db, user_id=partner_id, role="delivery_partner"):
        db.add(UserRoleAssignment(user_id=partner_id, role="delivery_partner", assigned_by_user_id=auth.user.id))
    db.commit()
    if not request.approved:
        _reassign_partner_orders(db, partner_id=partner_id, actor_user_id=auth.user.id, reason="partner_deactivated")
    return {"user_id": partner_id, "status": profile.status}


@router.get("/admin/delivery/partners/{partner_id}/zones")
def list_partner_delivery_zones(partner_id: int, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)) -> dict[str, Any]:
    _admin_required(db, auth.user.id)
    if db.get(DeliveryPartnerProfile, partner_id) is None:
        raise HTTPException(status_code=404, detail="Delivery partner profile not found.")
    zone_ids = db.scalars(select(DeliveryPartnerZone.zone_id).where(DeliveryPartnerZone.delivery_partner_user_id == partner_id)).all()
    return {"zone_ids": zone_ids}


@router.post("/admin/delivery/partners/{partner_id}/zones/{zone_id}", status_code=status.HTTP_201_CREATED)
def assign_partner_delivery_zone(partner_id: int, zone_id: int, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)) -> dict[str, Any]:
    _admin_required(db, auth.user.id)
    if db.get(DeliveryPartnerProfile, partner_id) is None:
        raise HTTPException(status_code=404, detail="Delivery partner profile not found.")
    zone = db.get(DeliveryZone, zone_id)
    if zone is None or not zone.is_active:
        raise HTTPException(status_code=409, detail="Only an active delivery zone can be assigned.")
    existing = db.scalar(select(DeliveryPartnerZone).where(DeliveryPartnerZone.delivery_partner_user_id == partner_id, DeliveryPartnerZone.zone_id == zone_id))
    if existing is None:
        db.add(DeliveryPartnerZone(delivery_partner_user_id=partner_id, zone_id=zone_id))
        db.commit()
    return {"partner_id": partner_id, "zone_id": zone_id, "assigned": True}


@router.delete("/admin/delivery/partners/{partner_id}/zones/{zone_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_partner_delivery_zone(partner_id: int, zone_id: int, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)) -> Response:
    _admin_required(db, auth.user.id)
    assignment = db.scalar(select(DeliveryPartnerZone).where(DeliveryPartnerZone.delivery_partner_user_id == partner_id, DeliveryPartnerZone.zone_id == zone_id))
    if assignment is not None:
        db.delete(assignment)
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/admin/delivery/zones")
def list_delivery_zones(auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)) -> dict[str, Any]:
    _admin_required(db, auth.user.id)
    zones = db.scalars(select(DeliveryZone).order_by(DeliveryZone.name)).all()
    return {"zones": [{"id": zone.id, "name": zone.name, "postal_codes": json.loads(zone.postal_codes or "[]"), "is_active": zone.is_active} for zone in zones]}


@router.post("/admin/delivery/zones", status_code=status.HTTP_201_CREATED)
def create_delivery_zone(request: DeliveryZoneRequest, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)) -> dict[str, Any]:
    _admin_required(db, auth.user.id)
    zone = DeliveryZone(name=request.name.strip(), postal_codes=json.dumps(sorted({item.strip() for item in request.postal_codes if item.strip()})), is_active=request.is_active)
    db.add(zone)
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(status_code=409, detail="A delivery zone with this name already exists.")
    return {"id": zone.id, "name": zone.name, "postal_codes": json.loads(zone.postal_codes), "is_active": zone.is_active}


@router.patch("/admin/delivery/zones/{zone_id}")
def update_delivery_zone(zone_id: int, request: DeliveryZoneUpdateRequest, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)) -> dict[str, Any]:
    _admin_required(db, auth.user.id)
    zone = db.get(DeliveryZone, zone_id)
    if zone is None:
        raise HTTPException(status_code=404, detail="Delivery zone not found.")
    zone.name = request.name.strip()
    zone.postal_codes = json.dumps(sorted({item.strip() for item in request.postal_codes if item.strip()}))
    zone.is_active = request.is_active
    db.commit()
    return {"id": zone.id, "name": zone.name, "postal_codes": json.loads(zone.postal_codes), "is_active": zone.is_active}


@router.post("/delivery/orders/{order_id}/location")
def update_delivery_location(order_id: str, request: LocationUpdateRequest, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)) -> dict[str, Any]:
    _delivery_profile(db, auth.user.id)
    assignment = db.scalar(select(DeliveryAssignment).where(DeliveryAssignment.order_id == order_id).with_for_update())
    if assignment is None or assignment.delivery_partner_user_id != auth.user.id or assignment.status not in {"accepted", "picked_up", "out_for_delivery"}:
        raise HTTPException(status_code=403, detail="This delivery is not assigned to the current partner.")
    db.add(DeliveryLocation(order_id=order_id, delivery_partner_user_id=auth.user.id, latitude=request.latitude, longitude=request.longitude))
    db.commit()
    return {"order_id": order_id, "recorded": True}


@router.get("/orders/{order_id}/delivery-tracking")
def customer_delivery_tracking(order_id: str, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)) -> dict[str, Any]:
    order = db.scalar(select(OrderHistory).where(OrderHistory.order_id == order_id, OrderHistory.user_id == auth.user.id))
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    location = db.scalar(select(DeliveryLocation).where(DeliveryLocation.order_id == order_id).order_by(DeliveryLocation.recorded_at.desc()))
    history = db.scalars(select(OrderLifecycleEvent).where(
        OrderLifecycleEvent.order_id == order_id,
        OrderLifecycleEvent.user_id == auth.user.id,
    ).order_by(OrderLifecycleEvent.created_at, OrderLifecycleEvent.id)).all()
    assignment = db.scalar(select(DeliveryAssignment).where(DeliveryAssignment.order_id == order_id))
    return {
        "order_id": order_id,
        "status": order.status,
        "delivery_partner": {"assigned": assignment is not None and assignment.delivery_partner_user_id is not None} if assignment else None,
        "location": None if location is None else {"latitude": float(location.latitude), "longitude": float(location.longitude), "recorded_at": location.recorded_at},
        "history": [{"status": item.to_status, "at": item.created_at} for item in history],
    }


@router.post("/orders/{order_id}/delivery-proof/otp")
def customer_delivery_otp(order_id: str, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)) -> dict[str, Any]:
    _delivery_profile(db, auth.user.id)
    assignment = db.scalar(select(DeliveryAssignment).where(
        DeliveryAssignment.order_id == order_id,
        DeliveryAssignment.delivery_partner_user_id == auth.user.id,
    ).with_for_update())
    if assignment is None:
        raise HTTPException(status_code=403, detail="This delivery is not assigned to the current partner.")
    order = db.scalar(select(OrderHistory).where(
        OrderHistory.order_id == order_id,
        OrderHistory.user_id == assignment.user_id,
    ).with_for_update())
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    if order.status not in {"out_for_delivery", "picked_up"}:
        raise HTTPException(status_code=409, detail="Proof of delivery is not available for this order yet.")
    code = f"{secrets.randbelow(1_000_000):06d}"
    proof = db.scalar(select(DeliveryProof).where(DeliveryProof.order_id == order_id).with_for_update())
    if proof is None:
        proof = DeliveryProof(order_id=order_id, otp_hash=hashlib.sha256(code.encode()).hexdigest(), expires_at=datetime.now(timezone.utc) + timedelta(minutes=15))
        db.add(proof)
    else:
        proof.otp_hash = hashlib.sha256(code.encode()).hexdigest()
        proof.expires_at = datetime.now(timezone.utc) + timedelta(minutes=15)
        proof.attempts = 0
        proof.verified_at = None
        proof.failed_at = None
    db.commit()
    return {"order_id": order_id, "otp": code, "expires_at": proof.expires_at}


@router.post("/delivery/orders/{order_id}/complete")
def complete_delivery(order_id: str, request: ProofVerificationRequest, idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"), auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)) -> dict[str, Any]:
    profile = _delivery_profile(db, auth.user.id)
    if idempotency_key is None:
        raise HTTPException(status_code=422, detail="Idempotency-Key is required.")
    assignment = db.scalar(select(DeliveryAssignment).where(DeliveryAssignment.order_id == order_id).with_for_update())
    proof = db.scalar(select(DeliveryProof).where(DeliveryProof.order_id == order_id).with_for_update())
    if assignment is None or assignment.delivery_partner_user_id != auth.user.id:
        raise HTTPException(status_code=403, detail="This delivery is not active for the current partner.")
    if proof is not None and proof.verified_at is not None:
        order = db.scalar(select(OrderHistory).where(OrderHistory.order_id == order_id))
        if order is not None and order.status == "delivered":
            return {"order": serialize_order_history(order), "replayed": True}
    if assignment.status != "out_for_delivery":
        raise HTTPException(status_code=403, detail="This delivery is not active for the current partner.")
    if proof is None:
        raise HTTPException(status_code=409, detail="A valid delivery proof is required.")
    now = datetime.now(timezone.utc)
    expires_at = proof.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < now or proof.attempts >= 5:
        raise HTTPException(status_code=409, detail="The delivery OTP has expired or exceeded its attempt limit.")
    proof.attempts += 1
    if not secrets.compare_digest(proof.otp_hash, hashlib.sha256(request.otp.encode()).hexdigest()):
        if proof.attempts >= 5:
            proof.failed_at = now
        db.commit()
        raise HTTPException(status_code=422, detail="The delivery OTP is invalid.")
    proof.verified_at = now
    db.commit()
    return _delivery_transition(order_id=order_id, target_status="delivered", idempotency_key=idempotency_key, auth=auth, db=db)


@router.get("/admin/delivery/analytics")
def delivery_analytics(auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)) -> dict[str, Any]:
    _admin_required(db, auth.user.id)
    rows = db.execute(select(DeliveryAssignment.status, func.count()).group_by(DeliveryAssignment.status)).all()
    by_status = {row[0]: int(row[1]) for row in rows}
    return {"assignments_by_status": by_status, "successful_deliveries": by_status.get("delivered", 0), "failed_deliveries": by_status.get("cancelled", 0), "total_assignments": sum(by_status.values())}


def _delivery_transition(
    *,
    order_id: str,
    target_status: str,
    idempotency_key: str | None,
    auth: AuthenticatedSession,
    db: Session,
    note: str | None = None,
) -> dict[str, Any]:
    profile = _delivery_profile(db, auth.user.id)
    if idempotency_key is None:
        raise HTTPException(status_code=422, detail="Idempotency-Key is required.")
    if target_status == "assigned_to_delivery":
        if not profile.is_online:
            raise HTTPException(status_code=409, detail="Go online before claiming a delivery.")
        order = db.scalar(select(OrderHistory).where(OrderHistory.order_id == order_id).with_for_update())
        if order is None:
            raise HTTPException(status_code=404, detail="Order not found.")
        active_zone_count = int(db.scalar(select(func.count()).select_from(DeliveryZone).where(DeliveryZone.is_active.is_(True))) or 0)
        if active_zone_count and _zone_for_order(order, db) is None:
            raise HTTPException(status_code=409, detail="This order is outside the active delivery zones.")
        assigned_zone = _zone_for_order(order, db) if active_zone_count else None
        if assigned_zone is not None and db.scalar(select(DeliveryPartnerZone.id).where(
            DeliveryPartnerZone.delivery_partner_user_id == auth.user.id,
            DeliveryPartnerZone.zone_id == assigned_zone.id,
        )) is None:
            raise HTTPException(status_code=409, detail="This partner is not eligible for the order's delivery zone.")
    try:
        order, replayed = transition_order(
            db,
            order_id=order_id,
            actor_user_id=auth.user.id,
            actor_role="delivery_partner",
            target_status=target_status,
            idempotency_key=idempotency_key,
            note=note,
        )
    except OperationsError as exc:
        _raise_operation_error(exc)
    return {"order": serialize_order_history(order), "replayed": replayed}


@router.post("/delivery/orders/{order_id}/claim")
def claim_delivery(
    order_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return _delivery_transition(
        order_id=order_id,
        target_status="assigned_to_delivery",
        idempotency_key=idempotency_key,
        auth=auth,
        db=db,
    )


@router.post("/delivery/orders/{order_id}/accept")
def accept_delivery(
    order_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return _delivery_transition(
        order_id=order_id,
        target_status="delivery_accepted",
        idempotency_key=idempotency_key,
        auth=auth,
        db=db,
    )


@router.post("/delivery/orders/{order_id}/transition")
def delivery_transition(
    order_id: str,
    request: TransitionRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if request.status not in {"picked_up", "out_for_delivery"}:
        raise HTTPException(status_code=422, detail="Delivery status is invalid.")
    return _delivery_transition(
        order_id=order_id,
        target_status=request.status,
        idempotency_key=idempotency_key,
        auth=auth,
        db=db,
    )


class DeliveryFailureRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Literal["customer_unavailable", "address_issue", "vehicle_issue", "safety_issue", "other"]
    note: str | None = Field(default=None, max_length=470)


@router.post("/delivery/orders/{order_id}/fail")
def fail_delivery(
    order_id: str,
    request: DeliveryFailureRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    note = f"failure_reason:{request.reason}"
    if request.note:
        note = f"{note}; {request.note}"
    return _delivery_transition(
        order_id=order_id,
        target_status="failed_delivery",
        idempotency_key=idempotency_key,
        auth=auth,
        db=db,
        note=note,
    )


@router.post("/delivery/orders/{order_id}/reject")
def reject_delivery(order_id: str, idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"), auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)) -> dict[str, Any]:
    _delivery_profile(db, auth.user.id)
    if not idempotency_key:
        raise HTTPException(status_code=422, detail="Idempotency-Key is required.")
    replay = db.scalar(select(DeliveryAssignmentEvent).where(
        DeliveryAssignmentEvent.order_id == order_id,
        DeliveryAssignmentEvent.actor_user_id == auth.user.id,
        DeliveryAssignmentEvent.idempotency_key == idempotency_key,
        DeliveryAssignmentEvent.action == "rejected",
    ))
    if replay is not None:
        current = db.scalar(select(DeliveryAssignment).where(DeliveryAssignment.order_id == order_id))
        return {"order_id": order_id, "assigned_partner": current.delivery_partner_user_id if current else None,
                "reassigned": bool(current and current.delivery_partner_user_id), "replayed": True}
    order = db.scalar(select(OrderHistory).where(OrderHistory.order_id == order_id).with_for_update())
    assignment = db.scalar(select(DeliveryAssignment).where(DeliveryAssignment.order_id == order_id).with_for_update())
    if order is None or assignment is None or assignment.delivery_partner_user_id != auth.user.id or assignment.status != "assigned":
        raise HTTPException(status_code=403, detail="This delivery cannot be rejected by the current partner.")
    assignment.status = "cancelled"
    assignment.updated_at = datetime.now(timezone.utc)
    db.add(DeliveryAssignmentEvent(order_id=order_id, actor_user_id=auth.user.id, action="rejected", from_status="assigned", to_status="cancelled", idempotency_key=idempotency_key))
    db.flush()
    partner_id = _reassign_delivery_order(db, order=order, actor_user_id=auth.user.id, reason="partner_rejected", exclude={auth.user.id})
    db.commit()
    return {"order_id": order_id, "assigned_partner": partner_id, "reassigned": partner_id is not None}


@router.post("/admin/delivery/orders/{order_id}/reassign")
def admin_reassign_delivery(order_id: str, request: DeliveryReassignmentRequest = DeliveryReassignmentRequest(), idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"), auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)) -> dict[str, Any]:
    _admin_required(db, auth.user.id)
    if not idempotency_key:
        raise HTTPException(status_code=422, detail="Idempotency-Key is required.")
    event_key = f"admin:{idempotency_key}"[:128]
    replay = db.scalar(select(DeliveryAssignmentEvent).where(
        DeliveryAssignmentEvent.order_id == order_id,
        DeliveryAssignmentEvent.idempotency_key == event_key,
        DeliveryAssignmentEvent.actor_user_id == auth.user.id,
    ))
    if replay is not None:
        current = db.scalar(select(DeliveryAssignment).where(DeliveryAssignment.order_id == order_id))
        return {"order_id": order_id, "assigned_partner": current.delivery_partner_user_id if current else None,
                "reassigned": bool(current and current.delivery_partner_user_id), "replayed": True}
    order = db.scalar(select(OrderHistory).where(OrderHistory.order_id == order_id).with_for_update())
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    if order.status == "failed_delivery":
        failed_assignment = db.scalar(select(DeliveryAssignment).where(
            DeliveryAssignment.order_id == order_id
        ).with_for_update())
        failed_partner_id = failed_assignment.delivery_partner_user_id if failed_assignment else None
        try:
            recovered_order, replayed = transition_order(
                db,
                order_id=order_id,
                actor_user_id=auth.user.id,
                actor_role="administrator",
                target_status="assigned_to_delivery",
                idempotency_key=event_key,
                note=request.reason,
            )
        except OperationsError as exc:
            _raise_operation_error(exc)
        candidate = _reassign_delivery_order(
            db, order=recovered_order, actor_user_id=auth.user.id,
            reason="failed_delivery_retry",
            exclude={failed_partner_id} if failed_partner_id is not None else set(),
        )
        # transition_order commits the lifecycle recovery before assignment
        # selection; persist the reassignment as a second atomic operation.
        db.commit()
        return {"order_id": order_id, "assigned_partner": candidate, "reassigned": candidate is not None, "replayed": replayed}
    candidate = _reassign_delivery_order(db, order=order, actor_user_id=auth.user.id, reason=request.reason)
    assignment = db.scalar(select(DeliveryAssignment).where(DeliveryAssignment.order_id == order_id))
    if assignment is not None:
        db.add(DeliveryAssignmentEvent(order_id=order_id, actor_user_id=auth.user.id, action="admin_reassign",
            from_status=assignment.status, to_status=assignment.status, idempotency_key=event_key))
    db.commit()
    return {"order_id": order_id, "assigned_partner": candidate, "reassigned": candidate is not None, "replayed": False}


@router.get("/admin/stats")
def admin_stats(
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        promotion_admin_principal(db, user_id=auth.user.id)
    except OperationsError as exc:
        _raise_operation_error(exc)
    order_rows = db.execute(
        select(
            OrderHistory.status,
            func.count(),
            func.coalesce(func.sum(OrderHistory.final_total), 0),
        ).group_by(OrderHistory.status)
    ).all()
    campaigns = int(db.scalar(select(func.count()).select_from(Promotion)) or 0)
    redemptions = int(db.scalar(select(func.count()).select_from(PromotionRedemption)) or 0)
    return {
        "orders": sum(int(row[1]) for row in order_rows),
        "order_value": str(sum((Decimal(str(row[2])) for row in order_rows), Decimal("0.00"))),
        "orders_by_status": {row[0]: int(row[1]) for row in order_rows},
        "campaigns": campaigns,
        "redemptions": redemptions,
    }


@router.get("/admin/orders")
def admin_orders(
    order_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        promotion_admin_principal(db, user_id=auth.user.id)
    except OperationsError as exc:
        _raise_operation_error(exc)
    if order_status and order_status not in _ORDER_STATUSES:
        raise HTTPException(status_code=422, detail="Order status is invalid.")
    query = select(OrderHistory)
    if order_status:
        query = query.where(OrderHistory.status == order_status)
    orders = db.scalars(
        query.order_by(OrderHistory.created_at.desc(), OrderHistory.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    payloads = []
    for order in orders:
        payload = serialize_order_history(order)
        payload.pop("delivery_address", None)
        payloads.append(payload)
    return {"orders": payloads, "limit": limit, "offset": offset}


@router.get("/admin/campaigns")
def admin_campaigns(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        promotion_admin_principal(db, user_id=auth.user.id)
    except OperationsError as exc:
        _raise_operation_error(exc)
    campaigns = db.scalars(
        select(Promotion).order_by(Promotion.created_at.desc()).limit(limit).offset(offset)
    ).all()
    results = []
    for campaign in campaigns:
        totals = db.execute(
            select(PromotionRedemption.status, func.count())
            .where(PromotionRedemption.promotion_id == campaign.id)
            .group_by(PromotionRedemption.status)
        ).all()
        payload = _promotion_payload(campaign)
        payload["redemptions"] = {row[0]: int(row[1]) for row in totals}
        results.append(payload)
    audits = db.scalars(
        select(PromotionAdminAuditEvent)
        .order_by(PromotionAdminAuditEvent.created_at.desc())
        .limit(50)
    ).all()
    return {
        "campaigns": results,
        "audit": [
            {
                "id": item.id,
                "actor_user_id": item.actor_user_id,
                "promotion_id": item.promotion_id,
                "action": item.action,
                "changes": item.changes_json,
                "created_at": item.created_at,
            }
            for item in audits
        ],
        "limit": limit,
        "offset": offset,
    }


@router.post("/admin/campaigns", status_code=status.HTTP_201_CREATED)
def create_campaign(
    request: CampaignRequest,
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        principal = promotion_admin_principal(db, user_id=auth.user.id)
        promotion = create_promotion_campaign(
            db,
            principal=principal,
            **request.model_dump(),
            commit=False,
        )
        promotion_admin_audit(
            db,
            actor_user_id=auth.user.id,
            promotion_id=promotion.id,
            action="created",
            changes=request.model_dump(mode="json"),
        )
        db.commit()
        db.refresh(promotion)
    except OperationsError as exc:
        db.rollback()
        _raise_operation_error(exc)
    except PromotionError as exc:
        db.rollback()
        _raise_promotion_error(exc)
    return _promotion_payload(promotion)


@router.patch("/admin/campaigns/{promotion_id}")
def update_campaign(
    promotion_id: int,
    request: CampaignUpdateRequest,
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    changes = request.model_dump(exclude_unset=True)
    try:
        principal = promotion_admin_principal(db, user_id=auth.user.id)
        promotion = update_promotion_campaign(
            db,
            principal=principal,
            promotion_id=promotion_id,
            changes=changes,
            commit=False,
        )
        promotion_admin_audit(
            db,
            actor_user_id=auth.user.id,
            promotion_id=promotion.id,
            action="updated",
            changes=changes,
        )
        db.commit()
        db.refresh(promotion)
    except OperationsError as exc:
        db.rollback()
        _raise_operation_error(exc)
    except PromotionError as exc:
        db.rollback()
        _raise_promotion_error(exc)
    return _promotion_payload(promotion)


@router.patch("/admin/campaigns/{promotion_id}/activation")
def activate_campaign(
    promotion_id: int,
    request: CampaignActivationRequest,
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        principal = promotion_admin_principal(db, user_id=auth.user.id)
        promotion = set_promotion_active(
            db,
            principal=principal,
            promotion_id=promotion_id,
            is_active=request.is_active,
            commit=False,
        )
        promotion_admin_audit(
            db,
            actor_user_id=auth.user.id,
            promotion_id=promotion.id,
            action="activated" if request.is_active else "deactivated",
            changes={"is_active": request.is_active},
        )
        db.commit()
        db.refresh(promotion)
    except OperationsError as exc:
        db.rollback()
        _raise_operation_error(exc)
    except PromotionError as exc:
        db.rollback()
        _raise_promotion_error(exc)
    return _promotion_payload(promotion)
