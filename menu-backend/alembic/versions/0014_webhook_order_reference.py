"""Associate processed payment webhook IDs with their order for safe replay reconciliation."""

from alembic import op
import sqlalchemy as sa

revision = "0014_webhook_order_reference"
down_revision = "0013_payment_financial_ledger"
branch_labels = None
depends_on = None
SCHEMA = "menu_backend"


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("payment_webhook_events", schema=SCHEMA)}
    if "order_id" not in columns:
        op.add_column("payment_webhook_events", sa.Column("order_id", sa.String(40), nullable=True), schema=SCHEMA)
    foreign_keys = {item["name"] for item in inspector.get_foreign_keys("payment_webhook_events", schema=SCHEMA)}
    if "fk_payment_webhook_events_order_id_orders" not in foreign_keys:
        op.create_foreign_key("fk_payment_webhook_events_order_id_orders", "payment_webhook_events", "orders", ["order_id"], ["id"], source_schema=SCHEMA, referent_schema=SCHEMA, ondelete="RESTRICT")
    indexes = {item["name"] for item in inspector.get_indexes("payment_webhook_events", schema=SCHEMA)}
    if "ix_menu_backend_payment_webhook_events_order_id" not in indexes:
        op.create_index("ix_menu_backend_payment_webhook_events_order_id", "payment_webhook_events", ["order_id"], schema=SCHEMA)


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    indexes = {item["name"] for item in inspector.get_indexes("payment_webhook_events", schema=SCHEMA)}
    if "ix_menu_backend_payment_webhook_events_order_id" in indexes:
        op.drop_index("ix_menu_backend_payment_webhook_events_order_id", table_name="payment_webhook_events", schema=SCHEMA)
    foreign_keys = {item["name"] for item in inspector.get_foreign_keys("payment_webhook_events", schema=SCHEMA)}
    if "fk_payment_webhook_events_order_id_orders" in foreign_keys:
        op.drop_constraint("fk_payment_webhook_events_order_id_orders", "payment_webhook_events", schema=SCHEMA, type_="foreignkey")
    columns = {column["name"] for column in inspector.get_columns("payment_webhook_events", schema=SCHEMA)}
    if "order_id" in columns:
        op.drop_column("payment_webhook_events", "order_id", schema=SCHEMA)
