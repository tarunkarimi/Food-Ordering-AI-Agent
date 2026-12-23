"""Focused order-linked customer support and audited administrator workflow."""

from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.api.dependencies import AuthenticatedSession, get_current_session
from src.db.database import get_db
from src.db.models import CustomerNotification, CustomerSupportAudit, CustomerSupportRequest, OrderHistory
from src.services.notifications import queue_order_notification
from src.services.operations import OperationsError, promotion_admin_principal

router = APIRouter()


class SupportCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_id: str | None = Field(default=None, min_length=1, max_length=255)
    category: Literal["order_status", "payment_refund", "delivery", "product_quality", "substitution", "other"]
    subject: str = Field(min_length=4, max_length=160)
    description: str = Field(min_length=10, max_length=3000)


class SupportUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["open", "in_review", "resolved", "closed"]
    resolution_notes: str = Field(min_length=3, max_length=2000)


def _serialize(row: CustomerSupportRequest, audit: list[CustomerSupportAudit] | None = None) -> dict[str, Any]:
    result = {"id": row.id, "order_id": row.order_id, "category": row.category,
              "subject": row.subject, "description": row.description, "status": row.status,
              "resolution_notes": row.resolution_notes, "created_at": row.created_at.isoformat(),
              "updated_at": row.updated_at.isoformat()}
    if audit is not None:
        result["history"] = [{"action": event.action, "from_status": event.from_status,
                              "to_status": event.to_status, "note": event.note,
                              "created_at": event.created_at.isoformat()} for event in audit]
    return result


def _audit(db: Session, row: CustomerSupportRequest, *, actor_id: int, role: str, action: str,
           from_status: str | None, to_status: str | None, note: str | None = None) -> None:
    db.add(CustomerSupportAudit(support_request_id=row.id, actor_user_id=actor_id, actor_role=role,
                                action=action, from_status=from_status, to_status=to_status, note=note))


@router.post("", status_code=201)
def create_support_request(request: SupportCreate, idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
                           auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)) -> dict[str, Any]:
    if idempotency_key is None or not 8 <= len(idempotency_key) <= 128:
        raise HTTPException(status_code=422, detail="A valid Idempotency-Key is required.")
    existing = db.scalar(select(CustomerSupportRequest).where(
        CustomerSupportRequest.user_id == auth.user.id, CustomerSupportRequest.idempotency_key == idempotency_key
    ))
    if existing is not None:
        if (existing.order_id, existing.category, existing.subject, existing.description) != (
            request.order_id, request.category, request.subject.strip(), request.description.strip()
        ):
            raise HTTPException(status_code=409, detail="This support request key was already used for different details.")
        return {"request": _serialize(existing), "replayed": True}
    if request.order_id and db.scalar(select(OrderHistory.id).where(
        OrderHistory.user_id == auth.user.id, OrderHistory.order_id == request.order_id
    )) is None:
        raise HTTPException(status_code=404, detail="The order was not found.")
    row = CustomerSupportRequest(id=str(uuid4()), user_id=auth.user.id, order_id=request.order_id,
                                 idempotency_key=idempotency_key, category=request.category,
                                 subject=request.subject.strip(), description=request.description.strip())
    db.add(row)
    db.flush()
    _audit(db, row, actor_id=auth.user.id, role="customer", action="created", from_status=None,
           to_status="open", note="Support request submitted.")
    db.commit()
    db.refresh(row)
    return {"request": _serialize(row), "replayed": False}


@router.get("")
def list_support_requests(limit: int = Query(default=25, ge=1, le=100), offset: int = Query(default=0, ge=0),
                          auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = db.scalars(select(CustomerSupportRequest).where(CustomerSupportRequest.user_id == auth.user.id)
                      .order_by(CustomerSupportRequest.created_at.desc(), CustomerSupportRequest.id.desc()).limit(limit).offset(offset)).all()
    return {"requests": [_serialize(row) for row in rows], "limit": limit, "offset": offset}


@router.get("/admin")
def admin_support_requests(status: Literal["open", "in_review", "resolved", "closed"] | None = None,
                           limit: int = Query(default=50, ge=1, le=100), offset: int = Query(default=0, ge=0),
                           auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        promotion_admin_principal(db, user_id=auth.user.id)
    except OperationsError:
        raise HTTPException(status_code=403, detail="Administrator access is required.") from None
    query = select(CustomerSupportRequest)
    if status:
        query = query.where(CustomerSupportRequest.status == status)
    rows = db.scalars(query.order_by(CustomerSupportRequest.created_at.asc(), CustomerSupportRequest.id.asc()).limit(limit).offset(offset)).all()
    return {"requests": [{**_serialize(row), "customer_reference": f"Customer #{row.user_id}"} for row in rows], "limit": limit, "offset": offset}


@router.patch("/admin/{request_id}")
def update_support_request(request_id: str, request: SupportUpdate,
                           auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        promotion_admin_principal(db, user_id=auth.user.id)
    except OperationsError:
        raise HTTPException(status_code=403, detail="Administrator access is required.") from None
    row = db.scalar(select(CustomerSupportRequest).where(CustomerSupportRequest.id == request_id).with_for_update())
    if row is None:
        raise HTTPException(status_code=404, detail="Support request was not found.")
    previous = row.status
    if previous != request.status or row.resolution_notes != request.resolution_notes.strip():
        row.status = request.status
        row.resolution_notes = request.resolution_notes.strip()
        row.resolved_by_user_id = auth.user.id if request.status in {"resolved", "closed"} else None
        _audit(db, row, actor_id=auth.user.id, role="administrator", action="updated",
               from_status=previous, to_status=request.status, note=row.resolution_notes)
        queue_order_notification(db, user_id=row.user_id, order_id=row.order_id,
                                 event_type="order_changed", event_key=f"support:{row.id}:{request.status}:{row.updated_at.isoformat()}",
                                 title="Support request updated", body=f"Support request {row.id} is {request.status.replace('_', ' ')}.",
                                 critical=request.status in {"resolved", "closed"})
        db.commit()
        db.refresh(row)
    history = db.scalars(select(CustomerSupportAudit).where(CustomerSupportAudit.support_request_id == row.id)
                         .order_by(CustomerSupportAudit.created_at, CustomerSupportAudit.id)).all()
    return {"request": _serialize(row, history)}


@router.get("/{request_id}")
def get_support_request(request_id: str, auth: AuthenticatedSession = Depends(get_current_session),
                        db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.scalar(select(CustomerSupportRequest).where(
        CustomerSupportRequest.id == request_id, CustomerSupportRequest.user_id == auth.user.id
    ))
    if row is None:
        raise HTTPException(status_code=404, detail="Support request was not found.")
    history = db.scalars(select(CustomerSupportAudit).where(CustomerSupportAudit.support_request_id == row.id)
                         .order_by(CustomerSupportAudit.created_at, CustomerSupportAudit.id)).all()
    return {"request": _serialize(row, history)}
