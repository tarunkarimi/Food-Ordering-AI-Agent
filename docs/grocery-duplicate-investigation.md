# Acceptance Grocery duplicate investigation

**Date:** 2026-12-29 (updated marketplace eligibility pass)
**Owner decision:** Keep all six records; investigate dependencies only.
**Data mutations:** None. No delete, merge, rename, deactivate, or identifier changes.

---

## Inventory (disposable `food_ordering_ci`, read-only)

All six share `name=Acceptance Grocery`, `business_type=grocery`, `listing_type=local_fixture`, and an identical 2-item Produce catalog (`Organic Apples`, `Organic Pears`). Descriptions are fixture-authored (`Disposable grocery acceptance store` or `Disposable`).

| Subdomain | Items | `owner_user_id` | Classification | Customer discovery |
|-----------|------:|-----------------|----------------|-------------------|
| `grocery-027eb3c8dc` | 2 | set | `acceptance_test_fixture` | **Hidden** |
| `grocery-a9242edc02` | 2 | set | `acceptance_test_fixture` | **Hidden** |
| `grocery-baa991a66a` | 2 | set | `acceptance_test_fixture` | **Hidden** |
| `grocery-c6bad42827` | 2 | set | `acceptance_test_fixture` | **Hidden** |
| `grocery-d1f704a877` | 2 | set | `acceptance_test_fixture` | **Hidden** |
| `grocery-ee0fa9503d` | 2 | set | `acceptance_test_fixture` | **Hidden** |

Related non-Acceptance grocery fixture preserved separately:

| Subdomain | Name | Items | Classification | Customer discovery |
|-----------|------|------:|----------------|-------------------|
| `manual-grocery` | Manual Test Grocer | 4 | `manual_test_fixture` (`cuisine_types` contains `synthetic`) | **Hidden** |

There is **no evidence** of genuine commercial onboarding for these six Acceptance tenants: identical SKUs, disposable descriptions, acceptance/E2E ownership roles. Visibility was previously inherited from `listing_type=local_fixture` only.

---

## Dependency map

| Area | Dependency |
|------|------------|
| Playwright e2e | Hard-codes `grocery-027eb3c8dc` in `live-grocery-browser-checkout.spec.js`, `grocery-substitution-lifecycle.spec.js` — now uses authorized internal catalog helpers |
| Backend e2e helpers | `backend/scripts/grocery_substitution_e2e_db_support.py` uses `grocery-027eb3c8dc` |
| Favorites tests | Prefer `manual-grocery` (400 when treated as restaurant favorite) |
| Manual testing seed | `manual-grocery` / `manual-restaurant` via `seed_manual_testing.py` |
| Orders / payments | Tenant-scoped by subdomain; historical orders remain valid (`grocery-027eb3c8dc` has the strongest order volume) |
| Marketplace visibility | Acceptance fixtures excluded from ordinary customer discovery; internal access via service key + `include_internal` |

No automated suite uniquely requires the five non-canonical Acceptance Grocery subdomains beyond presence in listing totals.

---

## Safe future resolution (recommendation only — not authorized)

1. Keep `manual-grocery` and pick **one** Acceptance Grocery canonical tenant (`grocery-027eb3c8dc` is the strongest candidate because e2e already depends on it).
2. Scan order history / inventory / cart lines for the other five subdomains before any cleanup.
3. Only after a separate owner approval: archive or delete unreferenced clones, never rows with historical order references.
4. Until then, leave all six unchanged.

---

## Confirmation

All six Acceptance Grocery records and associated catalog items were **preserved unchanged** during this investigation and during marketplace eligibility enforcement.
