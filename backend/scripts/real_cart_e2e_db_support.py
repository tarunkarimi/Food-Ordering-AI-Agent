"""Read counts and clean only one explicitly identified local E2E order.

Input and output use JSON on stdin/stdout. The helper is pinned to the
repository's disposable loopback database and never emits connection details.
"""

from __future__ import annotations

import json
import hashlib
import sys
import ast
from pathlib import Path

import psycopg
from sqlalchemy.engine import make_url

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from src.configs.config import config


EXPECTED_DATABASE = "food_ordering_ci"
EXPECTED_USER = "food_ordering_test_user"
EXPECTED_HOST = "127.0.0.1"
EXPECTED_PORT = 55432
EXPECTED_SUBDOMAIN = "test"


def _designated_test_email(account_name: str = "BATCH12_CUSTOMER_EMAIL") -> str:
    if account_name not in {"BATCH12_CUSTOMER_EMAIL", "E2E_EMAIL"}:
        raise ValueError("designated test account unavailable")
    source = Path(__file__).with_name("provision_e2e_user.py")
    module = ast.parse(source.read_text(encoding="utf-8"))
    for node in module.body:
        if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Constant):
            continue
        if any(isinstance(target, ast.Name) and target.id == account_name for target in node.targets):
            value = node.value.value
            if isinstance(value, str) and value.strip():
                return value.strip().lower()
    raise ValueError("designated test account unavailable")


def _resolve_test_order_id(
    requested_order_id: str | None,
    operation: tuple[str | None, str | None] | None,
) -> str | None:
    """Resolve an order only when this run's idempotency operation proves ownership."""
    operation_order_id = (
        operation[0] or operation[1]
        if operation is not None
        else None
    )

    if requested_order_id is not None:
        if operation is None or operation_order_id is None:
            raise ValueError("order is not linked to this test operation")
        if str(operation_order_id) != requested_order_id:
            raise ValueError("order operation identity mismatch")
        return requested_order_id

    return str(operation_order_id) if operation_order_id is not None else None


def _validate_session_owner(user_id: int, session: tuple[int] | None) -> bool:
    if session is None:
        return False
    if int(session[0]) != user_id:
        raise ValueError("session owner mismatch")
    return True


def _connect():
    url = make_url(config.DATABASE_URL)
    if (
        url.host != EXPECTED_HOST
        or url.port != EXPECTED_PORT
        or url.database != EXPECTED_DATABASE
        or url.username != EXPECTED_USER
        or not url.password
    ):
        raise ValueError("database target rejected")
    dsn = url.set(drivername="postgresql").render_as_string(hide_password=False)
    connection = psycopg.connect(dsn, connect_timeout=5, autocommit=True)
    identity = connection.execute(
        "SELECT current_database(), current_user"
    ).fetchone()
    if identity != (EXPECTED_DATABASE, EXPECTED_USER):
        connection.close()
        raise ValueError("database identity rejected")
    return connection


def _counts(connection, user_id: int) -> dict[str, int]:
    queries = {
        "menu_orders": "SELECT count(*) FROM menu_backend.orders",
        "menu_order_items": "SELECT count(*) FROM menu_backend.order_items",
        "order_history": "SELECT count(*) FROM public.order_history",
        "order_operations": "SELECT count(*) FROM public.order_operations",
        "carts": "SELECT count(*) FROM public.carts",
        "cart_items": "SELECT count(*) FROM public.cart_items",
    }
    result = {name: connection.execute(query).fetchone()[0] for name, query in queries.items()}
    result["user_sessions"] = connection.execute(
        "SELECT count(*) FROM public.user_sessions WHERE user_id = %s", (user_id,)
    ).fetchone()[0]
    result["user_active_sessions"] = connection.execute(
        "SELECT count(*) FROM public.user_sessions WHERE user_id = %s AND revoked_at IS NULL",
        (user_id,),
    ).fetchone()[0]
    result["user_order_history"] = connection.execute(
        "SELECT count(*) FROM public.order_history WHERE user_id = %s", (user_id,)
    ).fetchone()[0]
    result["user_order_operations"] = connection.execute(
        "SELECT count(*) FROM public.order_operations WHERE user_id = %s", (user_id,)
    ).fetchone()[0]
    result["user_cart_items"] = connection.execute(
        "SELECT count(*) FROM public.cart_items ci JOIN public.carts c ON c.id = ci.cart_id "
        "WHERE c.user_id = %s", (user_id,)
    ).fetchone()[0]
    result["user_carts"] = connection.execute(
        "SELECT count(*) FROM public.carts WHERE user_id = %s",
        (user_id,),
    ).fetchone()[0]
    result["user_menu_orders"] = connection.execute(
        "SELECT count(*) FROM menu_backend.orders WHERE user_id = %s", (str(user_id),)
    ).fetchone()[0]
    result["user_menu_order_items"] = connection.execute(
        "SELECT count(*) FROM menu_backend.order_items oi JOIN menu_backend.orders o ON o.id = oi.order_id "
        "WHERE o.user_id = %s", (str(user_id),)
    ).fetchone()[0]
    return result


