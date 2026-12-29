# My Orders Tab — Complete Audit (`/orders`)

**Date:** 2026-12-29
**Account:** `manual-customer@example.test` (local synthetic, disposable CI Postgres)
**Scope:** Customer order history, details, cancel, reorder, payment/refund presentation
**Out of scope:** Notifications, Support, Profile redesign; real Razorpay; Git/deploy; `auth-live.txt`

---

## 1. Screenshot element inventory

### Global navigation
| Element | Status |
|---------|--------|
| FoodAI logo + tagline | Present |
| Home / Restaurants / Favorites / Explore / FoodAI / My Orders / Notifications / Support / Profile | Present in desktop shell; mobile bottom nav is condensed (Home–Profile) |
| Active restaurant identity | Via selected subdomain / header context |
| Cart icon + count | Present |
| Customer identity | Account menu |

### Page heading
| Element | Status |
|---------|--------|
| YOUR ACCOUNT | Present |
| My orders | Present |
| Supporting copy | Present |

### Order cards (live session)
Live disposable data (Manual Test Kitchen) — not the Organic Apples grocery trio from the reference screenshots. Screenshots remain the visual UX reference; live records are separate legitimate orders.

| Field | Status |
|-------|--------|
| ORDER label | Present |
| Order ID + chevron → `/orders/{id}` | Present |
| Restaurant name | **Added** under order ID |
| Product lines (title × qty, first 3 + “more”) | Present |
| Delivering to recipient · city | Present (snapshot address) |
| Timestamp | `toLocaleString()` |
| Total | `final_total` / INR formatting |
| Status badge | Humanized (e.g. Payment Pending, not `Payment_pending`) |
| View details | Present |
| Reorder | Present (renamed from “Reorder with FoodAI”) |
| Cancel order | Shown for `confirmed` and `payment_pending` only |

### Footer
FoodAI, tagline, menu disclaimer, Explore menu, Ask FoodAI, My orders — present.

### Additional elements discovered
- Order details: payment card, refund history, timeline, substitutions panel, delivery tracking (when status in delivery set), sandbox pay controls for `payment_pending` + test provider.
- Loading / empty / error + Try again on list.
- Cart toast after reorder: review-before-checkout message.

---

## 2. Frontend architecture

| Piece | Location |
|-------|----------|
| Route `/orders`, `/orders/:id` | `frontend/src/App.jsx` (`parseRoute`, switch) |
| List page | `OrdersPage` in `CustomerPages.jsx` |
| Card | `OrderCard` |
| Status badge | `OrderStatus` + `frontend/src/orders/orderStatus.js` |
| Details | `OrderConfirmationPage` |
| Cancel | `cancelOrder` → `DELETE /api/cart/orders/{id}` via `apiRequest` |
| Reorder | `reorderFromHistory` → `POST /api/orders/{id}/reorder` → cart + `/cart` |
| Styles | `App.css` (`.orders-page`, `.order-card`, badges) |
| Auth | Bearer via `apiRequest` / fetch interceptor |

No parallel page implementations were created.

---

## 3. API mapping

```
OrdersPage
  GET /api/orders?limit=50&offset=0
    → AI backend orders router (auth user_id)
    → order_history table
    → serialize_order_history

Order details
  GET /api/orders/{order_id}
    → ownership filter user_id + order_id
    → + timeline via order_timeline

  GET /api/payments/orders/{order_id}
    → payment attempts / refunds (no secrets)

Cancel
  DELETE /api/cart/orders/{order_id}
    → begin_operation cancellation
    → menu-backend DELETE /orders/{id}?user_id&subdomain
    → optional refund if payment_status paid/partial
    → update_order_history_status cancelled

Reorder
  POST /api/orders/{order_id}/reorder
    → get_reorder_items (owner only)
    → validate_reorder_items (current menu prices)
    → add_reorder_items_to_cart (tenant isolation)
```

**Auth:** Session JWT; list/detail/reorder/cancel all scoped by `auth.user.id`. Client-supplied customer IDs are not accepted as authorization.

**Pagination:** `limit` 1–100 (default 50), `offset` ≥ 0. Newest-first via `created_at DESC`. No status filters in product UI (not invented).

---

## 4. Database schema (AI backend)

| Table / model | Role |
|---------------|------|
| `order_history` | Customer-owned snapshot (`user_id`, unique `order_id`, status, payment_*, totals, items_json, delivery_address_json) |
| `order_lifecycle_events` | Status timeline |
| `order_operations` | Idempotent checkout/cancel outbox |
| Cart / cart_items | Reorder destination |
| Payments (menu-backend) | Attempts, refunds, payment_status |
| Menu orders (menu-backend) | Authoritative cancel + lifecycle |

Ownership: `UniqueConstraint(user_id, order_id)`; FK user cascade; menu cancel requires matching `user_id` + `subdomain`.

