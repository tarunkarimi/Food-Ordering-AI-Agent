"""Idempotently add source-documented Hyderabad demo restaurant listings.

No dish/menu prices are fabricated. These listings intentionally start with
empty menus until reliable item-level data has been reviewed and licensed.
"""

import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from order_storage import normalize_database_url

load_dotenv(Path(__file__).with_name(".env"), override=False)

DB_NAME = "food_ordering_ci"
DB_USER = "food_ordering_test_user"
DB_HOST = "127.0.0.1"
DB_PORT = 55432
CITY_SLUG = "hyderabad-telangana-in"

# Coordinates and address/cuisine source URLs are kept alongside every record.
RESTAURANTS = [
    {"slug":"bawarchi-rtc-x-roads","name":"Bawarchi","cuisines":["Hyderabadi","North Indian","Chinese"],"address":"Plot No. 44, RTC X Road, beside Sandhya Theatre, Chikkadpally, New Nallakunta, Hyderabad, Telangana 500020","locality":"Chikkadpally","postal_code":"500020","lat":17.406358,"lon":78.497674,"source":"https://www.waze.com/live-map/directions/in/ts/hyderabad/bawarchi-restaurant?to=place.ChIJC5GIs-qZyzsRkIIAl7PFxwc","coordinate_source":"https://commons.wikimedia.org/wiki/File:RTC_x_roads_Bawarchi.jpg"},
    {"slug":"paradise-secunderabad","name":"Paradise Biryani","cuisines":["Hyderabadi","Biryani"],"address":"SD Road, Sappu Bagh Apartment, Jogani, Ramgopalpet, Secunderabad, Hyderabad, Telangana 500003","locality":"Secunderabad","postal_code":"500003","lat":17.4417195,"lon":78.4872914,"source":"https://www.paradisefoodcourt.com/contact.html","coordinate_source":"https://www.paradisefoodcourt.com/contact.html"},
    {"slug":"pista-house-toli-chowki","name":"Pista House","cuisines":["Hyderabadi","Biryani","Bakery"],"address":"Shop No. 9, 4-77/3/A Complex, Yousuf Tekri, Toli Chowki, Hyderabad, Telangana 500028","locality":"Toli Chowki","postal_code":"500028","lat":17.3977358,"lon":78.4252983,"source":"https://pistahouse.in/pages/store-locator-1","coordinate_source":"https://pistahouse.in/pages/store-locator-1"},
    {"slug":"chutneys-jubilee-hills","name":"Chutneys","cuisines":["South Indian","North Indian","Chinese"],"address":"1133, 8-2-293/8/A/13, Road No. 36, Jubilee Hills, Hyderabad, Telangana 500033","locality":"Jubilee Hills","postal_code":"500033","lat":17.42967,"lon":78.40961,"source":"https://indiarestros.com/r/chutneys-jubilee-hills-k9wccz00wb","coordinate_source":"https://indiarestros.com/r/chutneys-jubilee-hills-k9wccz00wb"},
    {"slug":"cafe-niloufer-red-hills","name":"Cafe Niloufer","cuisines":["Cafe","Tea","Desserts"],"address":"11-5-422/C/B, Red Hills Road, Lakdikapul, Hyderabad, Telangana 500004","locality":"Red Hills / Lakdikapul","postal_code":"500004","lat":17.39971,"lon":78.46273,"source":"https://cafeniloufer.com/pages/contact-us","coordinate_source":"https://indiarestros.com/r/cafe-niloufer-hyderabad-red-hills-q3py4k087d"},
    {"slug":"taj-mahal-hotel-abids","name":"Taj Mahal Hotel","cuisines":["South Indian","North Indian","Vegetarian"],"address":"4-1-999, Abids Road, Hyderabad, Telangana 500001","locality":"Abids","postal_code":"500001","lat":17.39190,"lon":78.47688,"source":"https://tmhgroup.in/contact-us/","coordinate_source":"https://indiarestros.com/r/dakshina-mandapa-gunfoundry-xzhafb5rwa"},
    {"slug":"kfc-abids-road","name":"KFC Abids Road","cuisines":["Fast Food","American"],"address":"H No. 5/9/322, TS No. 86, Ward 51, Gunfoundry, Abids Road, Hyderabad, Telangana 500001","locality":"Abids / Gunfoundry","postal_code":"500001","lat":17.395301,"lon":78.475901,"source":"https://restaurants.kfc.co.in/location/telangana/hyderabad","coordinate_source":"https://restaurants.kfc.co.in/kfc-abids-road-restaurants-abids-road-hyderabad-35154/Map"},
    {"slug":"karachi-bakery-moazzam-jahi","name":"Karachi Bakery","cuisines":["Bakery","Desserts"],"address":"Shop No. 5, Jambagh Road, Moazzam Jahi Market, Hyderabad, Telangana 500012","locality":"Moazzam Jahi Market","postal_code":"500012","lat":17.3884,"lon":78.4770,"source":"https://www.karachibakery.com/stores-locator","coordinate_source":"https://opentravelguide.com/india/telangana/restaurants/karachi-bakery-moazzam-jahi-market/"},
    {"slug":"hotel-shadab-charminar","name":"Hotel Shadab","cuisines":["Hyderabadi","Biryani","Mughlai"],"address":"21-1-142/144, Madina Circle, High Court Road, Charminar, Hyderabad, Telangana 500002","locality":"Madina Circle / Charminar","postal_code":"500002","lat":17.368888,"lon":78.4755104,"source":"https://indiarestros.com/r/shadab-hotel-ghansi-bazar-53awp72w6t","coordinate_source":"https://steller.co/p/hotel-shadab-qDMh38pACJD98HmUsdUmWt"},
    {"slug":"absolute-barbecues-as-rao-nagar","name":"Absolute Barbecues","cuisines":["Barbecue","North Indian","Continental"],"address":"3rd Floor, Radhika Multiplex, Dr. A. S. Rao Nagar, Kapra, Secunderabad, Telangana 500062","locality":"A. S. Rao Nagar","postal_code":"500062","lat":17.47698,"lon":78.56317,"source":"https://www.absolutebarbecues.com/best-bbq-grill-restaurant-near-me/hyderabad/secunderabad","coordinate_source":"https://indiarestros.com/r/absolute-barbecues-as-rao-nagar-dr-a-s-rao-nagar-jwvjg7bzak"},
]


