"""Tenant-scoped restaurant partner operations shared by the partner API."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from src.db.models.operations import UserRoleAssignment

RESTAURANT_ROLES = {"restaurant_partner", "restaurant_owner", "restaurant_manager", "restaurant_menu_editor", "restaurant_analyst"}
PERMISSIONS = {
    "restaurant_partner": {"profile", "menu", "inventory", "orders", "staff", "promotions", "analytics", "availability"},
    "restaurant_owner": {"profile", "menu", "inventory", "orders", "staff", "promotions", "analytics", "availability"},
    "restaurant_manager": {"profile", "menu", "inventory", "orders", "promotions", "analytics", "availability"},
    "restaurant_menu_editor": {"menu", "inventory"},
    "restaurant_analyst": {"analytics"},
}


def access(db: Session, *, user_id: int, subdomain: str, permission: str) -> str | None:
    rows = db.query(UserRoleAssignment).filter(
        UserRoleAssignment.user_id == user_id,
        UserRoleAssignment.is_active.is_(True),
    ).all()
    for row in rows:
        if row.role == "administrator" and row.restaurant_subdomain is None:
            return "administrator"
        if row.restaurant_subdomain == subdomain and row.role in RESTAURANT_ROLES and permission in PERMISSIONS[row.role]:
            return row.role
    return None


def require_access(db: Session, *, user_id: int, subdomain: str, permission: str) -> str:
    role = access(db, user_id=user_id, subdomain=subdomain, permission=permission)
    if role is None:
        raise PermissionError("You are not authorized to manage this restaurant.")
    return role


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    if not slug:
        raise ValueError("A restaurant name or subdomain is required.")
    return slug[:120]


def restaurant_payload(row: Any) -> dict[str, Any]:
    return dict(row) if row else {}


def get_restaurant(db: Session, subdomain: str) -> Any:
    return db.execute(text("SELECT * FROM menu_backend.restaurants WHERE subdomain=:s"), {"s": subdomain}).mappings().first()


def sync_catalog(db: Session, subdomain: str) -> None:
    restaurant = get_restaurant(db, subdomain)
    if restaurant is None:
        raise ValueError("Restaurant not found.")
    categories = db.execute(text("""
        SELECT c.id, c.name, c.display_order, c.is_active,
               COALESCE(jsonb_agg(jsonb_build_object('id', i.id, 'title', i.title,
                 'description', i.description, 'base_price', i.price, 'price', i.price,
                 'available', i.is_available AND c.is_active, 'is_vegetarian', i.is_vegetarian,
                 'dietary_tags', i.dietary_tags, 'image_url', i.image_url, 'attributes', i.attributes,
                 'variations', COALESCE((SELECT jsonb_agg(jsonb_build_object('id', v.id, 'name', v.name, 'price', v.price, 'available', v.is_available) ORDER BY v.id) FROM menu_backend.product_variants v WHERE v.item_id=i.id AND v.restaurant_subdomain=i.restaurant_subdomain), COALESCE(i.attributes->'variations', '[]'::jsonb)),
                 'brand', b.name, 'brand_image_url', b.image_url,
                 'unit_label', i.unit_label, 'unit_quantity', i.unit_quantity,
                 'substitution_policy', i.substitution_policy,
                 'category', c.name, 'is_featured', i.is_featured, 'display_order', i.display_order)
                 ORDER BY i.display_order, i.id) FILTER (WHERE i.id IS NOT NULL), '[]'::jsonb) AS items
        FROM menu_backend.restaurant_categories c
        LEFT JOIN menu_backend.menu_items i ON i.category_id=c.id AND i.restaurant_subdomain=c.restaurant_subdomain
        LEFT JOIN menu_backend.brands b ON b.id=i.brand_id AND b.restaurant_subdomain=i.restaurant_subdomain
        WHERE c.restaurant_subdomain=:s GROUP BY c.id ORDER BY c.display_order, c.id
    """), {"s": subdomain}).mappings().all()
    items: list[dict[str, Any]] = []
    for category in categories:
        if category["is_active"]:
            items.extend(category["items"] or [])
    db.execute(text("""
        INSERT INTO menu_backend.restaurant_catalogs (subdomain, restaurant_name, catalog_json, updated_at)
        VALUES (:s, :name, CAST(:catalog AS jsonb), now())
        ON CONFLICT (subdomain) DO UPDATE SET restaurant_name=EXCLUDED.restaurant_name,
        catalog_json=EXCLUDED.catalog_json, updated_at=now()
    """), {"s": subdomain, "name": restaurant["name"], "catalog": __import__("json").dumps({"items": items, "business_type": restaurant["business_type"]})})


def item_payload(row: Any) -> dict[str, Any]:
    value = dict(row)
    for key in ("price",):
        if value.get(key) is not None:
            value[key] = str(value[key])
    return value


def update_inventory(db: Session, *, subdomain: str, item_id: str, actor_user_id: int, delta: int, reason: str) -> dict[str, Any]:
    row = db.execute(text("""
        SELECT inv.* FROM menu_backend.inventory_items inv
        WHERE inv.restaurant_subdomain=:s AND inv.item_id=:i FOR UPDATE
    """), {"s": subdomain, "i": item_id}).mappings().first()
    if row is None:
        db.execute(text("INSERT INTO menu_backend.inventory_items (restaurant_subdomain,item_id,track_inventory,stock_quantity) VALUES (:s,:i,true,0)"), {"s": subdomain, "i": item_id})
        row = db.execute(text("SELECT * FROM menu_backend.inventory_items WHERE restaurant_subdomain=:s AND item_id=:i FOR UPDATE"), {"s": subdomain, "i": item_id}).mappings().one()
    quantity = int(row["stock_quantity"]) + delta
    if quantity < 0:
        raise ValueError("Stock cannot become negative.")
    db.execute(text("UPDATE menu_backend.inventory_items SET stock_quantity=:q, track_inventory=true, updated_at=now() WHERE id=:id"), {"q": quantity, "id": row["id"]})
    db.execute(text("INSERT INTO menu_backend.inventory_adjustments (inventory_item_id,delta,resulting_quantity,reason,actor_user_id) VALUES (:id,:d,:q,:r,:u)"), {"id": row["id"], "d": delta, "q": quantity, "r": reason, "u": actor_user_id})
    # A positive stock adjustment reopens a product that was automatically
    # marked unavailable when its tracked stock reached zero. Negative
    # adjustments leave an operator's availability choice intact unless they
    # exhaust the stock entirely.
    db.execute(text("UPDATE menu_backend.menu_items SET is_available=:available WHERE id=:i AND restaurant_subdomain=:s AND (:q=0 OR :d>0)"), {"available": quantity > 0, "i": item_id, "s": subdomain, "q": quantity, "d": delta})
    return {"item_id": item_id, "stock_quantity": quantity, "track_inventory": True}


def now_utc() -> datetime:
    return datetime.now(timezone.utc)
