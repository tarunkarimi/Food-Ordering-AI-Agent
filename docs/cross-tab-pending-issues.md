# FoodAI — Cross-Tab Pending Issues Tracker

**Purpose:** Carry forward unresolved work across customer tabs without silently reopening completed audits.
**Last updated:** 2026-12-29 (Final marketplace eligibility — fixtures hidden)
**Git / deploy / `auth-live.txt`:** not used by agent for these audits.
**Authoritative Batch 19 report:** `docs/batch-19-final-acceptance-report.md`
**Visibility policy:** `docs/restaurant-visibility-policy.md` · **Grocery investigation:** `docs/grocery-duplicate-investigation.md` · **Final visibility report:** `docs/demo-visibility-and-grocery-investigation-report.md`

Legend: **P0** launch-critical · **P1** should-fix before broad beta · **P2** enhancement / ops · **Blocked** needs env or user approval.

---

## HOME

| Issue | Root cause (if known) | Priority | Status | Dependency | Required verification | Needs user approval? |
|-------|----------------------|----------|--------|------------|----------------------|----------------------|
| Saved address management incomplete | No persisted user addresses historically | P1 | **Fixed (Batch 19)** | `/api/addresses` + checkout CRUD | API ownership tests + checkout UI; full human matrix optional | No |
| Serviceability not fully proven | Needed zone-backed honesty, not fabricated radius | P1 | **Fixed (Batch 19)** | `DeliveryZone` postal JSON | Unconfigured → null; covered/uncovered PINs verified | No |
| Duplicate grocery database records | Six acceptance-fixture tenants (identical Produce SKUs); hidden from customers; records preserved | P2 | **Investigated — keep all six; customer-hidden** | Catalog hygiene | `docs/grocery-duplicate-investigation.md`; e2e uses internal catalog for `grocery-027eb3c8dc` | **Yes** for any future cleanup |
| Missing locality information on some listings | Catalog fields sparse for fixtures | P2 | Open | Seed / restaurant metadata | Listing cards show locality when present only | No |

---

## RESTAURANTS

| Issue | Root cause (if known) | Priority | Status | Dependency | Required verification | Needs user approval? |
|-------|----------------------|----------|--------|------------|----------------------|----------------------|
| Remaining manual browser scenarios | Not every filter/sort/pagination combo re-run after latest fixes | P2 | Open | None | Manual checklist in restaurants audit | No |
| Marketplace fixture visibility | Customers must see only genuine eligible businesses | P1 | **Implemented** | `catalog_visibility.py` eligibility + `include_internal` | Customer surfaces exclude demo/manual/acceptance/automated fixtures; internal service-key access preserved | No |
| Unverified menus | `listing_type=demo` empty catalogs by design | P1 | Documented + hidden from customers | Menu verification pipeline | Do not mark verified without evidence; demos remain for internal access | No |
| Incomplete restaurant information | Sparse ratings / ETA / hours on many rows | P2 | Open | Catalog enrichment | Honest empty labels; no fabrication | No |

---

## FAVORITES

| Issue | Root cause (if known) | Priority | Status | Dependency | Required verification | Needs user approval? |
|-------|----------------------|----------|--------|------------|----------------------|----------------------|
| Execute customer engagement pytest against disposable test DB | Previously blocked by same-host safety | P1 | **Unblocked + verified (Batch 18)** | `food_ordering_ci` + inert `DATABASE_URL` host | `pytest tests/test_customer_engagement_api.py` green | No |
| Preserve verified save / idempotency / remove results | Live API already verified in Favorites audit | P0 | Verified (live + pytest) | Keep regression suite | — | No |

---

## EXPLORE

| Issue | Root cause (if known) | Priority | Status | Dependency | Required verification | Needs user approval? |
|-------|----------------------|----------|--------|------------|----------------------|----------------------|
| Hotel Shadab empty menu explained | Genuine `listing_type=demo`, `item_count=0` | P0 | Resolved | None | API + Explore UI | No |
| Full desktop pixel-level verification | Time-boxed embedded browser | P2 | Open | None | Desktop viewport pass | No |
| Forced API timeout UX | Catch path previously collapsed messaging | P2 | **Fixed + verified (Batch 19)** | `loadMenu` + Playwright delayed `/menu-api` | Timeout alert ≠ empty menu | No |
| Optional full Playwright / production build | Focused regressions only | P2 | **Improved (Batch 18)** | Chromium installed | Production build green; full Explore e2e optional | No |

