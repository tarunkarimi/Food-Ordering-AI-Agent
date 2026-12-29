"""PostgreSQL storage for restaurant and menu catalog data."""

import json
import os
from functools import lru_cache

from sqlalchemy import create_engine, text

from order_storage import normalize_database_url


class PostgresCatalogRepository:
    def __init__(self, database_url: str | None = None):
        url = database_url or os.getenv("MENU_DATABASE_URL", "")
        if not url.strip():
            raise RuntimeError("MENU_DATABASE_URL is required for restaurant catalog browsing.")
        self.engine = create_engine(normalize_database_url(url), pool_pre_ping=True, pool_size=3, max_overflow=2)

    def list_restaurants(self) -> list[dict]:
        statement = text(
            "SELECT r.subdomain, r.name AS restaurant_name, r.business_type, r.description, r.cuisine_types, "
            "r.address, r.locality, c.name AS city, c.state, c.country, r.postal_code, "
            "r.latitude, r.longitude, r.source_url, r.coordinate_source_url, r.listing_type, "
            "r.average_rating, r.delivery_estimate_minutes, r.minimum_order_value, "
            "r.delivery_available, r.is_active, r.operational_status, r.verification_status, "
            "r.accepting_orders, r.temporary_closure_reason, r.owner_user_id, "
            "COALESCE(rc.catalog_json, '{\"items\":[]} '::jsonb) AS catalog_json "
            "FROM menu_backend.restaurants r "
            "LEFT JOIN menu_backend.cities c ON c.id = r.city_id "
            "LEFT JOIN menu_backend.restaurant_catalogs rc ON rc.subdomain = r.subdomain "
            "ORDER BY r.name, r.subdomain"
        )
        with self.engine.connect() as connection:
            rows = connection.execute(statement).mappings().all()
        return [self._catalog_row(row) for row in rows]

    def health(self) -> bool:
        with self.engine.connect() as connection:
            has_restaurant = connection.scalar(
                text("SELECT EXISTS (SELECT 1 FROM menu_backend.restaurant_catalogs)")
            )
        return bool(has_restaurant)

    def get_restaurant(self, subdomain: str) -> dict | None:
        statement = text(
            "SELECT r.subdomain, r.name AS restaurant_name, r.business_type, r.description, r.cuisine_types, "
            "r.address, r.locality, c.name AS city, c.state, c.country, r.postal_code, "
            "r.latitude, r.longitude, r.source_url, r.coordinate_source_url, r.listing_type, "
            "r.average_rating, r.delivery_estimate_minutes, r.minimum_order_value, "
            "r.delivery_available, r.is_active, r.operational_status, r.verification_status, "
            "r.accepting_orders, r.temporary_closure_reason, r.owner_user_id, "
            "COALESCE(rc.catalog_json, '{\"items\":[]} '::jsonb) AS catalog_json "
            "FROM menu_backend.restaurants r "
            "LEFT JOIN menu_backend.cities c ON c.id = r.city_id "
            "LEFT JOIN menu_backend.restaurant_catalogs rc ON rc.subdomain = r.subdomain "
            "WHERE r.subdomain = :subdomain"
        )
        with self.engine.connect() as connection:
            row = connection.execute(statement, {"subdomain": subdomain}).mappings().first()
        return self._catalog_row(row) if row else None

    @staticmethod
    def _catalog_row(row) -> dict:
        catalog = row["catalog_json"]
        if isinstance(catalog, str):
            catalog = json.loads(catalog)
        return {
            "subdomain": row["subdomain"],
            "restaurant_name": row["restaurant_name"],
            "business_type": row.get("business_type", "restaurant"),
            "items": catalog["items"],
            "description": row.get("description"),
            "cuisine_types": row.get("cuisine_types") or [],
            "address": row.get("address"),
            "locality": row.get("locality"),
            "city": row.get("city"),
            "state": row.get("state"),
            "country": row.get("country"),
            "postal_code": row.get("postal_code"),
            "latitude": float(row["latitude"]) if row.get("latitude") is not None else None,
            "longitude": float(row["longitude"]) if row.get("longitude") is not None else None,
            "source_url": row.get("source_url"),
            "coordinate_source_url": row.get("coordinate_source_url"),
            "listing_type": row.get("listing_type"),
            "average_rating": float(row["average_rating"]) if row.get("average_rating") is not None else None,
            "delivery_estimate_minutes": row.get("delivery_estimate_minutes"),
            "minimum_order_value": float(row["minimum_order_value"]) if row.get("minimum_order_value") is not None else None,
            "delivery_available": row.get("delivery_available"),
            "is_active": row.get("is_active", True),
            "operational_status": row.get("operational_status", "active"),
            "verification_status": row.get("verification_status", "approved"),
            "accepting_orders": row.get("accepting_orders", True),
            "temporary_closure_reason": row.get("temporary_closure_reason"),
            "owner_user_id": row.get("owner_user_id"),
        }


@lru_cache(maxsize=1)
def get_catalog_repository() -> PostgresCatalogRepository:
    return PostgresCatalogRepository()
