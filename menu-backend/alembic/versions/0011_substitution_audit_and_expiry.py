"""Add substitution expiry and durable audit events."""

from alembic import op
import sqlalchemy as sa


revision = "0011_sub_audit_expiry"
down_revision = "0010_substitution_workflow"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("order_items", sa.Column("substitution_expires_at", sa.DateTime(timezone=True)), schema="menu_backend")
    op.create_table(
        "substitution_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("order_id", sa.String(40), nullable=False),
        sa.Column("order_item_id", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("actor_user_id", sa.String(128), nullable=False),
        sa.Column("idempotency_key", sa.String(128)),
        sa.Column("payload_json", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("order_id", "order_item_id", "action", "idempotency_key", name="uq_substitution_event_key"),
        schema="menu_backend",
    )


def downgrade() -> None:
    op.drop_table("substitution_events", schema="menu_backend")
    op.drop_column("order_items", "substitution_expires_at", schema="menu_backend")
