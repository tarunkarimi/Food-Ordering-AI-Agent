"""Persistent authenticated order-history database models."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base


class OrderHistory(Base):
    """Immutable local snapshot of a successfully placed authenticated order."""

    __tablename__ = "order_history"
    __table_args__ = (
        UniqueConstraint("user_id", "order_id", name="uq_order_history_user_order"),
    )

    id: Mapped[int] = mapped_column(
        primary_key=True,
        autoincrement=True,
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    order_id: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        unique=True,
        index=True,
    )

    restaurant_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    subdomain: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    payment_method: Mapped[str] = mapped_column(String(24), nullable=False, default="cash_on_delivery", server_default="cash_on_delivery")

    payment_status: Mapped[str] = mapped_column(String(24), nullable=False, default="cod_due", server_default="cod_due")

    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR", server_default="INR")

    subtotal: Mapped[float] = mapped_column(
        Numeric(12, 2),
        nullable=False,
    )

    discount_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        default=Decimal("0.00"),
        server_default="0",
    )

    loyalty_discount_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        default=Decimal("0.00"),
        server_default="0",
    )

    loyalty_points_redeemed: Mapped[int] = mapped_column(
        nullable=False,
        default=0,
        server_default="0",
    )

    final_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        default=Decimal("0.00"),
        server_default="0",
    )

    coupon_code: Mapped[str | None] = mapped_column(String(64), nullable=True)

    substitution_preference: Mapped[str] = mapped_column(
        String(24), nullable=False, default="ask_customer", server_default="ask_customer"
    )

    total_items: Mapped[int] = mapped_column(
        nullable=False,
    )

    items_json: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    delivery_address_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
