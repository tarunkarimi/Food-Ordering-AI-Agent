"""Read and deterministically expire owned grocery fixtures in the local test DB."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import psycopg
from sqlalchemy.engine import make_url

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from src.configs.config import config


EXPECTED = ("food_ordering_ci", "food_ordering_test_user", "127.0.0.1", 55432)


def connect():
    url = make_url(config.DATABASE_URL)
    actual = (url.database, url.username, url.host, url.port)
    if actual != EXPECTED:
        raise ValueError("designated disposable database required")
    connection = psycopg.connect(
        host=url.host, port=url.port, dbname=url.database,
        user=url.username, password=url.password,
    )
    if connection.execute("SELECT current_database()").fetchone() != (EXPECTED[0],):
        connection.close()
        raise ValueError("designated disposable database required")
    return connection


def order_identity(connection, order_id: str, user_id: int):
    order = connection.execute(
        "SELECT subtotal, final_total, status FROM menu_backend.orders WHERE id=%s AND user_id=%s AND subdomain=%s",
        (order_id, str(user_id), "grocery-027eb3c8dc"),
    ).fetchone()
    if order is None:
        raise ValueError("owned grocery order required")
    return order


def snapshot(payload: dict) -> dict:
    order_id = payload.get("order_id")
    user_id = payload.get("user_id")
    item_id = payload.get("item_id")
    if not isinstance(order_id, str) or not order_id or not isinstance(user_id, int) or not isinstance(item_id, int):
        raise ValueError("invalid grocery fixture identity")
    with connect() as connection:
        order = order_identity(connection, order_id, user_id)
        item = connection.execute(
            "SELECT id,item_id,title,quantity,unit_price,substitution_status,substitute_item_id,substitute_quantity,substitute_unit_price,substitution_expires_at FROM menu_backend.order_items WHERE id=%s AND order_id=%s",
            (item_id, order_id),
        ).fetchone()
        if item is None:
            raise ValueError("owned grocery item required")
        ids = [str(item[1])]
        if item[6] is not None:
            ids.append(str(item[6]))
        inventory = connection.execute(
            "SELECT item_id,stock_quantity FROM menu_backend.inventory_items WHERE restaurant_subdomain=%s AND item_id = ANY(%s) ORDER BY item_id",
            ("grocery-027eb3c8dc", ids),
        ).fetchall()
        events = connection.execute(
            "SELECT action,idempotency_key,actor_user_id FROM menu_backend.substitution_events WHERE order_id=%s AND order_item_id=%s ORDER BY id",
            (order_id, item_id),
        ).fetchall()
        return {
            "order": {"subtotal": float(order[0]), "final_total": float(order[1]), "status": order[2]},
            "item": {"id": item[0], "item_id": item[1], "title": item[2], "quantity": item[3], "unit_price": float(item[4]), "substitution_status": item[5], "substitute_item_id": item[6], "substitute_quantity": item[7], "substitute_unit_price": float(item[8]) if item[8] is not None else None, "expires_at": item[9].isoformat() if item[9] else None},
            "inventory": {str(row[0]): int(row[1]) for row in inventory},
            "events": [{"action": row[0], "idempotency_key": row[1], "actor_user_id": row[2]} for row in events],
        }


def expire(payload: dict) -> dict:
    order_id, user_id, item_id = payload.get("order_id"), payload.get("user_id"), payload.get("item_id")
    if not isinstance(order_id, str) or not isinstance(user_id, int) or not isinstance(item_id, int):
        raise ValueError("invalid grocery fixture identity")
    with connect() as connection, connection.transaction():
        order_identity(connection, order_id, user_id)
        changed = connection.execute(
            "UPDATE menu_backend.order_items SET substitution_expires_at=now()-interval '1 second' WHERE id=%s AND order_id=%s AND substitution_status='proposed'",
            (item_id, order_id),
        ).rowcount
        if changed != 1:
            raise ValueError("pending substitution proposal required")
    return {"expired": True}


def main() -> None:
    payload = json.load(sys.stdin)
    mode = payload.get("mode")
    result = expire(payload) if mode == "expire" else snapshot(payload) if mode == "snapshot" else None
    if result is None:
        raise ValueError("unsupported operation")
    print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"ok": False, "category": type(exc).__name__}, separators=(",", ":")))
        raise SystemExit(1)
