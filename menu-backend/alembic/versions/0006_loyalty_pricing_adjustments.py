"""Persist loyalty redemption amounts on menu orders."""

from alembic import op
import sqlalchemy as sa

revision = "0006_loyalty_pricing_adjustments"
down_revision = "0005_order_pricing_adjustments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "orders",
        sa.Column(
            "loyalty_discount_amount",
            sa.Numeric(12, 2),
            server_default="0",
            nullable=False,
        ),
        schema="menu_backend",
    )
    op.add_column(
        "orders",
        sa.Column(
            "loyalty_points_redeemed",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
        schema="menu_backend",
    )
    op.create_check_constraint(
        "ck_menu_order_loyalty_discount_nonnegative",
        "orders",
        "loyalty_discount_amount >= 0",
        schema="menu_backend",
    )
    op.create_check_constraint(
        "ck_menu_order_loyalty_points_nonnegative",
        "orders",
        "loyalty_points_redeemed >= 0",
        schema="menu_backend",
    )
    op.create_check_constraint(
        "ck_menu_order_combined_discount_lte_subtotal",
        "orders",
        "discount_amount + loyalty_discount_amount <= subtotal",
        schema="menu_backend",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_menu_order_combined_discount_lte_subtotal",
        "orders",
        schema="menu_backend",
    )
    op.drop_constraint(
        "ck_menu_order_loyalty_points_nonnegative",
        "orders",
        schema="menu_backend",
    )
    op.drop_constraint(
        "ck_menu_order_loyalty_discount_nonnegative",
        "orders",
        schema="menu_backend",
    )
    op.drop_column(
        "orders",
        "loyalty_points_redeemed",
        schema="menu_backend",
    )
    op.drop_column(
        "orders",
        "loyalty_discount_amount",
        schema="menu_backend",
    )
