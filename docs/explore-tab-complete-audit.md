# FoodAI Explore Tab — Complete Product Audit

**Scope:** Customer `/menu` Explore experience only (menu discovery, search, filters, sort, dish details, cart add).
**Date:** 2026-12-28
**Environments:** Frontend `127.0.0.1:5173`, Menu `8002` via `/menu-api`, AI/auth `8001`
**Browser account:** local E2E customer
**Git / GitHub / deploy / `auth-live.txt` / private `.env` overwrite:** not touched.

---

## A. Screenshot element inventory

Route observed: `/menu` with active restaurant **Hotel Shadab** (`hotel-shadab-charminar`).

| # | Element | Status | Notes |
|---|---------|--------|-------|
| 1 | FoodAI logo / home | Working | Shared chrome |
| 2 | Nav: Explore active | Working | `aria-current` on Explore |
| 3 | Selected restaurant identity | Working | Hero kicker `HOTEL SHADAB`; header store identity when desktop |
| 4 | Cart | Working | Tenant-scoped count |
| 5 | Logged-in customer / account menu | Working | Shared chrome |
| 6 | Hero kicker | Working | Restaurant name uppercased |
| 7 | Hero “Explore the menu” | Working | Dark radial/gradient hero + decorative ring |
| 8 | Hero supporting copy | Working | Demo-aware vs live-menu copy |
| 9 | Search dishes or ingredients | Working | Client-side on loaded menu; clear control |
| 10 | Sort control | Working | Recommended = API/menu order; price/name flatten list |
| 11 | Category chips | Working | From real `category` fields; All + restaurant categories |
| 12 | All dishes / Vegetarian / Non-vegetarian | Working | Explicit `is_vegetarian` / labels only |
| 13 | Price filter | Working | Any / Under ₹200 / ₹200–₹400 / Over ₹400; missing prices excluded when filtering |
| 14 | Available now checkbox | Working | Per-item availability flags only (not restaurant hours) |
| 15 | Dish count label | Working | Filtered count; loading label while fetching |
| 16 | Dish cards | Working | When catalog has items (e.g. Test Restaurant) |
| 17 | Empty / demo empty state | Working | Demo ≠ API error; CTA Browse restaurants |
| 18 | Error + Try again | Working | Verification/network failures only |
| 19 | Dish details `/menu/:id` | Working | Variations, qty, Add to cart |
| 20 | Footer links | Working | Explore / Ask FoodAI / My orders |
| 21 | Mobile bottom nav | Working with limitations | Can intercept mid-viewport clicks on short panes; dish purchase row sticky above nav |

**Counts:** Working 19 · Working with limitations 1 · Broken 0 · Missing 0 · N/A 0 · Inventoried 21

---

## B. Architecture and API mapping

```
Browser /menu
→ App route page "menu"
→ active restaurant = localStorage `food_agent_restaurant_subdomain`
  (written only after successful menu envelope verify)
→ loadMenu(subdomain)
→ GET /menu-api/?subdomain={subdomain}  → menu-backend:8002 get_menu
→ PostgresCatalogRepository.get_restaurant(subdomain)
→ restaurants + restaurant_catalogs / items
→ response: restaurant_name, subdomain, business_type, listing_type,
            item_count, available_item_count, categories, items[]
→ App setMenu + setRestaurantMetadata
→ visibleMenu (search + category) → sortedMenu (sort)
→ MenuPage (diet + price + available-now) → FoodCard / EmptyState
→ Add → manualCartRequest("add") with activeRestaurantContext.subdomain
→ AI backend cart APIs (session + restaurant subdomain)
```

| Concern | File / symbol |
|---------|----------------|
| Route | `App.jsx` `parseRoute` `/menu`, `/menu/:itemId` |
| Menu load | `App.jsx` `loadMenu` |
| Search/category | `App.jsx` `visibleMenu` |
| Sort | `App.jsx` `sortedMenu` + `getItemPrice` |
| Diet/price/available | `CustomerPages.jsx` `MenuPage` |
| Cards | `FoodCatalog.jsx` `FoodCard` |
| Availability util | `utils/menu.js` `isMenuItemAvailable` |
| Menu API | `menu-backend/main.py` `get_menu` |
| Detail API (restaurant page) | `GET /restaurants/{subdomain}` |

Search is **client-side on the currently loaded restaurant menu**, not a global search endpoint.

---

## C. Hotel Shadab empty-menu root cause

**Verdict: genuine empty demo discovery listing — not a frontend filter bug, not a silent tenant mismatch, not a failed API mistaken as empty.**

Evidence (live menu-backend after restart with envelope fix):

