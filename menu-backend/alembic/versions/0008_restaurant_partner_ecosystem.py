"""Add restaurant-partner management data without changing existing orders."""

from alembic import op
import sqlalchemy as sa

revision = "0008_partner_ecosystem"
down_revision = "0007_order_lifecycle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("restaurants", sa.Column("owner_user_id", sa.BigInteger()), schema="menu_backend")
    op.add_column("restaurants", sa.Column("contact_email", sa.String(320)), schema="menu_backend")
    op.add_column("restaurants", sa.Column("logo_url", sa.Text()), schema="menu_backend")
    op.add_column("restaurants", sa.Column("cover_image_url", sa.Text()), schema="menu_backend")
    op.add_column("restaurants", sa.Column("operational_status", sa.String(24), nullable=False, server_default="active"), schema="menu_backend")
    op.add_column("restaurants", sa.Column("verification_status", sa.String(24), nullable=False, server_default="approved"), schema="menu_backend")
    op.add_column("restaurants", sa.Column("accepting_orders", sa.Boolean(), nullable=False, server_default=sa.true()), schema="menu_backend")
    op.add_column("restaurants", sa.Column("temporary_closure_reason", sa.String(500)), schema="menu_backend")
    op.add_column("restaurants", sa.Column("operating_timezone", sa.String(64), nullable=False, server_default="Asia/Kolkata"), schema="menu_backend")
    op.create_check_constraint("ck_restaurant_operational_status", "restaurants", "operational_status IN ('onboarding','pending_review','active','suspended','closed')", schema="menu_backend")
    op.create_check_constraint("ck_restaurant_verification_status", "restaurants", "verification_status IN ('pending','approved','rejected')", schema="menu_backend")
    op.create_table(
        "restaurant_operating_hours",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("restaurant_subdomain", sa.String(255), sa.ForeignKey("menu_backend.restaurants.subdomain", ondelete="CASCADE"), nullable=False),
        sa.Column("day_of_week", sa.SmallInteger(), nullable=False),
        sa.Column("opens_at", sa.Time()),
        sa.Column("closes_at", sa.Time()),
        sa.Column("is_closed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.UniqueConstraint("restaurant_subdomain", "day_of_week", name="uq_restaurant_operating_hours_day"),
        sa.CheckConstraint("day_of_week BETWEEN 0 AND 6", name="ck_restaurant_hours_day"),
        sa.CheckConstraint("is_closed OR (opens_at IS NOT NULL AND closes_at IS NOT NULL AND opens_at < closes_at)", name="ck_restaurant_hours_range"),
        schema="menu_backend",
    )
    op.create_table(
        "restaurant_closures",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("restaurant_subdomain", sa.String(255), sa.ForeignKey("menu_backend.restaurants.subdomain", ondelete="CASCADE"), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.String(500)),
        sa.CheckConstraint("ends_at > starts_at", name="ck_restaurant_closure_range"),
        schema="menu_backend",
    )
    op.create_index("ix_restaurant_closures_window", "restaurant_closures", ["restaurant_subdomain", "starts_at", "ends_at"], schema="menu_backend")
    op.add_column("restaurant_categories", sa.Column("display_order", sa.Integer(), nullable=False, server_default="0"), schema="menu_backend")
    op.add_column("restaurant_categories", sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()), schema="menu_backend")
    op.add_column("menu_items", sa.Column("display_order", sa.Integer(), nullable=False, server_default="0"), schema="menu_backend")
    op.add_column("menu_items", sa.Column("is_featured", sa.Boolean(), nullable=False, server_default=sa.false()), schema="menu_backend")
    op.create_table(
        "inventory_items",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("restaurant_subdomain", sa.String(255), sa.ForeignKey("menu_backend.restaurants.subdomain", ondelete="CASCADE"), nullable=False),
        sa.Column("item_id", sa.String(255), sa.ForeignKey("menu_backend.menu_items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("track_inventory", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("stock_quantity", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("low_stock_threshold", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("restaurant_subdomain", "item_id", name="uq_inventory_restaurant_item"),
        sa.CheckConstraint("stock_quantity >= 0", name="ck_inventory_stock_nonnegative"),
        sa.CheckConstraint("low_stock_threshold >= 0", name="ck_inventory_threshold_nonnegative"),
        schema="menu_backend",
    )
    op.create_table(
        "inventory_adjustments",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("inventory_item_id", sa.Integer(), sa.ForeignKey("menu_backend.inventory_items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("delta", sa.Integer(), nullable=False),
        sa.Column("resulting_quantity", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(255), nullable=False),
        sa.Column("actor_user_id", sa.BigInteger()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("delta <> 0", name="ck_inventory_adjustment_nonzero"),
        sa.CheckConstraint("resulting_quantity >= 0", name="ck_inventory_adjustment_result_nonnegative"),
        schema="menu_backend",
    )
    op.create_index("ix_inventory_adjustments_item_created", "inventory_adjustments", ["inventory_item_id", "created_at"], schema="menu_backend")


def downgrade() -> None:
    op.drop_index("ix_inventory_adjustments_item_created", table_name="inventory_adjustments", schema="menu_backend")
    op.drop_table("inventory_adjustments", schema="menu_backend")
    op.drop_table("inventory_items", schema="menu_backend")
    op.drop_column("menu_items", "is_featured", schema="menu_backend")
    op.drop_column("menu_items", "display_order", schema="menu_backend")
    op.drop_column("restaurant_categories", "is_active", schema="menu_backend")
    op.drop_column("restaurant_categories", "display_order", schema="menu_backend")
    op.drop_index("ix_restaurant_closures_window", table_name="restaurant_closures", schema="menu_backend")
    op.drop_table("restaurant_closures", schema="menu_backend")
    op.drop_table("restaurant_operating_hours", schema="menu_backend")
    op.drop_constraint("ck_restaurant_verification_status", "restaurants", schema="menu_backend", type_="check")
    op.drop_constraint("ck_restaurant_operational_status", "restaurants", schema="menu_backend", type_="check")
    for name in ("operating_timezone", "temporary_closure_reason", "accepting_orders", "verification_status", "operational_status", "cover_image_url", "logo_url", "contact_email", "owner_user_id"):
        op.drop_column("restaurants", name, schema="menu_backend")
