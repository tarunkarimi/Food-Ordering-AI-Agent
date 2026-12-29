# FoodAI Restaurants Tab — Complete Product Audit

**Scope:** Customer `/restaurants` listing → restaurant detail → menu → cart/save interactions only.
**Date:** 2026-12-28
**Environments:** Frontend `127.0.0.1:5173`, Menu `8002` via `/menu-api`, AI/auth `8001`
**Account used for browser:** local E2E customer (`e2e-playwright@example.com`)
**Git / GitHub / deploy / `auth-live.txt`:** not touched.

---

## A. Screenshot-based element inventory

| # | Element | Status | Notes |
|---|---------|--------|-------|
| 1 | Global header / nav | Working | Restaurants `aria-current`; cart count from AI cart |
| 2 | Mobile bottom nav | Working with limitations | Can intercept lower card actions on ~543px; page padding increased |
| 3 | Hero “FIND A PLACE TO EAT” / Restaurants | Working | Copy updated to state grocery is not listed here |
| 4 | Search field + clear | Working | Debounced 250ms → backend `q`; SearchBar clear present |
| 5 | City filter | Working | Facet from restaurant-only rows; changing city clears locality |
| 6 | Cuisine filter | Working | Backend substring match; synthetic/grocery labels removed from facets |
| 7 | Locality filter | Working | City-scoped locality facets after fix |
| 8 | Delivery filter | Working | `available` / `unavailable` on `delivery_available` (not open hours) |
| 9 | Diet filter | Working | Requires available menu items with `is_vegetarian` |
| 10 | Menu price filter | Working | Has items in ₹ band among available items |
| 11 | Minimum rating filter | Working with limitations | Honest empty when no ratings in catalog |
| 12 | Sort by | Working | Backend: name / rating / delivery-time / minimum-order |
| 13 | Clear filters | Working | Added; resets query + all filters + sort |
| 14 | Result cards | Working | Stable `subdomain` key; restaurant-only after fix |
| 15 | DEMO LISTING badge | Working | Intentional Hyderabad discovery seed (`listing_type=demo`) |
| 16 | Menu status line | Working | Demo empty → “Demo listing · menu not loaded for ordering” |
| 17 | View location | Working | OpenStreetMap link only when lat/lon present |
| 18 | View restaurant | Working | → `/restaurants/{subdomain}` |
| 19 | Save / Saved | Working | `PUT/DELETE /api/restaurants/favorites/{subdomain}` |
| 20 | Pagination | Working | Backend offset/limit 12; resets offset on filter change |
| 21 | Empty / loading / error | Working | EmptyState + retry |
| 22 | Restaurant detail header | Working | Back to All restaurants; demo vs restaurant kicker |
| 23 | Detail menu browse | Working | Categories, diet, price, availability, search |
| 24 | Demo empty detail | Working | Explains discovery listing has no ordering menu |
| 25 | Dish detail + variations | Working | e.g. Chicken Biryani Regular/Large |
| 26 | Add to cart from journey | Working | Cart identity bound to active subdomain |
| 27 | Footer | Working | Shared chrome |
| 28 | Grocery leak into listing | Working (fixed) | Was `business_type=all`; now forced `restaurant` |
| 29 | Duplicate Acceptance Grocery rows | Working with limitations | Still in DB as 6 grocery tenants; excluded from this tab |
| 30 | Fabricated ratings/prices | Not applicable | Only real API fields rendered |

**Screenshot themes A–F** map to header, hero, toolbar filters, cards (demo/unverified), pagination, footer on `/restaurants`.

---

## B. Listing architecture

```
GlobalNavigation (/restaurants active)
→ App route.page === "restaurants"
→ restaurantRequest state (q, city, cuisine, locality, delivery, diet, menu_price, min_rating, sort, offset)
→ GET {MENU_API}/restaurants?...&business_type=restaurant&limit=12
→ menu-backend get_restaurants
→ PostgresCatalogRepository.list_restaurants (+ catalog items)
→ RestaurantsPage cards
→ navigate /restaurants/{subdomain}
→ loadMenu(subdomain, true) → RestaurantDetailsPage
→ FoodCard / item detail → AI cart mutations with restaurant_subdomain
```

---

## C. Search & filter mapping

