"""Store menu-service restaurant catalogs in PostgreSQL."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002_restaurant_catalogs"
down_revision = "0001_durable_orders"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "restaurant_catalogs",
        sa.Column("subdomain", sa.String(length=255), primary_key=True),
        sa.Column("restaurant_name", sa.String(length=255), nullable=False),
        sa.Column("catalog_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        schema="menu_backend",
    )


def downgrade() -> None:
    op.drop_table("restaurant_catalogs", schema="menu_backend")
