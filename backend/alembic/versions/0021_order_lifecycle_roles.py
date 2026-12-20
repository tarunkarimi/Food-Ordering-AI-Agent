"""Add trusted roles and persistent order fulfilment history."""

from alembic import op
import sqlalchemy as sa

revision = "0021_order_lifecycle_roles"
down_revision = "0020_promo_discount_cap"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_role_assignments",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("restaurant_subdomain", sa.String(length=255), nullable=True),
        sa.Column("assigned_by_user_id", sa.Integer(), nullable=True),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "role IN ('restaurant_partner', 'delivery_partner', 'administrator')",
            name="ck_user_role_assignments_role",
        ),
        sa.CheckConstraint(
            "(role = 'restaurant_partner' AND restaurant_subdomain IS NOT NULL) OR "
            "(role <> 'restaurant_partner' AND restaurant_subdomain IS NULL)",
            name="ck_user_role_assignments_restaurant_scope",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["assigned_by_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_user_role_assignments_global",
        "user_role_assignments",
        ["user_id", "role"],
        unique=True,
        postgresql_where=sa.text("restaurant_subdomain IS NULL"),
    )
    op.create_index(
        "uq_user_role_assignments_restaurant",
        "user_role_assignments",
        ["user_id", "role", "restaurant_subdomain"],
        unique=True,
        postgresql_where=sa.text("restaurant_subdomain IS NOT NULL"),
    )
    op.create_index(
        "ix_user_role_assignments_role_scope",
        "user_role_assignments",
        ["role", "restaurant_subdomain"],
    )

    op.create_table(
        "order_lifecycle_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.String(length=255), nullable=False),
        sa.Column("from_status", sa.String(length=32), nullable=True),
        sa.Column("to_status", sa.String(length=32), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
        sa.Column("actor_role", sa.String(length=32), nullable=False),
        sa.Column("restaurant_subdomain", sa.String(length=255), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id", "order_id"],
            ["order_history.user_id", "order_history.order_id"],
            ondelete="CASCADE",
            name="fk_order_lifecycle_event_order_owner",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "order_id",
            "idempotency_key",
            name="uq_order_lifecycle_event_order_key",
        ),
    )
    op.create_index(
        "ix_order_lifecycle_events_order_created",
        "order_lifecycle_events",
        ["order_id", "created_at"],
    )
    op.create_index(
        "ix_order_lifecycle_events_user_created",
        "order_lifecycle_events",
        ["user_id", "created_at"],
    )

    op.create_table(
        "delivery_assignments",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.String(length=255), nullable=False),
        sa.Column("delivery_partner_user_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=32), server_default="assigned", nullable=False),
        sa.Column(
            "assigned_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("picked_up_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('assigned', 'accepted', 'picked_up', 'out_for_delivery', "
            "'delivered', 'cancelled')",
            name="ck_delivery_assignments_status",
        ),
        sa.ForeignKeyConstraint(
            ["user_id", "order_id"],
            ["order_history.user_id", "order_history.order_id"],
            ondelete="CASCADE",
            name="fk_delivery_assignment_order_owner",
        ),
        sa.ForeignKeyConstraint(
            ["delivery_partner_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("order_id", name="uq_delivery_assignment_order"),
    )
    op.create_index(
        "ix_delivery_assignments_partner_status",
        "delivery_assignments",
        ["delivery_partner_user_id", "status"],
    )

    op.create_table(
        "delivery_assignment_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("order_id", sa.String(length=255), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("from_status", sa.String(length=32), nullable=True),
        sa.Column("to_status", sa.String(length=32), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["delivery_assignments.order_id"],
            ondelete="CASCADE",
            name="fk_delivery_assignment_event_assignment",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "order_id",
            "idempotency_key",
            name="uq_delivery_assignment_event_order_key",
        ),
    )
    op.create_index(
        "ix_delivery_assignment_events_order_created",
        "delivery_assignment_events",
        ["order_id", "created_at"],
    )

    op.create_table(
        "promotion_admin_audit_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
        sa.Column("promotion_id", sa.Integer(), nullable=True),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("changes_json", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["promotion_id"], ["promotions.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_promotion_admin_audit_campaign_created",
        "promotion_admin_audit_events",
        ["promotion_id", "created_at"],
    )

    op.execute(
        sa.text(
            "INSERT INTO order_lifecycle_events "
            "(user_id, order_id, from_status, to_status, actor_user_id, actor_role, "
            "restaurant_subdomain, idempotency_key, created_at) "
            "SELECT user_id, order_id, NULL, 'confirmed', user_id, 'customer', subdomain, "
            "'initial:' || md5(order_id), created_at FROM order_history"
        )
    )
    op.execute(
        sa.text(
            "INSERT INTO order_lifecycle_events "
            "(user_id, order_id, from_status, to_status, actor_user_id, actor_role, "
            "restaurant_subdomain, idempotency_key, created_at) "
            "SELECT user_id, order_id, 'confirmed', 'cancelled', user_id, 'customer', "
            "subdomain, 'legacy-cancel:' || md5(order_id), updated_at "
            "FROM order_history WHERE status = 'cancelled'"
        )
    )


def downgrade() -> None:
    op.drop_index(
        "ix_promotion_admin_audit_campaign_created",
        table_name="promotion_admin_audit_events",
    )
    op.drop_table("promotion_admin_audit_events")
    op.drop_index(
        "ix_delivery_assignment_events_order_created",
        table_name="delivery_assignment_events",
    )
    op.drop_table("delivery_assignment_events")
    op.drop_index(
        "ix_delivery_assignments_partner_status",
        table_name="delivery_assignments",
    )
    op.drop_table("delivery_assignments")
    op.drop_index(
        "ix_order_lifecycle_events_user_created",
        table_name="order_lifecycle_events",
    )
    op.drop_index(
        "ix_order_lifecycle_events_order_created",
        table_name="order_lifecycle_events",
    )
    op.drop_table("order_lifecycle_events")
    op.drop_index(
        "ix_user_role_assignments_role_scope",
        table_name="user_role_assignments",
    )
    op.drop_index(
        "uq_user_role_assignments_restaurant",
        table_name="user_role_assignments",
    )
    op.drop_index(
        "uq_user_role_assignments_global",
        table_name="user_role_assignments",
    )
    op.drop_table("user_role_assignments")
