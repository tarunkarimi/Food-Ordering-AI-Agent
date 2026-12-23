"""Transactional payment, refund, ledger, and settlement operations."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
import json
import os
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from financial_storage import FinancialLedgerEntry, FinancialSettlement, FinancialSettlementItem, PaymentAttempt, PaymentRefund, PaymentWebhookEvent
from order_storage import MenuOrder, MenuOrderLifecycleEvent, PostgresOrderRepository
from payment_provider import PaymentProviderError, TestPaymentProvider, get_provider


def _money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _expire_order(session: Session, order: MenuOrder, now: datetime) -> None:
    PostgresOrderRepository._restore_inventory(session, order)
    order.status = "cancelled"
    order.payment_status = "failed"
    order.cancelled_at = now
    key = f"payment-expired:{order.id}"
    if not session.scalar(select(MenuOrderLifecycleEvent.id).where(MenuOrderLifecycleEvent.order_id == order.id, MenuOrderLifecycleEvent.idempotency_key == key)):
        session.add(MenuOrderLifecycleEvent(order_id=order.id, from_status="payment_pending", to_status="cancelled", actor_user_id="system", actor_role="system", idempotency_key=key))


def _payment_view(attempt: PaymentAttempt) -> dict:
    provider = get_provider()
    return {
        "attempt_id": attempt.id,
        "order_id": attempt.order_id,
        "provider": attempt.provider,
        "provider_order_id": attempt.provider_order_id,
        "amount": str(attempt.amount),
        "currency": attempt.currency,
        "status": attempt.status,
        "expires_at": attempt.expires_at.isoformat(),
        "public_key": provider.public_key,
    }


def create_payment_attempt(session: Session, *, order_id: str, customer_user_id: str, idempotency_key: str) -> dict:
    expired = False
    result = None
    with session.begin():
        order = session.scalar(select(MenuOrder).where(MenuOrder.id == order_id, MenuOrder.user_id == customer_user_id).with_for_update())
        if order is None:
            raise LookupError("order_not_found")
        if order.payment_method != "online":
            raise ValueError("payment_not_required")
        existing = session.scalar(select(PaymentAttempt).where(PaymentAttempt.order_id == order_id, PaymentAttempt.idempotency_key == idempotency_key))
        if existing:
            return _payment_view(existing)
        now = datetime.now(timezone.utc)
        active_attempt = session.scalar(
            select(PaymentAttempt)
            .where(
                PaymentAttempt.order_id == order_id,
                PaymentAttempt.status.in_(("pending", "processing")),
                PaymentAttempt.expires_at >= now,
            )
            .order_by(PaymentAttempt.id.desc())
            .with_for_update()
        )
        if active_attempt is not None:
            # A fresh HTTP idempotency key must not create another payable
            # provider order while an earlier checkout session is still live.
            return _payment_view(active_attempt)
        if order.status != "payment_pending" or order.payment_status not in {"pending", "failed"}:
            raise ValueError("payment_not_retryable")
        if order.created_at + timedelta(minutes=30) < now:
            _expire_order(session, order, now)
            expired = True
        else:
            provider = get_provider()
            expires_at = datetime.now(timezone.utc) + timedelta(minutes=15)
            provider_order_id = provider.create_order(amount=Decimal(order.final_total), currency=order.currency, receipt=f"{order.id}-{idempotency_key[:20]}")
            attempt = PaymentAttempt(
                order_id=order.id,
                customer_user_id=order.user_id,
                provider=provider.name,
                provider_order_id=provider_order_id,
                idempotency_key=idempotency_key,
                amount=_money(Decimal(order.final_total)),
                currency=order.currency,
                status="pending",
                expires_at=expires_at,
            )
            session.add(attempt)
            order.payment_status = "pending"
            session.flush()
            result = _payment_view(attempt)
    if expired:
        raise TimeoutError("payment_session_expired")
    return result


def get_payment_summary(session: Session, *, order_id: str, user_id: str) -> dict:
    with session.begin():
        order = session.scalar(select(MenuOrder).where(MenuOrder.id == order_id, MenuOrder.user_id == user_id).with_for_update())
        if order is None:
            raise LookupError("order_not_found")
        attempts = list(session.scalars(select(PaymentAttempt).where(PaymentAttempt.order_id == order_id).order_by(PaymentAttempt.id.desc()).with_for_update()))
        now = datetime.now(timezone.utc)
        for attempt in attempts:
            if attempt.status in {"pending", "processing"} and attempt.expires_at < now:
                attempt.status = "expired"
        if order.status == "payment_pending" and order.created_at + timedelta(minutes=30) < now:
            _expire_order(session, order, now)
    refunds = list(session.scalars(select(PaymentRefund).where(PaymentRefund.order_id == order_id).order_by(PaymentRefund.id.desc())))
    return {
        "order_id": order.id,
        "payment_method": order.payment_method,
        "payment_status": order.payment_status,
        "order_status": order.status,
        "currency": order.currency,
        "amount": str(order.final_total),
        "provider": attempts[0].provider if attempts else None,
        "provider_order_id": attempts[0].provider_order_id if attempts else None,
        "public_key": get_provider().public_key if attempts else None,
        "attempts": [{"id": row.id, "status": row.status, "amount": str(row.amount), "provider_order_id": row.provider_order_id, "provider_payment_id": row.provider_payment_id, "created_at": row.created_at.isoformat()} for row in attempts],
        "refunds": [{"id": row.id, "amount": str(row.amount), "currency": row.currency, "status": row.status, "reason": row.reason, "created_at": row.created_at.isoformat()} for row in refunds],
    }


def _post_capture_ledger(session: Session, order: MenuOrder, attempt: PaymentAttempt) -> None:
    exists = session.scalar(select(FinancialLedgerEntry.id).where(FinancialLedgerEntry.idempotency_key == f"capture:{attempt.id}"))
    if exists:
        return
    amount = _money(Decimal(attempt.amount))
    rate = Decimal(order.commission_rate)
    commission = _money(amount * rate)
    restaurant_net = amount - commission
    rows = [
        ("platform", "platform", "capture", amount, f"capture:{attempt.id}"),
        ("platform", "platform", "platform_commission", commission, f"commission:{attempt.id}"),
        ("restaurant", order.subdomain, "restaurant_earning", restaurant_net, f"restaurant:{attempt.id}"),
    ]
    for recipient_type, recipient_id, entry_type, value, key in rows:
        if value == 0:
            continue
        session.add(FinancialLedgerEntry(order_id=order.id, recipient_type=recipient_type, recipient_id=recipient_id, entry_type=entry_type, amount=value, currency=order.currency, idempotency_key=key))


def _apply_payment_state(session: Session, attempt: PaymentAttempt, event_type: str, payment_id: str | None = None) -> str:
    order = session.scalar(select(MenuOrder).where(MenuOrder.id == attempt.order_id).with_for_update())
    if order is None:
        return "orphaned"
    if event_type in {"payment.captured", "verified.capture"}:
        if attempt.status == "captured":
            return "duplicate"
        attempt.status = "captured"
        attempt.provider_payment_id = payment_id or attempt.provider_payment_id
        if order.status == "payment_pending" and attempt.expires_at >= datetime.now(timezone.utc):
            order.status = "confirmed"
            order.payment_status = "paid"
            _post_capture_ledger(session, order, attempt)
        elif order.status == "cancelled" or attempt.expires_at < datetime.now(timezone.utc):
            order.payment_status = "paid"
            session.add(PaymentRefund(order_id=order.id, payment_attempt_id=attempt.id, idempotency_key=f"late-capture-refund:{attempt.id}", amount=_money(Decimal(attempt.amount)), currency=attempt.currency, status="pending", reason="Late capture after cancellation or expiry", actor_user_id="system"))
            provider_refund_id, refund_status = get_provider().create_refund(payment_id=payment_id or attempt.provider_payment_id, amount=_money(Decimal(attempt.amount)), idempotency_key=f"late-capture-refund:{attempt.id}")
            refund = session.scalar(select(PaymentRefund).where(PaymentRefund.idempotency_key == f"late-capture-refund:{attempt.id}"))
            refund.provider_refund_id = provider_refund_id
            refund.status = "succeeded" if refund_status == "succeeded" else "pending"
            if refund_status == "succeeded":
                _apply_payment_state(session, attempt, "refund.processed", provider_refund_id)
        return "captured"
    if event_type in {"payment.failed", "verified.failed"}:
        if attempt.status == "captured":
            return "stale"
        attempt.status = "failed"
        if order.status == "payment_pending":
            order.payment_status = "failed"
        return "failed"
    if event_type == "payment.authorized":
        if attempt.status not in {"captured", "failed", "expired", "cancelled"}:
            attempt.status = "processing"
            return "processing"
        return "stale"
    if event_type == "refund.processed":
        refund_id = payment_id
        refund = session.scalar(select(PaymentRefund).where(PaymentRefund.provider_refund_id == refund_id).with_for_update()) if refund_id else None
        if refund is None or refund.status == "succeeded":
            return "duplicate" if refund else "orphaned"
        refund.status = "succeeded"
        amount = _money(Decimal(refund.amount))
        total_refunded = session.scalar(select(func.coalesce(func.sum(PaymentRefund.amount), 0)).where(PaymentRefund.order_id == order.id, PaymentRefund.status == "succeeded")) or Decimal("0")
        order.payment_status = "refunded" if Decimal(total_refunded) >= Decimal(order.final_total) else "partially_refunded"
        session.add(FinancialLedgerEntry(order_id=order.id, recipient_type="customer", recipient_id=order.user_id, entry_type="refund", amount=amount, currency=order.currency, idempotency_key=f"refund-customer:{refund.id}"))
        proportion = amount / Decimal(attempt.amount) if attempt.amount else Decimal("0")
        commission_return = _money(amount * Decimal(order.commission_rate))
        restaurant_return = amount - commission_return
        for recipient, value, key in (("platform", commission_return, f"refund-platform:{refund.id}"), ("restaurant", restaurant_return, f"refund-restaurant:{refund.id}")):
            if value:
                session.add(FinancialLedgerEntry(order_id=order.id, recipient_type=recipient, recipient_id="platform" if recipient == "platform" else order.subdomain, entry_type="refund", amount=-value, currency=order.currency, idempotency_key=key))
        return "refunded"
    if event_type == "refund.failed":
        refund = session.scalar(select(PaymentRefund).where(PaymentRefund.provider_refund_id == payment_id).with_for_update()) if payment_id else None
        if refund and refund.status != "succeeded":
            refund.status = "failed"
            return "refund_failed"
        return "orphaned"
    return "ignored"


def verify_customer_payment(session: Session, *, order_id: str, user_id: str, provider_order_id: str, payment_id: str, signature: str) -> dict:
    attempt = session.scalar(select(PaymentAttempt).join(MenuOrder, MenuOrder.id == PaymentAttempt.order_id).where(PaymentAttempt.order_id == order_id, PaymentAttempt.customer_user_id == user_id, PaymentAttempt.provider_order_id == provider_order_id).with_for_update())
    if attempt is None:
        raise LookupError("payment_attempt_not_found")
    if attempt.status == "captured":
        return get_payment_summary(session, order_id=order_id, user_id=user_id)
    if attempt.expires_at < datetime.now(timezone.utc):
        attempt.status = "expired"
        raise TimeoutError("payment_session_expired")
    try:
        valid = get_provider().verify_payment(order_id=provider_order_id, payment_id=payment_id, signature=signature, amount=Decimal(attempt.amount), currency=attempt.currency)
    except PaymentProviderError:
        raise ConnectionError("payment_verification_unavailable") from None
    if not valid:
        raise PermissionError("payment_verification_failed")
    with session.begin_nested():
        outcome = _apply_payment_state(session, attempt, "verified.capture", payment_id)
    session.commit()
    return {**get_payment_summary(session, order_id=order_id, user_id=user_id), "verification": outcome}


def simulate_test_payment(session: Session, *, order_id: str, user_id: str, success: bool) -> dict:
    if os.getenv("APP_ENV", "development") not in {"development", "test"}:
        raise PermissionError("test_payment_disabled")
    provider = get_provider()
    if not isinstance(provider, TestPaymentProvider):
        raise PermissionError("test_payment_disabled")
    if not success:
        with session.begin():
            attempt = session.scalar(select(PaymentAttempt).where(PaymentAttempt.order_id == order_id, PaymentAttempt.customer_user_id == user_id).order_by(PaymentAttempt.id.desc()).with_for_update())
            if attempt is None:
                raise LookupError("payment_attempt_not_found")
            if attempt and attempt.status != "captured":
                _apply_payment_state(session, attempt, "verified.failed")
        return get_payment_summary(session, order_id=order_id, user_id=user_id)
    attempt = session.scalar(select(PaymentAttempt).where(PaymentAttempt.order_id == order_id, PaymentAttempt.customer_user_id == user_id).order_by(PaymentAttempt.id.desc()))
    if attempt is None:
        raise LookupError("payment_attempt_not_found")
    session.commit()
    payment_id = f"test_payment_{uuid4().hex}"
    signature = provider.payment_signature(attempt.provider_order_id, payment_id)
    return verify_customer_payment(session, order_id=order_id, user_id=user_id, provider_order_id=attempt.provider_order_id, payment_id=payment_id, signature=signature)


def process_webhook(session: Session, *, provider_name: str, event_id: str, raw_body: bytes, signature: str) -> dict:
    if len(raw_body) > 65536:
        raise ValueError("invalid_webhook_payload")
    provider = get_provider()
    if provider.name != provider_name or not provider.verify_webhook(raw_body, signature):
        raise PermissionError("invalid_webhook_signature")
    try:
        payload = json.loads(raw_body)
    except (ValueError, TypeError):
        raise ValueError("invalid_webhook_payload") from None
    if not isinstance(payload, dict) or not isinstance(event_id, str) or not event_id or len(event_id) > 128:
        raise ValueError("invalid_webhook_payload")
    event_type = payload.get("event")
    if event_type not in {"payment.captured", "payment.failed", "payment.authorized", "refund.processed", "refund.failed"}:
        event_type = "ignored"
    entity = payload.get("payload", {}).get("payment", {}).get("entity", {}) if isinstance(payload.get("payload"), dict) else {}
    refund_entity = payload.get("payload", {}).get("refund", {}).get("entity", {}) if isinstance(payload.get("payload"), dict) else {}
    provider_order_id = entity.get("order_id") if isinstance(entity, dict) else None
    provider_payment_id = entity.get("id") if isinstance(entity, dict) else None
    payment_id = refund_entity.get("id") if event_type.startswith("refund.") and isinstance(refund_entity, dict) else provider_payment_id
    try:
        # A previous read on a request-scoped SQLAlchemy session autobegins a
        # transaction. Webhook processing owns its commit boundary, so close
        # that read transaction before starting the locked state transition.
        if session.in_transaction():
            session.commit()
        with session.begin():
            duplicate = session.scalar(select(PaymentWebhookEvent).where(PaymentWebhookEvent.provider == provider_name, PaymentWebhookEvent.provider_event_id == event_id))
            if duplicate:
                return {"duplicate": True, "status": duplicate.status, "order_id": duplicate.order_id}
            if event_type.startswith("refund."):
                refund = session.scalar(select(PaymentRefund).where(PaymentRefund.provider_refund_id == payment_id)) if payment_id else None
                attempt = session.scalar(select(PaymentAttempt).where(PaymentAttempt.id == refund.payment_attempt_id).with_for_update()) if refund else None
            else:
                attempt = session.scalar(select(PaymentAttempt).where(PaymentAttempt.provider_order_id == provider_order_id).with_for_update()) if provider_order_id else None
            if event_type == "payment.captured" and attempt is not None:
                if entity.get("status") != "captured" or entity.get("amount") != int(_money(Decimal(attempt.amount)) * 100) or entity.get("currency") != attempt.currency:
                    raise ValueError("invalid_webhook_payload")
            if event_type == "refund.processed" and attempt is not None:
                refund = session.scalar(select(PaymentRefund).where(PaymentRefund.provider_refund_id == payment_id)) if payment_id else None
                if refund is None or refund_entity.get("status") != "processed" or refund_entity.get("amount") != int(_money(Decimal(refund.amount)) * 100):
                    raise ValueError("invalid_webhook_payload")
            audit_entity = refund_entity if event_type.startswith("refund.") else entity
            safe_audit = {key: audit_entity.get(key) for key in ("id", "order_id", "amount", "currency", "status") if isinstance(audit_entity, dict) and key in audit_entity}
            audit_payload = json.dumps({"event": event_type, "entity": safe_audit}, separators=(",", ":"))
            session.add(PaymentWebhookEvent(provider=provider_name, provider_event_id=event_id, event_type=event_type, payload_json=audit_payload, status="processed", order_id=attempt.order_id if attempt else None))
            outcome = _apply_payment_state(session, attempt, event_type, payment_id) if attempt else "ignored"
    except IntegrityError:
        session.rollback()
        return {"duplicate": True, "status": "processed"}
    order = session.get(MenuOrder, attempt.order_id) if attempt else None
    result = {"duplicate": False, "status": outcome, "order_id": attempt.order_id if attempt else None, "payment_status": order.payment_status if order else None, "order_status": order.status if order else None}
    # The summary lookup autobegins a read transaction after the event write
    # transaction has committed. Close it so callers can safely replay another
    # event using the same request-scoped session.
    if session.in_transaction():
        session.commit()
    return result


def create_refund(session: Session, *, order_id: str, actor_user_id: str, amount: Decimal | None, reason: str, idempotency_key: str) -> dict:
    if session.in_transaction() and not (session.new or session.dirty or session.deleted):
        session.commit()
    with session.begin():
        order = session.scalar(select(MenuOrder).where(MenuOrder.id == order_id).with_for_update())
        if order is None:
            raise LookupError("order_not_found")
        existing = session.scalar(select(PaymentRefund).where(PaymentRefund.idempotency_key == idempotency_key))
        if existing:
            if existing.order_id != order_id:
                raise ValueError("refund_idempotency_conflict")
            return {"refund_id": existing.id, "amount": str(existing.amount), "status": existing.status}
        attempt = session.scalar(select(PaymentAttempt).where(PaymentAttempt.order_id == order_id, PaymentAttempt.status == "captured").order_by(PaymentAttempt.id.desc()).with_for_update())
        if attempt is None or not attempt.provider_payment_id:
            raise ValueError("captured_payment_required")
        refunded = session.scalar(select(func.coalesce(func.sum(PaymentRefund.amount), 0)).where(PaymentRefund.payment_attempt_id == attempt.id, PaymentRefund.status.in_(["pending", "processing", "succeeded"]))) or Decimal("0")
        remaining = Decimal(attempt.amount) - Decimal(refunded)
        refund_amount = _money(remaining if amount is None else amount)
        if refund_amount <= 0 or refund_amount > remaining:
            raise ValueError("refund_amount_exceeds_remaining")
        provider = get_provider()
        provider_refund_id, status = provider.create_refund(payment_id=attempt.provider_payment_id, amount=refund_amount, idempotency_key=idempotency_key)
        refund = PaymentRefund(order_id=order_id, payment_attempt_id=attempt.id, provider_refund_id=provider_refund_id, idempotency_key=idempotency_key, amount=refund_amount, currency=attempt.currency, status=status, reason=reason, actor_user_id=actor_user_id)
        session.add(refund)
        session.flush()
        if status == "succeeded":
            # The provider response is a terminal confirmation, so reconcile it through the same event path.
            refund.status = "pending"
            _apply_payment_state(session, attempt, "refund.processed", provider_refund_id)
        return {"refund_id": refund.id, "amount": str(refund.amount), "currency": refund.currency, "status": refund.status}


def add_delivery_earning(session: Session, *, order_id: str, partner_user_id: str, amount: Decimal) -> None:
    key = f"delivery:{order_id}"
    if session.scalar(select(FinancialLedgerEntry.id).where(FinancialLedgerEntry.idempotency_key == key)):
        return
    session.add(FinancialLedgerEntry(order_id=order_id, recipient_type="delivery_partner", recipient_id=partner_user_id, entry_type="delivery_earning", amount=_money(amount), currency="INR", idempotency_key=key))


def financial_report(session: Session, *, recipient_type: str | None = None, recipient_id: str | None = None, from_date: datetime | None = None, to_date: datetime | None = None, status: str | None = None) -> dict:
    entries_query = select(FinancialLedgerEntry).order_by(FinancialLedgerEntry.created_at.desc()).limit(500)
    settlements_query = select(FinancialSettlement).order_by(FinancialSettlement.created_at.desc()).limit(200)
    if recipient_type:
        entries_query = entries_query.where(FinancialLedgerEntry.recipient_type == recipient_type)
        settlements_query = settlements_query.where(FinancialSettlement.recipient_type == recipient_type)
    if recipient_id:
        entries_query = entries_query.where(FinancialLedgerEntry.recipient_id == recipient_id)
        settlements_query = settlements_query.where(FinancialSettlement.recipient_id == recipient_id)
    if from_date:
        entries_query = entries_query.where(FinancialLedgerEntry.created_at >= from_date)
        settlements_query = settlements_query.where(FinancialSettlement.created_at >= from_date)
    if to_date:
        entries_query = entries_query.where(FinancialLedgerEntry.created_at <= to_date)
        settlements_query = settlements_query.where(FinancialSettlement.created_at <= to_date)
    entries = list(session.scalars(entries_query))
    commission_query = select(FinancialLedgerEntry).where(FinancialLedgerEntry.entry_type == "platform_commission").order_by(FinancialLedgerEntry.created_at.desc()).limit(500)
    if recipient_type == "restaurant" and recipient_id:
        commission_query = commission_query.join(MenuOrder, MenuOrder.id == FinancialLedgerEntry.order_id).where(MenuOrder.subdomain == recipient_id)
    if from_date:
        commission_query = commission_query.where(FinancialLedgerEntry.created_at >= from_date)
    if to_date:
        commission_query = commission_query.where(FinancialLedgerEntry.created_at <= to_date)
    commissions = list(session.scalars(commission_query))
    settlements = list(session.scalars(settlements_query))
    payments_query = select(PaymentAttempt).order_by(PaymentAttempt.created_at.desc()).limit(500)
    refunds_query = select(PaymentRefund).order_by(PaymentRefund.created_at.desc()).limit(500)
    if recipient_type == "restaurant" and recipient_id:
        payments_query = payments_query.join(MenuOrder, MenuOrder.id == PaymentAttempt.order_id).where(MenuOrder.subdomain == recipient_id)
        refunds_query = refunds_query.join(MenuOrder, MenuOrder.id == PaymentRefund.order_id).where(MenuOrder.subdomain == recipient_id)
    elif recipient_type == "delivery_partner" and recipient_id:
        payments_query = payments_query.join(MenuOrder, MenuOrder.id == PaymentAttempt.order_id).where(MenuOrder.delivery_partner_user_id == recipient_id)
        refunds_query = refunds_query.join(MenuOrder, MenuOrder.id == PaymentRefund.order_id).where(MenuOrder.delivery_partner_user_id == recipient_id)
    elif recipient_type == "customer" and recipient_id:
        payments_query = payments_query.join(MenuOrder, MenuOrder.id == PaymentAttempt.order_id).where(MenuOrder.user_id == recipient_id)
        refunds_query = refunds_query.join(MenuOrder, MenuOrder.id == PaymentRefund.order_id).where(MenuOrder.user_id == recipient_id)
    if from_date:
        payments_query = payments_query.where(PaymentAttempt.created_at >= from_date)
        refunds_query = refunds_query.where(PaymentRefund.created_at >= from_date)
    if to_date:
        payments_query = payments_query.where(PaymentAttempt.created_at <= to_date)
        refunds_query = refunds_query.where(PaymentRefund.created_at <= to_date)
    if status:
        payments_query = payments_query.where(PaymentAttempt.status == status)
        refunds_query = refunds_query.where(PaymentRefund.status == status)
        settlements_query = settlements_query.where(FinancialSettlement.status == status)
    payments = list(session.scalars(payments_query))
    refunds = list(session.scalars(refunds_query))
    return {
        "payments": [{"id": row.id, "order_id": row.order_id, "provider": row.provider, "provider_order_id": row.provider_order_id, "amount": str(row.amount), "currency": row.currency, "status": row.status, "created_at": row.created_at.isoformat()} for row in payments],
        "refunds": [{"id": row.id, "order_id": row.order_id, "provider_refund_id": row.provider_refund_id, "amount": str(row.amount), "currency": row.currency, "status": row.status, "reason": row.reason, "created_at": row.created_at.isoformat()} for row in refunds],
        "entries": [{"id": row.id, "order_id": row.order_id, "recipient_type": row.recipient_type, "recipient_id": row.recipient_id, "type": row.entry_type, "amount": str(row.amount), "currency": row.currency, "settlement_id": row.settlement_id, "created_at": row.created_at.isoformat()} for row in entries],
        "commissions": [{"id": row.id, "order_id": row.order_id, "amount": str(row.amount), "currency": row.currency, "created_at": row.created_at.isoformat()} for row in commissions] if recipient_type == "restaurant" else [],
        "settlements": [{"id": row.id, "recipient_type": row.recipient_type, "recipient_id": row.recipient_id, "amount": str(row.amount), "currency": row.currency, "status": row.status, "transaction_reference": row.transaction_reference, "created_at": row.created_at.isoformat()} for row in settlements],
    }


def create_settlement(session: Session, *, recipient_type: str, recipient_id: str, idempotency_key: str) -> dict:
    if recipient_type not in {"restaurant", "delivery_partner"}:
        raise ValueError("invalid_recipient_type")
    with session.begin():
        existing = session.scalar(select(FinancialSettlement).where(FinancialSettlement.idempotency_key == idempotency_key))
        if existing:
            if existing.recipient_type != recipient_type or existing.recipient_id != recipient_id:
                raise ValueError("settlement_idempotency_conflict")
            return {"settlement_id": existing.id, "amount": str(existing.amount), "status": existing.status}
        entries = list(session.scalars(select(FinancialLedgerEntry).where(FinancialLedgerEntry.recipient_type == recipient_type, FinancialLedgerEntry.recipient_id == recipient_id, FinancialLedgerEntry.settlement_id.is_(None)).with_for_update()))
        amount = sum((Decimal(row.amount) for row in entries), Decimal("0.00"))
        if amount <= 0 or not entries:
            raise ValueError("no_settleable_earnings")
        settlement = FinancialSettlement(recipient_type=recipient_type, recipient_id=recipient_id, amount=_money(amount), currency="INR", status="pending", idempotency_key=idempotency_key)
        session.add(settlement)
        session.flush()
        for entry in entries:
            entry.settlement_id = settlement.id
            session.add(FinancialSettlementItem(settlement_id=settlement.id, ledger_entry_id=entry.id))
        return {"settlement_id": settlement.id, "amount": str(settlement.amount), "status": settlement.status}


def mark_settlement_paid(session: Session, *, settlement_id: int, transaction_reference: str) -> dict:
    with session.begin():
        row = session.scalar(select(FinancialSettlement).where(FinancialSettlement.id == settlement_id).with_for_update())
        if row is None:
            raise LookupError("settlement_not_found")
        if row.status == "paid":
            if row.transaction_reference != transaction_reference:
                raise ValueError("settlement_conflict")
            return {"settlement_id": row.id, "amount": str(row.amount), "status": row.status}
        row.status = "paid"
        row.transaction_reference = transaction_reference
        return {"settlement_id": row.id, "amount": str(row.amount), "status": row.status}
