"""Add normalized city, restaurant, category, menu-item, and image records.

The JSON catalog remains in place as a compatibility snapshot. This migration
copies its current contents into normalized tables and does not touch orders.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003_multi_restaurant_catalog"
down_revision = "0002_restaurant_catalogs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "cities",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("slug", sa.String(120), nullable=False, unique=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("state", sa.String(160), nullable=False),
        sa.Column("country", sa.String(100), nullable=False),
        schema="menu_backend",
    )
    op.create_table(
        "restaurants",
        sa.Column("subdomain", sa.String(255), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("cuisine_types", postgresql.ARRAY(sa.String(80)), nullable=False, server_default="{}"),
        sa.Column("address", sa.Text()),
        sa.Column("locality", sa.String(180)),
        sa.Column("city_id", sa.Integer(), sa.ForeignKey("menu_backend.cities.id", ondelete="RESTRICT")),
        sa.Column("postal_code", sa.String(20)),
        sa.Column("latitude", sa.Numeric(9, 6)),
        sa.Column("longitude", sa.Numeric(9, 6)),
        sa.Column("phone", sa.String(40)),
        sa.Column("opening_hours", postgresql.JSONB(astext_type=sa.Text())),
        sa.Column("average_rating", sa.Numeric(2, 1)),
        sa.Column("delivery_estimate_minutes", sa.Integer()),
        sa.Column("minimum_order_value", sa.Numeric(12, 2)),
        sa.Column("delivery_available", sa.Boolean()),
        sa.Column("source_url", sa.Text()),
        sa.Column("coordinate_source_url", sa.Text()),
        sa.Column("verified_at", sa.Date()),
        sa.Column("listing_type", sa.String(32), nullable=False, server_default="demo"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("latitude IS NULL OR latitude BETWEEN -90 AND 90", name="ck_restaurant_latitude_range"),
        sa.CheckConstraint("longitude IS NULL OR longitude BETWEEN -180 AND 180", name="ck_restaurant_longitude_range"),
        sa.CheckConstraint("average_rating IS NULL OR average_rating BETWEEN 0 AND 5", name="ck_restaurant_rating_range"),
        sa.CheckConstraint("delivery_estimate_minutes IS NULL OR delivery_estimate_minutes > 0", name="ck_restaurant_delivery_eta_positive"),
        sa.CheckConstraint("minimum_order_value IS NULL OR minimum_order_value >= 0", name="ck_restaurant_minimum_nonnegative"),
        sa.CheckConstraint("listing_type IN ('demo', 'local_fixture')", name="ck_restaurant_listing_type"),
        schema="menu_backend",
    )
    op.create_index("ix_menu_restaurants_city_locality", "restaurants", ["city_id", "locality"], schema="menu_backend")
    op.create_table(
        "restaurant_categories",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("restaurant_subdomain", sa.String(255), sa.ForeignKey("menu_backend.restaurants.subdomain", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.UniqueConstraint("restaurant_subdomain", "name", name="uq_menu_restaurant_category_name"),
        schema="menu_backend",
    )
    op.create_table(
        "menu_items",
        sa.Column("id", sa.String(255), primary_key=True),
        sa.Column("restaurant_subdomain", sa.String(255), sa.ForeignKey("menu_backend.restaurants.subdomain", ondelete="CASCADE"), nullable=False),
        sa.Column("category_id", sa.Integer(), sa.ForeignKey("menu_backend.restaurant_categories.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("price", sa.Numeric(12, 2), nullable=False),
        sa.Column("is_available", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_vegetarian", sa.Boolean()),
        sa.Column("dietary_tags", postgresql.ARRAY(sa.String(80)), nullable=False, server_default="{}"),
        sa.Column("image_url", sa.Text()),
        sa.Column("attributes", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.UniqueConstraint("restaurant_subdomain", "id", name="uq_menu_item_restaurant_id"),
        schema="menu_backend",
    )
    op.create_index("ix_menu_items_restaurant_category", "menu_items", ["restaurant_subdomain", "category_id"], schema="menu_backend")
    op.create_index("ix_menu_items_title", "menu_items", ["title"], schema="menu_backend")
    op.create_table(
        "image_assets",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("asset_url", sa.Text(), nullable=False, unique=True),
        sa.Column("content_sha256", sa.String(64), nullable=False, unique=True),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("license_name", sa.String(180), nullable=False),
        sa.Column("alt_text", sa.String(500), nullable=False),
        sa.Column("image_type", sa.String(20), nullable=False),
        sa.Column("verification_status", sa.String(24), nullable=False),
        sa.Column("dish_item_id", sa.String(255), sa.ForeignKey("menu_backend.menu_items.id", ondelete="CASCADE"), unique=True),
        sa.Column("restaurant_subdomain", sa.String(255), sa.ForeignKey("menu_backend.restaurants.subdomain", ondelete="CASCADE")),
        sa.CheckConstraint("image_type IN ('dish', 'restaurant_logo', 'restaurant_cover')", name="ck_image_asset_type"),
        sa.CheckConstraint("verification_status IN ('verified', 'pending')", name="ck_image_asset_verification"),
        sa.CheckConstraint("image_type <> 'dish' OR dish_item_id IS NOT NULL", name="ck_dish_asset_has_item"),
        sa.CheckConstraint("image_type = 'dish' OR restaurant_subdomain IS NOT NULL", name="ck_restaurant_asset_has_restaurant"),
        schema="menu_backend",
    )
    op.add_column("restaurants", sa.Column("logo_asset_id", sa.Integer(), sa.ForeignKey("menu_backend.image_assets.id", ondelete="SET NULL")), schema="menu_backend")
    op.add_column("restaurants", sa.Column("cover_asset_id", sa.Integer(), sa.ForeignKey("menu_backend.image_assets.id", ondelete="SET NULL")), schema="menu_backend")

    connection = op.get_bind()
    connection.execute(sa.text(
        "INSERT INTO menu_backend.cities (slug, name, state, country) "
        "VALUES ('hyderabad-telangana-in', 'Hyderabad', 'Telangana', 'India')"
    ))
    catalogs = connection.execute(sa.text(
        "SELECT subdomain, restaurant_name, catalog_json FROM menu_backend.restaurant_catalogs"
    )).mappings().all()
    for catalog in catalogs:
        connection.execute(sa.text(
            "INSERT INTO menu_backend.restaurants (subdomain, name, listing_type) "
            "VALUES (:slug, :name, 'local_fixture')"
        ), {"slug": catalog["subdomain"], "name": catalog["restaurant_name"]})
        payload = catalog["catalog_json"]
        items = payload.get("items", []) if isinstance(payload, dict) else []
        for item in items:
            category = (item.get("category") or "Uncategorized").strip() or "Uncategorized"
            category_id = connection.execute(sa.text(
                "INSERT INTO menu_backend.restaurant_categories (restaurant_subdomain, name) "
                "VALUES (:slug, :name) ON CONFLICT (restaurant_subdomain, name) "
                "DO UPDATE SET name = EXCLUDED.name RETURNING id"
            ), {"slug": catalog["subdomain"], "name": category}).scalar_one()
            connection.execute(sa.text(
                "INSERT INTO menu_backend.menu_items "
                "(id, restaurant_subdomain, category_id, title, description, price, is_available, is_vegetarian, attributes) "
                "VALUES (:id, :slug, :category_id, :title, :description, :price, :available, :vegetarian, CAST(:attributes AS jsonb))"
            ), {
                "id": str(item["id"]), "slug": catalog["subdomain"], "category_id": category_id,
                "title": item["title"], "description": item.get("description"),
                "price": item.get("base_price", 0), "available": item.get("available", True),
                "vegetarian": item.get("is_vegetarian"),
                "attributes": __import__("json").dumps(item),
            })

    licensed_assets = [
        ("item-001", "/images/food/chicken-biryani.jpg", "bbba1ca70cadd83657cb3cf36d287f09354575c339f04831a21045a42204a7f3", "https://www.pexels.com/photo/delicious-indian-chicken-biryani-with-spicy-curry-28674660/", "Chicken biryani", "Kunal Lakhotia"),
        ("item-002", "/images/food/paneer-butter-masala.jpg", "94cd00305e2201e0cacebe968f9d76ba91a63a58dc2cea3bcc7dcbd6e3a35f1a", "https://www.pexels.com/photo/creamy-dish-in-white-ceramic-plate-11188417/", "Paneer butter masala", "Harish .P"),
        ("item-003", "/images/food/masala-dosa.jpg", "ff2e34b91ee1714415555d1b3f8cd3596ce89786162c9ec9ef379b7ceb03d8ba", "https://www.pexels.com/photo/close-up-of-food-12392915/", "Masala dosa", "Saveurs Secretes"),
        ("item-004", "/images/food/veg-fried-rice.jpg", "d298d687bce1f0bf6a7e730ea430e49d2c65fb37483546f0de5f7b2676956e49", "https://www.pexels.com/photo/delicious-plate-of-vegetable-fried-rice-garnished-36293910/", "Vegetable fried rice", "Sóc Năng Động"),
        ("item-005", "/images/food/chicken-65.jpg", "0b5c319ab9abe96c112def2dbc257d6b98b5e04a5e72dccfeb5e70ddab9d9400", "https://www.pexels.com/photo/spicy-crispy-chicken-dish-with-herbs-and-chili-33869805/", "Chicken 65", "kemas prima"),
    ]
    for dish_id, asset_url, digest, source, alt_text, photographer in licensed_assets:
        exists = connection.execute(sa.text(
            "SELECT EXISTS (SELECT 1 FROM menu_backend.menu_items WHERE id = :dish_id)"
        ), {"dish_id": dish_id}).scalar_one()
        if not exists:
            continue
        connection.execute(sa.text(
            "INSERT INTO menu_backend.image_assets "
            "(asset_url, content_sha256, source_url, license_name, alt_text, image_type, verification_status, dish_item_id) "
            "VALUES (:url, :digest, :source, :license, :alt, 'dish', 'verified', :dish_id)"
        ), {"url": asset_url, "digest": digest, "source": source,
            "license": f"Pexels license; photographer: {photographer}", "alt": alt_text,
            "dish_id": dish_id})
        connection.execute(sa.text(
            "UPDATE menu_backend.menu_items SET image_url = :url WHERE id = :dish_id"
        ), {"url": asset_url, "dish_id": dish_id})


def downgrade() -> None:
    op.drop_column("restaurants", "cover_asset_id", schema="menu_backend")
    op.drop_column("restaurants", "logo_asset_id", schema="menu_backend")
    op.drop_table("image_assets", schema="menu_backend")
    op.drop_index("ix_menu_items_title", table_name="menu_items", schema="menu_backend")
    op.drop_index("ix_menu_items_restaurant_category", table_name="menu_items", schema="menu_backend")
    op.drop_table("menu_items", schema="menu_backend")
    op.drop_table("restaurant_categories", schema="menu_backend")
    op.drop_index("ix_menu_restaurants_city_locality", table_name="restaurants", schema="menu_backend")
    op.drop_table("restaurants", schema="menu_backend")
    op.drop_table("cities", schema="menu_backend")
