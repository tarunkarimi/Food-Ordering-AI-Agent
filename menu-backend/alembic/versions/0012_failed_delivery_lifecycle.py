"""Permit persisted failed-delivery order states."""

from alembic import op

revision = "0012_failed_delivery"
down_revision = "0011_sub_audit_expiry"
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.drop_constraint("ck_menu_order_status", "orders", schema="menu_backend", type_="check")
    op.create_check_constraint("ck_menu_order_status", "orders", "status IN ('confirmed', 'preparing', 'ready_for_pickup', 'assigned_to_delivery', 'delivery_accepted', 'picked_up', 'out_for_delivery', 'delivered', 'failed_delivery', 'rejected', 'cancelled')", schema="menu_backend")

def downgrade() -> None:
    op.drop_constraint("ck_menu_order_status", "orders", schema="menu_backend", type_="check")
    op.create_check_constraint("ck_menu_order_status", "orders", "status IN ('confirmed', 'preparing', 'ready_for_pickup', 'assigned_to_delivery', 'delivery_accepted', 'picked_up', 'out_for_delivery', 'delivered', 'rejected', 'cancelled')", schema="menu_backend")