---

## FOODAI ASSISTANT

| Issue | Root cause (if known) | Priority | Status | Dependency | Required verification | Needs user approval? |
|-------|----------------------|----------|--------|------------|----------------------|----------------------|
| Empty Shadab chat inventable / error-prone | Missing empty-catalog short-circuit; cart mismatch aborted stream | P0 | **Fixed** | Menu + cart services | Recommend → honest empty | No |
| Cross-restaurant chat context mix | Thread not restaurant-scoped; FE greeting generic | P0 | **Fixed** | `build_session_config` + FE reset | Switch Test ↔ Shadab | No |
| Fallback vegetarian false positives | `"veg"`/`"vegetarian"` substring of non-veg labels | P0 | **Fixed** | Fallback scorer | Veg prompt → veg-only dishes | No |
| Gemini overload latency | Provider 429/overloaded; multi-model retry | P1 | Working with limitations | Google API | Fallback discloses busy model | No |
| Import pytest for chatbot modules | Previously same-host test DB | P1 | **Partially unblocked** | Disposable host separation | Targeted suites green; full agent pack optional | No |
| Live Gemini success + pronoun follow-ups | Configured key looks placeholder-length; live path not asserted | P1 | Open / **Blocked (env)** | Real Gemini key | “Does it contain paneer?” after recommend | No |
| State API 400 while other-restaurant cart exists | Intentional cart ownership guard | P2 | Documented | Cart clear UX | Clear cart then state sync | Optional |
| Prompt-injection automated suite | Not run this pass | P2 | Open | Disposable DB | Injection regression pack | No |
| Mobile nav covering assistant controls | Shared short-viewport issue | P2 | **Improved (Batch 18)** | Shared CSS padding | 390px Assistant | No |
| P-17 Profile prefs → Assistant | Prefs stored; tools call `get_user_preferences`; fallback now summarizes tool prefs | P2 | **Partial** | Gemini live path | API/unit/fallback verified; live chat personalization still user/manual | No |

---

## MY ORDERS

| Issue | Root cause (if known) | Priority | Status | Dependency | Required verification | Needs user approval? |
|-------|----------------------|----------|--------|------------|----------------------|----------------------|
| Raw `Payment_pending` badge | Underscore + CSS capitalize | P0 | **Fixed** | `orderStatus.js` | Badge shows “Payment Pending” | No |
| Reorder via chat / “with FoodAI” copy | Bypassed `POST /api/orders/{id}/reorder` | P0 | **Fixed** | Reorder service + cart | Reorder → cart, current prices, no pay | No |
| payment_pending cancel history stuck | Missing `from sqlalchemy import select` in `cart.py` | P0 | **Fixed** | Cancel reconciliation | Cancel unpaid online order → history cancelled | No |
| Cancel UI omitted payment_pending | Eligibility only `confirmed` | P1 | **Fixed** | Menu cancel rules | Cancel button on unpaid online | No |
| Refund clarity after cancel | Paid + refund pending looked settled | P1 | **Fixed** | Payment details UI | Details show refund pending note | No |
| Restaurant name absent on cards | Not rendered | P2 | **Fixed** | Serializer already returns name | Card shows restaurant | No |
| Cancel unit test refresh crash | `db.refresh` on SimpleNamespace | P0 | **Fixed (Batch 18)** | cart.py + test mock | `test_authenticated_order_cancellation` green | No |
| Backend reorder/cancel pytest | Previously same-host block | P1 | **Unblocked + verified (Batch 18)** | Disposable DB | Cancellation + cart/checkout suites green | No |
| Mobile nav covers order actions | Shared short-viewport / fixed nav | P2 | **Improved (Batch 18)** | Shared CSS + Orders in mobile nav | 390px mid-card click | No |
| Playwright reorder e2e | Spec updated | P2 | Open | Playwright runner | `reorder-ai.spec.js` green | No |
| Large history pagination UX | UI loads single `limit=50` page | P2 | Documented | Optional infinite scroll | Manual with many rows | No |