def snapshot(payload: dict) -> dict:
    user_id = payload.get("user_id")
    if payload.get("designated_test_account") is True:
        if user_id is not None:
            raise ValueError("invalid designated test account request")
        with _connect() as connection:
            connection.execute("BEGIN READ ONLY")
            rows = connection.execute(
                "SELECT id FROM public.users WHERE lower(trim(email)) = %s",
                (_designated_test_email(payload.get("designated_test_account_email", "BATCH12_CUSTOMER_EMAIL")),),
            ).fetchall()
            if len(rows) != 1:
                raise ValueError("designated test account is not unique")
            user_id = rows[0][0]
            return {"ok": True, "user_id": user_id, "counts": _counts(connection, user_id)}
    if not isinstance(user_id, int) or user_id <= 0:
        raise ValueError("invalid test owner")
    with _connect() as connection:
        connection.execute("BEGIN READ ONLY")
        result = {"ok": True, "counts": _counts(connection, user_id)}
        cart_item_id = payload.get("cart_item_id")
        if cart_item_id is not None:
            if not isinstance(cart_item_id, str) or not cart_item_id.strip():
                raise ValueError("invalid cart item verification request")
            result["cart_item_matches"] = connection.execute(
                "SELECT count(*) FROM public.cart_items ci JOIN public.carts c ON c.id = ci.cart_id "
                "WHERE c.user_id = %s AND c.subdomain = %s AND ci.item_id = %s",
                (user_id, EXPECTED_SUBDOMAIN, cart_item_id),
            ).fetchone()[0] > 0
        order_id = payload.get("order_id")
        address = payload.get("delivery_address")
        if order_id is not None or address is not None:
            if not isinstance(order_id, str) or not order_id or not isinstance(address, dict):
                raise ValueError("invalid address verification request")
            history_address = connection.execute(
                "SELECT delivery_address_json FROM public.order_history WHERE user_id = %s AND order_id = %s",
                (user_id, order_id),
            ).fetchone()
            menu_address = connection.execute(
                "SELECT delivery_address_json FROM menu_backend.orders WHERE user_id = %s AND id = %s",
                (str(user_id), order_id),
            ).fetchone()
            result["delivery_address_matches"] = bool(
                history_address and menu_address
                and history_address[0] and menu_address[0]
                and json.loads(history_address[0]) == address
                and json.loads(menu_address[0]) == address
            )
        return result


