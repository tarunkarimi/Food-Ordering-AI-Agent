# Notifications Tab — Complete Audit (`/notifications`)

**Date:** 2026-12-29
**Account:** `manual-customer@example.test` (local synthetic)
**Scope:** Preferences, inbox, read/unread, event hooks, outbox/worker, navigation badge
**Out of scope:** Support/Profile redesign; real Email/SMS; real Razorpay; Git/deploy; `auth-live.txt`

---

## 1. Element inventory and status

| Element | Classification | Evidence |
|---------|----------------|----------|
| Page heading / subtitle | Working | Browser `/notifications` |
| Preferences card | Working | Controlled checkboxes + help text |
| In-app toggle | Working | Filters non-critical when off; critical remain |
| Email toggle | Working with limitations | Requires verified email; external delivery off in local test |
| SMS toggle | Working with limitations | Requires verified phone; external delivery off in local test |
| Save preferences | Working | Dirty-state disable; success/error feedback |
| Notification history | Working | Live events: order_placed, payment_succeeded, preparing, refund_initiated |
| Category/event label | Working | Humanized (`Order Placed`) |
| Title / body / timestamp | Working | API + UI |
| Order reference + View order | Working | Navigates to `/orders/{id}` |
| Unread / Read pills | Working | Visual + count |
| Mark as read | Working | Idempotent API; browser verified |
| Mark all as read | Working | API existed; UI wired |
| Empty state | Working | Added when list empty |
| Loading / error / retry | Working | Added |
| Nav unread badge | Working | Desktop nav `Notifications, N unread` |
| Outbox worker | Working with limitations | Runs in app lifespan; skips when external delivery disabled |
| Real Email/SMS | Not applicable (local) | `NOTIFICATION_EXTERNAL_DELIVERY_ENABLED` false in manual env |
| Mobile nav Notifications entry | Missing / limited | Condensed mobile nav omits Notifications (shared pattern) |
| Backend pytest suite | Blocked | DatabaseSafetyConfigurationError same-host test DB |

**Counts:** Working 16 · Working w/ limitations 3 · Missing/limited 1 · Blocked 1 · N/A 1

---

## 2. Real-life journey

Customer checkout → `record_order_notification(order_placed)` → optional email/SMS delivery rows → worker claims jobs → in-app inbox lists notification → customer opens Notifications → Mark as read / View order → order details.

Payment success/failure, lifecycle transitions (preparing → delivered), refunds, substitutions, and support updates also call `record_order_notification` with idempotent `event_key`.

Customer cancel now also emits `cancelled` (and refund with unified `refund:{id}:pending` key).

---

## 3. Architecture

```
CustomerNotificationsPage
  GET/PUT /api/notifications/preferences
  GET /api/notifications
  POST /api/notifications/{id}/read
  POST /api/notifications/read-all
    → notifications.py routes (auth.user.id)
    → customer_notifications / notification_preferences / notification_deliveries
Event sources → record_order_notification → optional NotificationDelivery
Background: _lifecycle_outbox_worker → dispatch_notification_outbox
```

Frontend: `CustomerOperationsPages.jsx`, `GlobalNavigation.jsx`, `App.jsx`, `App.css`.

---

## 4. API / database

| Endpoint | Auth | Notes |
|----------|------|-------|
| `GET /api/notifications` | Yes | limit/offset; unread respects in-app filter |
| `GET/PUT /api/notifications/preferences` | Yes | Email/SMS require verified destination |
| `POST /api/notifications/{id}/read` | Yes | Owner-only; idempotent |
| `POST /api/notifications/read-all` | Yes | Owner-scoped |
| Admin delivery health/retry | Admin | Not customer UI |

Tables: `notification_preferences`, `customer_notifications` (unique user_id+event_key), `notification_deliveries` (unique notification+channel).

---

## 5–6. Events and outbox

| Event | Source | Critical |
|-------|--------|----------|
| order_placed | cart checkout | Yes |
| payment_succeeded / failed | payments reconcile | Yes |
| preparing…delivered / cancelled | operations lifecycle | Mixed |
| refund_* | payments / cancel | Yes |
| substitution_* | operations routes | No |
| cancelled (customer cancel) | cart cancel | Yes |

Worker: lease + skip_locked, exponential backoff, max 8 attempts, `skipped` when external delivery disabled. Order/payment success is independent of provider delivery.

---

## 7. Preferences

- Defaults: in-app on, email/sms off (until saved row exists).
- Disabling in-app hides non-critical history; critical remain; unread count matches visible filter.
- Email/SMS create delivery jobs only when enabled + verified; local test mode does not send.
- Save is dirty-aware; failed save does not claim success.

---

## 8. Read/unread

- Default unread; mark-as-read sets `read_at`; repeat is idempotent.
- Mark all as read updates owner rows.
- List render does not auto-mark read.
- Nav badge refreshes on route/auth and when inbox reports unread.

---

## 9–10. Defects and fixes

| ID | Defect | Root cause | Fix |
|----|--------|------------|-----|
| N-01 | Sparse UX (no empty/unread/order link/mark-all) | Minimal batch-16 page | Expanded `CustomerNotificationsPage` |
| N-02 | No nav unread badge | Not wired | App fetch + `nav-unread-badge` |
| N-03 | Unread count ignored in-app filter | Counted all unread | Filter critical when in-app off |
| N-04 | Customer cancel lacked `cancelled` notify | Only refund hook | Emit `order-cancelled:{id}` |
| N-05 | Duplicate refund notifications | Different event_key schemes | Unify to `refund:{id}:pending` |
| N-06 | Uncontrolled prefs / weak a11y | `defaultChecked` form | Controlled + htmlFor/help |
| N-07 | Historical duplicate refunds | Pre-fix keys | Documented; not deleted |

---

## 11. Files changed

- `frontend/src/pages/CustomerOperationsPages.jsx`
- `frontend/src/components/GlobalNavigation.jsx`
- `frontend/src/App.jsx`
- `frontend/src/App.css`
- `frontend/e2e/customer-operations.spec.js`
- `backend/src/api/routes/notifications.py`
- `backend/src/api/routes/cart.py`
- `docs/notifications-tab-complete-audit.md`
- `docs/notifications-manual-testing-guide.md`
- `docs/notifications-manual-test-results.md`
- `docs/cross-tab-pending-issues.md`

---

## 12. Automated tests

| Suite | Result |
|-------|--------|
| `npm run build` | Passed |
| `tests/test_customer_operations_batch16.py` | **Blocked** — DatabaseSafetyConfigurationError |
| Playwright `customer-operations.spec.js` | Spec updated; not executed in CI harness this pass |

Live API checks executed: prefs PUT, mark-all, mark-read, isolation (restaurant user empty inbox), order_placed generation.

---

## 13. Browser evidence

- Preferences + history rendered; humanized labels.
- Unread pill, Mark as read, Mark all as read, View order.
- Nav aria-label `Notifications, 1 unread` then cleared after read.
- “You are up to date.” after mark-read.
- Desktop 1280 and prior mobile layouts; no horizontal overflow observed on page.

---

## 14. Remaining limitations

- Mobile bottom nav still omits Notifications (shared short-nav constraint).
- Real Email/SMS not exercised (by design in local/manual env).
- Backend pytest blocked until disposable DB host policy satisfied.
- Pre-existing duplicate refund rows remain in history.
- `restaurant_accepted` copy exists but lifecycle mainly emits preparing/etc.

---

## 15. Protection confirmation

No Git/GitHub/commit/push/deploy. `auth-live.txt` untouched. Private `.env` not overwritten. Disposable local DB only.
