# Batch 19 — Final Acceptance, Cross-Tab Defect Closure & Release Verification

**Date:** 2026-12-29
**Branch (expected):** `feature/persistence-build-001`
**Executor:** Autonomous coding agent (local Cursor)
**Scope:** Address CRUD + honest serviceability; Explore timeout ≠ empty; FoodAI prefs/fallback isolation; notifications lifecycle evidence; restaurant regression; grocery dedupe decision; isolated migration roundtrip; browser/e2e/build; documentation.

**Protections confirmed:** No Git operations. No deploy. `auth-live.txt` untouched. Private `.env` not overwritten. Live disposable app DB (`food_ordering_ci`) not wiped. Destructive migration roundtrips used only `food_ordering_migration_ci`. No real payments / Email / SMS.

---

## 1. Starting state and classification

Authoritative inputs: `docs/batch-18-cross-tab-closure-report.md`, `docs/cross-tab-pending-issues.md`, `docs/application-manual-testing-index.md`, plus tab audits.

| Class | Batch 18 carry-forward | Batch 19 outcome |
|-------|------------------------|------------------|
| Reproducible defects | Explore timeout messaging soft; no persisted saved-address API | **Fixed** |
| Incomplete product functionality | Home address CRUD / checkout picker | **Implemented** (checkout + API) |
| Browser/manual acceptance | Notifications matrix; restaurant filters; P-17 live chat | Partially automated; remainder **user manual** |
| Environment blockers | Full `RunDbTests` on live API DB; live Gemini | Migration isolated OK; Gemini **not claimed** |
| Product decisions needing approval | Grocery Acceptance Grocery duplicates; demo visibility | **Awaiting approval** (data unchanged) |
| Accepted limitations | Sparse restaurant metadata; no fabricated ratings/ETA | Preserved |

---

## 2. Defects found, root causes, and fixes

| Defect | Root cause | Fix |
|--------|------------|-----|
| Saved addresses were session/checkout-only | No `user_delivery_addresses` table / API | Alembic `0029_user_delivery_addresses`, model, service, `/api/addresses` CRUD, checkout picker + update/default/delete |
| Serviceability fabricated or absent | No zone-backed check at checkout | `evaluate_postal_serviceability` against active `DeliveryZone` postal JSON; honest `zones_configured=false` / `serviceable=null` message; checkout blocks only when zones configured and PIN outside |
| Menu timeout looked like generic/empty failure | Catch path collapsed messages | `loadMenu` preserves timeout vs unreachable vs verify failure; empty success remains non-error |
| Prefs AI unit test hit live Gemini / fallback | Patch of `_model_with_tools` bypassed by `_invoke_model_with_tools` rebuild | Tests patch `_invoke_model_with_tools`; fallback summarizes tool preference payloads and applies diet/spice/cuisine hints |
| Checkout address manage actions unstyled | Used non-existent `secondary-button` class | Switched to `secondary-action` + CSS for action row |

---

## 3. Files changed (Batch 19)

**Backend**

- `backend/alembic/versions/0029_user_delivery_addresses.py`
- `backend/src/db/models/user_delivery_address.py`
- `backend/src/db/models/__init__.py`
- `backend/src/services/delivery_addresses.py`
- `backend/src/api/routes/delivery_addresses.py`
- `backend/src/api/router.py`
- `backend/src/api/routes/cart.py` (checkout serviceability gate)
- `backend/src/agents/nodes/chatbot.py` (preference-aware fallback)
- `backend/tests/test_delivery_addresses_api.py` (new)
- `backend/tests/test_preferences_ai.py`

**Frontend**

- `frontend/src/App.jsx` (Explore timeout messaging — carried from earlier Batch 19 work)
- `frontend/src/pages/CustomerPages.jsx` (checkout saved-address CRUD controls + Home copy)
- `frontend/src/App.css` (saved-address action layout)
- `frontend/tests/exploreMenuEmpty.test.js` (timeout assertion)

**Docs**

