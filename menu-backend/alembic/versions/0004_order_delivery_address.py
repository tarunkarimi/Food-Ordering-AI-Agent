"""persist immutable delivery address snapshots on menu orders"""

from alembic import op
import sqlalchemy as sa

revision = "0004_order_delivery_address"
down_revision = "0003_multi_restaurant_catalog"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("orders", sa.Column("delivery_address_json", sa.Text(), nullable=True), schema="menu_backend")


def downgrade() -> None:
    op.drop_column("orders", "delivery_address_json", schema="menu_backend")
