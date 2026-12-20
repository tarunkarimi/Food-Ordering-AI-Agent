"""Persist store-proposed product substitutions and customer decisions."""

from alembic import op
import sqlalchemy as sa


revision = "0010_substitution_workflow"
down_revision = "0009_quick_commerce_catalog"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("order_items", sa.Column("substitution_status", sa.String(20), nullable=False, server_default="none"), schema="menu_backend")
    op.add_column("order_items", sa.Column("substitute_item_id", sa.String(255)), schema="menu_backend")
    op.add_column("order_items", sa.Column("substitute_title", sa.String(500)), schema="menu_backend")
    op.add_column("order_items", sa.Column("substitute_quantity", sa.Integer()), schema="menu_backend")
    op.add_column("order_items", sa.Column("substitute_unit_price", sa.Numeric(12, 2)), schema="menu_backend")
    op.add_column("order_items", sa.Column("substitution_note", sa.String(500)), schema="menu_backend")
    op.add_column("order_items", sa.Column("substitution_resolved_at", sa.DateTime(timezone=True)), schema="menu_backend")
    op.create_check_constraint(
        "ck_menu_order_item_substitution_status",
        "order_items",
        "substitution_status IN ('none','proposed','approved','rejected','unavailable')",
        schema="menu_backend",
    )
    op.create_check_constraint(
        "ck_menu_order_item_substitute_quantity",
        "order_items",
        "substitute_quantity IS NULL OR substitute_quantity > 0",
        schema="menu_backend",
    )


def downgrade() -> None:
    op.drop_constraint("ck_menu_order_item_substitute_quantity", "order_items", schema="menu_backend", type_="check")
    op.drop_constraint("ck_menu_order_item_substitution_status", "order_items", schema="menu_backend", type_="check")
    for name in ("substitution_resolved_at", "substitution_note", "substitute_unit_price", "substitute_quantity", "substitute_title", "substitute_item_id", "substitution_status"):
        op.drop_column("order_items", name, schema="menu_backend")