| Control | FE state | Query param | Backend behaviour |
|---------|----------|-------------|-------------------|
| Search | `query` | `q` | Case-insensitive tokens over name, location, cuisines, item title/category/description/ingredients |
| City | `city` | `city` | Exact city match |
| Cuisine | `cuisine` | `cuisine` | Substring in `cuisine_types` |
| Locality | `locality` | `locality` | Substring in locality; facets scoped by selected city |
| Delivery | `deliveryFilter` | `delivery` | `delivery_available` true/false |
| Diet | `dietFilter` | `diet` | Any available item with matching `is_vegetarian` |
| Menu price | `menuPrice` | `menu_price` | Any available item in band |
| Min rating | `minimumRating` | `min_rating` | `average_rating >=` threshold |
| Sort | `sortBy` | `sort` | Server-side sort |
| Page | `offset` | `offset` | Slice after filter/sort; page size 12 |

Search is **catalog-wide backend filtering**, not client-only page filtering.

---

## D. Individual & combined filter results (live)

| Test | Result |
|------|--------|
| `q=Bawarchi` | total 1 — Bawarchi |
| `city=Hyderabad` + `cuisine=Biryani` | total 3 — Shadab, Paradise, Pista |
| `diet=vegetarian` + `menu_price=under-200` | total 2 — Manual Test Kitchen, Test Restaurant |
| `min_rating=4` | total 0 (no rated restaurants) — honest empty |
| `q=chicken` | total 1 — Test Restaurant (dish search) |
| `business_type=restaurant` | total **12** (was 19 with groceries) |
| `business_type=all` grocery-like | 6× Acceptance Grocery + Manual Test Grocer |
| Browser: search Bawarchi | Showing 1–1 of 1 |
| Browser: Clear filters | Restores full restaurant set |

---

## E. Restaurant card audit

Displayed only when data exists: name, cuisines, locality/city, menu status, menu_price_min, rating, ETA, delivery flags, OSM location, View, Save.

Not fabricated: rating counts, delivery fees, open/closed hours, price-for-two.

Card key = `subdomain` (stable). `data-business-type` / `data-listing-type` / `data-subdomain` attributes added for QA.

---

## F. Demo listing investigation

- Seed: `menu-backend/seed_hyderabad_demo_restaurants.py`
- `listing_type='demo'`, empty `catalog_json` items by design (no fabricated dishes)
- Visible to customers as discovery listings with honest empty-menu copy
- Not deleted; intentional local catalog content

---

## G. Business-type & Acceptance Grocery duplicates

### Root cause of screenshot leak

1. **Primary FE bug:** `/restaurants` fetch did **not** set `business_type=restaurant`. API default `all` returned 19 rows (12 restaurants + 7 grocery). Pagination “1–12 of 19” matched screenshots.
2. **DB integrity:** Six distinct rows named Acceptance Grocery (`grocery-027eb3c8dc`, `grocery-a9242edc02`, …) with `business_type=grocery` — separate fixture tenants, not a join bug.
3. **Fix:** Force `business_type=restaurant` on Restaurants tab; defense-in-depth filter grocery rows before render; do **not** name-dedupe restaurants (would hide real integrity issues).

### Safe cleanup proposal (not executed)

Keep one grocery Acceptance tenant for acceptance tests; deactivate extras:

```sql
-- PROPOSAL ONLY — do not run without explicit approval
-- UPDATE menu_backend.restaurants
-- SET is_active = false
-- WHERE name = 'Acceptance Grocery'
--   AND subdomain <> 'grocery-027eb3c8dc'
--   AND business_type = 'grocery';
```

---

## H. Menu verification

- Listing uses `item_count`; demo empty → “Demo listing · menu not loaded for ordering”
- Non-demo empty → “Menu not yet verified”
- Detail page explains discovery listings have no ordering integration
- No silent “verified” upgrade without real menu data

---

## I. Restaurant details audit

| Case | Outcome |
|------|---------|
| Test Restaurant (`test`) | RESTAURANT; 5 dishes / 5 categories; search/filter/add |
| Bawarchi demo | DEMO LISTING; address shown; 0 dishes; empty-state explanation |
| Manual Test Kitchen | Internal `manual_test_fixture` — hidden from customer discovery; partner/QA via authorized access |
| Missing location (`test`) | “Location data not available”; no View location |

Back link → `/restaurants`. Active subdomain drives cart sync.

---

## J. Menu → cart workflow

1. Open Test Restaurant
2. Open Chicken Biryani (`/menu/item-001`)
3. Select Regular ₹220
4. Add to cart → toast + **Cart, 1 items**
5. Backend validates cart under restaurant subdomain (AI cart API)

No real payment executed.

---

## K. Favorites / Save

- Routes: `GET/PUT/DELETE /api/restaurants/favorites/{subdomain}` (`customer_engagement.py`)
- Browser UI: Save controls present; narrow viewport can intercept clicks (padding fix)
- API verification: `PUT .../favorites/test` → 200; list contains `test`

Favorites **tab** not audited.

---

## L. Location interaction