---

## 5. Order status lifecycle

### Customer-visible order statuses (supported in product code)
`payment_pending`, `confirmed`, `preparing`, `ready_for_pickup`, `assigned_to_delivery`, `delivery_accepted`, `picked_up`, `out_for_delivery`, `delivered`, `failed_delivery`, `rejected`, `cancelled`

### Payment statuses (separate)
`cod_due`, `pending`, `paid`, `failed`, `refunded`, `partially_refunded`

### Transition table (customer actions)

| Current state | Requested action | Expected next state | Authorized actor |
|---|---|---|---|
| `payment_pending` | Cancel | `cancelled` (+ no refund if unpaid) | Owning customer |
| `confirmed` | Cancel | `cancelled` (+ refund init if paid) | Owning customer |
| `preparing`+ | Cancel | Rejected / upstream non-cancel | Customer blocked in UI; menu only allows confirmed/payment_pending |
| any owned | Reorder | Cart updated (no new order) | Owning customer |
| `payment_pending` | Pay (test/online) | `confirmed` when paid | Owning customer |
| restaurant/delivery | Lifecycle transitions | preparing → … → delivered | Partner roles via operations APIs |

**Screenshot Confirmed vs Payment_pending:** these are **order** statuses. Online checkout starts as `payment_pending` + `payment_status=pending`; after capture, order becomes `confirmed` + `payment_status=paid`. Badges must not show raw underscores.

---

## 6. Order-card field verification (live)

| Order | Status | Items | Total | Notes |
|-------|--------|-------|-------|-------|
| ORD-AF3DA176… | Payment Pending | Biryani ×1 | ₹8.50 | Online unpaid; Cancel shown |
| ORD-1C962FE83… | Cancelled | Biryani ×2 | ₹17.00 | Paid + refund pending |
| ORD-74A032C4… | Confirmed | Biryani ×2, Paneer ×1 | ₹26.25 | Cancel shown |
| ORD-2BC51E7C… | Preparing | Biryani ×1 | ₹8.50 | No Cancel |

Address snapshots remain “Manual Customer · Hyderabad” (not live profile overwrite).

---

## 7. Order details verification

Verified for cancelled paid order ORD-1C962FE83…:
- Order ID, restaurant, items, subtotal/final total
- Timeline humanized (`Payment Pending`, `Cancelled`)
- Payment: **Paid** with note that cancel ≠ refund complete
- Refund history: **Pending · (not completed yet)**
- No provider secrets exposed

---

## 8. Status history / tracking

- Timeline from `GET /api/orders/{id}` when events exist.
- Delivery tracking panel only for delivery-active statuses; refresh button; no fabricated ETA/map when location absent.
- No websocket polling on list; details refresh on demand / payment poll paths in App.

---

## 9. Cancellation

- UI + menu allow: `confirmed`, `payment_pending`.
- Ownership enforced; wrong user → 404.
- Idempotent replay returns cancelled success.
- Paid cancel initiates refund (`status: pending`) — not labeled Refunded until confirmed.
- **Bug fixed:** `payment_pending` cancel reconciliation crashed with `NameError: select is not defined` in `cart.py`, leaving menu cancelled but history stuck. Added `from sqlalchemy import select`, hardened reconciliation (status update first; soft-fail loyalty/promo release).

---

## 10. Reorder

Previously: “Reorder with FoodAI” → chat `Reorder order {id}` (misleading; bypassed validated API).

**Now:** `POST /api/orders/{id}/reorder` → current menu prices → cart → navigate `/cart` with review toast. No auto checkout/payment. Cross-restaurant non-empty cart → 409. Idempotent line quantities.

Playwright e2e updated accordingly (`frontend/e2e/reorder-ai.spec.js`).

---

## 11. Payment / refund reconciliation

| Situation | Order status | Payment status | UI |
|-----------|--------------|----------------|----|
| Online unpaid | payment_pending | pending | Payment Pending badge; pay controls |
| Online paid | confirmed | paid | Confirmed |
| Cancel after pay | cancelled | paid (until refund settles) | Cancelled + refund pending text |
| COD | confirmed/preparing… | cod_due | No online pay card |

Never claim Refunded while refund `pending`.

---

## 12. Tenant / customer isolation

| Check | Result |
|-------|--------|
| Other user GET order | 404 |
| Other user DELETE cancel | 404 |
| Other user POST reorder | 404 |
| Missing order id | 404 |

---

## 13. Pagination / sorting

API supports limit/offset; UI loads one page (`limit=50`). Newest first. No infinite scroll yet — acceptable for ≤50; large histories remain API-paginated if UI later loads more. No invented filters.

---

## 14. Loading / error / empty