- `docs/batch-19-final-acceptance-report.md` (this file)
- `docs/cross-tab-pending-issues.md`
- `docs/application-manual-testing-index.md`

---

## 4. Home — address CRUD and serviceability

### API / integration (Passed by API/integration automation)

| Case | Result |
|------|--------|
| Unauthenticated GET `/api/addresses` → 401 | Passed |
| Create / list / patch label / delete | Passed (`test_delivery_addresses_api.py`) |
| Cross-user ownership (other user 404 / empty list) | Passed |
| Duplicate label → 422 | Passed |
| Serviceability with no zones → `serviceable=null`, honest message | Passed |
| Serviceability with zone covering `500034` → true; `560001` → false | Passed |
| Live API smoke (signup → verify → CRUD → delete) against disposable `food_ordering_ci` | Passed |
| Checkout gate when zones configured and PIN unserviceable | Implemented (422 path in cart checkout) |

### Browser automation

| Case | Result |
|------|--------|
| Home “Manage delivery address” → checkout | Passed by browser automation |
| Checkout delivery form + save checkbox | Passed by browser automation |
| PIN `500034` shows zone serviceability status | Passed by browser automation (`Deliveries are available in the Batch19 Zone …`) |
| Full place-order with saved-address roundtrip | Not tested (avoided unnecessary order noise; API covered) |
| User-performed manual matrix | Not tested (preserve for user) |

---

## 5. Explore — timeout and empty catalogs

| Case | Evidence | Result |
|------|----------|--------|
| Successful menu (Manual Test Kitchen) | Browser Explore `/menu` | Passed by browser automation |
| Demo empty (Hotel Shadab) | Menu API `listing=demo items=0`; UI “Menu not yet verified” | Passed by browser automation + API |
| Timeout ≠ empty | Playwright delayed `/menu-api/**` >15s → alert `The menu request timed out. Please try again.` and no “empty menu” | Passed by browser automation |
| Connection refused / abort | Playwright `route.abort` → `The menu service could not be reached…` (distinct from empty) | Passed by browser automation |
| Unit guards | `node --test tests/exploreMenuEmpty.test.js` | 3 passed |
| Malformed / wrong subdomain / in-flight switch | Code path validates envelope; not exhaustively UI-probed | Partial / Not tested |

Tenant isolation and Shadab demo-empty behavior preserved.

---

## 6. FoodAI — Gemini and personalization

| Check | Result |
|-------|--------|
| `GOOGLE_API_KEY` present | Configured, length 28 → treated as **placeholder-like**; live Gemini **not claimed** |
| Prefs tools / API isolation | `test_user_preferences*.py`, `test_preferences_ai.py` green after patch |
| Fallback preference summary + diet/spice/cuisine scoring | Implemented in `chatbot.py` |
| Empty Shadab catalog does not invent dishes | Browser automation: vegetarian prompt → honest empty-catalog reply |
| Provider failure honest fallback | Covered by unit/fallback suites; live overloaded Gemini not re-run |
| Live Gemini personalization / pronoun follow-ups | **Blocked** — no trustworthy live key evidence |
| P-17 end-to-end chat with Profile prefs | Still requires user when real Gemini available |

---

## 7. Notifications — lifecycle matrix

| Event family | Wiring | Verification |
|--------------|--------|--------------|
| order_placed / cancelled / refund_initiated | `cart.py` → `queue_order_notification` | Prior Batch 16/18 + `test_customer_operations_batch16.py` **Passed** this batch (suite included) |
| payment_succeeded / payment_failed / refund_* | `payments.py` | Code + EVENT_COPY present; no real provider calls |
| substitution_* | `operations.py` | Code present |
| support_created / support_updated | `support.py` | batch16 assertion for `support_created` + `event_key` **Passed** |
| Duplicate prevention | Unique `event_key` | batch16 dedupe test **Passed** |
| Read/unread / mark / prefs / badge | Customer ops API + Playwright | `customer-operations.spec.js` **3 e2e passed** (with profile specs) |
| External Email/SMS | Disabled in local test mode UI copy | Observed on Notifications page; no real sends |
| Full human matrix in guide | — | **Not tested** (user guide remains) |

