"""Authenticated notification inbox, preferences and delivery health."""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.api.dependencies import AuthenticatedSession, get_current_session
from src.configs.config import config
from src.db.database import get_db
from src.db.models import CustomerNotification, NotificationDelivery, NotificationPreference, User
from src.services.notifications import notification_delivery_health
from src.services.operations import OperationsError, promotion_admin_principal

router = APIRouter()


class PreferenceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    in_app_enabled: bool
    email_enabled: bool
    sms_enabled: bool


def _serialize(row: CustomerNotification) -> dict[str, Any]:
    return {
        "id": row.id,
        "order_id": row.order_id,
        "event_type": row.event_type,
        "event_key": row.event_key,
        "title": row.title,
        "body": row.body,
        "critical": row.critical,
        "is_read": row.is_read,
        "created_at": row.created_at.isoformat(),
        "read_at": row.read_at.isoformat() if row.read_at else None,
    }


@router.get("")
def list_notifications(limit: int = Query(default=30, ge=1, le=100), offset: int = Query(default=0, ge=0),
                       unread_only: bool = False, auth: AuthenticatedSession = Depends(get_current_session),
                       db: Session = Depends(get_db)) -> dict[str, Any]:
    preference = db.get(NotificationPreference, auth.user.id)
    query = select(CustomerNotification).where(CustomerNotification.user_id == auth.user.id)
    if preference is not None and not preference.in_app_enabled:
        query = query.where(CustomerNotification.critical.is_(True))
    if unread_only:
        query = query.where(CustomerNotification.is_read.is_(False))
    total = int(db.scalar(select(func.count()).select_from(query.subquery())) or 0)
    unread_query = select(func.count()).select_from(CustomerNotification).where(
        CustomerNotification.user_id == auth.user.id,
        CustomerNotification.is_read.is_(False),
    )
    if preference is not None and not preference.in_app_enabled:
        unread_query = unread_query.where(CustomerNotification.critical.is_(True))
    unread = int(db.scalar(unread_query) or 0)
    rows = db.scalars(query.order_by(CustomerNotification.created_at.desc(), CustomerNotification.id.desc()).limit(limit).offset(offset)).all()
    return {"notifications": [_serialize(row) for row in rows], "total": total, "unread": unread, "limit": limit, "offset": offset}


@router.get("/preferences")
def get_notification_preferences(auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(NotificationPreference, auth.user.id)
    return {"preferences": {"in_app_enabled": row.in_app_enabled if row else True,
                             "email_enabled": row.email_enabled if row else False,
                             "sms_enabled": row.sms_enabled if row else False,
                             "order_critical_always_in_app": True}}


@router.put("/preferences")
def update_notification_preferences(request: PreferenceUpdate, auth: AuthenticatedSession = Depends(get_current_session),
                                    db: Session = Depends(get_db)) -> dict[str, Any]:
    if request.email_enabled and (not auth.user.email or not auth.user.email_verified):
        raise HTTPException(status_code=422, detail="Verify an email address before enabling email notifications.")
    if request.sms_enabled and (not auth.user.phone or not auth.user.phone_verified):
        raise HTTPException(status_code=422, detail="Verify a phone number before enabling SMS notifications.")
    row = db.get(NotificationPreference, auth.user.id)
    if row is None:
        row = NotificationPreference(user_id=auth.user.id)
        db.add(row)
    row.in_app_enabled = request.in_app_enabled
    row.email_enabled = request.email_enabled
    row.sms_enabled = request.sms_enabled
    db.commit()
    return get_notification_preferences(auth, db)


@router.post("/{notification_id}/read")
def mark_notification_read(notification_id: str, auth: AuthenticatedSession = Depends(get_current_session),
                           db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.scalar(select(CustomerNotification).where(
        CustomerNotification.id == notification_id, CustomerNotification.user_id == auth.user.id
    ).with_for_update())
    if row is None:
        raise HTTPException(status_code=404, detail="Notification was not found.")
    if not row.is_read:
        row.is_read = True
        row.read_at = datetime.now(timezone.utc)
        db.commit()
    return {"notification": _serialize(row)}


@router.post("/read-all")
def mark_all_notifications_read(auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)) -> dict[str, int]:
    count = db.query(CustomerNotification).filter(
        CustomerNotification.user_id == auth.user.id, CustomerNotification.is_read.is_(False)
    ).update({CustomerNotification.is_read: True, CustomerNotification.read_at: datetime.now(timezone.utc)}, synchronize_session=False)
    db.commit()
    return {"updated": int(count)}


@router.get("/admin/delivery-health")
def admin_notification_delivery_health(auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        promotion_admin_principal(db, user_id=auth.user.id)
    except OperationsError:
        raise HTTPException(status_code=403, detail="Administrator access is required.") from None
    return {"delivery": notification_delivery_health(db), "external_delivery_enabled": config.NOTIFICATION_EXTERNAL_DELIVERY_ENABLED}


@router.post("/admin/deliveries/{delivery_id}/retry")
def retry_notification_delivery(delivery_id: int, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        promotion_admin_principal(db, user_id=auth.user.id)
    except OperationsError:
        raise HTTPException(status_code=403, detail="Administrator access is required.") from None
    row = db.scalar(select(NotificationDelivery).where(NotificationDelivery.id == delivery_id).with_for_update())
    if row is None:
        raise HTTPException(status_code=404, detail="Notification delivery was not found.")
    if row.status not in {"failed", "skipped"}:
        raise HTTPException(status_code=409, detail="Only failed or skipped notification deliveries can be retried.")
    row.status = "pending"
    row.attempts = 0
    row.last_error = None
    row.next_attempt_at = datetime.now(timezone.utc)
    db.commit()
    return {"delivery_id": row.id, "status": row.status}
