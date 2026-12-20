"""Add transactional lifecycle synchronization outbox."""

from alembic import op
import sqlalchemy as sa

revision = "0022_order_lifecycle_outbox"
down_revision = "0021_order_lifecycle_roles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "order_lifecycle_outbox",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("order_id", sa.String(255), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("from_status", sa.String(32), nullable=False),
        sa.Column("to_status", sa.String(32), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), nullable=False),
        sa.Column("actor_role", sa.String(32), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("processing_token", sa.String(36)),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("processed_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.String(500)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("order_id", "sequence", name="uq_lifecycle_outbox_order_sequence"),
    )
    op.create_index("ix_lifecycle_outbox_dispatch", "order_lifecycle_outbox", ["status", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_lifecycle_outbox_dispatch", table_name="order_lifecycle_outbox")
    op.drop_table("order_lifecycle_outbox")