def main() -> None:
    if os.getenv("FOODAI_ALLOW_LOCAL_RESTAURANT_SEED") != "1":
        raise SystemExit("Set FOODAI_ALLOW_LOCAL_RESTAURANT_SEED=1 to seed the verified local test database.")
    raw_url = (os.getenv("MENU_MIGRATION_DATABASE_URL") or os.getenv("MENU_DATABASE_URL") or "").strip()
    if not raw_url:
        raise SystemExit("MENU_MIGRATION_DATABASE_URL is required.")
    parsed = make_url(raw_url)
    if (parsed.database, parsed.username, parsed.host, parsed.port) != (DB_NAME, DB_USER, DB_HOST, DB_PORT):
        raise SystemExit("Refusing to seed: database identity must match the verified loopback test database.")

    engine = create_engine(normalize_database_url(raw_url), pool_pre_ping=True)
    with engine.begin() as connection:
        identity = connection.execute(text(
            "SELECT current_database(), current_user"
        )).one()
        if identity != (DB_NAME, DB_USER):
            raise SystemExit("Refusing to seed: connected PostgreSQL identity differs from the required local target.")
        city_id = connection.execute(text(
            "SELECT id FROM menu_backend.cities WHERE slug=:slug"
        ), {"slug": CITY_SLUG}).scalar_one()
        for restaurant in RESTAURANTS:
            connection.execute(text("""
                INSERT INTO menu_backend.restaurants
                  (subdomain,name,cuisine_types,address,locality,city_id,postal_code,latitude,longitude,
                   source_url,coordinate_source_url,verified_at,listing_type,is_active,updated_at)
                VALUES (:slug,:name,:cuisines,:address,:locality,:city_id,:postal,:lat,:lon,
                        :source,:coordinate_source,CURRENT_DATE,'demo',true,now())
                ON CONFLICT (subdomain) DO UPDATE SET
                  name=EXCLUDED.name,cuisine_types=EXCLUDED.cuisine_types,address=EXCLUDED.address,
                  locality=EXCLUDED.locality,city_id=EXCLUDED.city_id,postal_code=EXCLUDED.postal_code,
                  latitude=EXCLUDED.latitude,longitude=EXCLUDED.longitude,source_url=EXCLUDED.source_url,
                  coordinate_source_url=EXCLUDED.coordinate_source_url,verified_at=CURRENT_DATE,
                  listing_type='demo',is_active=true,
                  updated_at=now()
            """), {"slug":restaurant["slug"],"name":restaurant["name"],"cuisines":restaurant["cuisines"],
                   "address":restaurant["address"],"locality":restaurant["locality"],"city_id":city_id,
                   "postal":restaurant["postal_code"],"lat":restaurant["lat"],"lon":restaurant["lon"],
                   "source":restaurant["source"],"coordinate_source":restaurant["coordinate_source"]})
            connection.execute(text("""
                INSERT INTO menu_backend.restaurant_catalogs (subdomain,restaurant_name,catalog_json,updated_at)
                VALUES (:slug,:name,'{"items":[]}'::jsonb,now())
                ON CONFLICT (subdomain) DO NOTHING
            """), {"slug":restaurant["slug"],"name":restaurant["name"]})
    engine.dispose()
    print(f"Seeded {len(RESTAURANTS)} source-documented Hyderabad demo listings; menus remain empty pending verified menu data.")


if __name__ == "__main__":
    main()
