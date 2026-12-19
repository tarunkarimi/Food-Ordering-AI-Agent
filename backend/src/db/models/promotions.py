"""Persistent promotions and loyalty ledger models."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base


class Promotion(Base):
    __tablename__ = "promotions"
    __table_args__ = (
        CheckConstraint(
            "promotion_type IN ('percentage', 'flat', 'free_delivery')",
            name="ck_promotions_type",
        ),
        CheckConstraint(
            "owner_type IN ('platform', 'restaurant')",
            name="ck_promotions_owner_type",
        ),
        CheckConstraint(
            "(owner_type = 'platform' AND restaurant_subdomain IS NULL) OR "
            "(owner_type = 'restaurant' AND restaurant_subdomain IS NOT NULL)",
            name="ck_promotions_owner_scope",
        ),
        CheckConstraint("amount >= 0", name="ck_promotions_amount_nonnegative"),
        CheckConstraint(
            "promotion_type <> 'percentage' OR amount <= 100",
            name="ck_promotions_percentage_range",
        ),
        CheckConstraint(
            "min_order_value >= 0",
            name="ck_promotions_minimum_nonnegative",
        ),
        CheckConstraint(
            "max_discount IS NULL OR max_discount >= 0",
            name="ck_promotions_maximum_nonnegative",
        ),
        CheckConstraint(
            "max_redemptions IS NULL OR max_redemptions > 0",
            name="ck_promotions_global_limit_positive",
        ),
        CheckConstraint(
            "per_customer_limit IS NULL OR per_customer_limit > 0",
            name="ck_promotions_customer_limit_positive",
        ),
        CheckConstraint(
            "ends_at IS NULL OR starts_at IS NULL OR ends_at > starts_at",
            name="ck_promotions_validity_range",
        ),
        Index("ix_promotions_active_window", "is_active", "starts_at", "ends_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    promotion_type: Mapped[str] = mapped_column(String(24), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    min_order_value: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0")
    )
    max_discount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    owner_type: Mapped[str] = mapped_column(String(16), nullable=False)
    restaurant_subdomain: Mapped[str | None] = mapped_column(String(255))
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    max_redemptions: Mapped[int | None] = mapped_column(Integer)
    per_customer_limit: Mapped[int | None] = mapped_column(Integer)
    first_order_only: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class PromotionRedemption(Base):
    __tablename__ = "promotion_redemptions"
    __table_args__ = (
        UniqueConstraint(
            "promotion_id",
            "user_id",
            "idempotency_key",
            name="uq_promotion_redemption_user_key",
        ),
        UniqueConstraint("order_id", name="uq_promotion_redemption_order"),
        ForeignKeyConstraint(
            ["user_id", "order_id"],
            ["order_history.user_id", "order_history.order_id"],
            ondelete="CASCADE",
            name="fk_promotion_redemption_order_owner",
        ),
        CheckConstraint(
            "status IN ('reserved', 'redeemed', 'released')",
            name="ck_promotion_redemptions_status",
        ),
        CheckConstraint(
            "item_subtotal >= 0",
            name="ck_promotion_redemptions_item_subtotal_nonnegative",
        ),
        CheckConstraint(
            "discount_amount >= 0",
            name="ck_promotion_redemptions_discount_nonnegative",
        ),
        CheckConstraint(
            "discount_amount <= item_subtotal",
            name="ck_promotion_redemptions_discount_lte_subtotal",
        ),
        Index(
            "ix_promotion_redemptions_promotion_status",
            "promotion_id",
            "status",
        ),
        Index(
            "ix_promotion_redemptions_user_status",
            "user_id",
            "status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    promotion_id: Mapped[int] = mapped_column(
        ForeignKey("promotions.id", ondelete="RESTRICT"), nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    order_id: Mapped[str | None] = mapped_column(String(255))
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    item_subtotal: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    discount_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="reserved"
    )
    reservation_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    redeemed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LoyaltyConfiguration(Base):
    __tablename__ = "loyalty_configuration"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_loyalty_configuration_singleton"),
        CheckConstraint(
            "earning_points_per_currency >= 0",
            name="ck_loyalty_earning_ratio_nonnegative",
        ),
        CheckConstraint(
            "redemption_currency_per_point >= 0",
            name="ck_loyalty_redemption_ratio_nonnegative",
        ),
        CheckConstraint(
            "minimum_redemption_points >= 0",
            name="ck_loyalty_minimum_points_nonnegative",
        ),
        CheckConstraint(
            "max_redemption_points_per_order >= 0",
            name="ck_loyalty_maximum_points_nonnegative",
        ),
        CheckConstraint(
            "max_redemption_percent BETWEEN 0 AND 100",
            name="ck_loyalty_maximum_percent_range",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    is_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    earning_points_per_currency: Mapped[Decimal] = mapped_column(
        Numeric(12, 4), nullable=False, default=Decimal("0")
    )
    redemption_currency_per_point: Mapped[Decimal] = mapped_column(
        Numeric(12, 4), nullable=False, default=Decimal("0")
    )
    minimum_redemption_points: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    max_redemption_points_per_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    max_redemption_percent: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("0")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class LoyaltyTransaction(Base):
    __tablename__ = "loyalty_transactions"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "reference_key",
            name="uq_loyalty_transaction_user_reference",
        ),
        ForeignKeyConstraint(
            ["user_id", "order_id"],
            ["order_history.user_id", "order_history.order_id"],
            ondelete="CASCADE",
            name="fk_loyalty_transaction_order_owner",
        ),
        CheckConstraint(
            "transaction_type IN ('earn', 'redeem', 'reversal', 'adjustment')",
            name="ck_loyalty_transaction_type",
        ),
        CheckConstraint(
            "status IN ('posted', 'reserved', 'released')",
            name="ck_loyalty_transaction_status",
        ),
        CheckConstraint("points <> 0", name="ck_loyalty_transaction_nonzero"),
        Index("ix_loyalty_transactions_user_created", "user_id", "created_at"),
        Index("ix_loyalty_transactions_order", "order_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    order_id: Mapped[str | None] = mapped_column(String(255))
    reference_key: Mapped[str] = mapped_column(String(160), nullable=False)
    transaction_type: Mapped[str] = mapped_column(String(16), nullable=False)
    points: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="posted"
    )
    eligible_spend: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class LoyaltyRedemptionReservation(Base):
    __tablename__ = "loyalty_redemption_reservations"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "idempotency_key",
            name="uq_loyalty_redemption_user_key",
        ),
        UniqueConstraint("order_id", name="uq_loyalty_redemption_order"),
        ForeignKeyConstraint(
            ["user_id", "order_id"],
            ["order_history.user_id", "order_history.order_id"],
            ondelete="CASCADE",
            name="fk_loyalty_redemption_order_owner",
        ),
        CheckConstraint(
            "status IN ('reserved', 'redeemed', 'released')",
            name="ck_loyalty_redemption_reservation_status",
        ),
        CheckConstraint("points > 0", name="ck_loyalty_redemption_points_positive"),
        CheckConstraint(
            "discount_amount > 0",
            name="ck_loyalty_redemption_discount_positive",
        ),
        Index(
            "ix_loyalty_redemption_user_status_expiry",
            "user_id",
            "status",
            "reservation_expires_at",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    order_id: Mapped[str | None] = mapped_column(String(255))
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    points: Mapped[int] = mapped_column(Integer, nullable=False)
    discount_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    eligible_subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="reserved"
    )
    reservation_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    redeemed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
