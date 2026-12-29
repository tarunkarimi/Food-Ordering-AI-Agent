# Batch 18 — Cross-Tab Closure, Integration Hardening & Release Readiness

**Date:** 2026-12-29
**Branch:** `feature/persistence-build-001`
**Executor:** Autonomous coding agent (local office Cursor)
**Scope:** Reconcile Home→Profile audits; fix high-impact regressions; unblock safe disposable-DB/pytest and Playwright; shared nav/auth/prefs integration; documentation.

---

## 1. Starting repository state

- Dirty working tree with Batches 1–17 plus tab-audit uncommitted work (Support/Profile CSS/API, engagement routes, docs).
- Running services preserved: Vite `:5173`, menu `:8002`, disposable Postgres `food-ordering-test-postgres` on `127.0.0.1:55432`, AI API `:8001` (restarted during this batch with process-scoped disposable credentials).
- `auth-live.txt` present and **untouched**. Private `.env` **not overwritten**.

---

## 2. Existing issues reviewed

Authoritative sources: `docs/cross-tab-pending-issues.md` + nine tab complete audits + manual guides/results.

Approximate inventory entering Batch 18:

| Status | Count (approx.) |
|--------|----------------:|
| Fixed / verified / resolved | ~31 |
| Open | ~20 |
| Blocked (env) | ~8 |
| Accepted / documented limitations | ~16 |

Almost all prior **P0 code defects** were already fixed in tab audits.

---

## 3. Defects confirmed this batch

| Defect | Evidence |
|--------|----------|
| `in_review` → `closed` allowed (skipped `resolved`) | `test_support_admin_status_transitions…` expected 422, got 200 |
| Notification list omitted `event_key` | `KeyError: 'event_key'` in batch16 support notification assertion |
| Cancel reconciliation `db.refresh(owned_order)` crashed on non-ORM unit doubles | `UnmappedInstanceError` → 503 in cancellation unit test |
| Mobile nav omitted Orders / Notifications | Cross-tab tracker P2; condensed link set |
| Short-viewport padding weak on assistant/orders/notifications | Shared fixed mobile nav overlap reports |
| Pytest “blocked” only when run without disposable host separation | App + test both loopback → `DatabaseSafetyConfigurationError` |
| Playwright Chromium missing; CI port isolation when `CI=true` | Install + `FOODAI_ALLOW_REUSE_LOCAL_FRONTEND` without CI |
| Stale `DATABASE_URL` process env after pytest could point API at `ci-config.invalid` | Login 500 / DNS failure until cleared |

---

## 4. Fixes implemented

1. **Support transitions:** removed `closed` from `in_review` allow-list (`support.py`) so path is open → in_review → resolved → closed.
2. **Notifications serialize `event_key`** for authenticated inbox (`notifications.py`).
3. **Cancel refresh** catches `UnmappedInstanceError`; unit test mocks `queue_order_notification`.
4. **Mobile nav:** Home, Restaurants, Favorites, Explore, **My Orders**, Cart, **Notifications** (unread badge), Support, Profile (+ ops links); horizontal scroll retained.
5. **Mobile page bottom padding** aligned for profile/assistant/orders/notifications/support.
6. **Playwright specs** updated for nav badge `/api/notifications` mocks and stricter Unread/loyalty locators.
7. **Safe pytest:** process `DATABASE_URL=ci-config.invalid` + `TEST_DATABASE_*` → disposable `food_ordering_ci@127.0.0.1:55432` (no safety bypass; no `.env` write).
8. **Playwright Chromium** installed; profile + customer-ops e2e **3 passed**.

---

## 5. Files changed (Batch 18 delta)

- `backend/src/api/routes/support.py`
- `backend/src/api/routes/notifications.py`
- `backend/src/api/routes/cart.py`
- `backend/tests/test_authenticated_order_cancellation.py`
- `frontend/src/components/GlobalNavigation.jsx`
- `frontend/src/App.css`
- `frontend/e2e/profile-preferences.spec.js`
- `frontend/e2e/customer-operations.spec.js`
- `docs/cross-tab-pending-issues.md`
- `docs/application-manual-testing-index.md` (new)
- `docs/batch-18-cross-tab-closure-report.md` (this file)

Prior uncommitted Support/Profile/audit work retained.

---

## 6–11. Shared integration findings

