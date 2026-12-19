"""Add idempotent loyalty redemption reservations and order pricing fields."""

from alembic import op
import sqlalchemy as sa

revision = "0018_loyalty_redemption"
down_revision = "0017_offers_loyalty"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "order_history",
        sa.Column(
            "loyalty_discount_amount",
            sa.Numeric(12, 2),
            server_default="0",
            nullable=False,
        ),
    )
    op.add_column(
        "order_history",
        sa.Column(
            "loyalty_points_redeemed",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_order_history_loyalty_discount_nonnegative",
        "order_history",
        "loyalty_discount_amount >= 0",
    )
    op.create_check_constraint(
        "ck_order_history_loyalty_points_nonnegative",
        "order_history",
        "loyalty_points_redeemed >= 0",
    )

    op.create_table(
        "loyalty_redemption_reservations",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.String(length=255)),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("points", sa.Integer(), nullable=False),
        sa.Column("discount_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("eligible_subtotal", sa.Numeric(12, 2), nullable=False),
        sa.Column(
            "status",
            sa.String(length=16),
            server_default="reserved",
            nullable=False,
        ),
        sa.Column("reservation_expires_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("redeemed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('reserved', 'redeemed', 'released')",
            name="ck_loyalty_redemption_reservation_status",
        ),
        sa.CheckConstraint("points > 0", name="ck_loyalty_redemption_points_positive"),
        sa.CheckConstraint(
            "discount_amount > 0",
            name="ck_loyalty_redemption_discount_positive",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["user_id", "order_id"],
            ["order_history.user_id", "order_history.order_id"],
            ondelete="CASCADE",
            name="fk_loyalty_redemption_order_owner",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "idempotency_key",
            name="uq_loyalty_redemption_user_key",
        ),
        sa.UniqueConstraint("order_id", name="uq_loyalty_redemption_order"),
    )
    op.create_index(
        "ix_loyalty_redemption_user_status_expiry",
        "loyalty_redemption_reservations",
        ["user_id", "status", "reservation_expires_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_loyalty_redemption_user_status_expiry",
        table_name="loyalty_redemption_reservations",
    )
    op.drop_table("loyalty_redemption_reservations")
    op.drop_constraint(
        "ck_order_history_loyalty_points_nonnegative",
        "order_history",
        type_="check",
    )
    op.drop_constraint(
        "ck_order_history_loyalty_discount_nonnegative",
        "order_history",
        type_="check",
    )
    op.drop_column("order_history", "loyalty_points_redeemed")
    op.drop_column("order_history", "loyalty_discount_amount")
