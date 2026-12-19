"""Prevent coupon snapshots from exceeding their reserved subtotal."""

from alembic import op

revision = "0020_promo_discount_cap"
down_revision = "0019_promo_redemption_snapshot"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_check_constraint(
        "ck_promotion_redemptions_discount_lte_subtotal",
        "promotion_redemptions",
        "discount_amount <= item_subtotal",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_promotion_redemptions_discount_lte_subtotal",
        "promotion_redemptions",
        type_="check",
    )
