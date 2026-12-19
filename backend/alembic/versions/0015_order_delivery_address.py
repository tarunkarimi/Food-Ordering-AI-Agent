"""persist immutable delivery address snapshots on order history"""

from alembic import op
import sqlalchemy as sa

revision = "0015_order_delivery_address"
down_revision = "0014_order_operations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("order_history", sa.Column("delivery_address_json", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("order_history", "delivery_address_json")
