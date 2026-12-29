# Marketplace catalog visibility policy

**Effective:** 2026-12-29
**Owner principle:** Normal customers see genuine, intentionally onboarded, eligible businesses only. Demo, sample, QA, seed, acceptance, and automated fixtures stay internal.

Central implementation: `menu-backend/catalog_visibility.py` (`classify_business`, `is_marketplace_eligible`, `customer_discovery_allowed`).

---

## Classification (evidence-based)

Classification uses persisted catalog fields — not display-name heuristics alone.

| Classification | Evidence | Customer discovery |
|----------------|----------|-------------------|
| `demo` | `listing_type=demo` | **Hidden** |
| `manual_test_fixture` | `cuisine_types` contains `synthetic` (seed_manual_testing convention) and/or exact description `Synthetic local manual-testing business.` | **Hidden** |
| `acceptance_test_fixture` | Exact descriptions `Disposable grocery acceptance store` or `Disposable` | **Hidden** |
| `automated_catalog_fixture` | `listing_type=local_fixture` with no `owner_user_id`, no cuisine tokens, no description (e.g. seeded `test`) | **Hidden** |
| `not_yet_eligible` | Inactive / not `operational_status=active` / not `verification_status=approved` | **Hidden** |
| `genuine_eligible` | Approved + active + not an internal fixture. Partner-created rows currently keep `listing_type=local_fixture` after approval. | **Visible** |
| `ambiguous` | Unexpected `listing_type` with otherwise active/approved status | **Hidden** until eligibility is established |

Do **not** promote incomplete or fixture-tagged rows to genuine. Do **not** hide an approved partner business merely because `listing_type` remains `local_fixture`.

---

## Customer surfaces (default)

Filtering runs **before** facets, totals, sorting, and pagination on:

- `GET /restaurants`
- `GET /cities`
- `GET /products`
- `GET /` (menu by subdomain)
- `GET /restaurants/{subdomain}`

Direct customer detail/menu access to a hidden business returns **404**.
`include_demo=true` or `include_internal=true` alone **cannot** bypass the policy.

Frontend Home, Restaurants, Explore, search, grocery discovery, and recommendations consume these filtered APIs. No frontend-only security filter.

Favorites: resolving a hidden tenant via the public catalog returns 404, so customers cannot newly favorite fixtures; existing favorite rows may serialize without live catalog enrichment.

---

## Authorized internal access

Callers that present a valid `X-Menu-Service-Key` **and** (`include_internal=true` **or** `include_demo=true`) may list/fetch internal catalogs for admin/ops/QA tooling.

- Admin ops catalog: `operations.py` uses service headers + `include_demo` / `include_internal`.
- Disposable Playwright grocery E2E: `frontend/e2e/helpers/internalCatalog.js` injects the service key server-side for fixture tenants (notably `grocery-027eb3c8dc`) without writing the key into page JS.
- Optional Vite proxy: `FOODAI_E2E_INTERNAL_CATALOG=1` + `MENU_SERVICE_API_KEY` injects the same headers on `/menu-api` proxy traffic.
- Optional AI menu fetch: `FOODAI_E2E_INTERNAL_CATALOG=1` allows the agent cart tool to request internal catalogs during disposable E2E only.

Restaurant-partner management continues to use ownership-scoped SQL routes under `/api/partner/...` and is not gated by this discovery filter.

---

## Historical business records

Order history, payments, refunds, support tickets, and invoices remain governed by their own authorization rules and stored restaurant identifiers/names. Discovery filtering is **not** applied to those APIs. Fixture tenants and their order rows are preserved unchanged.

---

## Investigated disposable CI tenants

See `docs/demo-visibility-and-grocery-investigation-report.md` and `docs/grocery-duplicate-investigation.md` for per-tenant evidence. Summary:

- `manual-restaurant` / `manual-grocery` → manual test fixtures (hidden).
- Six Acceptance Grocery tenants → acceptance fixtures (hidden from customers; records preserved; E2E uses authorized internal access for `grocery-027eb3c8dc`).
- `test` → automated catalog fixture (hidden).
