"""Extend the normalized catalog for grocery and convenience businesses.

The existing restaurant catalog and order tables remain compatible.  Grocery
products use the same menu_items rows, with business_type and product metadata
making the distinction explicit rather than duplicating the catalog service.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0009_quick_commerce_catalog"
down_revision = "0008_partner_ecosystem"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "restaurants",
        sa.Column("business_type", sa.String(24), nullable=False, server_default="restaurant"),
        schema="menu_backend",
    )
    op.create_check_constraint(
        "ck_restaurant_business_type",
        "restaurants",
        "business_type IN ('restaurant','grocery','supermarket','convenience')",
        schema="menu_backend",
    )
    op.add_column(
        "restaurant_categories",
        sa.Column("parent_id", sa.Integer(), sa.ForeignKey("menu_backend.restaurant_categories.id", ondelete="RESTRICT")),
        schema="menu_backend",
    )
    op.create_index(
        "ix_menu_categories_parent",
        "restaurant_categories",
        ["restaurant_subdomain", "parent_id"],
        schema="menu_backend",
    )
    op.create_table(
        "brands",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("restaurant_subdomain", sa.String(255), sa.ForeignKey("menu_backend.restaurants.subdomain", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("image_url", sa.Text()),
        sa.UniqueConstraint("restaurant_subdomain", "name", name="uq_menu_brand_restaurant_name"),
        schema="menu_backend",
    )
    op.add_column(
        "menu_items",
        sa.Column("brand_id", sa.Integer(), sa.ForeignKey("menu_backend.brands.id", ondelete="SET NULL")),
        schema="menu_backend",
    )
    op.add_column("menu_items", sa.Column("unit_label", sa.String(40)), schema="menu_backend")
    op.add_column("menu_items", sa.Column("unit_quantity", sa.Numeric(12, 3)), schema="menu_backend")
    op.add_column(
        "menu_items",
        sa.Column("substitution_policy", sa.String(24), nullable=False, server_default="ask_customer"),
        schema="menu_backend",
    )
    op.create_check_constraint(
        "ck_menu_item_substitution_policy",
        "menu_items",
        "substitution_policy IN ('allow_any','ask_customer','reject')",
        schema="menu_backend",
    )
    op.create_table(
        "product_variants",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("restaurant_subdomain", sa.String(255), sa.ForeignKey("menu_backend.restaurants.subdomain", ondelete="CASCADE"), nullable=False),
        sa.Column("item_id", sa.String(255), sa.ForeignKey("menu_backend.menu_items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("sku", sa.String(120)),
        sa.Column("price", sa.Numeric(12, 2), nullable=False),
        sa.Column("attributes", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("is_available", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.UniqueConstraint("restaurant_subdomain", "item_id", "name", name="uq_product_variant_name"),
        sa.CheckConstraint("price >= 0", name="ck_product_variant_price_nonnegative"),
        schema="menu_backend",
    )
    op.create_index("ix_product_variants_item", "product_variants", ["restaurant_subdomain", "item_id"], schema="menu_backend")
    op.add_column("orders", sa.Column("substitution_preference", sa.String(24), nullable=False, server_default="ask_customer"), schema="menu_backend")
    op.add_column("orders", sa.Column("substitution_notes", sa.String(500)), schema="menu_backend")
    op.create_check_constraint(
        "ck_menu_order_substitution_preference",
        "orders",
        "substitution_preference IN ('allow','ask_customer','reject')",
        schema="menu_backend",
    )


def downgrade() -> None:
    op.drop_constraint("ck_menu_order_substitution_preference", "orders", schema="menu_backend", type_="check")
    op.drop_column("orders", "substitution_notes", schema="menu_backend")
    op.drop_column("orders", "substitution_preference", schema="menu_backend")
    op.drop_index("ix_product_variants_item", table_name="product_variants", schema="menu_backend")
    op.drop_table("product_variants", schema="menu_backend")
    op.drop_constraint("ck_menu_item_substitution_policy", "menu_items", schema="menu_backend", type_="check")
    for name in ("substitution_policy", "unit_quantity", "unit_label", "brand_id"):
        op.drop_column("menu_items", name, schema="menu_backend")
    op.drop_table("brands", schema="menu_backend")
    op.drop_index("ix_menu_categories_parent", table_name="restaurant_categories", schema="menu_backend")
    op.drop_column("restaurant_categories", "parent_id", schema="menu_backend")
    op.drop_constraint("ck_restaurant_business_type", "restaurants", schema="menu_backend", type_="check")
    op.drop_column("restaurants", "business_type", schema="menu_backend")
