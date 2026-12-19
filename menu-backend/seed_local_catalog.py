"""Idempotently seed the existing local menu fixture into PostgreSQL."""

import json
import os

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from main import MENUS
from order_storage import normalize_database_url


EXPECTED_DATABASE = "food_ordering_ci"
EXPECTED_HOSTS = {"127.0.0.1", "localhost"}
EXPECTED_PORT = 55432


def main() -> None:
    if os.getenv("FOODAI_ALLOW_LOCAL_CATALOG_SEED") != "1":
        raise SystemExit("Set FOODAI_ALLOW_LOCAL_CATALOG_SEED=1 to seed the verified local test database.")

    raw_url = os.getenv("MENU_MIGRATION_DATABASE_URL", "").strip()
    if not raw_url:
        raise SystemExit("MENU_MIGRATION_DATABASE_URL is required.")
    parsed = make_url(raw_url)
    if (
        parsed.database != EXPECTED_DATABASE
        or parsed.host not in EXPECTED_HOSTS
        or parsed.port != EXPECTED_PORT
    ):
        raise SystemExit("Refusing to seed: database must be food_ordering_ci on loopback port 55432.")

    engine = create_engine(normalize_database_url(raw_url), pool_pre_ping=True)
    with engine.begin() as connection:
        actual_database = connection.execute(text("SELECT current_database()")).scalar_one()
        if actual_database != EXPECTED_DATABASE:
            raise SystemExit("Refusing to seed: connected PostgreSQL identity is not the verified local database.")

        for subdomain, menu in MENUS.items():
            connection.execute(
                text(
                    "INSERT INTO menu_backend.restaurant_catalogs "
                    "(subdomain, restaurant_name, catalog_json, updated_at) "
                    "VALUES (:subdomain, :restaurant_name, CAST(:catalog AS jsonb), now()) "
                    "ON CONFLICT (subdomain) DO UPDATE SET "
                    "restaurant_name = EXCLUDED.restaurant_name, "
                    "catalog_json = EXCLUDED.catalog_json, updated_at = now()"
                ),
                {
                    "subdomain": subdomain,
                    "restaurant_name": menu["restaurant_name"],
                    "catalog": json.dumps({"items": menu["items"]}),
                },
            )
    engine.dispose()
    print(f"Seeded {len(MENUS)} existing local restaurant catalog(s) into {EXPECTED_DATABASE}.")


if __name__ == "__main__":
    main()
