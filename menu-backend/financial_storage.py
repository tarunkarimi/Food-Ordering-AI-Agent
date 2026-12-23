"""Durable payment and payout records owned by the menu/order database."""

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from order_storage import MENU_SCHEMA, OrderBase


class PaymentAttempt(OrderBase):
    __tablename__ = "payment_attempts"
    __table_args__ = (
        UniqueConstraint("order_id", "idempotency_key", name="uq_payment_attempt_order_key"),
        UniqueConstraint("provider_order_id", name="uq_payment_attempt_provider_order"),
        UniqueConstraint("provider_payment_id", name="uq_payment_attempt_provider_payment"),
        CheckConstraint("amount > 0", name="ck_payment_attempt_amount_positive"),
        CheckConstraint("status IN ('pending', 'processing', 'captured', 'failed', 'cancelled', 'expired')", name="ck_payment_attempt_status"),
        {"schema": MENU_SCHEMA},
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[str] = mapped_column(String(40), ForeignKey(f"{MENU_SCHEMA}.orders.id", ondelete="RESTRICT"), nullable=False, index=True)
    customer_user_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(24), nullable=False)
    provider_order_id: Mapped[str] = mapped_column(String(128), nullable=False)
    provider_payment_id: Mapped[str | None] = mapped_column(String(128))
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))


class PaymentWebhookEvent(OrderBase):
    __tablename__ = "payment_webhook_events"
    __table_args__ = (UniqueConstraint("provider", "provider_event_id", name="uq_payment_webhook_provider_event"), {"schema": MENU_SCHEMA})
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[str | None] = mapped_column(String(40), ForeignKey(f"{MENU_SCHEMA}.orders.id", ondelete="RESTRICT"), index=True)
    provider: Mapped[str] = mapped_column(String(24), nullable=False)
    provider_event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="processed")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class PaymentRefund(OrderBase):
    __tablename__ = "payment_refunds"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_payment_refund_idempotency_key"),
        UniqueConstraint("provider_refund_id", name="uq_payment_refund_provider_id"),
        CheckConstraint("amount > 0", name="ck_payment_refund_amount_positive"),
        CheckConstraint("status IN ('pending', 'processing', 'succeeded', 'failed')", name="ck_payment_refund_status"),
        {"schema": MENU_SCHEMA},
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[str] = mapped_column(String(40), ForeignKey(f"{MENU_SCHEMA}.orders.id", ondelete="RESTRICT"), nullable=False, index=True)
    payment_attempt_id: Mapped[int] = mapped_column(Integer, ForeignKey(f"{MENU_SCHEMA}.payment_attempts.id", ondelete="RESTRICT"), nullable=False)
    provider_refund_id: Mapped[str | None] = mapped_column(String(128))
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    actor_user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))


class FinancialLedgerEntry(OrderBase):
    __tablename__ = "financial_ledger_entries"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_financial_ledger_idempotency_key"),
        CheckConstraint("entry_type IN ('capture', 'platform_commission', 'restaurant_earning', 'delivery_earning', 'refund', 'adjustment')", name="ck_financial_ledger_entry_type"),
        CheckConstraint("recipient_type IN ('platform', 'restaurant', 'delivery_partner', 'customer')", name="ck_financial_ledger_recipient_type"),
        {"schema": MENU_SCHEMA},
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[str] = mapped_column(String(40), ForeignKey(f"{MENU_SCHEMA}.orders.id", ondelete="RESTRICT"), nullable=False, index=True)
    recipient_type: Mapped[str] = mapped_column(String(24), nullable=False)
    recipient_id: Mapped[str] = mapped_column(String(128), nullable=False)
    entry_type: Mapped[str] = mapped_column(String(32), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    settlement_id: Mapped[int | None] = mapped_column(Integer, ForeignKey(f"{MENU_SCHEMA}.financial_settlements.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class FinancialSettlement(OrderBase):
    __tablename__ = "financial_settlements"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_financial_settlement_idempotency_key"),
        UniqueConstraint("transaction_reference", name="uq_financial_settlement_transaction_reference"),
        CheckConstraint("amount > 0", name="ck_financial_settlement_amount_positive"),
        CheckConstraint("status IN ('pending', 'paid', 'failed')", name="ck_financial_settlement_status"),
        CheckConstraint("recipient_type IN ('restaurant', 'delivery_partner')", name="ck_financial_settlement_recipient_type"),
        {"schema": MENU_SCHEMA},
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    recipient_type: Mapped[str] = mapped_column(String(24), nullable=False)
    recipient_id: Mapped[str] = mapped_column(String(128), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    transaction_reference: Mapped[str | None] = mapped_column(String(128))
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))


class FinancialSettlementItem(OrderBase):
    __tablename__ = "financial_settlement_items"
    __table_args__ = (UniqueConstraint("ledger_entry_id", name="uq_financial_settlement_item_ledger_entry"), {"schema": MENU_SCHEMA})
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    settlement_id: Mapped[int] = mapped_column(Integer, ForeignKey(f"{MENU_SCHEMA}.financial_settlements.id", ondelete="CASCADE"), nullable=False, index=True)
    ledger_entry_id: Mapped[int] = mapped_column(Integer, ForeignKey(f"{MENU_SCHEMA}.financial_ledger_entries.id", ondelete="RESTRICT"), nullable=False)
