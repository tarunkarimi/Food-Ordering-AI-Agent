# Support Tab — Complete Audit (`/support`)

**Date:** 2026-12-29
**Account:** `manual-customer@example.test` / admin `manual-admin@example.test` (local synthetic)
**Scope:** Customer Support form, Your requests, order association, categories, status lifecycle, admin queue, notifications, security
**Out of scope:** Profile tab redesign; real Email/SMS; Git/deploy; `auth-live.txt`; private `.env` overwrite

---

## 1. Element inventory and status

| Element | Classification | Evidence |
|---------|----------------|----------|
| Page heading / subtitle | Working | Browser `/support` |
| Active Support nav (desktop) | Working | `aria-current` on Support |
| Submit form card | Working | Stacked single-column after CSS fix |
| Order ID selector (optional) | Working | Own recent orders from `GET /api/orders` |
| Free-text foreign Order ID | Working (rejected) | API 404 ownership check |
| Issue category (6 options) | Working | Values match DB check constraint |
| Category guidance hints | Working | Per-category helper text |
| Subject + counter | Working | Client + server strip/min length |
| Description + counter | Working | Multiline; escaped as text in React |
| Submit request button | Working | Disabled while submitting |
| Double-submit / idempotency | Working | `Idempotency-Key` + DB unique |
| Success / error notice | Working | Browser submit confirmed |
| Your requests list | Working | Persists after refresh |
| Status pills / labels | Working | Submitted / In progress / Resolved / Closed |
| Linked order + View order | Working | Navigates via `navigate` prop |
| Request history drawer | Working | Customer-safe history (no internal notes) |
| Empty / loading / error / retry | Working | Added |
| Admin support queue | Working with limitations | Ops admin page; prompt-based notes |
| Admin status transitions | Working | Enforced allow-list |
| Internal notes privacy | Working | `internal_note` action hidden from customer |
| Customer-visible response | Working | `resolution_notes` |
| Create/update notifications | Working | `support_created` / `support_updated` |
| Real Email/SMS for support | Not applicable (local) | External delivery off |
| Mobile nav Support entry | Working | Added to mobile nav |
| Mobile nav covering Submit | Working with limitations | Sticky submit + extra page padding; short height may still clip |
| Expandable long description | Working | Show more / Show less (customer + admin) |
| Admin long subject wrap | Working | `overflow-wrap` / `break-all` + card `min-width: 0` |
| Separate status vs internal note actions | Working | No auto second prompt after status update |
| Closed ticket actions | Working | Reopen + internal note only; API enforces transitions |
| Backend pytest suite | Blocked | `DatabaseSafetyConfigurationError` same-host |
| Playwright customer-ops | Blocked | Chromium binary missing in sandbox cache |

**Counts (post-polish):** Working 27 · Working w/ limitations 1 · Blocked 2 · N/A 1

---

## 2. Screenshot defects and fixes

**Before:** `<label>` defaults to `display: inline`, so Order ID + Issue category + Subject sat on one colliding horizontal row inside `.ops-order-card`.

**After:** `.support-form-fields` / `.support-field` use CSS grid stacking; full-width controls; 44px touch targets; focus/error borders; desktop max-width 720px; mobile full-width submit.

---

## 3. Real-life support journey

Customer notices missing item → `/support` → optionally selects own order → Product quality → subject/description → Submit → `POST /api/support` (auth + ownership + idempotency) → ticket `open` + audit `created` + `support_created` notification → appears under Your requests → admin marks In progress / resolves with customer-visible notes (+ optional internal note) → `support_updated` notification → customer sees status label + response; never sees internal notes.

---

## 4. Frontend → backend architecture

```
CustomerSupportPage (CustomerOperationsPages.jsx)
  GET  /api/orders?limit=20          → order selector
  POST /api/support                  → create (+ Idempotency-Key)
  GET  /api/support                  → list
  GET  /api/support/{id}             → detail + customer history
AdministratorOperationsPage
  GET  /api/support/admin
  PATCH /api/support/admin/{id}      → status + resolution_notes + optional internal_note
    → support.py → CustomerSupportRequest / CustomerSupportAudit
    → queue_order_notification(...)
```

---

## 5. API mapping

| Endpoint | Auth | Notes |
|----------|------|-------|
| `POST /api/support` | Customer | Idempotency-Key required; order ownership; strip blanks |
| `GET /api/support` | Customer | Owner-scoped list |
| `GET /api/support/{id}` | Customer | Owner-only; customer-safe history |
| `GET /api/support/admin` | Administrator | Queue + full history |
| `PATCH /api/support/admin/{id}` | Administrator | Transition allow-list; notifies customer |

---

## 6. Database mapping

| Table | Role |
|-------|------|
| `customer_support_requests` | Ticket; category/status checks; unique `(user_id, idempotency_key)` |
| `customer_support_audit` | Created / updated / internal_note events |
| `order_history` | Ownership verification for optional `order_id` |
| `customer_notifications` | `support_created` / `support_updated` via event_key |

---

## 7–10. Workflows and lifecycle

**Customer:** submit optional-order ticket → track Submitted / In progress / Resolved / Closed → read support response → open linked order.

**Admin:** queue → Mark in progress → Resolve → Close → Reopen (closed → in_review). Invalid: `open → closed`.