`EVENT_COPY` keys present (23): includes order/payment/refund/substitution/support families listed in tracker.

---

## 8. Restaurants — regression

| Check | Result |
|-------|--------|
| Listing + filters (city/cuisine/locality/diet/price/rating/sort) | Passed by browser automation (`/restaurants`) |
| Demo labels honest; Manual Test Kitchen orderable | Passed by browser automation |
| Grocery excluded from Restaurants tab force | Prior guard + `restaurantsListingGuard.test.js` **Passed** |
| Hotel Shadab detail empty demo | Passed by browser automation |
| Ratings/hours fabrication | None introduced |

---

## 9. Grocery catalog deduplication — decision required

**Evidence (menu API, read-only):**

| Name | Subdomain | Items | Notes |
|------|-----------|------:|-------|
| Acceptance Grocery | `grocery-027eb3c8dc` | 2 | `listing_type=local_fixture` |
| Acceptance Grocery | `grocery-a9242edc02` | 2 | same |
| Acceptance Grocery | `grocery-baa991a66a` | 2 | same |
| Acceptance Grocery | `grocery-c6bad42827` | 2 | same |
| Acceptance Grocery | `grocery-d1f704a877` | 2 | same |
| Acceptance Grocery | `grocery-ee0fa9503d` | 2 | same |
| Manual Test Grocer | `manual-grocery` | 4 | Distinct store; keep |

**Classification:** Genuine leftover **duplicate fixture tenants** (same display name, distinct subdomains), not pack-size variants or multi-store SKUs.

**Proposed policy (needs owner approval):**

1. Keep `manual-grocery`.
2. Collapse Acceptance Grocery to **one** canonical subdomain (recommend earliest or the one referenced by any historical orders).
3. Re-point or archive orphan fixture tenants only after order/history reference scan.
4. Do **not** delete rows that appear on unpaid/paid order lines.

**Action this batch:** Data **unchanged**. UI Home grocery strip already name-dedupes preferring `manual-*`.

---

## 10. Full isolated migration verification

| Step | Database | Result |
|------|----------|--------|
| Disposable Postgres verify | `127.0.0.1:55432` | Passed (`test-postgres.ps1 Verify`) |
| Prepare migration DB | `food_ordering_migration_ci` | Passed |
| Additive upgrade on app DB | `food_ordering_ci` → `0029_user_delivery_addresses` | Passed (non-destructive upgrade only) |
| Upgrade → downgrade `0028_customer_ops` → upgrade head | `food_ordering_migration_ci` only | **Passed** (`MIGRATION_ROUNDTRIP_OK`) |
| Menu-backend alembic upgrade head | `food_ordering_migration_ci` | Passed (`0014_webhook_order_reference`) |
| Full `RunDbTests` wipe/recreate of `food_ordering_ci` while API live | — | **Not run** (would collide with live API); isolated roundtrip satisfies Batch 19 isolation requirement |

Safety validator was not disabled. App API restarted with process-scoped disposable URL only (no `.env` rewrite).

---

## 11. Browser / responsive

| Scenario | Viewport | Result |
|----------|----------|--------|
| Authenticated Home + mobile nav links | Desktop + 390×844 | Passed by browser automation |
| Horizontal overflow @ 390 | Notifications | `scrollWidth==clientWidth` (no overflow) |
| Checkout address + serviceability | Desktop | Passed by browser automation |
| Restaurants filters | Desktop | Passed by browser automation |
| Explore timeout | Playwright Chromium | Passed (`hasTimeout=true`, `hasEmpty=false`) |
| FoodAI Shadab empty honesty | Mobile nav present | Passed by browser automation |
| Support/Profile deep re-audit | — | Not re-audited; no regression evidence |
| User manual guide rows | — | Preserved; not overwritten |

---

## 12. Automated regression commands and counts

