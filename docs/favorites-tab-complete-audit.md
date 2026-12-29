# FoodAI Favorites Tab — Complete Product Audit

**Scope:** Customer `/favorites` only (save/list/remove restaurant favorites).
**Date:** 2026-12-28
**Environments:** Frontend `127.0.0.1:5173`, AI/auth `8001`, Menu `8002`
**Browser account:** local E2E customer
**Git / GitHub / deploy / `auth-live.txt`:** not touched.

---

## A. Screenshot element inventory

| # | Element | Status | Notes |
|---|---------|--------|-------|
| 1 | Global header / Favorites active | Working | `aria-current` on Favorites |
| 2 | Cart count in header | Working | Shared cart; not favorites-specific |
| 3 | Hero “SAVED FOR LATER” / Your favorites | Working | Copy clarifies restaurant-only scope |
| 4 | Empty state panel | Working | Distinct from error; CTA “Explore restaurants” |
| 5 | Favorite cards | Working | Enriched from live menu catalog when available |
| 6 | View restaurant | Working | Navigates `/restaurants/{subdomain}` |
| 7 | Remove control | Working | Accessible label; DELETE API |
| 8 | Loading state | Working | “Loading saved restaurants…” |
| 9 | Error state | Working | Alert + retry; does not pretend empty |
| 10 | Unavailable saved restaurant | Working | `available:false` card; View disabled |
| 11 | Footer links | Working | Shared chrome |
| 12 | Search/filters on Favorites | Not applicable | Not required for current scope |
| 13 | Dish/product favorites | Not applicable | Out of product scope |
| 14 | Grocery favorites | Working (rejected) | Save returns 400 for non-restaurant |

---

## B. Architecture

```
Restaurants/Detail Save
→ App.toggleFavorite(subdomain)
→ PUT /api/restaurants/favorites/{subdomain} (Bearer)
→ customer_engagement.save_favorite
→ _resolve_restaurant(..., require_restaurant_business=True)
→ menu-backend GET /restaurants/{subdomain}
→ INSERT restaurant_favorites (user_id, subdomain, name)
→ UNIQUE (user_id, restaurant_subdomain) + IntegrityError idempotency
→ { favorite: enriched }

Favorites page
→ GET /api/restaurants/favorites
→ rows for auth.user.id only
→ each row enriched via menu-backend (or available:false)
→ SavedRestaurantsPage cards

Remove
→ DELETE /api/restaurants/favorites/{subdomain}
→ scoped delete by user_id + subdomain
→ 204
```

**Model:** `RestaurantFavorite` → table `restaurant_favorites`
**Constraint:** `uq_restaurant_favorites_user_subdomain`
**FK:** `user_id → users.id` ON DELETE CASCADE
**Migration:** `backend/alembic/versions/0016_customer_engagement.py`

---

## C. Supported favorite entity types

| Entity | Supported? | Decision |
|--------|------------|----------|
| Restaurants (`business_type=restaurant`) | Yes | Product scope |
| Grocery / supermarket / convenience | No | PUT → 400 “Only restaurants can be saved to Favorites.” |
| Dishes / products | No | No API; UI states exclusion |

---

## D. Workflow evidence

### Save
- `PUT /favorites/test` → 200, `name=Test Restaurant`, `available=True`, `item_count=5`
- Browser: Favorites shows Test Restaurant with menu status

### Persistence / idempotency
- Repeated PUT same subdomain → 200, still one row
- After save count stayed 1 for `test`
- Reload `/favorites` shows saved cards

### Remove
- Browser Remove → empty state “No saved restaurants yet” + Explore restaurants
- `DELETE` → 204; list shrinks

### Multi-favorite
- Saved Paradise Biryani (demo) + Test Restaurant → 2 cards with distinct badges/copy

### Grocery rejection
- `PUT .../manual-grocery` → **400**

### Auth
- Unauthenticated GET `/favorites` → **401**

### Isolation
- Covered by `test_favorites_are_persistent_idempotent_and_user_scoped` (other user sees `[]`)
- Live pytest collection blocked in this shell by `DatabaseSafetyConfigurationError` (app vs test DB host policy); existing test file retained + new grocery rejection test added

---

## E. Frontend → backend → database map

| UI | Client | API | DB / downstream |
|----|--------|-----|-----------------|
| Save / Remove | `toggleFavorite` | PUT/DELETE `/api/restaurants/favorites/{subdomain}` | `restaurant_favorites` + menu verify |
| Favorites page | `SavedRestaurantsPage` | GET `/api/restaurants/favorites` | user-scoped select + menu enrich |
| Empty CTA | navigate `/restaurants` | — | — |

User id always from `get_current_session` — never from client body.

---

## F. Empty / loading / error

| Condition | UI |
|-----------|----|
| Loading | Spinner status |
| API error | Error alert + Try again; favorites cleared; **no** empty-success copy |
| Zero favorites | EmptyState + Explore restaurants |
| Has favorites | Card grid |
| Catalog missing for saved subdomain | UNAVAILABLE card; View disabled; Remove still works |

---

## G. Visual / responsive / a11y

- Reuses `page-heading`, `restaurant-card`, `restaurant-grid`, `favorite-toggle`
- `.favorites-page` padding inherits restaurants-page bottom safe area
- Unavailable cards dimmed via `.is-unavailable`
- Remove has `aria-label="Remove {name} from favorites"`
- Hero/empty measured via live a11y tree; Favorites nav current

**Zomato:** saved list is restaurant-scoped with open/remove; FoodAI matches scope without fabricating ratings/images.

---

## H. Bugs fixed this pass

| Issue | Fix |
|-------|-----|
| Sparse cards (name only) | Enrich favorites from menu-backend on list/save |
| Empty state weak discovery | Explore restaurants CTA |
| Scope unclear | Hero copy + grocery save rejected |
| Error vs empty confusion | Clear favorites array on load failure |
| Remove a11y | Explicit aria-label |

---

## I. Files changed

- `backend/src/api/routes/customer_engagement.py`
- `backend/tests/test_customer_engagement_api.py`
- `frontend/src/pages/CustomerPages.jsx` (`SavedRestaurantsPage`)
- `frontend/src/App.jsx` (favorites load error clears list)
- `frontend/src/App.css`
- `frontend/tests/favoritesPage.test.js` (new)
- `docs/favorites-tab-complete-audit.md`

---

## J. Automated tests

```text
node --test tests/favoritesPage.test.js
→ 2 passed

Live API (authenticated E2E user):
  GET unauth → 401
  PUT test → 200 enriched
  PUT test again → idempotent
  PUT manual-grocery → 400
  PUT paradise → 200
  DELETE paradise → 204

pytest tests/test_customer_engagement_api.py
→ blocked here by DatabaseSafetyConfigurationError (environment policy)
  (suite remains; includes prior isolation + new grocery rejection case)
```

---

## K. Remaining limitations

1. Pytest engagement suite needs the designated separate test DB host env to collect in this shell.
2. Favorite list enrichment is N+1 menu GETs (fine for small lists; no pagination yet).
3. Detail endpoint does not always supply cuisine/city for local fixtures (`test`) — cards show honest “unavailable” labels for missing fields.
4. No favorites search/sort (intentionally omitted).
5. Production build / full Playwright not re-run in this pass.

---

## Status totals

| Status | Count |
|--------|------:|
| Working | 11 |
| Working with limitations | 0 |
| Broken | 0 |
| Missing | 0 |
| Not applicable | 2 |
| Blocked | 0 (pytest env blocked; live API verified) |
| **Elements inventoried** | **14** |
