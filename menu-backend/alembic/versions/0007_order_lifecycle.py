"""Persist supported fulfilment status transitions."""

from alembic import op
import sqlalchemy as sa

revision = "0007_order_lifecycle"
down_revision = "0006_loyalty_pricing_adjustments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_menu_order_status",
        "orders",
        schema="menu_backend",
        type_="check",
    )
    op.create_check_constraint(
        "ck_menu_order_status",
        "orders",
        "status IN ('confirmed', 'preparing', 'ready_for_pickup', "
        "'assigned_to_delivery', 'delivery_accepted', 'picked_up', "
        "'out_for_delivery', 'delivered', 'rejected', 'cancelled')",
        schema="menu_backend",
    )
    op.add_column(
        "orders",
        sa.Column("delivery_partner_user_id", sa.String(length=128), nullable=True),
        schema="menu_backend",
    )
    op.create_table(
        "order_lifecycle_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("order_id", sa.String(length=40), nullable=False),
        sa.Column("from_status", sa.String(length=32), nullable=True),
        sa.Column("to_status", sa.String(length=32), nullable=False),
        sa.Column("actor_user_id", sa.String(length=128), nullable=False),
        sa.Column("actor_role", sa.String(length=32), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["menu_backend.orders.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "order_id",
            "idempotency_key",
            name="uq_menu_order_lifecycle_order_key",
        ),
        schema="menu_backend",
    )
    op.create_index(
        "ix_menu_order_lifecycle_order_created",
        "order_lifecycle_events",
        ["order_id", "created_at"],
        schema="menu_backend",
    )
    op.execute(
        sa.text(
            "INSERT INTO menu_backend.order_lifecycle_events "
            "(order_id, from_status, to_status, actor_user_id, actor_role, "
            "idempotency_key, created_at) "
            "SELECT id, NULL, 'confirmed', user_id, 'customer', "
            "'initial:' || md5(idempotency_key), created_at "
            "FROM menu_backend.orders"
        )
    )
    op.execute(
        sa.text(
            "INSERT INTO menu_backend.order_lifecycle_events "
            "(order_id, from_status, to_status, actor_user_id, actor_role, "
            "idempotency_key, created_at) "
            "SELECT id, 'confirmed', 'cancelled', user_id, 'customer', "
            "'legacy-cancel:' || md5(id), cancelled_at "
            "FROM menu_backend.orders WHERE status = 'cancelled' AND cancelled_at IS NOT NULL"
        )
    )


def downgrade() -> None:
    connection = op.get_bind()
    unsupported_count = connection.scalar(
        sa.text(
            "SELECT count(*) FROM menu_backend.orders "
            "WHERE status NOT IN ('confirmed', 'cancelled')"
        )
    )
    if unsupported_count:
        raise RuntimeError(
            "Cannot downgrade order lifecycle while non-legacy order statuses exist."
        )
    op.drop_index(
        "ix_menu_order_lifecycle_order_created",
        table_name="order_lifecycle_events",
        schema="menu_backend",
    )
    op.drop_table("order_lifecycle_events", schema="menu_backend")
    op.drop_column(
        "orders",
        "delivery_partner_user_id",
        schema="menu_backend",
    )
    op.drop_constraint(
        "ck_menu_order_status",
        "orders",
        schema="menu_backend",
        type_="check",
    )
    op.create_check_constraint(
        "ck_menu_order_status",
        "orders",
        "status IN ('confirmed', 'cancelled')",
        schema="menu_backend",
    )