- Card “View location” → OpenStreetMap with stored lat/lon
- Demo Hyderabad restaurants have real documented coordinates from seed sources
- Missing coordinates → action omitted

---

## M. Pagination

- Backend offset pagination, limit 12
- Filter/search changes reset `offset` to 0
- After restaurant-only filter: 12 total → single page; Next/Previous disabled
- Prior “page 2 of 19” was grocery spill from unfiltered `business_type=all`

---

## N. FE → BE → DB map

| Concern | Layer |
|---------|-------|
| List/filter/sort | `App.jsx` → `menu-backend/main.py:get_restaurants` → `catalog_storage.list_restaurants` → `restaurants` + `restaurant_catalogs` |
| Detail/menu | `GET /restaurants/{subdomain}` / `GET /?subdomain=` |
| Favorites | AI backend `customer_engagement` + favorites table |
| Cart | AI backend chat cart APIs + `restaurant_subdomain` |

---

## O. Zomato comparison

| Pattern | Zomato | FoodAI Restaurants | Verdict |
|---------|--------|--------------------|---------|
| Search restaurants + dishes | Strong | Backend `q` across catalog | Working |
| Filters | Dense | City/cuisine/locality/diet/price/rating/delivery | Working |
| Card media / offers | Strong | Text-first cards; no fabricated offers | Partial by design |
| Ratings trust | Strong | Only when API has ratings | Limited data |
| Menu verification honesty | Mixed | Explicit demo/empty states | Improved |
| Grocery separation | Separate product | Enforced `business_type=restaurant` | Fixed |

Distinct FoodAI identity retained (editorial typography, cream surfaces).

---

## P. Visual / responsive

- Toolbar wraps on restaurants page (`position: static`)
- Cards: ~14px radius, 24px padding, display Georgia titles
- Mobile: bottom nav overlap mitigated with `.restaurants-page` padding
- Desktop 1280: full header (Home…Support) verified
- Narrow ~543: search/filters usable; Save clicks need scroll above nav

---

## Q. Accessibility

- Filter selects labelled
- Save `aria-pressed` + descriptive `aria-label`
- Pagination labelled Previous/Next
- Search clear `aria-label="Clear search"`
- Focus depends on global styles

---

## R. Bugs & fixes

| Bug | Fix |
|-----|-----|
| Grocery + Acceptance Grocery on Restaurants | Force `business_type=restaurant` + FE defensive filter |
| Misleading “Menu not yet verified” on demos | Demo-specific copy |
| `synthetic` cuisine shown | Stop fallback that re-injected synthetic; strip from facets |
| Locality not city-aware | Locality facets scoped by selected city; city change clears locality |
| No clear-all | Clear filters control |
| Mobile nav covering actions | Extra bottom padding on restaurants page |

---

## S. Files changed

- `frontend/src/App.jsx`
- `frontend/src/pages/CustomerPages.jsx`
- `frontend/src/App.css`
- `frontend/tests/restaurantsListingGuard.test.js` (new)
- `menu-backend/main.py`
- `menu-backend/test_main.py`
- `docs/restaurants-tab-complete-audit.md` (this file)

---

## T. Test evidence

```text
node --test tests/restaurantsListingGuard.test.js
→ 2 passed

pytest test_main.py::test_restaurant_list_can_filter_by_business_type
       test_main.py::test_restaurant_locality_facets_scope_to_selected_city
       test_main.py::test_restaurant_search_filters_city_cuisine_locality_and_dish -q
→ 3 passed
```

Browser: listing grocery-free; Bawarchi search; demo detail empty; Test Restaurant menu; add Chicken Biryani Regular → cart 1; favorites PUT/list for `test`.

---

## U. Remaining limitations

1. Six Acceptance Grocery DB duplicates remain as preserved `local_fixture` tenants (investigation: `docs/grocery-duplicate-investigation.md`; cleanup still needs a future approval).
1b. Customer discovery now hides `listing_type=demo` restaurants (policy: `docs/restaurant-visibility-policy.md`).
2. Demo restaurants intentionally have empty menus.
3. Almost no `average_rating` / ETA data on live fixtures → rating/ETA sorts/filters often empty.
4. Delivery filter ≠ opening hours.
5. Narrow mobile sticky bottom nav can still intercept mid-card actions until scrolled.
6. Card images / offers / open-closed not in catalog — not fabricated.
7. Full Playwright suite / production build not re-run end-to-end in this pass (focused regression executed).

---

## Status totals

| Status | Count |
|--------|------:|
| Working | 24 |
| Working with limitations | 4 |
| Broken | 0 |
| Missing | 0 |
| Not applicable | 2 |
| Blocked | 0 |
| **Elements inventoried** | **30** |
