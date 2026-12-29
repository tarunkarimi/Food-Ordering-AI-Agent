# Support Tab — Manual Test Results

**Date:** 2026-12-29 (updated after UX polish pass)
**Executor:** Agent (browser + live API) unless noted
**Environment:** local Vite `:5173`, AI API `:8001`, synthetic users

Legend: **Pass** / **Fail** / **Blocked** / **Not tested** (user should complete)

| Test ID | Result | Actual result | Evidence / notes |
|---------|--------|---------------|------------------|
| S-01 | Pass | General request created; listed as Submitted | Live API + browser |
| S-02 | Pass | Order-linked Product quality ticket; View order present | Browser submit |
| S-03 | Pass (user) | Full category matrix completed by user | Preserved per user confirmation |
| S-04 | Pass (API) | Nonexistent order → 404 | Live API |
| S-05 | Pass (API) | Cross-user GET → 404; foreign order create → 404 | Live API |
| S-06 | Pass | Empty/whitespace subject rejected | API + FE |
| S-07 | Pass | Blank/short description rejected | API + FE |
| S-08 | Pass (API + admin UI) | Long description created; admin Show more/less present | Live API create + `/ops/admin` Show more |
| S-09 | Pass (user) | Double-click submission verified by user | Preserved per user confirmation |
| S-10 | Pass | Refresh still shows tickets | Browser reload |
| S-11 | Pass (browser) | Admin queue shows customer ref, category, subject, description, order | `/ops/admin` as `manual-admin` |
| S-12 | Pass | open → in_review with customer-visible note only (no auto internal prompt) | API + admin UI split actions |
| S-13 | Pass | Independent **Add internal note** action; no status change | API + admin buttons |
| S-14 | Pass | Customer history omits internal notes | Live API |
| S-15 | Pass | support_created / support_updated notifications | Live API |
| S-16 | Pass | Stacked form; mobile Support nav entry present | Browser |
| S-17 | Pass (agent browser) | 390×844: Support in mobile nav; sticky Submit; no overlap (gap ≈16px); clickable via elementFromPoint; no page overflow; submit created ticket “S17 sticky submit check”. Also checked 390×667 — Submit still clear of nav. | CDP geometry + live submit; screenshot |
| S-18 | Pass | Customer PATCH admin → 403 | Live API |
| S-19 (new) | Pass | Long unbroken subject wraps in admin card; card itself does not overflow | CDP: subject scrollWidth ≤ clientWidth |
| S-20 (new) | Pass | Closed ticket: only Reopen + Add internal note; closed→resolved 422 | Browser + API |
| S-21 (new) | Pass | Internal note after close allowed; status stays closed; customer never sees note | Live API |

---

## Agent-executed extras

| Check | Result |
|-------|--------|
| Status update cancel (prompt null) | Implemented: status notice “canceled”; no API call |
| Internal note cancel | Implemented: cancel notice; no API call |
| Frontend production build | Pass |
| Pytest batch16 | Blocked — DB safety host policy |
| Playwright customer-operations | Blocked — Chromium binary missing |

Remaining for you: none required for S-03 / S-09 / S-17 (user completed S-03 and S-09; agent completed S-17 at 390×844 and 390×667).
