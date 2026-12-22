"""Allow failed delivery lifecycle states in persisted assignments."""

from alembic import op

revision = "0026_failed_delivery_lifecycle"
down_revision = "0025_substitution_preference"
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.drop_constraint("ck_delivery_assignments_status", "delivery_assignments", type_="check")
    op.create_check_constraint("ck_delivery_assignments_status", "delivery_assignments", "status IN ('assigned', 'accepted', 'picked_up', 'out_for_delivery', 'delivered', 'cancelled', 'failed')")

def downgrade() -> None:
    op.drop_constraint("ck_delivery_assignments_status", "delivery_assignments", type_="check")
    op.create_check_constraint("ck_delivery_assignments_status", "delivery_assignments", "status IN ('assigned', 'accepted', 'picked_up', 'out_for_delivery', 'delivered', 'cancelled')")