- Loading spinner on list/details.
- API failure → error + Try again (not empty-state).
- Empty only when HTTP OK and zero orders.
- Cancel/reorder errors surface in `actionError` / cart toast.

---

## 15. Visual / responsive

| Metric (desktop ~558×322 embedded) | Value |
|------------------------------------|-------|
| Page width | ~513px |
| Heading | Georgia 33px / 600 |
| Card padding / radius | 17px / 12px |
| Badge | 9px, humanized labels |
| Overflow-X | none |

| 390×844 mobile | Value |
|----------------|-------|
| Card width | ~375px |
| Overflow-X | none |
| Actions | flex-wrap |
| Badge | Payment Pending verified |

Mobile bottom nav can intercept mid-card clicks on short viewports (shared issue; tracked cross-tab).

---

## 16. Accessibility

- Status/errors use `role="alert"` / `role="status"` where present.
- Order ID is a button; details have landmarks for payment/tracking.
- Touch targets on mobile wrap; some secondary actions remain compact (~30px height) — acceptable but not WCAG AAA.

---

## 17. Bugs and root causes

| ID | Issue | Root cause | Priority | Fix status |
|----|-------|------------|----------|------------|
| MO-01 | Badge showed `Payment_pending` | Raw status + CSS capitalize | P0 | **Fixed** — `formatOrderStatusLabel` |
| MO-02 | Reorder bypassed validated API / misleading “with FoodAI” | Chat sendMessage path | P0 | **Fixed** — dedicated reorder API + cart |
| MO-03 | Cancel only for confirmed in UI | Incomplete eligibility | P1 | **Fixed** — include payment_pending |
| MO-04 | payment_pending cancel left history stuck | Missing `select` import → NameError in reconciliation | P0 | **Fixed** |
| MO-05 | Cancelled+paid looked fully settled | No refund-pending copy | P1 | **Fixed** — details payment note |
| MO-06 | Restaurant missing on cards | Not rendered | P2 | **Fixed** |
| MO-07 | Mobile nav overlaps card actions | Shared short viewport | P2 | Open (cross-tab) |
| MO-08 | Backend pytest reorder suite | DatabaseSafetyConfigurationError same-host test DB | P1 | Blocked (env) |

Organic Apples triple cards in screenshots: not present in current disposable DB; treated as prior grocery fixture evidence, not deleted.

---

## 18. Files modified

- `frontend/src/orders/orderStatus.js` (new)
- `frontend/src/pages/CustomerPages.jsx`
- `frontend/src/App.jsx`
- `frontend/src/App.css`
- `frontend/e2e/reorder-ai.spec.js`
- `frontend/tests/orderStatus.test.js` (new)
- `frontend/package.json`
- `backend/src/api/routes/cart.py`
- `backend/src/services/order_history.py`
- `docs/my-orders-tab-complete-audit.md` (this file)
- `docs/cross-tab-pending-issues.md`

---

## 19. Tests and browser evidence

### Automated
| Suite | Result |
|-------|--------|
| `npm run test:order-status` | 2 passed |
| `npm run test:checkout-state` | 6 passed |
| `npm run build` | success |
| `npm run lint` | existing warnings only |
| menu-backend `pytest -k "cancel or order_lookup"` | 4 passed |
| backend `tests/test_reorder_*.py` | **Blocked** — DatabaseSafetyConfigurationError |

### API / browser (executed)
- List orders; details cancelled+refund pending; Payment Pending badge class `is-payment-pending`
- Reorder → `/cart`, qty 2 @ ₹8.50, review toast, no payment
- Cancel confirmed (idempotent); cancel payment_pending after import fix
- Isolation 404s for restaurant identity against customer order
- 390px no horizontal overflow

### Still pending manual
- Playwright e2e run in CI browser harness
- Full desktop pixel compare vs marketing screenshots
- Forced API timeout on `/api/orders`
- Hundreds-of-orders pagination UX
- Realtime status push (not implemented)

---

## 20. Acceptance criteria checklist

| Criterion | Met? |
|-----------|------|
| Accurate cards | Yes (live) |
| Ownership enforced | Yes |
| Status mapping humanized | Yes |
| Details consistent | Yes |
| Valid cancel transitions | Yes (after MO-04) |
| Refund status accurate | Yes |
| Reorder current catalog | Yes |
| Cart tenant isolation | Yes (API) |
| Duplicate actions safe | Yes (cancel/reorder idempotent) |
| Payment/order reconciliation | Yes |
| Loading/failure clear | Yes |
| History usable | Yes for ≤50 |
| Responsive verified | Yes 390 + desktop embedded |
| Automated regressions | Partial (FE + menu; BE reorder blocked) |
| Documentation | Yes |
| Cross-tab preserved | Yes |

**Other tabs:** not redesigned.
**Git / GitHub / deploy / auth-live.txt:** not used.
