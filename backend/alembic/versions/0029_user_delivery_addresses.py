"""Persist authenticated customer saved delivery addresses."""

from alembic import op
import sqlalchemy as sa

revision = "0029_user_delivery_addresses"
down_revision = "0028_customer_ops"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_delivery_addresses",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("label", sa.String(length=40), nullable=False, server_default="Home"),
        sa.Column("recipient_name", sa.String(length=100), nullable=False),
        sa.Column("phone", sa.String(length=20), nullable=False),
        sa.Column("house_building", sa.String(length=100), nullable=False),
        sa.Column("street_locality", sa.String(length=200), nullable=False),
        sa.Column("landmark", sa.String(length=150)),
        sa.Column("city", sa.String(length=100), nullable=False),
        sa.Column("state", sa.String(length=100), nullable=False),
        sa.Column("postal_code", sa.String(length=6), nullable=False),
        sa.Column("delivery_instructions", sa.Text()),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("user_id", "label", name="uq_user_delivery_address_label"),
    )
    op.create_index(
        "ix_user_delivery_addresses_user_id",
        "user_delivery_addresses",
        ["user_id"],
    )
    op.create_index(
        "ix_user_delivery_addresses_postal_code",
        "user_delivery_addresses",
        ["postal_code"],
    )


def downgrade() -> None:
    op.drop_index("ix_user_delivery_addresses_postal_code", table_name="user_delivery_addresses")
    op.drop_index("ix_user_delivery_addresses_user_id", table_name="user_delivery_addresses")
    op.drop_table("user_delivery_addresses")
