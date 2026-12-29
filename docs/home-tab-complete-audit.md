# FoodAI Home Tab — Complete Product Teardown & Audit

**Scope:** Customer Home route `/` only. No other tabs changed for this completion pass.
**Date:** 2026-12-28 (final completion pass)
**Environments:** Frontend `127.0.0.1:5173`, Menu via `/menu-api` → `8002`, AI `8001`
**Account used:** `manual-customer@example.test` (local synthetic)
**Git / GitHub / deploy / `auth-live.txt` / office credentials:** not touched.

---

## A. Home tab element inventory (final)

| # | Element | Status | Notes |
|---|---------|--------|-------|
| 1 | Site header (logo, nav, cart, account) | Working | Shared chrome; Home active state verified |
| 2 | Mobile bottom nav | Working with limitations | Fixed; short viewports still tight |
| 3 | Full-bleed food hero | Working | Dark immersive hero, collage, scroll cue |
| 4 | Hero headline “Good food. Good mood.” | Working | Hardcoded brand copy |
| 5 | Hero search + grouped suggestions | Working | Debounced catalog search: menu + restaurants + grocery + products; submit → `/menu` |
| 6 | Search clear control | Working | Single React `Clear search`; native WebKit cancel suppressed |
| 7 | Explore menu CTA | Working | → `/menu` |
| 8 | Ask FoodAI CTA | Working | → `/assistant` |
| 9 | Ordering-from + delivery address CTA | Working with limitations | Shows active tenant; “Add/Change address” → checkout address form (`sessionStorage`). No saved-address API / serviceability gate |
| 10 | Editorial motion section | Working | Grocery vs restaurant copy when `business_type` is grocery/supermarket/convenience |
| 11 | Category / aisle chips | Working | Restaurant: “EXPLORE BY CRAVING”; Grocery: “SHOP BY AISLE” (e.g. All items / Produce) |
| 12 | Cuisine facet chips + counts | Working | From `GET /restaurants?business_type=restaurant` facets |
| 13 | View all restaurants | Working | → `/restaurants` |
| 14 | Highest rated listings | Working with limitations | Shown only when ratings exist |
| 15 | Explore restaurants cards | Working | Restaurant-only after `business_type` filter |
| 16 | Nearby grocery & essentials | Working | Deduped grocery listings; separate from restaurants |
| 17 | Essentials SKU strip | Working with limitations | Live `/products` rows; Add navigates to store (tenant-safe cart). OOS disabled |
| 18 | Featured dishes/items | Working | Unique titles; grocery context uses “FROM THIS STORE” |
| 19 | AI callout | Working | → `/assistant` |
| 20 | Product story hero | Working | Marketing; CTA → `/assistant` |
| 21 | Ordering Intelligence panel | Working with limitations | Lazy AI `8001`; active subdomain |
| 22 | Global footer links | Working | Explore menu / Ask FoodAI / My orders |
| 23 | Full address picker + geolocation gate | Missing / Not applicable on Home | Checkout owns address capture; no Home saved-address list API |
| 24 | Promotional offer carousel | Not applicable on Home | Offers exist on **Cart** via `GET /api/offers` — not fabricated on Home |
| 25 | Voice search | Not applicable | Not a product requirement; no nonfunctional mic icon |
| 26 | Pure-veg / open-closed / delivery fee on cards | Missing / partial | ETA & delivery flags when API provides them |

**Screenshot mapping**

| Screenshot theme | App section | Route context |
|------------------|-------------|---------------|
| A Restaurant discovery | `home-restaurant-discovery` | `/` |
| B Dish discovery | Featured `FoodCard` grid | Active tenant menu |
| C Dark brand story | `home-product-story` | `/` |
| D Ordering Intelligence + footer | Panel + `GlobalFooter` | `/` |
| E Grocery/store editorial | `home-editorial` | Active store/restaurant |
| F Main food hero + search | `home-hero` | `/` |
| Issue A All/Produce | Category section under grocery tenant | `/` with Acceptance Grocery selected |
| Issue B duplicate X | Hero `SearchBar` | `/` |

---

## B. ISSUE A — All / Produce (“Explore by craving”)

### Investigation answers

