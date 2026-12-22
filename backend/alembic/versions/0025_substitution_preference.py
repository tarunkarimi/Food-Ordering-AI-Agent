"""Persist the customer's grocery substitution preference."""

from alembic import op
import sqlalchemy as sa


revision = "0025_substitution_preference"
down_revision = "0024_delivery_ops"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "order_history",
        sa.Column("substitution_preference", sa.String(24), nullable=False, server_default="ask_customer"),
    )
    op.create_check_constraint(
        "ck_order_history_substitution_preference",
        "order_history",
        "substitution_preference IN ('allow','ask_customer','reject')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_order_history_substitution_preference", "order_history", type_="check")
    op.drop_column("order_history", "substitution_preference")
