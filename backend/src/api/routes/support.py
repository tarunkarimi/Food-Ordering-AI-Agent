"""Focused order-linked customer support and audited administrator workflow."""

from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.api.dependencies import AuthenticatedSession, get_current_session
from src.db.database import get_db
from src.db.models import CustomerSupportAudit, CustomerSupportRequest, OrderHistory
from src.services.notifications import queue_order_notification
from src.services.operations import OperationsError, promotion_admin_principal

router = APIRouter()

SUPPORT_STATUSES = ("open", "in_review", "resolved", "closed")
SUPPORT_TRANSITIONS: dict[str, set[str]] = {
    "open": {"in_review", "resolved"},
    "in_review": {"open", "resolved"},
    "resolved": {"closed", "in_review"},
    "closed": {"in_review"},
}
STATUS_LABELS = {
    "open": "Submitted",
    "in_review": "In progress",
    "resolved": "Resolved",
    "closed": "Closed",
}


class SupportCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_id: str | None = Field(default=None, max_length=255)
    category: Literal["order_status", "payment_refund", "delivery", "product_quality", "substitution", "other"]
    subject: str = Field(min_length=1, max_length=160)
    description: str = Field(min_length=1, max_length=3000)

    @field_validator("order_id", mode="before")
    @classmethod
    def blank_order_id(cls, value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    @field_validator("subject", "description")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("must not be blank")
        return cleaned

    @model_validator(mode="after")
    def enforce_lengths(self) -> "SupportCreate":
        if len(self.subject) < 4:
            raise ValueError("subject must be at least 4 characters")
        if len(self.description) < 10:
            raise ValueError("description must be at least 10 characters")
        return self


class SupportUpdate(BaseModel):
    """Admin update: status change with customer-visible notes, and/or an internal-only note.

    Internal notes may be added on any status, including closed, without changing status.
    Status transitions remain server-enforced via SUPPORT_TRANSITIONS.
    """

    model_config = ConfigDict(extra="forbid")
    status: Literal["open", "in_review", "resolved", "closed"] | None = None
    resolution_notes: str | None = Field(default=None, max_length=2000)
    internal_note: str | None = Field(default=None, max_length=2000)

    @field_validator("resolution_notes", mode="before")
    @classmethod
    def strip_resolution(cls, value: Any) -> str | None:
        if value is None:
            return None
        cleaned = str(value).strip()
        return cleaned or None

    @field_validator("internal_note", mode="before")
    @classmethod
    def blank_internal(cls, value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    @model_validator(mode="after")
    def require_status_or_internal(self) -> "SupportUpdate":
        if self.status is None and self.internal_note is None:
            raise ValueError("Provide a status transition or an internal note.")
        if self.status is not None:
            if not self.resolution_notes or len(self.resolution_notes) < 3:
                raise ValueError("Customer-visible response is required for status updates.")
        return self


def _customer_history(audit: list[CustomerSupportAudit]) -> list[dict[str, Any]]:
    """Customer-safe history: no internal notes, no admin private notes."""
    events: list[dict[str, Any]] = []
    for event in audit:
        if event.action == "internal_note":
            continue
        entry: dict[str, Any] = {
            "action": event.action,
            "from_status": event.from_status,
            "to_status": event.to_status,
            "created_at": event.created_at.isoformat(),
            "status_label": STATUS_LABELS.get(event.to_status or "", event.to_status),
        }
        if event.action == "created":
            entry["note"] = "Support request submitted."
        elif event.action == "updated" and event.note:
            # Customer-visible response travels with status updates via resolution_notes.
            entry["note"] = event.note
        events.append(entry)
    return events


def _admin_history(audit: list[CustomerSupportAudit]) -> list[dict[str, Any]]:
    return [
        {
            "action": event.action,
            "from_status": event.from_status,
            "to_status": event.to_status,
            "note": event.note,
            "actor_role": event.actor_role,
            "created_at": event.created_at.isoformat(),
        }
        for event in audit
    ]


def _serialize(
    row: CustomerSupportRequest,
    audit: list[CustomerSupportAudit] | None = None,
    *,
    for_admin: bool = False,
) -> dict[str, Any]:
    result = {
        "id": row.id,
        "order_id": row.order_id,
        "category": row.category,
        "subject": row.subject,
        "description": row.description,
        "status": row.status,
        "status_label": STATUS_LABELS.get(row.status, row.status),
        "resolution_notes": row.resolution_notes,
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
    }
    if audit is not None:
        result["history"] = _admin_history(audit) if for_admin else _customer_history(audit)
    return result


def _audit(
    db: Session,
    row: CustomerSupportRequest,
    *,
    actor_id: int,
    role: str,
    action: str,
    from_status: str | None,
    to_status: str | None,
    note: str | None = None,
) -> None:
    db.add(
        CustomerSupportAudit(
            support_request_id=row.id,
            actor_user_id=actor_id,
            actor_role=role,
            action=action,
            from_status=from_status,
            to_status=to_status,
            note=note,
        )
    )


@router.post("", status_code=201)
def create_support_request(
    request: SupportCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if idempotency_key is None or not 8 <= len(idempotency_key) <= 128:
        raise HTTPException(status_code=422, detail="A valid Idempotency-Key is required.")
    existing = db.scalar(
        select(CustomerSupportRequest).where(
            CustomerSupportRequest.user_id == auth.user.id,
            CustomerSupportRequest.idempotency_key == idempotency_key,
        )
    )
    if existing is not None:
        if (existing.order_id, existing.category, existing.subject, existing.description) != (
            request.order_id,
            request.category,
            request.subject,
            request.description,
        ):
            raise HTTPException(
                status_code=409,
                detail="This support request key was already used for different details.",
            )
        return {"request": _serialize(existing), "replayed": True}
    if request.order_id and db.scalar(
        select(OrderHistory.id).where(
            OrderHistory.user_id == auth.user.id,
            OrderHistory.order_id == request.order_id,
        )
    ) is None:
        raise HTTPException(status_code=404, detail="The order was not found.")
    row = CustomerSupportRequest(
        id=str(uuid4()),
        user_id=auth.user.id,
        order_id=request.order_id,
        idempotency_key=idempotency_key,
        category=request.category,
        subject=request.subject,
        description=request.description,
    )
    db.add(row)
    db.flush()
    _audit(
        db,
        row,
        actor_id=auth.user.id,
        role="customer",
        action="created",
        from_status=None,
        to_status="open",
        note="Support request submitted.",
    )
    queue_order_notification(
        db,
        user_id=row.user_id,
        order_id=row.order_id,
        event_type="support_created",
        event_key=f"support:{row.id}:created",
        title="Support request received",
        body=f"We received your support request ({row.id[:8]}). Our team will review it shortly.",
        critical=False,
    )
    db.commit()
    db.refresh(row)
    return {"request": _serialize(row), "replayed": False}


@router.get("")
def list_support_requests(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = db.scalars(
        select(CustomerSupportRequest)
        .where(CustomerSupportRequest.user_id == auth.user.id)
        .order_by(CustomerSupportRequest.created_at.desc(), CustomerSupportRequest.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return {"requests": [_serialize(row) for row in rows], "limit": limit, "offset": offset}


@router.get("/admin")
def admin_support_requests(
    status: Literal["open", "in_review", "resolved", "closed"] | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        promotion_admin_principal(db, user_id=auth.user.id)
    except OperationsError:
        raise HTTPException(status_code=403, detail="Administrator access is required.") from None
    query = select(CustomerSupportRequest)
    if status:
        query = query.where(CustomerSupportRequest.status == status)
    rows = db.scalars(
        query.order_by(CustomerSupportRequest.created_at.asc(), CustomerSupportRequest.id.asc())
        .limit(limit)
        .offset(offset)
    ).all()
    payloads = []
    for row in rows:
        history = db.scalars(
            select(CustomerSupportAudit)
            .where(CustomerSupportAudit.support_request_id == row.id)
            .order_by(CustomerSupportAudit.created_at, CustomerSupportAudit.id)
        ).all()
        payloads.append(
            {
                **_serialize(row, history, for_admin=True),
                "customer_reference": f"Customer #{row.user_id}",
            }
        )
    return {"requests": payloads, "limit": limit, "offset": offset}


@router.patch("/admin/{request_id}")
def update_support_request(
    request_id: str,
    request: SupportUpdate,
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        promotion_admin_principal(db, user_id=auth.user.id)
    except OperationsError:
        raise HTTPException(status_code=403, detail="Administrator access is required.") from None
    row = db.scalar(
        select(CustomerSupportRequest).where(CustomerSupportRequest.id == request_id).with_for_update()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Support request was not found.")
    previous = row.status
    changed = False
    if request.status is not None:
        if previous != request.status and request.status not in SUPPORT_TRANSITIONS.get(previous, set()):
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Cannot move a {previous.replace('_', ' ')} request to "
                    f"{request.status.replace('_', ' ')}."
                ),
            )
        status_changed = previous != request.status
        notes_changed = row.resolution_notes != request.resolution_notes
        if status_changed or notes_changed:
            row.status = request.status
            row.resolution_notes = request.resolution_notes
            row.resolved_by_user_id = auth.user.id if request.status in {"resolved", "closed"} else None
            row.updated_at = datetime.now(timezone.utc)
            _audit(
                db,
                row,
                actor_id=auth.user.id,
                role="administrator",
                action="updated",
                from_status=previous,
                to_status=request.status,
                note=row.resolution_notes,
            )
            queue_order_notification(
                db,
                user_id=row.user_id,
                order_id=row.order_id,
                event_type="support_updated",
                event_key=f"support:{row.id}:{request.status}:{row.updated_at.isoformat()}",
                title="Support request updated",
                body=(
                    f"Your support request ({row.id[:8]}) is now "
                    f"{STATUS_LABELS.get(request.status, request.status)}."
                ),
                critical=request.status in {"resolved", "closed"},
            )
            changed = True
    if request.internal_note:
        # Internal notes are allowed on any status, including closed, and never notify the customer.
        _audit(
            db,
            row,
            actor_id=auth.user.id,
            role="administrator",
            action="internal_note",
            from_status=row.status,
            to_status=row.status,
            note=request.internal_note,
        )
        row.updated_at = datetime.now(timezone.utc)
        changed = True
    if changed:
        db.commit()
        db.refresh(row)
    history = db.scalars(
        select(CustomerSupportAudit)
        .where(CustomerSupportAudit.support_request_id == row.id)
        .order_by(CustomerSupportAudit.created_at, CustomerSupportAudit.id)
    ).all()
    return {"request": {**_serialize(row, history, for_admin=True), "customer_reference": f"Customer #{row.user_id}"}}


@router.get("/{request_id}")
def get_support_request(
    request_id: str,
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = db.scalar(
        select(CustomerSupportRequest).where(
            CustomerSupportRequest.id == request_id,
            CustomerSupportRequest.user_id == auth.user.id,
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Support request was not found.")
    history = db.scalars(
        select(CustomerSupportAudit)
        .where(CustomerSupportAudit.support_request_id == row.id)
        .order_by(CustomerSupportAudit.created_at, CustomerSupportAudit.id)
    ).all()
    return {"request": _serialize(row, history, for_admin=False)}