1. **Component:** `HomePage` → `CategoryNavigation` (`FoodCatalog.jsx`).
2. **Purpose:** Filter the **active tenant’s catalog categories**, then navigate to `/menu` with that category selected.
3. **Why “All” and “Produce”:** Acceptance Grocery’s live catalog has a single aisle category named **Produce** (fresh fruit SKUs: Organic Apples, Organic Pears). The chips are **not** invented Home filters — they are the store’s menu categories.
4. **Produce meaning:** Grocery aisle for fresh produce (fruit), not a restaurant cuisine and not a global marketplace taxonomy.
5. **Endpoint:** Categories come from the already-loaded menu (`GET /menu-api/?subdomain=` or restaurant detail). No separate category API.
6. **Tables:** `menu_backend.restaurants` + `restaurant_catalogs.catalog_json` (`business_type=grocery`).
7. **All selected:** Shows all items in that store’s catalog on `/menu`.
8. **Produce selected:** Filters `/menu` to the Produce aisle only (verified: Produce `aria-pressed=true`, region “Produce”).
9. **Results differ:** Yes — Produce shows only produce SKUs.
10. **Counts:** Correct for the fixture (2 Produce items).
11. **Intentional?** Yes — category chips mirror the active catalog. The **labeling** as “craving” was wrong for grocery.
12. **Duplication?** Related to restaurant cuisine chips (catalog-wide facets) but different purpose: aisle/category for the **selected** tenant vs cuisine browse across restaurants.

### Final IA

| Context | Eyebrow | Heading | All chip | Behaviour |
|---------|---------|---------|----------|-----------|
| Restaurant | EXPLORE BY CRAVING | What sounds good? | All dishes | Menu categories |
| Grocery / supermarket / convenience | SHOP BY AISLE | What do you need? | All items | Store aisles (e.g. Produce) |

Supporting copy explains Produce as fresh fruit. Editorial / featured sections also switch grocery wording (“THE AISLES…”, “FROM THIS STORE”).

**Not done:** Inventing fake Zomato/Zepto category taxonomies or hardcoding aisle lists unrelated to catalog data.

---

## C. ISSUE B — Duplicate search X controls

### Root cause

`SearchBar` uses `type="search"` (mobile search keyboard). Chromium draws a **native** `::-webkit-search-cancel-button` **and** the app renders a custom React clear button (`aria-label="Clear search"`). Screenshot showed both.

### Fix

1. Keep one React clear button that calls `onChange("")` (updates `searchQuery` state).
2. Suppress native cancel/decoration via CSS on `.catalog-search input[type="search"]` (`appearance: textfield` + `::-webkit-search-cancel-button { display: none }`).
3. Keep panel open while typing (`setSearchOpen(true)` on change ≥2 chars); blur close skips if focus remains inside `.home-search-shell`.

### Verification

- Accessibility tree: exactly one `Clear search` while query present.
- Clear empties input, removes clear button, closes suggestions.
- Narrow mobile (390×844): single clear; no horizontal overflow.
- Unit tests: `frontend/tests/homeSearchClear.test.js` (3 passed).

---

## D. Remaining capability decisions

### Address picker

- **Scope decision:** Lite CTA only on Home.
- Shows delivery preview from `sessionStorage` checkout address when present.
- “Add address” / “Change address” navigates to checkout address capture.
- **Not built:** Saved-address list API, service-area matrix, silent geolocation.
- **Status:** Working with limitations / remaining gap vs Zomato–Zepto location-first UX.

### Global search

- **Implemented on Home:** Debounced (280ms) parallel fetches:
  - `GET /menu-api/restaurants?q=&business_type=restaurant`
  - `GET /menu-api/restaurants?q=&business_type=grocery`
  - `GET /menu-api/products?q=&available_only=true`
  - Client filter of active menu items
- Grouped listbox: From this menu / Restaurants / Grocery stores / Products.
- Enter still navigates to `/menu` with query for client filter there.
- **Status:** Working (catalog-backed discovery; not a separate search microservice).

### Promotions

- Legitimate offers load on **Cart** (`GET /api/offers`).
- **Home:** no promo carousel — omit rather than fabricate discounts.
- **Status:** Not applicable on Home.

### Voice search

- Not a stated product requirement; unsupported browsers / mic privacy risk.
- **Status:** Not applicable (intentionally omitted; no dead mic icon).

### SKU / stock grid

- Home “Essentials from grocery stores” uses real `/products` per grocery subdomain.
- Availability reflected (unavailable Add disabled).
- Add routes into the owning store so cart/stock checks stay tenant-correct.
- **Status:** Working with limitations (preview strip, not full Zepto aisle grid).

