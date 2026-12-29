# Final marketplace visibility audit — consolidated report

**Date:** 2026-12-29
**Scope:** Evidence-based classification of local fixtures; customer discovery limited to genuine eligible businesses; preserve all fixture data and E2E access for `grocery-027eb3c8dc`.

---

## 1. Executive summary

- Customers no longer see demo, manual-test, acceptance, or automated catalog fixtures on Home / Restaurants / Grocery / search / products / detail.
- Classification is centralized in `menu-backend/catalog_visibility.py` and does **not** treat `local_fixture` as automatically genuine.
- All **six Acceptance Grocery** tenants and both previously visible local_fixture restaurants remain in the database **unchanged**.
- Authorized internal access uses `X-Menu-Service-Key` + (`include_internal=true` or `include_demo=true`).
- Live disposable CI verification: customer `/restaurants` total **0** (no genuine partners present); internal list still returns fixtures including all six Acceptance Groceries.
- Menu pytest: **79 passed**. Frontend node tests: **12 passed** (5 suites).

---

## 2. Local_fixture restaurants

| Subdomain | Name | Evidence | Classification | Customer |
|-----------|------|----------|----------------|----------|
| `manual-restaurant` | Manual Test Kitchen | `seed_manual_testing.py`; cuisine `synthetic`; description `Synthetic local manual-testing business.`; owner roles for manual testing | `manual_test_fixture` | Hidden |
| `test` | Test Restaurant | Seeded catalog fixture; `owner_user_id` null; empty cuisine/description; used by automated/catalog tests | `automated_catalog_fixture` | Hidden |

Neither record shows intentional customer-marketplace onboarding beyond fixture/partner-test workflows. Historical orders exist (`manual-restaurant` 9, `test` 12) and remain accessible via order APIs.

---

## 3. Acceptance Grocery tenants (individual)

| Subdomain | Description | Owner | Orders (sample) | Classification |
|-----------|-------------|-------|-----------------|---------------|
| `grocery-027eb3c8dc` | Disposable grocery acceptance store | yes | 95 | `acceptance_test_fixture` |
| `grocery-a9242edc02` | Disposable grocery acceptance store | yes | — | `acceptance_test_fixture` |
| `grocery-baa991a66a` | Disposable | yes | 1 | `acceptance_test_fixture` |
| `grocery-c6bad42827` | Disposable grocery acceptance store | yes | 1 | `acceptance_test_fixture` |
| `grocery-d1f704a877` | Disposable | yes | 1 | `acceptance_test_fixture` |
| `grocery-ee0fa9503d` | Disposable | yes | 1 | `acceptance_test_fixture` |

Identical Produce SKUs; no commercial onboarding evidence. Customer discovery: **hidden**. Records: **unchanged**.

---

## 4. Manual Test Grocer

| Subdomain | Classification | Evidence |
|-----------|----------------|----------|
| `manual-grocery` | `manual_test_fixture` | Same synthetic seed convention as Manual Test Kitchen |

Customer discovery: **hidden**. Partner management routes unchanged.

---

## 5. `grocery-027eb3c8dc` E2E dependency

- Still hard-coded in live grocery Playwright specs and substitution DB helpers.
- Specs now assert the tenant is **absent** from public discovery and load catalog via `frontend/e2e/helpers/internalCatalog.js` (service key + `include_internal`).
- Browser UI traffic for those specs injects the same authorized headers without exposing the key to page JS.
- Partner inventory adjustments continue through `/api/partner/...`.

---

## 6. Classification table (investigated set)

| Business | Class | Customer visible |
|----------|-------|------------------|
| Demo Hyderabad samples (`listing_type=demo`) | `demo` | No |
| `manual-restaurant` | `manual_test_fixture` | No |
| `manual-grocery` | `manual_test_fixture` | No |
| Six Acceptance Grocery | `acceptance_test_fixture` | No |
| `test` | `automated_catalog_fixture` | No |
| Approved partner businesses (when present) | `genuine_eligible` | Yes (subject to active/serviceability) |

