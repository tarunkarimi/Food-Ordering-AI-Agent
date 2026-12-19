"""Persist coupon terms reserved for an idempotent checkout."""

from alembic import op
import sqlalchemy as sa

revision = "0019_promo_redemption_snapshot"
down_revision = "0018_loyalty_redemption"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "promotion_redemptions",
        sa.Column(
            "item_subtotal",
            sa.Numeric(12, 2),
            server_default="0",
            nullable=False,
        ),
    )
    op.add_column(
        "promotion_redemptions",
        sa.Column(
            "discount_amount",
            sa.Numeric(12, 2),
            server_default="0",
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_promotion_redemptions_item_subtotal_nonnegative",
        "promotion_redemptions",
        "item_subtotal >= 0",
    )
    op.create_check_constraint(
        "ck_promotion_redemptions_discount_nonnegative",
        "promotion_redemptions",
        "discount_amount >= 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_promotion_redemptions_discount_nonnegative",
        "promotion_redemptions",
        type_="check",
    )
    op.drop_constraint(
        "ck_promotion_redemptions_item_subtotal_nonnegative",
        "promotion_redemptions",
        type_="check",
    )
    op.drop_column("promotion_redemptions", "discount_amount")
    op.drop_column("promotion_redemptions", "item_subtotal")