**Statuses:** `open` (Submitted) → `in_review` (In progress) → `resolved` → `closed`.

**Order security:** blank/`"   "` → `null`; foreign/missing order → 404; only authenticated user's orders in selector; backend re-checks ownership.

---

## 11. Notification integration

| Event | When | Critical |
|-------|------|----------|
| `support_created` | Ticket create | No |
| `support_updated` | Admin status/response change | Yes when resolved/closed |

No claim of external Email/SMS delivery in UI.

---

## 12. Defects and root causes

| Defect | Root cause | Fix |
|--------|------------|-----|
| Horizontal colliding form | Inline `<label>` without grid | `.support-field` stacked grid CSS |
| Whitespace-only subject accepted | Pydantic `min_length` counted spaces | Strip validators + length after strip |
| Blank order string treated as ID | No blank coercion | `order_id` blank → `null` |
| No create-time notification | Only admin update notified | `queue_order_notification(support_created)` |
| Cancel path `NameError` risk | Prior pass called `record_order_notification` | Restored `queue_order_notification` in cart cancel |
| Customer could see admin internals | Shared history serialization | Filter `internal_note`; customer-safe history |
| Form layout / UX incomplete | Minimal batch-16 page | Full form + history + order picker |
| `App.jsx` missing navigate | Support page unlinked to orders | Pass `navigate` |
| Open→closed allowed | Over-broad transitions | Tightened allow-list |

---

## 13. Files modified

- `backend/src/api/routes/support.py`
- `backend/src/services/notifications.py` (EVENT_COPY)
- `backend/src/api/routes/cart.py` (cancel notify name fix)
- `backend/tests/test_customer_operations_batch16.py`
- `frontend/src/pages/CustomerOperationsPages.jsx`
- `frontend/src/pages/OperationsPages.jsx`
- `frontend/src/App.jsx`
- `frontend/src/App.css`
- `frontend/e2e/customer-operations.spec.js`
- `docs/support-tab-complete-audit.md` (this file)
- `docs/support-manual-testing-guide.md`
- `docs/support-manual-test-results.md`
- `docs/cross-tab-pending-issues.md`

---

## 14. Automated test results

| Suite | Result |
|-------|--------|
| Live API smoke (create, ownership, whitespace, notify, admin privacy) | Passed against local `:8001` |
| `pytest tests/test_customer_operations_batch16.py` | **Blocked** — test DB host must differ from app DB |
| Playwright `customer-operations.spec.js` | **Blocked** — Chromium headless binary missing |
| `npm run build` | Passed |

---

## 15–16. Browser / visual verification

- Mobile viewport: stacked form confirmed; submit succeeded; success status shown.
- Desktop 1280×900: Support tab active; form single-column; request cards with status pills.
- Shared mobile-nav overlap on Submit remains (cross-tab P2).

---

## 17. Manual tests you must execute

See `docs/support-manual-testing-guide.md` (cases S-01…S-22). Results: `docs/support-manual-test-results.md`.

---

## UX polish addendum (same day)

### Defects fixed
| Defect | Fix |
|--------|-----|
| Admin long subject overflow | `.support-admin-subject` wrap + card `overflow-x: clip` / `min-width: 0` |
| Tall long descriptions | Shared `ExpandableText` with Show more / Show less |
| Dual admin prompts | Status update prompts only for customer-visible note; separate **Add internal note** |
| Cancel sounding like success | Explicit “canceled” status notice; no API call |
| Closed accidental transitions | UI hides Resolve/Close; API rejects closed→resolved; reopen explicit |
| Internal note after close | Intentionally allowed via `internal_note`-only PATCH; no customer notify |
| Mobile Support missing | Support link added to mobile nav |
| Submit under mobile nav | Sticky form actions + increased support-page bottom padding |

### Closed-ticket policy
Internal notes may be added after closure without changing status. Status reopen is the only allowed transition from `closed` (`closed` → `in_review`).

---

## 18. Remaining limitations / blockers

- Pytest blocked by disposable DB host policy.
- Playwright browsers not installed in this environment.
- No separate “waiting for customer” status in schema (would need migration).
- Admin notes still use `window.prompt` (clearer copy; not a full form UI).
- Dense admin desktop header can still overflow horizontally (shared nav).
- S-17 sticky Submit verified by agent at **390×844** and **390×667** (CDP geometry + live submit). Residual risk only if device safe-area / nav height diverges sharply from that harness.

---

## 19. Cross-tab issues retained

Prior Home / Restaurants / Favorites / Explore / Assistant / My Orders / Notifications open and blocked items preserved in `docs/cross-tab-pending-issues.md`. Support S-17 closed; Profile audit completed in the same run (see Profile docs).

---

## 20. Local testing instructions

1. AI API: `backend` → `python -m uvicorn src.main:app --host 127.0.0.1 --port 8001`
2. Frontend: `frontend` → `npm run dev -- --host 127.0.0.1`
3. Login as `manual-customer@example.test` → `/support`
4. Admin queue: `manual-admin@example.test` → `/ops/admin` support section
5. Do **not** point pytest at the live app DB host without a separate disposable test host.

---

## Protection confirmation

- No Git commands or Git integrations used.
- No GitHub or office account accessed for this project.
- No commit or push.
- No upload or deployment.
- All changes remain local under the project folder.
- `auth-live.txt` untouched.
- Private `.env` not overwritten.
