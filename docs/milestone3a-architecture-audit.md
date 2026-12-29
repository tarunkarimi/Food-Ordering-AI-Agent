# Milestone 3A architecture audit

Audit performed against the existing worktree before Milestone 3A implementation.

## Existing architecture

- The menu backend reads `MENU_DATABASE_URL` independently from the main backend. Both currently resolve to the verified local PostgreSQL target `food_ordering_ci` at `127.0.0.1:55432`, but they own separate schemas and are validated separately.
- The menu backend already has a `menu_backend.restaurant_catalogs` JSONB table and `/restaurants`, `/restaurants/{subdomain}`, and `/?subdomain=...` endpoints. Detail lookups select one subdomain, so the current JSON catalog is isolated by restaurant.
- The current local catalog has one `test` restaurant, 197 dishes, and 18 categories. Its catalog JSON has no dish image references. The existing Test Restaurant data is assembled in `menu-backend/main.py` and written by `menu-backend/seed_local_catalog.py`.
- Categories are inferred from item strings inside each JSON document. There are no normalized city, locality, restaurant, category, menu-item, dietary-tag, or image-asset tables in the menu schema. Restaurant metadata is limited to subdomain and name.
- The menu migration files define `0001_durable_orders` and `0002_restaurant_catalogs`. Before implementation, the independently configured menu database was queried read-only: it reports migration revision `0002_restaurant_catalogs`, five orders, five order items, and one catalog row containing the existing 197-item Test Restaurant. The earlier claim that the version table was absent was incorrect; the revision is present and current.
- The frontend already reuses `/restaurants`, restaurant detail routes, restaurant-specific menu requests, category filtering, retry/error states, and the Vite `/api` proxy to port 8002. Restaurant discovery only searches restaurant name and displays counts. It has no city, cuisine, or locality filters or location fields.
- `FoodCatalog.jsx` maps five dish IDs/titles to local images, then falls back to category images and a shared default. The 197 persisted dishes have no image references, so many dishes reuse the same fallback. Six local image files exist; no asset registry, license metadata, content hashes, or uniqueness validation exists.
- No local frontend, main-backend, or menu-backend process was listening on ports 5173, 8002, or 8001 during this audit, so real-browser verification is currently unavailable until the existing services are started.

## Preservation and implementation implications

- Preserve `restaurant_catalogs`, its Test Restaurant row and 197 dishes, and all order tables. Any relational catalog migration should be additive and copy the existing catalog into new tables transactionally, with the original JSON row retained until verified.
- Keep the existing restaurant-specific endpoints and frontend routes; extend their data contract rather than replacing them.
- Treat business listings as demo catalog records unless real ordering availability is independently established. Do not display unverified ratings, hours, phone numbers, delivery coverage, or delivery estimates.
- The existing target database is local and loopback-only. No production, Supabase, or Render target was accessed.

## Source and implementation boundary

Candidate business locations were researched from official business location pages where available and corroborated map/directory sources for coordinates. Those listings remain demo catalog entries. No official delivery/order integration was found, and no published item-level menu with reliable prices was collected for every candidate. The implementation therefore must not generate dish/price records for those venues. The five existing local food photographs are licensed as documented in `frontend/public/images/food/ATTRIBUTION.md`; a shared/category fallback violates the desired uniqueness model and must be removed. A normalized city/restaurant/category/item/image registry and a complete verified dish-image set remain broader work than can be honestly marked complete with the available verified catalog inputs.

## Implementation and validation update — 2026-12-19

