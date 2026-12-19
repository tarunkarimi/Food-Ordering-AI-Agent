"""Add persistent promotion and loyalty foundations."""

from alembic import op
import sqlalchemy as sa

revision = "0017_offers_loyalty"
down_revision = "0016_customer_engagement"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "order_history",
        sa.Column("discount_amount", sa.Numeric(12, 2), server_default="0", nullable=False),
    )
    op.add_column(
        "order_history",
        sa.Column("final_total", sa.Numeric(12, 2), nullable=True),
    )
    op.add_column(
        "order_history",
        sa.Column("coupon_code", sa.String(length=64), nullable=True),
    )
    op.execute("UPDATE order_history SET final_total = subtotal WHERE final_total IS NULL")
    op.alter_column("order_history", "final_total", nullable=False, server_default="0")

    op.create_table(
        "promotions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("promotion_type", sa.String(length=24), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("min_order_value", sa.Numeric(12, 2), nullable=False),
        sa.Column("max_discount", sa.Numeric(12, 2)),
        sa.Column("owner_type", sa.String(length=16), nullable=False),
        sa.Column("restaurant_subdomain", sa.String(length=255)),
        sa.Column("starts_at", sa.DateTime(timezone=True)),
        sa.Column("ends_at", sa.DateTime(timezone=True)),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("max_redemptions", sa.Integer()),
        sa.Column("per_customer_limit", sa.Integer()),
        sa.Column("first_order_only", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "promotion_type IN ('percentage', 'flat', 'free_delivery')",
            name="ck_promotions_type",
        ),
        sa.CheckConstraint(
            "owner_type IN ('platform', 'restaurant')",
            name="ck_promotions_owner_type",
        ),
        sa.CheckConstraint(
            "(owner_type = 'platform' AND restaurant_subdomain IS NULL) OR "
            "(owner_type = 'restaurant' AND restaurant_subdomain IS NOT NULL)",
            name="ck_promotions_owner_scope",
        ),
        sa.CheckConstraint("amount >= 0", name="ck_promotions_amount_nonnegative"),
        sa.CheckConstraint(
            "promotion_type <> 'percentage' OR amount <= 100",
            name="ck_promotions_percentage_range",
        ),
        sa.CheckConstraint(
            "min_order_value >= 0",
            name="ck_promotions_minimum_nonnegative",
        ),
        sa.CheckConstraint(
            "max_discount IS NULL OR max_discount >= 0",
            name="ck_promotions_maximum_nonnegative",
        ),
        sa.CheckConstraint(
            "max_redemptions IS NULL OR max_redemptions > 0",
            name="ck_promotions_global_limit_positive",
        ),
        sa.CheckConstraint(
            "per_customer_limit IS NULL OR per_customer_limit > 0",
            name="ck_promotions_customer_limit_positive",
        ),
        sa.CheckConstraint(
            "ends_at IS NULL OR starts_at IS NULL OR ends_at > starts_at",
            name="ck_promotions_validity_range",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code", name="uq_promotions_code"),
    )
    op.create_index(
        "ix_promotions_active_window",
        "promotions",
        ["is_active", "starts_at", "ends_at"],
    )

    op.create_table(
        "promotion_redemptions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("promotion_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.String(length=255)),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="reserved", nullable=False),
        sa.Column("reservation_expires_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("redeemed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('reserved', 'redeemed', 'released')",
            name="ck_promotion_redemptions_status",
        ),
        sa.ForeignKeyConstraint(
            ["promotion_id"], ["promotions.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["user_id", "order_id"],
            ["order_history.user_id", "order_history.order_id"],
            ondelete="CASCADE",
            name="fk_promotion_redemption_order_owner",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "promotion_id",
            "user_id",
            "idempotency_key",
            name="uq_promotion_redemption_user_key",
        ),
        sa.UniqueConstraint("order_id", name="uq_promotion_redemption_order"),
    )
    op.create_index(
        "ix_promotion_redemptions_promotion_status",
        "promotion_redemptions",
        ["promotion_id", "status"],
    )
    op.create_index(
        "ix_promotion_redemptions_user_status",
        "promotion_redemptions",
        ["user_id", "status"],
    )

    op.create_table(
        "loyalty_configuration",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("earning_points_per_currency", sa.Numeric(12, 4), nullable=False),
        sa.Column("redemption_currency_per_point", sa.Numeric(12, 4), nullable=False),
        sa.Column("minimum_redemption_points", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_redemption_points_per_order", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_redemption_percent", sa.Numeric(5, 2), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_loyalty_configuration_singleton"),
        sa.CheckConstraint(
            "earning_points_per_currency >= 0",
            name="ck_loyalty_earning_ratio_nonnegative",
        ),
        sa.CheckConstraint(
            "redemption_currency_per_point >= 0",
            name="ck_loyalty_redemption_ratio_nonnegative",
        ),
        sa.CheckConstraint(
            "minimum_redemption_points >= 0",
            name="ck_loyalty_minimum_points_nonnegative",
        ),
        sa.CheckConstraint(
            "max_redemption_points_per_order >= 0",
            name="ck_loyalty_maximum_points_nonnegative",
        ),
        sa.CheckConstraint(
            "max_redemption_percent BETWEEN 0 AND 100",
            name="ck_loyalty_maximum_percent_range",
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "loyalty_transactions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.String(length=255)),
        sa.Column("reference_key", sa.String(length=160), nullable=False),
        sa.Column("transaction_type", sa.String(length=16), nullable=False),
        sa.Column("points", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="posted", nullable=False),
        sa.Column("eligible_spend", sa.Numeric(12, 2)),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "transaction_type IN ('earn', 'redeem', 'reversal', 'adjustment')",
            name="ck_loyalty_transaction_type",
        ),
        sa.CheckConstraint(
            "status IN ('posted', 'reserved', 'released')",
            name="ck_loyalty_transaction_status",
        ),
        sa.CheckConstraint("points <> 0", name="ck_loyalty_transaction_nonzero"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["user_id", "order_id"],
            ["order_history.user_id", "order_history.order_id"],
            ondelete="CASCADE",
            name="fk_loyalty_transaction_order_owner",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "reference_key",
            name="uq_loyalty_transaction_user_reference",
        ),
    )
    op.create_index(
        "ix_loyalty_transactions_user_created",
        "loyalty_transactions",
        ["user_id", "created_at"],
    )
    op.create_index(
        "ix_loyalty_transactions_order",
        "loyalty_transactions",
        ["order_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_loyalty_transactions_order", table_name="loyalty_transactions")
    op.drop_index("ix_loyalty_transactions_user_created", table_name="loyalty_transactions")
    op.drop_table("loyalty_transactions")
    op.drop_table("loyalty_configuration")
    op.drop_index("ix_promotion_redemptions_user_status", table_name="promotion_redemptions")
    op.drop_index("ix_promotion_redemptions_promotion_status", table_name="promotion_redemptions")
    op.drop_table("promotion_redemptions")
    op.drop_index("ix_promotions_active_window", table_name="promotions")
    op.drop_table("promotions")
    op.drop_column("order_history", "coupon_code")
    op.drop_column("order_history", "final_total")
    op.drop_column("order_history", "discount_amount")
