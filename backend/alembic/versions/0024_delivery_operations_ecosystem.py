"""Persist delivery partner operations, zones, tracking and proof of delivery."""

from alembic import op
import sqlalchemy as sa

revision = "0024_delivery_ops"
down_revision = "0023_restaurant_partner_roles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "delivery_partner_profiles",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("phone", sa.String(32)), sa.Column("vehicle_type", sa.String(32)),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("is_online", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("verification_note", sa.String(500)), sa.Column("verified_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('pending','approved','suspended','deactivated')", name="ck_delivery_partner_profile_status"),
    )
    op.create_index("ix_delivery_partner_profiles_status_online", "delivery_partner_profiles", ["status", "is_online"])
    op.create_table(
        "delivery_zones",
        sa.Column("id", sa.Integer(), primary_key=True), sa.Column("name", sa.String(120), nullable=False),
        sa.Column("postal_codes", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("name", name="uq_delivery_zones_name"),
    )
    op.create_table(
        "delivery_partner_zones",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("delivery_partner_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("zone_id", sa.Integer(), sa.ForeignKey("delivery_zones.id", ondelete="CASCADE"), nullable=False),
        sa.UniqueConstraint("delivery_partner_user_id", "zone_id", name="uq_delivery_partner_zone"),
    )
    op.create_table(
        "delivery_locations",
        sa.Column("id", sa.Integer(), primary_key=True), sa.Column("order_id", sa.String(255), nullable=False),
        sa.Column("delivery_partner_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("latitude", sa.Numeric(9, 6), nullable=False), sa.Column("longitude", sa.Numeric(9, 6), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_delivery_locations_order_recorded", "delivery_locations", ["order_id", "recorded_at"])
    op.create_table(
        "delivery_proofs",
        sa.Column("id", sa.Integer(), primary_key=True), sa.Column("order_id", sa.String(255), nullable=False),
        sa.Column("otp_hash", sa.String(128), nullable=False), sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("verified_at", sa.DateTime(timezone=True)), sa.Column("failed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("order_id", name="uq_delivery_proofs_order"),
    )


def downgrade() -> None:
    op.drop_table("delivery_proofs")
    op.drop_index("ix_delivery_locations_order_recorded", table_name="delivery_locations")
    op.drop_table("delivery_locations")
    op.drop_table("delivery_partner_zones")
    op.drop_index("ix_delivery_partner_profiles_status_online", table_name="delivery_partner_profiles")
    op.drop_table("delivery_zones")
    op.drop_table("delivery_partner_profiles")