| Command | Result |
|---------|--------|
| `pytest tests/test_delivery_addresses_api.py tests/test_customer_operations_batch16.py -q` | **7 passed** |
| `pytest tests/test_user_preferences_api.py tests/test_user_preferences.py tests/test_preferences_ai.py tests/test_menu_search_fallback_empty.py tests/test_customer_engagement_api.py tests/test_authenticated_order_cancellation.py -q` | Initially 1 failed (prefs roundtrip); after fix: prefs+fallback **15 passed**; engagement/cancel included in earlier combined run **45 passed / 1 failed** then prefs fixed |
| Re-run `pytest tests/test_preferences_ai.py tests/test_menu_search_fallback_empty.py -q` | **15 passed** |
| `node --test tests/exploreMenuEmpty.test.js tests/restaurantsListingGuard.test.js` | **5 passed** |
| `npx playwright test e2e/customer-operations.spec.js e2e/profile-preferences.spec.js` | **3 passed** |
| Playwright delayed menu-api timeout probe | Timeout message observed |
| `npm run lint` (oxlint) | Exit 0 (warnings only; no errors) |
| `npm run build` | Exit 0 |
| Conflict-marker scan on touched files | Clean |
| `git diff --check` | **Not run** (Git prohibited) |

Exact combined “all backend tests” suite was not re-run end-to-end after every edit; targeted high-risk suites above were executed with recorded counts.

---

## 13. Remaining open issues (severity)

| Issue | Severity | Notes |
|-------|----------|-------|
| Grocery Acceptance Grocery ×6 cleanup | P2 | Awaiting owner approval |
| Demo listing visibility policy | P1 | Product decision |
| Live Gemini + P-17 chat personalization | P1/P2 | Blocked on real provider key |
| User manual notification/order matrices | P2 | Guides unchanged |
| Sparse restaurant metadata | P2 | Accepted limitation |
| Admin dense nav overflow | P2 | Carry-forward |

---

## 14. Manual scenarios still requiring the user

1. Full Home address create/edit/delete/default across two real accounts in a human browser (automation covered API + partial checkout UI).
2. Complete `notifications-manual-testing-guide.md` unread/mark-all preference matrix with real order/payment events.
3. Live Gemini recommend → pronoun follow-up when a real API key is configured.
4. Owner decision on Acceptance Grocery dedupe and demo visibility.

**Do not** treat this report’s automation rows as user-manual **Passed**.

---

## 15. Environmental blockers

- Live Gemini personalization: configured key length suggests placeholder; live success not asserted.
- Full destructive `RunDbTests` on `food_ordering_ci` deferred while Vite/menu/AI stack uses that database; isolated `food_ordering_migration_ci` roundtrip completed instead.

---

## 16. Protection confirmation

- No Git status/diff/commit/push/pull/rebase/amend/checkout/reset/clean/stash.
- No deployment or upload.
- `auth-live.txt` never opened.
- Private `.env` not overwritten.
- No wipe of live disposable app DB volumes.
- No real payments, refunds, customer Email, or SMS.

---

## 17. Acceptance criteria checklist

1. Safely fixable high-priority defects fixed — **Yes** (addresses, serviceability honesty, timeout messaging, prefs test/fallback).
2. No evidence of critical workflow regression — **Yes** (orders/nav/support/profile e2e still green).
3. Home address CRUD + ownership verified — **API yes**; browser partial.
4. Explore timeout truthful + recoverable — **Yes**.
5. FoodAI fallback + isolation verified — **Yes**; live Gemini **Blocked**.
6. Notification lifecycle verified — **Automation yes**; full human matrix open.
7. Restaurant regressions checked — **Yes**.
8. Grocery dedupe implemented or awaiting approval — **Awaiting approval**.
9. Isolated migration verification — **Passed** on `food_ordering_migration_ci`.
10. Relevant automated tests + production build — **Passed** (recorded above).
11. Documentation reflects evidence — **This report + tracker/index updates**.
12. No protected resource touched — **Confirmed**.
