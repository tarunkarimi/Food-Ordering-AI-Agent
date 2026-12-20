"""Authenticated role-scoped fulfilment and campaign administration APIs."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import secrets
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.api.dependencies import AuthenticatedSession, get_current_session
from src.db.database import get_db
from src.db.models import (
    DeliveryAssignment,
    DeliveryLocation,
    DeliveryPartnerProfile,
    DeliveryPartnerZone,
    DeliveryProof,
    DeliveryZone,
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
    available = db.scalars(
        select(OrderHistory)
        .where(
            OrderHistory.status == "ready_for_pickup",
            ~select(DeliveryAssignment.id)
            .where(DeliveryAssignment.order_id == OrderHistory.order_id)
            .exists(),
        )
        .order_by(OrderHistory.created_at)
        .limit(limit)
        .offset(offset)
    ).all()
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
        "status": item.status, "is_online": item.is_online, "verification_note": item.verification_note} for item in profiles]}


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
    return {"user_id": partner_id, "status": profile.status}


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
    return {"order_id": order_id, "status": order.status, "location": None if location is None else {"latitude": float(location.latitude), "longitude": float(location.longitude), "recorded_at": location.recorded_at}}


@router.post("/orders/{order_id}/delivery-proof/otp")
def customer_delivery_otp(order_id: str, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)) -> dict[str, Any]:
    order = db.scalar(select(OrderHistory).where(OrderHistory.order_id == order_id, OrderHistory.user_id == auth.user.id).with_for_update())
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
    if assignment is None or assignment.delivery_partner_user_id != auth.user.id or assignment.status != "out_for_delivery":
        raise HTTPException(status_code=403, detail="This delivery is not active for the current partner.")
    if proof is None or proof.verified_at is not None:
        raise HTTPException(status_code=409, detail="A valid delivery proof is required.")
    now = datetime.now(timezone.utc)
    if proof.expires_at < now or proof.attempts >= 5:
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
    try:
        order, replayed = transition_order(
            db,
            order_id=order_id,
            actor_user_id=auth.user.id,
            actor_role="delivery_partner",
            target_status=target_status,
            idempotency_key=idempotency_key,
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
    if request.status not in {"picked_up", "out_for_delivery", "delivered"}:
        raise HTTPException(status_code=422, detail="Delivery status is invalid.")
    return _delivery_transition(
        order_id=order_id,
        target_status=request.status,
        idempotency_key=idempotency_key,
        auth=auth,
        db=db,
    )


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
