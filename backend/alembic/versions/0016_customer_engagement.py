"""Add persistent restaurant favorites and verified reviews."""

from alembic import op
import sqlalchemy as sa

revision = "0016_customer_engagement"
down_revision = "0015_order_delivery_address"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_order_history_user_order",
        "order_history",
        ["user_id", "order_id"],
    )
    op.create_table(
        "restaurant_favorites",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("restaurant_subdomain", sa.String(length=255), nullable=False),
        sa.Column("restaurant_name", sa.String(length=255), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "restaurant_subdomain",
            name="uq_restaurant_favorites_user_subdomain",
        ),
    )
    op.create_index(
        "ix_restaurant_favorites_user_id",
        "restaurant_favorites",
        ["user_id"],
    )
    op.create_table(
        "restaurant_reviews",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.String(length=255), nullable=False),
        sa.Column("restaurant_subdomain", sa.String(length=255), nullable=False),
        sa.Column("rating", sa.Integer(), nullable=False),
        sa.Column("review_text", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "rating BETWEEN 1 AND 5",
            name="ck_restaurant_reviews_rating",
        ),
        sa.CheckConstraint(
            "length(trim(review_text)) BETWEEN 1 AND 1000",
            name="ck_restaurant_reviews_text_length",
        ),
        sa.ForeignKeyConstraint(
            ["user_id", "order_id"],
            ["order_history.user_id", "order_history.order_id"],
            ondelete="CASCADE",
            name="fk_restaurant_reviews_order_owner",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("order_id", name="uq_restaurant_reviews_order"),
    )
    op.create_index(
        "ix_restaurant_reviews_subdomain_created",
        "restaurant_reviews",
        ["restaurant_subdomain", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_restaurant_reviews_subdomain_created",
        table_name="restaurant_reviews",
    )
    op.drop_table("restaurant_reviews")
    op.drop_index(
        "ix_restaurant_favorites_user_id",
        table_name="restaurant_favorites",
    )
    op.drop_table("restaurant_favorites")
    op.drop_constraint(
        "uq_order_history_user_order",
        "order_history",
        type_="unique",
    )