---

## E. Element → frontend → backend map (updated)

### Hero search suggestions
1. `SearchBar` + `.home-search-results` listbox
2. State: `searchQuery` (App) + `searchOpen` / `searchHits` (HomePage)
3. HTTP: restaurants (×2 business types) + products on menu-backend
4. Menu matches: client-side on loaded `menu`
5. Clear: React button → `setSearchQuery("")`

### Category / aisle chips
1. `categories` from loaded menu
2. `onCategory` + `navigate("/menu")`
3. Menu page filters by `selectedCategory`

### Grocery essentials
1. App loads grocery listings then `GET /products?subdomain=&available_only=false`
2. Home renders up to 4 SKUs; navigate to store for add

### Featured Add
1. `FoodCard` → AI cart mutation for active subdomain

### Ordering Intelligence
1. `GET /api/ordering-intelligence?...&subdomain=` with active subdomain

---

## F. Database / tenant integrity

- Authority: Postgres `restaurants` + `restaurant_catalogs.catalog_json`.
- `business_type` separates restaurant vs grocery discovery.
- Multiple Acceptance Grocery fixture rows still exist; Home grocery strip **name-dedupes** (prefers `manual-*`) — ops cleanup optional.
- Test Restaurant menu restored to unique dishes earlier; featured dedupe by title remains as safety net.
- Invalid `localStorage` subdomain (e.g. `manual-test-kitchen`) 404s menu — use real subdomains (`test`, `grocery-027eb3c8dc`).

---

## G. Browser scenario evidence (this pass)

| Scenario | Result |
|----------|--------|
| Grocery Home aisle IA | SHOP BY AISLE / All items / Produce; explanation copy present |
| Produce chip | → `/menu` with Produce pressed; Produce region |
| Restaurant Home craving IA | EXPLORE BY CRAVING + menu categories |
| Search “biryani” | Listbox: menu Chicken Biryani, restaurants, products |
| Clear search | Query cleared; panel gone; one clear control beforehand |
| Duplicate X | Only React clear visible |
| Essentials strip | Milk/Rice/Apples Add; Oil unavailable disabled |
| Featured dishes (test) | Biryani, Paneer, Dosa, Fried Rice |
| Mobile 390px | Search usable; no horizontal overflow |
| Address CTA | Add address present |

---

## H. Automated tests

```text
frontend: node --test tests/homeSearchClear.test.js
→ 3 passed

menu-backend: pytest test_main.py::test_restaurant_list_can_filter_by_business_type
              test_main.py::test_restaurant_discovery_lists_configured_service_catalogs -q
→ 2 passed
```

---

## I. Files changed (this completion pass)

- `frontend/src/pages/CustomerPages.jsx` — aisle/craving IA, grocery editorial/featured copy, search open/blur fix, discovery search (prior), address CTA (prior), essentials strip (prior)
- `frontend/src/components/FoodCatalog.jsx` — SearchBar clear + comment (prior)
- `frontend/src/App.css` — native search cancel suppression; home search panel styles
- `frontend/src/App.jsx` — grocery products / delivery preview props (prior)
- `frontend/tests/homeSearchClear.test.js` — clear + aisle + search-open regression
- `docs/home-tab-complete-audit.md` — this document
- Menu-backend `business_type` work from earlier Home audit (unchanged this pass)

---

## J. Status totals (final)

| Status | Count |
|--------|------:|
| Working | 16 |
| Working with limitations | 5 |
| Broken | 0 |
| Missing / partial | 2 |
| Not applicable (documented) | 3 |
| Blocked | 0 |
| **Elements inventoried** | **26** |

---

## K. Remaining limitations (honest)

1. No Zomato-style saved delivery pin / serviceability on Home.
2. Offer carousel intentionally absent on Home (cart owns offers).
3. Voice search intentionally absent.
4. Demo restaurants often lack live open/closed, fee, distance.
5. Acceptance Grocery still missing city/locality in DB.
6. Surplus Acceptance Grocery DB fixtures (UI dedupes).
7. Full Zepto-scale aisle browsing remains on store/menu pages, not Home.

---

## L. Compliance

- No other customer tabs redesigned in this pass (menu only used to verify Produce filter destination).
- Zero Git / GitHub / Origin / commit / push / deploy / upload.
- `auth-live.txt` not read.
- Private `.env` not overwritten.
- No real SMS / email / payment charges.
- Docker volumes / production DB not reset.