### Authentication / security
- Session-scoped ownership for prefs, support, notifications, favorites (pytest + prior live audits).
- Logout invalidates token (Profile audit); protected routes behind AuthGate.
- Admin support PATCH forbidden to customers (batch16).

### Navigation
- Desktop links unchanged; mobile expanded with Orders + Notifications badge.
- Verified @ 390×844 on Profile/Assistant: nav includes Notifications (15 unread), Orders, Support, Profile.

### Cart / checkout / orders / payments
- Prior My Orders fixes retained (reorder API, payment_pending cancel, refund clarity).
- Authenticated cart/checkout/cancellation pytest suites green on disposable DB this batch.
- No real payment transactions executed.

### Notifications / support
- Support create still queues notifications; `event_key` now visible to client serializers.
- Internal notes remain filtered from customer history (batch16).
- Invalid `in_review→closed` now 422 again.

### Profile / AI preferences
- Prefs persist: cuisine South Indian, dietary vegetarian, spice hot (API after login restore).
- Recommendation tools import `get_user_preferences` (code evidence).
- Live Gemini chat personalization (P-17 end-to-end utterance) **not claimed** — provider path left for user when Gemini healthy; Assistant UI loads with restaurant-scoped greeting.

---

## 12. Test environment configuration

| Resource | Identity |
|----------|----------|
| Disposable Postgres | Docker `food-ordering-test-postgres`, DB `food_ordering_ci`, port **55432**, verified via `scripts/test-postgres.ps1 -Action Verify` |
| Pytest app placeholder | `DATABASE_URL=postgresql+psycopg://ci-config.invalid:5432/runtime_unused` (separate host identity) |
| Playwright | Chromium installed; reuse existing Vite `:5173` with `FOODAI_ALLOW_REUSE_LOCAL_FRONTEND=1` and **without** `CI=true` |
| Manual AI API | Process env points at verified disposable DB credentials (compose.env); **`.env` not overwritten** |

---

## 13. Automated test results

| Suite | Result |
|-------|--------|
| Backend targeted (prefs, engagement, batch16, auth_me, cancel, cart, checkout, promotions, account_email) | **81 passed** |
| Menu-backend unit (`--ignore=test_order_storage_integration`) | **80 passed** |
| Frontend oxlint | Pass (existing warnings) |
| Frontend production build | Pass |
| `git diff --check` | Pass (CRLF warnings only) |
| Playwright `profile-preferences` + `customer-operations` | **3 passed** after Chromium install + locator/mock fixes |
| Full `RunDbTests` alembic downgrade cycle | **Not run** while shared disposable DB backs the live manual API (avoid schema churn) |

---

## 14. Browser verification results

- Profile login restored after API credential fix; prefs displayed.
- Mobile nav @ 390×844 includes Orders + Notifications unread badge + Support + Profile.
- Assistant page loads for Test Restaurant with recommend prompts (live Gemini response not asserted this pass).
- Prior Support S-17 @ 390×844 / 390×667 preserved.

---

## 15. Blocked tests and exact reasons

| Item | Reason |
|------|--------|
| Full backend `pytest` via `RunDbTests` including migration downgrade while app uses `food_ordering_ci` | Would churn schema under live manual API; deferred |
| Live Gemini pronoun / P-17 chat proof | External provider availability / latency; not invented |
| Destructive grocery catalog dedupe | Requires user approval |
| Demo listing visibility product policy | Product decision |

Note: Prior “pytest blocked forever” claim is **resolved for targeted suites** when using the official disposable host separation pattern.

---

## 16. Outstanding manual tests

See `docs/application-manual-testing-index.md`. Highest value: Home address/serviceability, Explore timeout UX, Assistant live Gemini + P-17 chat, Notifications matrix, Restaurants filter spot-check.

---

## 17. Accepted limitations

- Profile identity display-only; no clear-to-null prefs API; loyalty inactive until configured.
- Demo empty catalogs (Hotel Shadab) remain honest empty.
- Real Email/SMS off locally.
- No `waiting_for_customer` support status.
- Orders history single `limit=50` page.
- Home saved-address CRUD incomplete (product/API surface).

---

## 18. Release readiness assessment

**Ready for further manual acceptance testing.**

Not “ready for staging/production deployment” without: operator config (loyalty, notifications external, Gemini), full migration/smoke on an isolated disposable stack, and completion of remaining manual matrices. No production deployment performed or claimed.
