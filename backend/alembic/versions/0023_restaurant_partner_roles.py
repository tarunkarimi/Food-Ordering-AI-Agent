"""Allow scoped restaurant owner and staff roles."""

from alembic import op
import sqlalchemy as sa

revision = "0023_restaurant_partner_roles"
down_revision = "0022_order_lifecycle_outbox"
branch_labels = None
depends_on = None


def _replace_checks(roles: str, scope: str) -> None:
    op.drop_constraint("ck_user_role_assignments_role", "user_role_assignments", type_="check")
    op.drop_constraint("ck_user_role_assignments_restaurant_scope", "user_role_assignments", type_="check")
    op.create_check_constraint("ck_user_role_assignments_role", "user_role_assignments", f"role IN ({roles})")
    op.create_check_constraint("ck_user_role_assignments_restaurant_scope", "user_role_assignments", scope)


def upgrade() -> None:
    _replace_checks(
        "'restaurant_partner', 'restaurant_owner', 'restaurant_manager', 'restaurant_menu_editor', 'restaurant_analyst', 'delivery_partner', 'administrator'",
        "(role IN ('restaurant_partner','restaurant_owner','restaurant_manager','restaurant_menu_editor','restaurant_analyst') AND restaurant_subdomain IS NOT NULL) OR (role IN ('delivery_partner','administrator') AND restaurant_subdomain IS NULL)",
    )


def downgrade() -> None:
    _replace_checks(
        "'restaurant_partner', 'delivery_partner', 'administrator'",
        "(role = 'restaurant_partner' AND restaurant_subdomain IS NOT NULL) OR (role <> 'restaurant_partner' AND restaurant_subdomain IS NULL)",
    )