def cleanup(payload: dict) -> dict:
    user_id = payload.get("user_id")
    item_id = payload.get("item_id")
    idempotency_key = payload.get("idempotency_key")
    order_id = payload.get("order_id")
    session_id = payload.get("session_id")
    user_carts_before = payload.get("user_carts_before")
    if (
        not isinstance(user_id, int)
        or user_id <= 0
        or not isinstance(item_id, str)
        or not item_id.strip()
        or not isinstance(idempotency_key, str)
        or not idempotency_key.strip()
        or (session_id is not None and (not isinstance(session_id, str) or not session_id.strip()))
        or (order_id is not None and (not isinstance(order_id, str) or not order_id.strip()))
        or (user_carts_before is not None and (not isinstance(user_carts_before, int) or user_carts_before < 0))
    ):
        raise ValueError("invalid cleanup identity")

    with _connect() as connection:
        with connection.transaction():
            cart_rows = connection.execute(
                "SELECT c.id, c.subdomain, ci.item_id FROM public.carts c "
                "LEFT JOIN public.cart_items ci ON ci.cart_id = c.id "
                "WHERE c.user_id = %s FOR UPDATE OF c",
                (user_id,),
            ).fetchall()
            if any(row[1] != EXPECTED_SUBDOMAIN for row in cart_rows):
                raise ValueError("cart ownership mismatch")
            cart_item_ids = {row[2] for row in cart_rows if row[2] is not None}
            if cart_item_ids - {item_id}:
                raise ValueError("unexpected cart contents preserved")

            operation = connection.execute(
                "SELECT order_id, upstream_order_id FROM public.order_operations "
                "WHERE user_id = %s AND idempotency_key = %s FOR UPDATE",
                (user_id, idempotency_key),
            ).fetchone()
            if operation is None and order_id:
                operation_rows = connection.execute(
                    "SELECT order_id, upstream_order_id FROM public.order_operations "
                    "WHERE user_id = %s AND (order_id = %s OR upstream_order_id = %s) "
                    "FOR UPDATE",
                    (user_id, order_id, order_id),
                ).fetchall()
                if len(operation_rows) == 1:
                    operation = operation_rows[0]
            resolved_order_id = _resolve_test_order_id(order_id, operation)

            deleted_cart_items = connection.execute(
                "DELETE FROM public.cart_items ci USING public.carts c "
                "WHERE ci.cart_id = c.id AND c.user_id = %s "
                "AND c.subdomain = %s AND ci.item_id = %s",
                (user_id, EXPECTED_SUBDOMAIN, item_id),
            ).rowcount

            deleted_order_items = 0
            deleted_history = 0
            deleted_operations = 0
            deleted_orders = 0
            if resolved_order_id:
                order = connection.execute(
                    "SELECT user_id, subdomain FROM menu_backend.orders "
                    "WHERE id = %s FOR UPDATE",
                    (resolved_order_id,),
                ).fetchone()
                if order and (str(order[0]) != str(user_id) or order[1] != EXPECTED_SUBDOMAIN):
                    raise ValueError("order owner mismatch")
                history = connection.execute(
                    "SELECT count(*) FROM public.order_history "
                    "WHERE user_id = %s AND order_id = %s",
                    (user_id, resolved_order_id),
                ).fetchone()[0]
                if history > 1:
                    raise ValueError("ambiguous order history")
                deleted_history = connection.execute(
                    "DELETE FROM public.order_history WHERE user_id = %s AND order_id = %s",
                    (user_id, resolved_order_id),
                ).rowcount
                matching_operations = connection.execute(
                    "SELECT id FROM public.order_operations WHERE user_id = %s "
                    "AND (idempotency_key = %s OR order_id = %s OR upstream_order_id = %s) "
                    "FOR UPDATE",
                    (user_id, idempotency_key, resolved_order_id, resolved_order_id),
                ).fetchall()
                operation_ids = [row[0] for row in matching_operations]
                if operation_ids:
                    deleted_operations = connection.execute(
                        "DELETE FROM public.order_operations WHERE user_id = %s AND id = ANY(%s)",
                        (user_id, operation_ids),
                    ).rowcount
                if order:
                    deleted_order_items = connection.execute(
                        "SELECT count(*) FROM menu_backend.order_items WHERE order_id = %s",
                        (resolved_order_id,),
                    ).fetchone()[0]
                    deleted_orders = connection.execute(
                        "DELETE FROM menu_backend.orders WHERE id = %s AND user_id = %s AND subdomain = %s",
                        (resolved_order_id, str(user_id), EXPECTED_SUBDOMAIN),
                    ).rowcount
            elif operation:
                deleted_operations = connection.execute(
                    "DELETE FROM public.order_operations WHERE user_id = %s AND idempotency_key = %s",
                    (user_id, idempotency_key),
                ).rowcount

            deleted_sessions = 0
            if session_id:
                session = connection.execute(
                    "SELECT user_id FROM public.user_sessions WHERE id = %s FOR UPDATE",
                    (session_id,),
                ).fetchone()
                if _validate_session_owner(user_id, session):
                    deleted_sessions = connection.execute(
                        "DELETE FROM public.user_sessions WHERE id = %s AND user_id = %s",
                        (session_id, user_id),
                    ).rowcount

            deleted_empty_cart = 0
            if user_carts_before == 0:
                current_cart_count = connection.execute(
                    "SELECT count(*) FROM public.carts WHERE user_id = %s AND subdomain = %s",
                    (user_id, EXPECTED_SUBDOMAIN),
                ).fetchone()[0]
                if current_cart_count > 1:
                    raise ValueError("ambiguous synthetic cart cleanup")
                if current_cart_count == 1:
                    deleted_empty_cart = connection.execute(
                        "DELETE FROM public.carts c WHERE c.user_id = %s AND c.subdomain = %s "
                        "AND NOT EXISTS (SELECT 1 FROM public.cart_items ci WHERE ci.cart_id = c.id)",
                        (user_id, EXPECTED_SUBDOMAIN),
                    ).rowcount

            connection.execute(
                "SELECT 1 FROM public.users WHERE id = %s", (user_id,)
            ).fetchone()
            return {
                "ok": True,
                "deleted_cart_items": deleted_cart_items,
                "deleted_order_items_by_cascade": deleted_order_items if deleted_orders else 0,
                "deleted_history": deleted_history,
                "deleted_operations": deleted_operations,
                "deleted_orders": deleted_orders,
                "deleted_sessions": deleted_sessions,
                "deleted_empty_cart": deleted_empty_cart,
            }