---

## NOTIFICATIONS

| Issue | Root cause (if known) | Priority | Status | Dependency | Required verification | Needs user approval? |
|-------|----------------------|----------|--------|------------|----------------------|----------------------|
| Sparse inbox UX | Minimal batch-16 page | P0 | **Fixed** | CustomerOperationsPages | Empty/unread/order link/mark-all | No |
| No nav unread badge | Not wired | P0 | **Fixed** | App + GlobalNavigation | Badge matches unread | No |
| Unread count vs in-app filter | Counted all unread | P1 | **Fixed** | notifications list API | Disable in-app → unread matches visible | No |
| Cancel missing cancelled notify | Only refund hook | P0 | **Fixed** | cart cancel | Cancel → cancelled card | No |
| Duplicate refund notifications | Divergent event_key schemes | P1 | **Fixed** | cancel + payments keys | New cancels dedupe; old rows remain | No |
| Missing `event_key` in list API | Serializer omitted field | P1 | **Fixed (Batch 18)** | notifications.py | batch16 support notify assertion | No |
| Backend notification pytest | Previously same-host block | P1 | **Unblocked + verified (Batch 18)** | Disposable DB | `test_customer_operations_batch16` green | No |
| Mobile nav omits Notifications | Condensed bottom nav | P2 | **Fixed (Batch 18)** | GlobalNavigation | Notifications + unread badge in mobile nav | No |
| Playwright customer-ops e2e | Chromium missing / locator drift | P2 | **Verified (Batch 18)** | Chromium install | `customer-operations.spec.js` green | No |
| Remaining manual matrix | Guide created; automation covers batch16 + customer-ops e2e | P2 | Open (user) | User browser | `notifications-manual-testing-guide.md` | No |

---

## SUPPORT

| Issue | Root cause (if known) | Priority | Status | Dependency | Required verification | Needs user approval? |
|-------|----------------------|----------|--------|------------|----------------------|----------------------|
| Horizontal colliding form labels | Inline `<label>` without stacked grid | P0 | **Fixed** | App.css support form | Desktop + 390px screenshots | No |
| Whitespace-only subject accepted | Pydantic counted spaces | P0 | **Fixed** | support.py validators | 422 on `"    "` | No |
| Blank order_id string treated as ID | No blank coercion | P0 | **Fixed** | SupportCreate | `"   "` → null | No |
| No notification on ticket create | Only admin update hooked | P1 | **Fixed** | queue_order_notification | support_created inbox | No |
| Internal notes leaked via history | Shared serialize | P0 | **Fixed** | customer history filter | Customer GET omits internal_note | No |
| Cancel notify NameError | Wrong `record_order_notification` name | P0 | **Fixed** | cart.py | Cancel still notifies | No |
| Order free-text only | No customer order picker | P1 | **Fixed** | GET /api/orders | Selector shows own orders | No |
| `in_review` → `closed` skipped resolved | Transition allow-list too broad | P0 | **Fixed (Batch 18)** | SUPPORT_TRANSITIONS | batch16 expects 422 | No |
| Backend pytest batch16 | Previously same-host block | P1 | **Unblocked + verified (Batch 18)** | Disposable DB | pytest green | No |
| Playwright customer-ops | Chromium missing | P2 | **Verified (Batch 18)** | Chromium | Spec green | No |
| Mobile nav omitted Support | Condensed mobile link set | P2 | **Fixed** | GlobalNavigation | Support in mobile nav | No |
| Mobile nav covers Submit | Fixed bottom nav | P2 | **Verified fixed (S-17)** | Sticky submit + page padding | Agent CDP 390×844 / 390×667 | No |
| Admin dual-prompt confusion | Status update auto-asked for internal note | P1 | **Fixed** | Separate status vs internal actions | Cancel does not claim success | No |
| Long subject overflow on admin cards | Missing wrap/min-width constraints | P0 | **Fixed** | App.css support-admin-subject | Unbroken strings wrap in card | No |
| Tall long descriptions | Full text always expanded | P1 | **Fixed** | ExpandableText Show more/less | Customer + admin | No |
| Closed ticket internal notes | Policy unclear | P1 | **Documented + supported** | internal_note-only PATCH | Status unchanged; customer hidden | No |
| Admin desktop header overflow with many ops links | Dense desktop nav | P2 | Open | Shared header | Optional nav collapse | Optional |
| No waiting_for_customer status | Schema only open/in_review/resolved/closed | P2 | Documented | Migration if product wants it | Product decision | **Yes** |