```text
GET http://127.0.0.1:8002/?subdomain=hotel-shadab-charminar
→ 200
→ restaurant_name=Hotel Shadab
→ subdomain=hotel-shadab-charminar
→ business_type=restaurant
→ listing_type=demo
→ item_count=0
→ items=[]

GET /restaurants/hotel-shadab-charminar
→ listing_type=demo, item_count=0
```

| Hypothesis | Result |
|------------|--------|
| 1. Zero dishes in catalog | **True** for this demo listing |
| 2. Catalog has rows but API omits | False — item_count 0 matches items[] |
| 3. Wrong restaurant context | False — name/subdomain match |
| 4. Tenant mismatch | False — envelope requires `data.subdomain === requested` |
| 5. API error shown as empty | **Was** a prior UX defect; fixed |
| 6. Frontend filters hide all | False — item_count 0 before filters |
| 7. Inactive/unavailable only | False — no items at all |

**Prior defect:** `GET /` omitted `listing_type` / `item_count`, so Explore treated successful empty demo as a verification-style empty error (“The restaurant returned an empty menu”).

**Fix:** `get_menu` returns `listing_type`, `item_count`, categories, location fields. Explore shows **Menu not yet verified** for `listing_type === "demo"` and **This menu is empty** for successful non-demo empty catalogs. API failures keep the error + Try again path. Successful empties are no longer set as `menuError`.

No dummy dishes inserted. No silent restaurant switch. Demo not marked verified.

---

## D. Tenant isolation

| Scenario | Result |
|----------|--------|
| Explore after `/restaurants/hotel-shadab-charminar` | Hero HOTEL SHADAB; ls=`hotel-shadab-charminar` |
| Explore after `/restaurants/test` | TEST RESTAURANT; 5 dishes |
| Refresh `/menu` | Uses saved verified subdomain |
| Cart on Test then open Shadab | Header cart **0** (lines filtered by active subdomain) |
| Envelope identity check | Rejects mismatched subdomain / invalid items |

Stale localStorage cannot invent a menu: load must verify envelope; failures clear metadata and show error.

---

## E. Search

- Scope: loaded restaurant menu only (title, description, category, brand, cuisine, tags, labels, ingredients, search_terms).
- Case-insensitive token AND matching.
- Composes with category (App) and diet/price/available (MenuPage).
- Clear search restores full list.
- Browser: `paneer` → only Paneer Butter Masala.

---

## F. Dietary filters

- Source: `is_vegetarian` / `is_veg` / `vegetarian` booleans and VEG / NON-VEG labels.
- Unknown dietary state is **not** inferred from name/image; unknown dishes drop out of veg and non-veg filters.
- FoodCard badge only when diet is known.
- Browser: Vegetarian + Under ₹200 → Paneer, Masala Dosa, Veg Fried Rice.

---

## G. Price filter

- Source: `base_price` or `variation.price` from API (INR via `formatCurrency`).
- Missing/non-numeric prices are excluded when a price band is active (not treated as ₹0).
- Backend remains source of truth on cart/checkout.

---

## H. Available now

- Means **menu-item** availability (`available` / `is_available` / `is_active` / status), via `isMenuItemAvailable`.
- Not restaurant open hours, not inventory systems, not delivery ETA.
- A dish is orderable only if item flags allow; restaurant open ≠ automatic orderability.

---

## I. Sorting

| Option | Meaning |
|--------|---------|
| Recommended (menu order) | Stable API/catalog order; category sections preserved |
| Price low/high | Numeric `getItemPrice`; **flattened** list (not category-bound) |
| Name | `localeCompare` on title; flattened |

**Defect fixed:** With one dish per category, price/name sorts looked like no-ops because category grouping restored original section order. Non-recommended sorts now flatten.

No invented popularity algorithm.

---

## J. Menu categories

- Derived from real item `category` / `category_name` / `menu_category`.
- Test Restaurant live categories: Biryani, Indian Vegetarian Mains, Breakfast, Rice and Pulao, Non-Vegetarian Starters.
- Empty categories omitted; uncategorized → “From the menu”.
- No fabricated Starters/Mains taxonomy beyond backend data.

---

## K. Dish cards and details

Cards show backend title, description, category badge, diet badge (when known), price/from-price, availability, Add.
Multi-variation items open `/menu/:id` for option selection before add.
Missing description uses honest fallback copy (not invented ingredients).

---

## L. Cart integration

| Check | Result |
|-------|--------|
| Add with variations | Opens detail; Regular/Large prices from API |
| Add from detail | Cart 1 → 2; toast “Quantity updated for Chicken Biryani” |
| Subdomain on lines | `restaurant_subdomain` filter for header count |
| Switch to Shadab | Cart shows 0 for that tenant context |
| No real payment | Not exercised |

