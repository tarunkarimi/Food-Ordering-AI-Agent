"""Read-only validator for the local menu catalog's dish image registry."""

import json
import os
from pathlib import Path
import hashlib

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


ROOT = Path(__file__).resolve().parents[1]
EXPECTED = ("food_ordering_ci", "food_ordering_test_user", "127.0.0.1", 55432)


def main() -> None:
    load_dotenv(ROOT / "menu-backend" / ".env", override=False)
    raw = os.getenv("MENU_DATABASE_URL", "").strip()
    if not raw:
        raise SystemExit("MENU_DATABASE_URL is not configured.")
    url = make_url(raw)
    if (url.database, url.username, url.host, url.port) != EXPECTED:
        raise SystemExit("Refusing validation: only the verified local menu test database is allowed.")

    engine = create_engine(raw)
    with engine.connect() as connection:
        if connection.execute(text("SELECT current_database(), current_user")).one() != EXPECTED[:2]:
            raise SystemExit("Refusing validation: connected database identity does not match.")
        total = connection.execute(text("SELECT count(*) FROM menu_backend.menu_items")).scalar_one()
        image_rows = connection.execute(text("""
            SELECT i.id, i.image_url, a.content_sha256, a.source_url, a.license_name, a.alt_text
            FROM menu_backend.menu_items i
            LEFT JOIN menu_backend.image_assets a ON a.dish_item_id=i.id
            ORDER BY i.id
        """)).mappings().all()
        restaurant_total = connection.execute(text("SELECT count(*) FROM menu_backend.restaurants")).scalar_one()
        demo_location_coverage = connection.execute(text("""
            SELECT count(*) FROM menu_backend.restaurants
            WHERE listing_type='demo' AND latitude IS NOT NULL AND longitude IS NOT NULL
              AND source_url IS NOT NULL AND coordinate_source_url IS NOT NULL
        """)).scalar_one()
        cover_total = connection.execute(text("""
            SELECT count(*) FROM menu_backend.image_assets
            WHERE image_type='restaurant_cover'
        """)).scalar_one()
    engine.dispose()

    manifest_path = ROOT / "frontend" / "public" / "images" / "food" / "asset-registry.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    by_dish = {entry["dishId"]: entry for entry in manifest}
    urls, hashes = [], []
    valid, missing, metadata_missing = 0, 0, 0
    for row in image_rows:
        asset = by_dish.get(row["id"])
        if not asset or not row["image_url"] or not row["content_sha256"]:
            missing += 1
            continue
        asset_file = ROOT / "frontend" / "public" / asset["url"].lstrip("/")
        file_hash = hashlib.sha256(asset_file.read_bytes()).hexdigest() if asset_file.is_file() else ""
        if (row["image_url"] != asset["url"] or row["content_sha256"] != file_hash
                or asset["sha256"] != file_hash):
            missing += 1
            continue
        valid += 1
        urls.append(row["image_url"])
        hashes.append(file_hash)
        if not (row["source_url"] and row["license_name"] and row["alt_text"] and asset.get("source") and asset.get("license")):
            metadata_missing += 1

    duplicate_urls = len(urls) - len(set(urls))
    duplicate_hashes = len(hashes) - len(set(hashes))
    print(f"restaurants={restaurant_total}")
    print(f"restaurants_with_verified_location_source={demo_location_coverage}")
    print(f"total_dishes={total}")
    print(f"dishes_with_valid_unique_image_assets={valid}")
    print(f"dishes_missing_image_assets={missing}")
    print(f"duplicate_image_urls={duplicate_urls}")
    print(f"duplicate_content_hashes={duplicate_hashes}")
    print(f"assets_missing_source_or_license_metadata={metadata_missing}")
    print(f"restaurant_cover_assets={cover_total}")


if __name__ == "__main__":
    main()
