"""Persist customer notifications, delivery attempts and support requests."""

from alembic import op
import sqlalchemy as sa

revision = "0028_customer_ops"
down_revision = "0027_order_payment_metadata"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "notification_preferences",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("in_app_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("email_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("sms_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "customer_notifications",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("order_id", sa.String(255)),
        sa.Column("event_key", sa.String(180), nullable=False),
        sa.Column("event_type", sa.String(48), nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("body", sa.String(500), nullable=False),
        sa.Column("critical", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("read_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("user_id", "event_key", name="uq_customer_notification_event"),
    )
    op.create_index("ix_customer_notifications_inbox", "customer_notifications", ["user_id", "created_at"])
    op.create_index("ix_customer_notifications_order", "customer_notifications", ["order_id", "created_at"])
    op.create_table(
        "notification_deliveries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("notification_id", sa.String(36), sa.ForeignKey("customer_notifications.id", ondelete="CASCADE"), nullable=False),
        sa.Column("channel", sa.String(12), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("processing_token", sa.String(36)),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.String(80)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("notification_id", "channel", name="uq_notification_delivery_channel"),
        sa.CheckConstraint("channel IN ('email','sms')", name="ck_notification_delivery_channel"),
        sa.CheckConstraint("status IN ('pending','processing','sent','failed','skipped')", name="ck_notification_delivery_status"),
    )
    op.create_index("ix_notification_deliveries_dispatch", "notification_deliveries", ["status", "next_attempt_at"])
    op.create_table(
        "customer_support_requests",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("order_id", sa.String(255)),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("subject", sa.String(160), nullable=False),
        sa.Column("description", sa.String(3000), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        sa.Column("resolution_notes", sa.String(2000)),
        sa.Column("resolved_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("category IN ('order_status','payment_refund','delivery','product_quality','substitution','other')", name="ck_support_category"),
        sa.CheckConstraint("status IN ('open','in_review','resolved','closed')", name="ck_support_status"),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_support_request_user_key"),
    )
    op.create_index("ix_support_user_created", "customer_support_requests", ["user_id", "created_at"])
    op.create_index("ix_support_status_created", "customer_support_requests", ["status", "created_at"])
    op.create_table(
        "customer_support_audit",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("support_request_id", sa.String(36), sa.ForeignKey("customer_support_requests.id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("actor_role", sa.String(24), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("from_status", sa.String(16)),
        sa.Column("to_status", sa.String(16)),
        sa.Column("note", sa.String(2000)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_support_audit_request_created", "customer_support_audit", ["support_request_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_support_audit_request_created", table_name="customer_support_audit")
    op.drop_table("customer_support_audit")
    op.drop_index("ix_support_status_created", table_name="customer_support_requests")
    op.drop_index("ix_support_user_created", table_name="customer_support_requests")
    op.drop_table("customer_support_requests")
    op.drop_index("ix_notification_deliveries_dispatch", table_name="notification_deliveries")
    op.drop_table("notification_deliveries")
    op.drop_index("ix_customer_notifications_order", table_name="customer_notifications")
    op.drop_index("ix_customer_notifications_inbox", table_name="customer_notifications")
    op.drop_table("customer_notifications")
    op.drop_table("notification_preferences")
