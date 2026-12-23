"""Persist verified payments, refunds, ledger entries, and settlements."""

from alembic import op
import sqlalchemy as sa

revision = "0013_payment_financial_ledger"
down_revision = "0012_failed_delivery"
branch_labels = None
depends_on = None
SCHEMA = "menu_backend"


def upgrade() -> None:
    op.add_column("orders", sa.Column("payment_method", sa.String(24), nullable=False, server_default="cash_on_delivery"), schema=SCHEMA)
    op.add_column("orders", sa.Column("payment_status", sa.String(24), nullable=False, server_default="cod_due"), schema=SCHEMA)
    op.add_column("orders", sa.Column("commission_rate", sa.Numeric(7, 4), nullable=False, server_default="0"), schema=SCHEMA)
    op.add_column("orders", sa.Column("currency", sa.String(3), nullable=False, server_default="INR"), schema=SCHEMA)
    op.drop_constraint("ck_menu_order_status", "orders", schema=SCHEMA, type_="check")
    op.create_check_constraint("ck_menu_order_status", "orders", "status IN ('confirmed','preparing','ready_for_pickup','assigned_to_delivery','delivery_accepted','picked_up','out_for_delivery','delivered','failed_delivery','rejected','cancelled','payment_pending')", schema=SCHEMA)
    op.create_check_constraint("ck_menu_order_payment_status", "orders", "payment_status IN ('cod_due','pending','paid','failed','refunded','partially_refunded')", schema=SCHEMA)

    op.create_table("payment_attempts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("order_id", sa.String(40), sa.ForeignKey(f"{SCHEMA}.orders.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("customer_user_id", sa.String(128), nullable=False),
        sa.Column("provider", sa.String(24), nullable=False),
        sa.Column("provider_order_id", sa.String(128), nullable=False),
        sa.Column("provider_payment_id", sa.String(128)),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="INR"),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("order_id", "idempotency_key", name="uq_payment_attempt_order_key"),
        sa.UniqueConstraint("provider_order_id", name="uq_payment_attempt_provider_order"),
        sa.UniqueConstraint("provider_payment_id", name="uq_payment_attempt_provider_payment"),
        sa.CheckConstraint("amount > 0", name="ck_payment_attempt_amount_positive"),
        sa.CheckConstraint("status IN ('pending','processing','captured','failed','cancelled','expired')", name="ck_payment_attempt_status"),
        schema=SCHEMA,
    )
    op.create_index("ix_menu_backend_payment_attempts_order_id", "payment_attempts", ["order_id"], schema=SCHEMA)
    op.create_index("ix_menu_backend_payment_attempts_customer_user_id", "payment_attempts", ["customer_user_id"], schema=SCHEMA)

    op.create_table("payment_webhook_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("provider", sa.String(24), nullable=False),
        sa.Column("provider_event_id", sa.String(128), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="processed"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("provider", "provider_event_id", name="uq_payment_webhook_provider_event"),
        schema=SCHEMA,
    )

    op.create_table("payment_refunds",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("order_id", sa.String(40), sa.ForeignKey(f"{SCHEMA}.orders.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("payment_attempt_id", sa.Integer(), sa.ForeignKey(f"{SCHEMA}.payment_attempts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("provider_refund_id", sa.String(128)),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="INR"),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("reason", sa.String(255), nullable=False),
        sa.Column("actor_user_id", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("idempotency_key", name="uq_payment_refund_idempotency_key"),
        sa.UniqueConstraint("provider_refund_id", name="uq_payment_refund_provider_id"),
        sa.CheckConstraint("amount > 0", name="ck_payment_refund_amount_positive"),
        sa.CheckConstraint("status IN ('pending','processing','succeeded','failed')", name="ck_payment_refund_status"),
        schema=SCHEMA,
    )
    op.create_index("ix_menu_backend_payment_refunds_order_id", "payment_refunds", ["order_id"], schema=SCHEMA)

    op.create_table("financial_settlements",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("recipient_type", sa.String(24), nullable=False),
        sa.Column("recipient_id", sa.String(128), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="INR"),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("transaction_reference", sa.String(128)),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("idempotency_key", name="uq_financial_settlement_idempotency_key"),
        sa.UniqueConstraint("transaction_reference", name="uq_financial_settlement_transaction_reference"),
        sa.CheckConstraint("amount > 0", name="ck_financial_settlement_amount_positive"),
        sa.CheckConstraint("status IN ('pending','paid','failed')", name="ck_financial_settlement_status"),
        sa.CheckConstraint("recipient_type IN ('restaurant','delivery_partner')", name="ck_financial_settlement_recipient_type"),
        schema=SCHEMA,
    )

    op.create_table("financial_ledger_entries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("order_id", sa.String(40), sa.ForeignKey(f"{SCHEMA}.orders.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("recipient_type", sa.String(24), nullable=False),
        sa.Column("recipient_id", sa.String(128), nullable=False),
        sa.Column("entry_type", sa.String(32), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="INR"),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("settlement_id", sa.Integer(), sa.ForeignKey(f"{SCHEMA}.financial_settlements.id", ondelete="RESTRICT")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("idempotency_key", name="uq_financial_ledger_idempotency_key"),
        sa.CheckConstraint("entry_type IN ('capture','platform_commission','restaurant_earning','delivery_earning','refund','adjustment')", name="ck_financial_ledger_entry_type"),
        sa.CheckConstraint("recipient_type IN ('platform','restaurant','delivery_partner','customer')", name="ck_financial_ledger_recipient_type"),
        schema=SCHEMA,
    )
    op.create_index("ix_menu_backend_financial_ledger_entries_order_id", "financial_ledger_entries", ["order_id"], schema=SCHEMA)

    op.create_table("financial_settlement_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("settlement_id", sa.Integer(), sa.ForeignKey(f"{SCHEMA}.financial_settlements.id", ondelete="CASCADE"), nullable=False),
        sa.Column("ledger_entry_id", sa.Integer(), sa.ForeignKey(f"{SCHEMA}.financial_ledger_entries.id", ondelete="RESTRICT"), nullable=False),
        sa.UniqueConstraint("ledger_entry_id", name="uq_financial_settlement_item_ledger_entry"),
        schema=SCHEMA,
    )
    op.create_index("ix_menu_backend_financial_settlement_items_settlement_id", "financial_settlement_items", ["settlement_id"], schema=SCHEMA)


def downgrade() -> None:
    op.drop_table("financial_settlement_items", schema=SCHEMA)
    op.drop_index("ix_menu_backend_financial_ledger_entries_order_id", table_name="financial_ledger_entries", schema=SCHEMA)
    op.drop_table("financial_ledger_entries", schema=SCHEMA)
    op.drop_table("financial_settlements", schema=SCHEMA)
    op.drop_index("ix_menu_backend_payment_refunds_order_id", table_name="payment_refunds", schema=SCHEMA)
    op.drop_table("payment_refunds", schema=SCHEMA)
    op.drop_index("ix_menu_backend_payment_attempts_customer_user_id", table_name="payment_attempts", schema=SCHEMA)
    op.drop_index("ix_menu_backend_payment_attempts_order_id", table_name="payment_attempts", schema=SCHEMA)
    op.drop_table("payment_webhook_events", schema=SCHEMA)
    op.drop_table("payment_attempts", schema=SCHEMA)
    op.drop_constraint("ck_menu_order_payment_status", "orders", schema=SCHEMA, type_="check")
    op.drop_constraint("ck_menu_order_status", "orders", schema=SCHEMA, type_="check")
    op.create_check_constraint("ck_menu_order_status", "orders", "status IN ('confirmed','preparing','ready_for_pickup','assigned_to_delivery','delivery_accepted','picked_up','out_for_delivery','delivered','failed_delivery','rejected','cancelled')", schema=SCHEMA)
    op.drop_column("orders", "currency", schema=SCHEMA)
    op.drop_column("orders", "commission_rate", schema=SCHEMA)
    op.drop_column("orders", "payment_status", schema=SCHEMA)
    op.drop_column("orders", "payment_method", schema=SCHEMA)