---

## PROFILE

| Issue | Root cause (if known) | Priority | Status | Dependency | Required verification | Needs user approval? |
|-------|----------------------|----------|--------|------------|----------------------|----------------------|
| Oversized preference PATCH → 500 | DB String length without API max_length | P0 | **Fixed** | preferences route + service | Live API 422 on 200-char cuisine | No |
| Notes / counters / mobile padding weak | Single-line notes; small type; nav clearance | P2 | **Fixed** | ProfilePage + App.css | 390×844 CDP | No |
| Empty Save confusing | Allowed empty PATCH payload client-side | P2 | **Fixed** | ProfilePage guard | Empty save alert | No |
| Account field editing absent | Product/API: Profile is display-only for identity | P2 | Documented limitation | Future profile APIs | Do not invent fields | Optional |
| Clear preference fields to null | Service treats None as no-op | P2 | Documented limitation | Explicit clear API | Product decision | **Yes** if adding clear |
| Loyalty program inactive | `LoyaltyConfiguration` not enabled | P1 | Documented limitation | Ops config + eligible orders | Truthful 0 + inactive copy | No |
| Backend prefs pytest | Previously same-host block | P1 | **Unblocked + verified (Batch 18)** | Disposable DB | `test_user_preferences_api.py` green | No |
| Playwright profile e2e | Chromium / port / mocks | P2 | **Verified (Batch 18)** | Chromium + reuse frontend | `profile-preferences.spec.js` 2 passed | No |
| Live Assistant preference personalization | Prefs API + tool wiring confirmed; live Gemini chat not asserted | P2 | Open / **Blocked (env)** | Gemini availability | P-17 manual chat | No |

---

## BATCH 18 / 19 SHARED

| Issue | Priority | Status | Notes |
|-------|----------|--------|-------|
| Pytest same-host safety misunderstanding | P1 | **Resolved (procedure)** | Use inert non-loopback `DATABASE_URL` + disposable TEST URL; do not disable validator |
| Playwright Chromium missing | P2 | **Resolved locally** | `npx playwright install chromium` |
| API process env polluted by pytest `ci-config.invalid` | P0 | **Mitigated** | Clear process `DATABASE_URL` or set verified disposable URL before uvicorn; do not write secrets into `.env` via agent |
| Full `RunDbTests` migration downgrade under live API DB | P1 | **Mitigated (Batch 19)** | Upgrade/downgrade/upgrade completed on isolated `food_ordering_migration_ci`; app DB only additive `0029` |
| Saved addresses + zone serviceability | P1 | **Fixed (Batch 19)** | See Batch 19 report |
| Explore timeout messaging | P2 | **Fixed (Batch 19)** | Playwright delayed proxy timeout |

---

## Explicit non-actions

- Do not silently reopen completed Home / Restaurants / Favorites / Explore / FoodAI Assistant / My Orders / Notifications / Support / Profile audit fixes without evidence.
- Do not insert dummy menu items or mark demo menus verified.
- Do not run Git commits / pushes / deploy from the office Cursor agent for this project.
- Do not invent Profile account-edit fields or loyalty balances.
- Do not bypass `DatabaseSafetyConfigurationError`.
- Do not merge/delete Acceptance Grocery tenants without owner approval.

---

## Next

See `docs/batch-19-final-acceptance-report.md` and `docs/application-manual-testing-index.md` for acceptance evidence and remaining owner/manual work.