---

## M. Empty / loading / error

| Condition | UI |
|-----------|----|
| Loading | “Setting the table…” |
| Demo empty (`listing_type=demo`, item_count=0) | Menu not yet verified + Browse restaurants |
| Successful empty non-demo | This menu is empty + Try again (refetch) |
| Filters/search miss | No dishes found (not empty catalog) |
| API/verify failure | Error alert + Try again |
| catalogEmpty uses `item_count` | Prevents search/category empties looking like empty catalogs |

Try again calls `loadMenu(getSavedRestaurantSubdomain())`; preserves App search/sort state; MenuPage local filters remain.

---

## N. Zomato / Zepto comparison (usability only)

| Pattern | Zomato / Zepto | FoodAI Explore |
|---------|----------------|----------------|
| Restaurant identity | Strong store context | Hero kicker + metadata locality |
| Search | Deep menu search | Client search on loaded menu (honest scope) |
| Diet | Veg/non-veg toggles | Same; no name inference |
| Categories | Horizontal chips | Sticky category chips from API |
| Empty demo | Usually not sold as orderable | Explicit “not yet verified” |
| Add | Quick add / customize | Add or detail for variations |

FoodAI identity retained; no proprietary assets copied.

---

## O. Visual / responsive / a11y

- Hero: dark gradient, decorative ring, Georgia display title (existing system).
- Sticky search toolbar; sticky categories.
- Narrow Android / short browser pane: mobile nav fixed; dish purchase row sticky above nav after fix.
- Search has accessible label/`inputId`; sort/price selects labelled; diet buttons `aria-pressed`.
- Focus styles exist for quantity/add controls in shared CSS.

---

## P. Defects fixed this pass

| Defect | Layer | Fix |
|--------|-------|-----|
| Demo empty shown as API/empty error | menu `GET /` + App + MenuPage | Return `listing_type`/`item_count`; honest demo/empty/error states |
| Filter miss mistaken for empty catalog | MenuPage | Use `restaurantMetadata.item_count` for catalogEmpty |
| Price filter treated missing as ₹0 | MenuPage | Require finite price when band active |
| Recommended label opaque | MenuPage | “Recommended (menu order)” |
| Sort no-op under category groups | MenuPage | Flatten when sort ≠ recommended |
| Dish Add covered by mobile nav | App.css | Sticky `.dish-purchase-row` above mobile nav |

---

## Q. Files changed

- `menu-backend/main.py` — `get_menu` envelope (`listing_type`, counts, categories, location)
- `menu-backend/test_main.py` — envelope + demo empty listing tests
- `frontend/src/App.jsx` — do not treat successful empty as menuError; MenuPage props/retry
- `frontend/src/pages/CustomerPages.jsx` — Explore empty IA, price/diet honesty, flatten sort
- `frontend/src/App.css` — mobile dish purchase sticky clearance
- `frontend/tests/exploreMenuEmpty.test.js` — new
- `docs/explore-tab-complete-audit.md` — this file
- `docs/cross-tab-pending-issues.md` — new tracker

Home / Restaurants / Favorites tab product surfaces were not reopened except shared files required for Explore (`App.jsx`, `CustomerPages.jsx`, `App.css`).

---

## R. Automated and browser evidence

```text
node --test tests/exploreMenuEmpty.test.js
→ 2 passed

pytest test_main.py::test_valid_menu_request
       test_main.py::test_get_menu_exposes_demo_listing_type_for_empty_catalogs -q
→ 2 passed
```

Browser:

- Hotel Shadab `/menu` → HOTEL SHADAB, 0 dishes, “Menu not yet verified”, Browse restaurants (not error copy).
- Test Restaurant → 5 dishes, real categories/prices/diet badges.
- Search `paneer` → single match; clear restores list.
- Veg + Under ₹200 → 3 veg dishes under ₹200.
- Sort price-low → Masala Dosa ₹100 … Chicken Biryani ₹220 under “Price: low to high”.
- Add Chicken Biryani Regular → cart 2; switch to Shadab → cart 0.

---

## S. Remaining manual / optional

1. Full desktop width pixel pass outside the short embedded browser pane.
2. Intentional API kill / timeout UX (error path code-reviewed; live kill not forced).
3. Production build / full Playwright suite (not re-run; focused regressions passed).
4. Grocery Explore context if product later routes grocery catalogs through `/menu`.

---

## Status

Explore tab audit complete for acceptance criteria in this pass. Awaiting explicit instruction before any other tab.