def agent_checkout_identity(payload: dict) -> dict:
    """Calculate the exact AI checkout outbox key without opening a database connection."""
    user_id = payload.get("user_id")
    previous_order_id = payload.get("previous_order_id")
    order_payload = payload.get("order_payload")
    if (
        not isinstance(user_id, int)
        or user_id <= 0
        or (previous_order_id is not None and not isinstance(previous_order_id, str))
        or not isinstance(order_payload, dict)
        or order_payload.get("subdomain") != EXPECTED_SUBDOMAIN
        or str(order_payload.get("user_id")) != str(user_id)
        or not isinstance(order_payload.get("items"), list)
        or not isinstance(order_payload.get("delivery_address"), dict)
    ):
        raise ValueError("invalid AI checkout identity request")
    canonical = json.dumps(order_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    fingerprint = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    intent = hashlib.sha256(
        f"{user_id}:{previous_order_id or 'new'}:{fingerprint}".encode("utf-8")
    ).hexdigest()
    return {"ok": True, "fingerprint": fingerprint, "idempotency_key": f"agent-{intent}"}


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        mode = payload.get("mode")
        if mode == "snapshot":
            result = snapshot(payload)
        elif mode == "cleanup":
            result = cleanup(payload)
        elif mode == "agent_checkout_identity":
            result = agent_checkout_identity(payload)
        else:
            raise ValueError("unsupported operation")
        print(json.dumps(result, separators=(",", ":")))
        return 0
    except Exception as exc:
        # Do not echo database exceptions, configuration, or input data.
        category = type(exc).__name__
        message = str(exc)
        sanitized_categories = {
            "order operation identity mismatch": "order_operation_identity_mismatch",
            "order is not linked to this test operation": "order_operation_identity_missing",
            "invalid cleanup identity": "invalid_cleanup_identity",
            "cart ownership mismatch": "cart_ownership_mismatch",
            "unexpected cart contents preserved": "unexpected_cart_contents",
            "order owner mismatch": "order_owner_mismatch",
            "ambiguous order history": "ambiguous_order_history",
            "session owner mismatch": "session_owner_mismatch",
            "ambiguous synthetic cart cleanup": "ambiguous_synthetic_cart_cleanup",
            "database target rejected": "database_target_rejected",
        }
        for marker, sanitized in sanitized_categories.items():
            if marker in message.casefold():
                category = sanitized
                break
        print(json.dumps({"ok": False, "category": category}, separators=(",", ":")))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
