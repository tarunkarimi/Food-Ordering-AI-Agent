"""Idempotently seed synthetic manual-test identities into verified local CI PostgreSQL."""
from __future__ import annotations

import json
import os
import sys
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from src.security.passwords import hash_password  # noqa: E402

EXPECTED_DATABASE = "food_ordering_ci"
EXPECTED_HOSTS = {"127.0.0.1", "localhost"}
EXPECTED_PORT = 55432
ACCOUNTS = {
    "manual-customer@example.test": None,
    "manual-restaurant@example.test": "manual-restaurant",
    "manual-grocery@example.test": "manual-grocery",
    "manual-delivery@example.test": None,
    "manual-admin@example.test": None,
}


def main() -> None:
    raw = os.environ.get("DATABASE_URL", "")
    password = os.environ.get("FOODAI_MANUAL_TEST_PASSWORD", "")
    if os.environ.get("FOODAI_ALLOW_MANUAL_SEED") != "1":
        raise SystemExit("Manual seeding requires the local startup script opt-in.")
    if len(password) < 12:
        raise SystemExit("Use a temporary manual-test password of at least 12 characters.")
    target = make_url(raw)
    if (target.database != EXPECTED_DATABASE or target.host not in EXPECTED_HOSTS
            or target.port != EXPECTED_PORT or target.username != "food_ordering_test_user"):
        raise SystemExit("Refusing seed: target is not the designated loopback disposable database.")
    engine = create_engine(raw, pool_pre_ping=True)
    encoded = hash_password(password)
    with engine.begin() as db:
        if db.execute(text("SELECT current_database()")).scalar_one() != EXPECTED_DATABASE:
            raise SystemExit("Connected database identity did not match the approved disposable target.")
        ids = {}
        for email, scope in ACCOUNTS.items():
            user_id = db.execute(text("""
                INSERT INTO users (email,password_hash,email_verified,is_active)
                VALUES (:email,:hash,true,true)
                ON CONFLICT (email) DO UPDATE SET password_hash=EXCLUDED.password_hash,
                  email_verified=true,is_active=true,updated_at=now()
                RETURNING id
            """), {"email": email, "hash": encoded}).scalar_one()
            ids[email] = user_id
            if scope:
                db.execute(text("""
                    INSERT INTO menu_backend.restaurants
                      (subdomain,name,description,cuisine_types,address,locality,postal_code,
                       listing_type,owner_user_id,operational_status,verification_status,
                       accepting_orders,business_type)
                    VALUES (:slug,:name,:description,ARRAY['synthetic'],
                       '12 Test Market Road','Hyderabad','500001','local_fixture',:owner,
                       'active','approved',true,:kind)
                    ON CONFLICT (subdomain) DO UPDATE SET owner_user_id=EXCLUDED.owner_user_id,
                      operational_status='active',verification_status='approved',accepting_orders=true
                """), {"slug": scope, "name": "Manual Test Kitchen" if scope == "manual-restaurant" else "Manual Test Grocer",
                      "description": "Synthetic local manual-testing business.", "owner": user_id,
                      "kind": "restaurant" if scope == "manual-restaurant" else "grocery"})
                for role in ("restaurant_owner", "restaurant_partner"):
                    db.execute(text("""INSERT INTO user_role_assignments
                      (user_id,role,restaurant_subdomain,assigned_by_user_id,is_active)
                      VALUES (:uid,:role,:scope,:uid,true)
                      ON CONFLICT DO NOTHING"""), {"uid": user_id, "role": role, "scope": scope})
                category = db.execute(text("""INSERT INTO menu_backend.restaurant_categories
                  (restaurant_subdomain,name,display_order,is_active) VALUES (:scope,'Manual picks',0,true)
                  ON CONFLICT (restaurant_subdomain,name) DO UPDATE SET is_active=true RETURNING id"""), {"scope": scope}).scalar_one()
                products = ([
                    ("manual-biryani", "Hyderabadi Vegetable Biryani", "8.50", True, "portion", "1"),
                    ("manual-paneer", "Paneer Butter Masala", "9.25", True, "portion", "1"),
                    ("manual-dosa", "Masala Dosa", "6.75", True, "portion", "1"),
                ] if scope == "manual-restaurant" else [
                    ("manual-milk", "Farm Fresh Milk", "2.40", True, "litre", "1"),
                    ("manual-rice", "Basmati Rice", "5.80", True, "kg", "1"),
                    ("manual-apples", "Kashmir Apples", "4.20", True, "kg", "1"),
                    ("manual-oil", "Cold Pressed Groundnut Oil", "7.90", False, "litre", "1"),
                ])
                for item_id, title, price, available, unit, quantity in products:
                    db.execute(text("""INSERT INTO menu_backend.menu_items
                      (id,restaurant_subdomain,category_id,title,description,price,is_available,
                       is_vegetarian,dietary_tags,attributes,display_order,is_featured,unit_label,
                       unit_quantity,substitution_policy)
                      VALUES (:id,:scope,:category,:title,'Synthetic local test product',:price,
                       :available,true,ARRAY['synthetic'], '{}'::jsonb,0,true,:unit,:quantity,'ask_customer')
                      ON CONFLICT (id) DO UPDATE SET restaurant_subdomain=EXCLUDED.restaurant_subdomain,
                       category_id=EXCLUDED.category_id,title=EXCLUDED.title,price=EXCLUDED.price,
                       is_available=EXCLUDED.is_available,unit_label=EXCLUDED.unit_label,
                       unit_quantity=EXCLUDED.unit_quantity"""), {"id": item_id, "scope": scope, "category": category,
                      "title": title, "price": price, "available": available, "unit": unit, "quantity": quantity})
                    if scope == "manual-grocery":
                        db.execute(text("""INSERT INTO menu_backend.inventory_items
                          (restaurant_subdomain,item_id,track_inventory,stock_quantity,low_stock_threshold)
                          VALUES (:scope,:id,true,:stock,2) ON CONFLICT (restaurant_subdomain,item_id)
                          DO UPDATE SET track_inventory=true,stock_quantity=EXCLUDED.stock_quantity"""),
                          {"scope": scope, "id": item_id, "stock": 0 if not available else 18})
                image_by_id = {
                    "manual-biryani": "/images/food/chicken-biryani.jpg",
                    "manual-paneer": "/images/food/paneer-butter-masala.jpg",
                    "manual-dosa": "/images/food/masala-dosa.jpg",
                    "manual-milk": "/images/food/indian-meal.jpg",
                    "manual-rice": "/images/food/veg-fried-rice.jpg",
                    "manual-apples": "/images/food/indian-meal.jpg",
                    "manual-oil": "/images/food/indian-meal.jpg",
                }
                catalog_items = [{"id": item_id, "title": title, "category": "Manual picks",
                    "description": "Synthetic local test product", "base_price": float(price),
                    "is_vegetarian": True, "available": available, "labels": ["SYNTHETIC", "VEG"],
                    "tags": ["SYNTHETIC"], "image_url": image_by_id.get(item_id, "/images/food/indian-meal.jpg"),
                    "variations": [{"id": "regular", "name": "Standard", "price": price}]}
                    for item_id, title, price, available, _unit, _quantity in products]
                db.execute(text("""INSERT INTO menu_backend.restaurant_catalogs
                  (subdomain,restaurant_name,catalog_json,updated_at)
                  VALUES (:scope,:name,CAST(:catalog AS jsonb),now()) ON CONFLICT (subdomain)
                  DO UPDATE SET restaurant_name=EXCLUDED.restaurant_name,catalog_json=EXCLUDED.catalog_json,updated_at=now()"""),
                  {"scope": scope, "name": "Manual Test Kitchen" if scope == "manual-restaurant" else "Manual Test Grocer",
                   "catalog": json.dumps({"items": catalog_items})})
        delivery_id = ids["manual-delivery@example.test"]
        db.execute(text("""INSERT INTO user_role_assignments
          (user_id,role,restaurant_subdomain,assigned_by_user_id,is_active)
          VALUES (:uid,'delivery_partner',NULL,:uid,true) ON CONFLICT DO NOTHING"""), {"uid": delivery_id})
        db.execute(text("""INSERT INTO delivery_partner_profiles
          (user_id,phone,vehicle_type,status,is_online,verification_note,verified_at)
          VALUES (:uid,'+910000000004','bicycle','approved',true,'Synthetic manual-test profile',now())
          ON CONFLICT (user_id) DO UPDATE SET status='approved',is_online=true"""), {"uid": delivery_id})
        admin_id = ids["manual-admin@example.test"]
        db.execute(text("""INSERT INTO user_role_assignments
          (user_id,role,restaurant_subdomain,assigned_by_user_id,is_active)
          VALUES (:uid,'administrator',NULL,:uid,true) ON CONFLICT DO NOTHING"""), {"uid": admin_id})
    engine.dispose()
    print("Seeded five synthetic manual identities and restaurant/grocery scopes in food_ordering_ci.")


if __name__ == "__main__":
    main()
