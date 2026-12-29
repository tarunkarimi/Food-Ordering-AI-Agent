# FoodAI — Application Manual Testing Index

**Purpose:** Single index of customer-facing manual test guides and what still needs a human browser pass.
**Last updated:** 2026-12-29 (demo visibility + grocery investigation)
**Rule:** Do not mark a guide test **Passed** from code inspection or automated suites alone.
**Batch 19 automation evidence:** `docs/batch-19-final-acceptance-report.md` (separate from user-manual results).
**Visibility policy:** `docs/restaurant-visibility-policy.md` · **Grocery investigation:** `docs/grocery-duplicate-investigation.md`

---

## Tab guides and results

| Tab | Guide | Results | Agent status summary | Remaining for user |
|-----|-------|---------|----------------------|--------------------|
| Home | `docs/manual-testing-guide.md` (Home sections) + `docs/home-tab-complete-audit.md` | `docs/manual-test-results.md` | Batch 19: saved-address API + checkout CRUD/serviceability automated; Home CTA → checkout | Human address matrix across two accounts; place-order with saved address |
| Restaurants | restaurants audit + manual guide sections | manual-test-results | Demo restaurants hidden from customer discovery (API + Playwright); fixtures remain | Owner spot-check Home/Restaurants empty of Hotel Shadab etc.; admin/internal demo access |
| Favorites | favorites audit | — | Live save/remove/idempotency verified earlier | Optional re-confirm after long downtime |
| Explore | explore audit | — | Shadab empty honest; **timeout ≠ empty** Playwright-verified (Batch 19) | Optional desktop pixel pass |
| FoodAI Assistant | foodai-assistant audit | — | Empty-catalog honesty re-verified; prefs fallback improved | Live Gemini + pronoun follow-ups + P-17 when real key available |
| My Orders | my-orders audit | — | Status/reorder/cancel/refund UX fixed earlier | Optional large-history pagination; 390px mid-card actions |
| Notifications | `docs/notifications-manual-testing-guide.md` | `docs/notifications-manual-test-results.md` | batch16 + customer-ops e2e green; EVENT_COPY matrix wired | Complete unread matrix in guide (do not overwrite prior user rows) |
| Support | `docs/support-manual-testing-guide.md` | `docs/support-manual-test-results.md` | S-03/S-09 user; S-17 agent @ 390×844 | Preserve user S-03/S-09 |
| Profile | `docs/profile-manual-testing-guide.md` | `docs/profile-manual-test-results.md` | Prefs isolation + Playwright green | Optional P-17 Assistant consumption with live Gemini |

Platform / ops / financials: `docs/manual-testing-guide.md`, `docs/batch17-platform-readiness.md`, `docs/financial-operations.md`.

---

## Shared cross-tab checks (manual)

| ID | Check | Expected | Batch 19 automation note |
|----|-------|----------|--------------------------|
| X-01 | Desktop nav active states across all 9 customer tabs | Correct `aria-current` | Spot-checked; not exhaustive |
| X-02 | Mobile nav @ 390×844 includes Orders, Notifications (badge), Support, Profile | Links reachable; horizontal scroll OK | Notifications @ 390: no horizontal overflow |
| X-03 | Cart does not merge across restaurant/grocery tenants | Clear/switch prompts | Not re-probed this batch |
| X-04 | Logout then Back | Auth gate only; no prefs/orders leak | Not re-probed this batch |
| X-05 | Support create → Notifications inbox | `support_created` without internal notes | Covered by batch16 automation |

---

## Owner decisions still required

1. **Grocery cleanup (optional later):** Collapse surplus Acceptance Grocery tenants — investigation complete; all six kept; any cleanup needs a new approval.
2. **Gemini:** Supply a real local provider key if live personalization acceptance is required.

---

## How to record results

Copy the tab’s guide row into its results file (or append). Statuses: **Not tested** / **Passed** / **Failed** / **Blocked**.
Never replace a user-entered **Passed/Failed** with an automation result.
