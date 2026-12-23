"""Authenticated customer payment and administrator finance APIs."""

import json
import secrets
from typing import Any, Literal
from urllib.parse import urlencode

import requests
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from src.api.dependencies import AuthenticatedSession, get_current_session
from src.configs.config import config
from src.db.database import get_db
from src.db.models import OrderHistory
from src.db.models.order_operation import OrderOperation
from src.services.promotions import finalize_loyalty_redemption, finalize_promotion_redemption, release_loyalty_redemption, release_promotion_reservation
from src.services.menu_backend import menu_service_headers
from src.services.notifications import queue_order_notification
from src.services.operations import OperationsError, active_roles_for_user, has_role, promotion_admin_principal

router = APIRouter()


class VerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider_order_id: str = Field(min_length=1, max_length=128)
    payment_id: str = Field(min_length=1, max_length=128)
    signature: str = Field(min_length=1, max_length=256)


class TestResultRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    success: bool


class RefundRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_id: str = Field(min_length=1, max_length=40)
    amount: str | None = Field(default=None, max_length=16)
    reason: str = Field(min_length=3, max_length=255)


class SettlementRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recipient_type: Literal["restaurant", "delivery_partner"]
    recipient_id: str = Field(min_length=1, max_length=128)


class SettlementPaidRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    transaction_reference: str = Field(min_length=3, max_length=128)


def _owned_order(db: Session, *, user_id: int, order_id: str) -> OrderHistory:
    order = db.query(OrderHistory).filter_by(user_id=user_id, order_id=order_id).first()
    if order is None:
        raise HTTPException(status_code=404, detail="Order was not found.")
    return order


def _menu(method: str, path: str, *, json_body: dict[str, Any] | None = None, headers: dict[str, str] | None = None):
    try:
        response = requests.request(method, f"{config.MENU_BACKEND_URL.rstrip('/')}{path}", json=json_body, headers={**menu_service_headers(), **(headers or {})}, timeout=15)
    except requests.RequestException:
        raise HTTPException(status_code=503, detail="Payment service is temporarily unavailable.") from None
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if not response.ok:
        raise HTTPException(status_code=response.status_code if response.status_code < 500 else 503, detail=(payload or {}).get("detail", "Payment operation failed.") if isinstance(payload, dict) else "Payment operation failed.")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=503, detail="Payment service returned an invalid response.")
    return payload


def _reconcile_history(db: Session, order_id: str, result: dict[str, Any]) -> None:
    payment_status = result.get("payment_status")
    row = db.query(OrderHistory).filter_by(order_id=order_id).first()
    previous_payment_status = row.payment_status if row else None
    if row and payment_status in {"cod_due", "pending", "paid", "failed", "refunded", "partially_refunded"}:
        row.payment_status = payment_status
    if payment_status == "paid":
        if row:
            row.payment_status = "paid"
            if row.status == "payment_pending":
                row.status = "confirmed"
        operation = db.query(OrderOperation).filter_by(order_id=order_id, operation_type="checkout").first()
        if operation is not None:
            try:
                payload = json.loads(operation.request_json)
            except (TypeError, ValueError):
                payload = {}
            adjustment = payload.get("pricing_adjustment") or {}
            if adjustment.get("coupon_code"):
                finalize_promotion_redemption(db, user_id=operation.user_id, idempotency_key=operation.idempotency_key, order_id=order_id)
            if adjustment.get("loyalty_points_redeemed", 0):
                finalize_loyalty_redemption(db, user_id=operation.user_id, idempotency_key=operation.idempotency_key, order_id=order_id)
    elif result.get("order_status") == "cancelled":
        if row:
            row.payment_status = "failed"
            if row.status == "payment_pending":
                row.status = "cancelled"
        operation = db.query(OrderOperation).filter_by(order_id=order_id, operation_type="checkout").first()
        if operation is not None:
            release_promotion_reservation(db, user_id=operation.user_id, idempotency_key=operation.idempotency_key)
            release_loyalty_redemption(db, user_id=operation.user_id, idempotency_key=operation.idempotency_key)
    if row and payment_status == "paid" and previous_payment_status != "paid":
        queue_order_notification(db, user_id=row.user_id, order_id=order_id, event_type="payment_succeeded", event_key=f"payment:{order_id}:paid")
    elif row and payment_status == "failed" and previous_payment_status != "failed":
        queue_order_notification(db, user_id=row.user_id, order_id=order_id, event_type="payment_failed", event_key=f"payment:{order_id}:failed:{len(result.get('attempts') or [])}")
    if row:
        for refund in result.get("refunds") or []:
            refund_status = refund.get("status")
            event_type = {"pending": "refund_initiated", "processing": "refund_initiated", "succeeded": "refund_completed", "failed": "refund_failed"}.get(refund_status)
            if event_type:
                queue_order_notification(db, user_id=row.user_id, order_id=order_id, event_type=event_type,
                                         event_key=f"refund:{refund.get('id')}:{refund_status}")
        db.commit()


