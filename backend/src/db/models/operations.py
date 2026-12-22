"""Trusted role assignments and persistent fulfilment history."""

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base


class UserRoleAssignment(Base):
    """An operator-provisioned role; customers are implicit by default."""

    __tablename__ = "user_role_assignments"
    __table_args__ = (
        CheckConstraint(
            "role IN ('restaurant_partner', 'restaurant_owner', 'restaurant_manager', 'restaurant_menu_editor', 'restaurant_analyst', 'delivery_partner', 'administrator')",
            name="ck_user_role_assignments_role",
        ),
        CheckConstraint(
            "(role IN ('restaurant_partner','restaurant_owner','restaurant_manager','restaurant_menu_editor','restaurant_analyst') AND restaurant_subdomain IS NOT NULL) OR "
            "(role IN ('delivery_partner','administrator') AND restaurant_subdomain IS NULL)",
            name="ck_user_role_assignments_restaurant_scope",
        ),
        Index(
            "uq_user_role_assignments_global",
            "user_id",
            "role",
            unique=True,
            postgresql_where=text("restaurant_subdomain IS NULL"),
            sqlite_where=text("restaurant_subdomain IS NULL"),
        ),
        Index(
            "uq_user_role_assignments_restaurant",
            "user_id",
            "role",
            "restaurant_subdomain",
            unique=True,
            postgresql_where=text("restaurant_subdomain IS NOT NULL"),
            sqlite_where=text("restaurant_subdomain IS NOT NULL"),
        ),
        Index("ix_user_role_assignments_role_scope", "role", "restaurant_subdomain"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    restaurant_subdomain: Mapped[str | None] = mapped_column(String(255))
    assigned_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class OrderLifecycleEvent(Base):
    """Append-only order status event with authenticated actor attribution."""

    __tablename__ = "order_lifecycle_events"
    __table_args__ = (
        UniqueConstraint(
            "order_id",
            "idempotency_key",
            name="uq_order_lifecycle_event_order_key",
        ),
        ForeignKeyConstraint(
            ["user_id", "order_id"],
            ["order_history.user_id", "order_history.order_id"],
            ondelete="CASCADE",
            name="fk_order_lifecycle_event_order_owner",
        ),
        Index("ix_order_lifecycle_events_order_created", "order_id", "created_at"),
        Index("ix_order_lifecycle_events_user_created", "user_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(nullable=False)
    order_id: Mapped[str] = mapped_column(String(255), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(32))
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    restaurant_subdomain: Mapped[str | None] = mapped_column(String(255))
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    note: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class OrderLifecycleOutbox(Base):
    """Retryable menu-backend synchronization for authoritative lifecycle events."""

    __tablename__ = "order_lifecycle_outbox"
    __table_args__ = (
        UniqueConstraint("order_id", "sequence", name="uq_lifecycle_outbox_order_sequence"),
        Index("ix_lifecycle_outbox_dispatch", "status", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    order_id: Mapped[str] = mapped_column(String(255), nullable=False)
    sequence: Mapped[int] = mapped_column(nullable=False)
    from_status: Mapped[str] = mapped_column(String(32), nullable=False)
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_user_id: Mapped[int] = mapped_column(nullable=False)
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    processing_token: Mapped[str | None] = mapped_column(String(36))
    attempts: Mapped[int] = mapped_column(nullable=False, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class DeliveryAssignment(Base):
    """The single active delivery partner assigned to an order."""

    __tablename__ = "delivery_assignments"
    __table_args__ = (
        CheckConstraint(
            "status IN ('assigned', 'accepted', 'picked_up', 'out_for_delivery', 'delivered', 'cancelled', 'failed')",
            name="ck_delivery_assignments_status",
        ),
        ForeignKeyConstraint(
            ["user_id", "order_id"],
            ["order_history.user_id", "order_history.order_id"],
            ondelete="CASCADE",
            name="fk_delivery_assignment_order_owner",
        ),
        UniqueConstraint("order_id", name="uq_delivery_assignment_order"),
        Index("ix_delivery_assignments_partner_status", "delivery_partner_user_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(nullable=False)
    order_id: Mapped[str] = mapped_column(String(255), nullable=False)
    delivery_partner_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="assigned")
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    picked_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class DeliveryAssignmentEvent(Base):
    """Append-only audit events for delivery assignment actions."""

    __tablename__ = "delivery_assignment_events"
    __table_args__ = (
        UniqueConstraint(
            "order_id",
            "idempotency_key",
            name="uq_delivery_assignment_event_order_key",
        ),
        ForeignKeyConstraint(
            ["order_id"],
            ["delivery_assignments.order_id"],
            ondelete="CASCADE",
            name="fk_delivery_assignment_event_assignment",
        ),
        Index("ix_delivery_assignment_events_order_created", "order_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(String(255), nullable=False)
    actor_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(32))
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class PromotionAdminAuditEvent(Base):
    """Audit record for every protected campaign mutation."""

    __tablename__ = "promotion_admin_audit_events"
    __table_args__ = (
        Index("ix_promotion_admin_audit_campaign_created", "promotion_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    actor_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    promotion_id: Mapped[int | None] = mapped_column(
        ForeignKey("promotions.id", ondelete="SET NULL")
    )
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    changes_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