Ambiguous unexpected listing types with approved/active status are withheld until eligibility is established.

---

## 7. Customer visibility changes

| Surface | Before (demo-only hide) | After |
|---------|-------------------------|-------|
| Restaurant list | Fixtures visible | Fixtures hidden |
| Grocery discovery | Acceptance + Manual Grocer visible | Hidden |
| Direct detail/menu | Fixtures 200 | Fixtures 404 |
| Internal + service key | Demos only | Demos + fixtures |

---

## 8. Backend / frontend files changed

| File | Purpose |
|------|---------|
| `menu-backend/catalog_visibility.py` | Eligibility + classification policy |
| `menu-backend/main.py` | `include_internal` + assert/filter wiring |
| `menu-backend/catalog_storage.py` | Expose `owner_user_id` for classification |
| `menu-backend/test_catalog_visibility.py` | Classification unit coverage |
| `menu-backend/test_main.py` | API discovery / bypass / fixture hide tests |
| `backend/src/api/routes/operations.py` | Admin catalog `include_internal` |
| `backend/src/agents/tools/cart.py` | Optional E2E-only internal menu fetch |
| `frontend/vite.config.js` | Optional E2E proxy injection |
| `frontend/e2e/helpers/internalCatalog.js` | Authorized fixture catalog access |
| `frontend/e2e/live-grocery-browser-checkout.spec.js` | Preserve grocery-027 workflow |
| `frontend/e2e/grocery-substitution-lifecycle.spec.js` | Same |
| Docs listed below | Policy + investigation updates |

No schema migration. No business row updates/deletes.

---

## 9. Admin / QA / partner access

| Path | Status |
|------|--------|
| Customer query-param bypass | Blocked (404 / empty) without valid service key |
| Admin ops with service key | Intact |
| Partner `/api/partner/...` | Intact (ownership SQL) |
| Playwright grocery fixture path | Intact via internal helper |

---

## 10. Historical record preservation

Discovery filtering is not applied to orders, payments, refunds, support, or invoices. Favorites of hidden tenants may lack live catalog enrichment but rows remain.

---

## 11. Tests executed

| Suite | Result |
|-------|--------|
| `menu-backend` `test_catalog_visibility.py` + `test_main.py` | **79 passed** |
| Frontend `node --test` (5 suites) | **12 passed** |
| Live API probe on disposable CI | Public total 0; internal fixtures present; records unchanged |

---

## 12. Browser verification

Live menu API through restarted `:8002` confirmed:

- Public list empty of fixtures/demos
- Public detail for `grocery-027eb3c8dc`, `manual-restaurant`, `test` → 404
- Internal list includes all six Acceptance Groceries + manuals + `test`

Frontend Home/Restaurants empty-state honesty depends on the same APIs (no genuine partners on this disposable DB).

---

## 13. Documentation updated

- `docs/restaurant-visibility-policy.md`
- `docs/grocery-duplicate-investigation.md`
- `docs/demo-visibility-and-grocery-investigation-report.md` (this report)
- `docs/cross-tab-pending-issues.md`

---

## 14. Remaining limitations

- Disposable CI currently has **no** genuine eligible partner restaurants — customer discovery is correctly empty until real onboarded businesses exist.
- Live Playwright grocery/AI suites require `MENU_SERVICE_API_KEY` in the Playwright process env (already required for fixture access).
- Optional `FOODAI_E2E_INTERNAL_CATALOG=1` must not be enabled for ordinary customer-facing Vite/backends.

---

## 15. Safety boundaries

Respected: no Git; no `auth-live.txt`; no `.env` overwrite; disposable `food_ordering_ci@127.0.0.1:55432` only; no Acceptance Grocery row mutations; no destructive cleanup; no real payments/notifications.