@router.post("/orders/{order_id}/attempts")
def start_payment(order_id: str, idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"), auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    _owned_order(db, user_id=auth.user.id, order_id=order_id)
    if not idempotency_key or not 8 <= len(idempotency_key) <= 128:
        raise HTTPException(status_code=400, detail="A valid payment idempotency key is required.")
    return _menu("POST", f"/payments/orders/{order_id}/attempts", json_body={"user_id": str(auth.user.id), "idempotency_key": idempotency_key})


@router.get("/orders/{order_id}")
def get_payment(order_id: str, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    _owned_order(db, user_id=auth.user.id, order_id=order_id)
    result = _menu("GET", f"/payments/orders/{order_id}?user_id={auth.user.id}")
    _reconcile_history(db, order_id, result)
    return result


@router.post("/orders/{order_id}/verify")
def verify_payment(order_id: str, request: VerifyRequest, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    _owned_order(db, user_id=auth.user.id, order_id=order_id)
    result = _menu("POST", f"/payments/orders/{order_id}/verify", json_body={"user_id": str(auth.user.id), **request.model_dump()})
    _reconcile_history(db, order_id, result)
    return result


@router.post("/orders/{order_id}/test-result")
def test_payment_result(order_id: str, request: TestResultRequest, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    _owned_order(db, user_id=auth.user.id, order_id=order_id)
    result = _menu("POST", f"/payments/orders/{order_id}/test-result", json_body={"user_id": str(auth.user.id), "success": request.success})
    _reconcile_history(db, order_id, result)
    return result


@router.post("/webhooks/{provider_name}")
async def payment_webhook(provider_name: str, request: Request, db: Session = Depends(get_db)):
    raw_body = await request.body()
    signature = request.headers.get("x-razorpay-signature") or request.headers.get("x-test-signature") or ""
    event_id = request.headers.get("x-razorpay-event-id") or request.headers.get("x-test-event-id") or ""
    try:
        response = requests.post(f"{config.MENU_BACKEND_URL.rstrip('/')}/payments/webhooks/{provider_name}", data=raw_body, headers={**menu_service_headers(), "Content-Type": "application/json", "X-Razorpay-Signature": signature, "X-Razorpay-Event-Id": event_id}, timeout=15)
    except requests.RequestException:
        raise HTTPException(status_code=503, detail="Payment webhook processing is temporarily unavailable.") from None
    if not response.ok:
        raise HTTPException(status_code=response.status_code if response.status_code < 500 else 503, detail="Payment webhook was not accepted.")
    result = response.json()
    order_id = result.get("order_id") if isinstance(result, dict) else None
    if isinstance(order_id, str):
        history = db.query(OrderHistory).filter_by(order_id=order_id).first()
        if history is not None:
            summary = _menu("GET", f"/payments/orders/{order_id}?user_id={history.user_id}")
            summary["order_status"] = result.get("order_status") or summary.get("order_status")
            _reconcile_history(db, order_id, summary)
    return result


@router.post("/admin/refunds")
def refund_order(request: RefundRequest, idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"), auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try:
        promotion_admin_principal(db, user_id=auth.user.id)
    except OperationsError:
        raise HTTPException(status_code=403, detail="Administrator access is required.") from None
    if not idempotency_key or not 8 <= len(idempotency_key) <= 128:
        raise HTTPException(status_code=400, detail="A valid refund idempotency key is required.")
    body = {**request.model_dump(), "actor_user_id": str(auth.user.id), "idempotency_key": idempotency_key}
    result = _menu("POST", "/payments/refunds", json_body=body)
    order = db.query(OrderHistory).filter_by(order_id=request.order_id).first()
    if order is not None:
        status_event = "refund_completed" if result.get("status") == "succeeded" else "refund_initiated"
        queue_order_notification(db, user_id=order.user_id, order_id=order.order_id, event_type=status_event,
                                 event_key=f"refund:{result.get('refund_id')}:{result.get('status')}")
        db.commit()
    return result


@router.get("/admin/financials")
def admin_financials(recipient_type: Literal["platform", "restaurant", "delivery_partner", "customer"] | None = None, recipient_id: str | None = None, from_date: str | None = None, to_date: str | None = None, status: str | None = None, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try:
        promotion_admin_principal(db, user_id=auth.user.id)
    except OperationsError:
        raise HTTPException(status_code=403, detail="Administrator access is required.") from None
    query = "?" + urlencode({key: value for key, value in {"recipient_type": recipient_type, "recipient_id": recipient_id, "from_date": from_date, "to_date": to_date, "status": status}.items() if value is not None})
    return _menu("GET", f"/financials{query}")


@router.get("/partner/financials")
def partner_financials(auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    results: list[dict[str, Any]] = []
    if has_role(db, user_id=auth.user.id, role="delivery_partner"):
        results.append({"recipient_type": "delivery_partner", "recipient_id": str(auth.user.id), **_menu("GET", f"/financials?{urlencode({'recipient_type': 'delivery_partner', 'recipient_id': str(auth.user.id)})}")})
    for role in active_roles_for_user(db, user_id=auth.user.id):
        if role["role"] in {"restaurant_partner", "restaurant_owner", "restaurant_manager"} and role.get("restaurant_subdomain"):
            subdomain = role["restaurant_subdomain"]
            results.append({"recipient_type": "restaurant", "recipient_id": subdomain, **_menu("GET", f"/financials?{urlencode({'recipient_type': 'restaurant', 'recipient_id': subdomain})}")})
    if not results:
        raise HTTPException(status_code=403, detail="Partner financial access is required.")
    return {"accounts": results}


@router.post("/admin/settlements")
def create_admin_settlement(request: SettlementRequest, idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"), auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try:
        promotion_admin_principal(db, user_id=auth.user.id)
    except OperationsError:
        raise HTTPException(status_code=403, detail="Administrator access is required.") from None
    if not idempotency_key or not 8 <= len(idempotency_key) <= 128:
        raise HTTPException(status_code=400, detail="A valid settlement idempotency key is required.")
    return _menu("POST", "/financials/settlements", json_body={**request.model_dump(), "idempotency_key": idempotency_key})


@router.post("/admin/settlements/{settlement_id}/paid")
def mark_admin_settlement_paid(settlement_id: int, request: SettlementPaidRequest, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try:
        promotion_admin_principal(db, user_id=auth.user.id)
    except OperationsError:
        raise HTTPException(status_code=403, detail="Administrator access is required.") from None
    return _menu("POST", f"/financials/settlements/{settlement_id}/paid", json_body=request.model_dump())
