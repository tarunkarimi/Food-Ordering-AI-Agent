"""Persist coupon adjustments on menu orders."""

from alembic import op
import sqlalchemy as sa

revision = "0005_order_pricing_adjustments"
down_revision = "0004_order_delivery_address"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "orders",
        sa.Column("discount_amount", sa.Numeric(12, 2), server_default="0", nullable=False),
        schema="menu_backend",
    )
    op.add_column(
        "orders",
        sa.Column("final_total", sa.Numeric(12, 2), nullable=True),
        schema="menu_backend",
    )
    op.add_column(
        "orders",
        sa.Column("coupon_code", sa.String(length=64), nullable=True),
        schema="menu_backend",
    )
    op.execute(
        "UPDATE menu_backend.orders SET final_total = subtotal WHERE final_total IS NULL"
    )
    op.alter_column(
        "orders",
        "final_total",
        existing_type=sa.Numeric(12, 2),
        nullable=False,
        server_default="0",
        schema="menu_backend",
    )
    op.create_check_constraint(
        "ck_menu_order_discount_nonnegative",
        "orders",
        "discount_amount >= 0",
        schema="menu_backend",
    )
    op.create_check_constraint(
        "ck_menu_order_discount_lte_subtotal",
        "orders",
        "discount_amount <= subtotal",
        schema="menu_backend",
    )
    op.create_check_constraint(
        "ck_menu_order_final_total_nonnegative",
        "orders",
        "final_total >= 0",
        schema="menu_backend",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_menu_order_final_total_nonnegative", "orders", schema="menu_backend"
    )
    op.drop_constraint(
        "ck_menu_order_discount_lte_subtotal", "orders", schema="menu_backend"
    )
    op.drop_constraint(
        "ck_menu_order_discount_nonnegative", "orders", schema="menu_backend"
    )
    op.drop_column("orders", "coupon_code", schema="menu_backend")
    op.drop_column("orders", "final_total", schema="menu_backend")
    op.drop_column("orders", "discount_amount", schema="menu_backend")