- Applied menu-backend migration `0003_multi_restaurant_catalog`. It added `cities`, `restaurants`, `restaurant_categories`, `menu_items`, and `image_assets` to the existing `menu_backend` schema. The prior JSON catalog remains as a compatibility snapshot. The migration copied the existing 197 Test Restaurant items and 18 categories into normalized tables and added unique constraints for asset URL, SHA-256, and dish association.
- The migration ran only after verifying the configured menu connection as `food_ordering_ci` / `food_ordering_test_user` through `127.0.0.1:55432`. Before/after counts remained: orders 5, order items 5, catalog rows 1, JSON catalog items 197. Afterward normalized counts are 197 menu items, 18 restaurant categories, five licensed dish assets, and revision `0003_multi_restaurant_catalog`.
- Added an idempotent local seed for ten source-documented Hyderabad demo listings: Bawarchi (RTC X Roads), Paradise Biryani (Secunderabad), Pista House (Toli Chowki), Chutneys (Jubilee Hills), Cafe Niloufer (Red Hills/Lakdikapul), Taj Mahal Hotel (Abids), KFC (Abids Road), Karachi Bakery (Moazzam Jahi Market), Hotel Shadab (Madina Circle), and Absolute Barbecues (A. S. Rao Nagar). Their address, locality, cuisine labels, coordinate sources, and business address sources are stored per restaurant. They are marked as demo listings. No delivery availability, rating, opening state, hours, or delivery estimate is asserted.
- No item-level menus or prices were added for those ten businesses. The new demo listings have empty menus; Test Restaurant remains the existing local 197-item fixture. Published and verified menus, current pricing, restaurant-specific cover assets, and ordering permissions remain outstanding. The listings do not claim affiliation or a delivery relationship.
- Discovery API now exposes city, cuisine, locality, dish/name search, pagination, per-restaurant categories, category-filtered items, and missing/inactive restaurant handling. The frontend provides a Hyderabad-default city selector, cuisine/locality filters, search across restaurant/cuisine/dish names, map links when coordinates exist, and an explicit unavailable-menu state for demo entries.
- Removed category-level and shared dish-image fallbacks. Five item-specific Pexels photos have a local registry, source/license metadata, and validated SHA-256 values. Validator result against the normalized local menu catalog: 197 total dishes, five valid unique assets, 192 missing, zero duplicate URLs, zero duplicate hashes, zero assets missing source/license metadata, and zero restaurant-cover assets. This is partial coverage, not completion.
- Backend `menu-backend/test_main.py`: 46 passed. Frontend `npm run lint` and `npm run build` passed after replacing an effect-driven city default with a render-derived selection. A database-backed TestClient smoke check passed `/cities`, `/restaurants`, Test Restaurant details, a sourced empty demo detail, and a missing restaurant 404. Local HTTP health checks returned 200 for the menu backend, main backend, and frontend.
- Real browser workflow was not completed. The computer-use browser session failed to initialize, and no authenticated browser session was available. Restaurant search/filter/detail behavior is therefore not claimed as browser-verified; the API and unit checks are separate from browser verification.
- No main-backend database, users, authentication rows, or order data were changed. No production service, Supabase, or Render was accessed. No Git index or commit history was changed.

### Source register

The seeded source URLs are stored with each listing in `menu-backend/seed_hyderabad_demo_restaurants.py`.

| Listing | Business/address source | Coordinate source |
| --- | --- | --- |
| Bawarchi | [Waze listing](https://www.waze.com/live-map/directions/in/ts/hyderabad/bawarchi-restaurant?to=place.ChIJC5GIs-qZyzsRkIIAl7PFxwc) | [Wikimedia Commons geotag](https://commons.wikimedia.org/wiki/File:RTC_x_roads_Bawarchi.jpg) |
| Paradise Biryani | [Paradise contact page](https://www.paradisefoodcourt.com/contact.html) | [Paradise map/contact](https://www.paradisefoodcourt.com/contact.html) |
| Pista House | [Pista House locator](https://pistahouse.in/pages/store-locator-1) | [Pista House locator/directions](https://pistahouse.in/pages/store-locator-1) |
| Chutneys | [IndiaRestros location record](https://indiarestros.com/r/chutneys-jubilee-hills-k9wccz00wb) | [IndiaRestros coordinates](https://indiarestros.com/r/chutneys-jubilee-hills-k9wccz00wb) |
| Cafe Niloufer | [Official contact page](https://cafeniloufer.com/pages/contact-us) | [IndiaRestros location record](https://indiarestros.com/r/cafe-niloufer-hyderabad-red-hills-q3py4k087d) |
| Taj Mahal Hotel | [Official contact page](https://tmhgroup.in/contact-us/) | [Address-matched Dakshina Mandapa record](https://indiarestros.com/r/dakshina-mandapa-gunfoundry-xzhafb5rwa) |
| KFC | [Official Hyderabad locator](https://restaurants.kfc.co.in/location/telangana/hyderabad) | [Official Abids Road map](https://restaurants.kfc.co.in/kfc-abids-road-restaurants-abids-road-hyderabad-35154/Map) |
| Karachi Bakery | [Official store locator](https://www.karachibakery.com/stores-locator) | [Moazzam Jahi Market location guide](https://opentravelguide.com/india/telangana/restaurants/karachi-bakery-moazzam-jahi-market/) |
| Hotel Shadab | [IndiaRestros location record](https://indiarestros.com/r/shadab-hotel-ghansi-bazar-53awp72w6t) | [Steller geotag record](https://steller.co/p/hotel-shadab-qDMh38pACJD98HmUsdUmWt) |
| Absolute Barbecues | [Official Secunderabad outlet](https://www.absolutebarbecues.com/best-bbq-grill-restaurant-near-me/hyderabad/secunderabad) | [IndiaRestros location record](https://indiarestros.com/r/absolute-barbecues-as-rao-nagar-dr-a-s-rao-nagar-jwvjg7bzak) |
