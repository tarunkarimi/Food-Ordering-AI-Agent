"""Retain payment state in the authenticated order-history projection."""

from alembic import op
import sqlalchemy as sa

revision = "0027_order_payment_metadata"
down_revision = "0026_failed_delivery_lifecycle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("order_history", sa.Column("payment_method", sa.String(24), nullable=False, server_default="cash_on_delivery"))
    op.add_column("order_history", sa.Column("payment_status", sa.String(24), nullable=False, server_default="cod_due"))
    op.add_column("order_history", sa.Column("currency", sa.String(3), nullable=False, server_default="INR"))
    op.create_check_constraint("ck_order_history_payment_method", "order_history", "payment_method IN ('online','cash_on_delivery')")
    op.create_check_constraint("ck_order_history_payment_status", "order_history", "payment_status IN ('cod_due','pending','paid','failed','refunded','partially_refunded')")


def downgrade() -> None:
    op.drop_constraint("ck_order_history_payment_status", "order_history", type_="check")
    op.drop_constraint("ck_order_history_payment_method", "order_history", type_="check")
    op.drop_column("order_history", "currency")
    op.drop_column("order_history", "payment_status")
    op.drop_column("order_history", "payment_method")
