# Support Tab — Manual Testing Guide

**App:** FoodAI `/support`
**Customer:** `manual-customer@example.test`
**Admin:** `manual-admin@example.test`
**Password:** the local synthetic password used at startup (the temporary synthetic password entered when starting the local manual testing stack)

Mark results only after browser execution. Do not mark Pass from API-only checks unless the case is explicitly API-only.

---

| Test ID | Role | Preconditions | Steps | Expected |
|---------|------|---------------|-------|----------|
| S-01 | Customer | Logged in | Open `/support`, leave order blank, category Other, valid subject/description, Submit | Success notice; ticket under Your requests as Submitted |
| S-02 | Customer | Has at least one order | Select own order from Order ID dropdown, Product quality, submit | Ticket shows Linked order + View order works |
| S-03 | Customer | — | Submit once per category (order_status, payment_refund, delivery, product_quality, substitution, other) | Each value stored and labeled correctly in history |
| S-04 | Customer / API | — | Attempt nonexistent order ID via API or crafted request | 404 “order was not found”; form shows error if UI path used |
| S-05 | Customer / API | Second customer exists | Use another customer’s order ID | 404; no ticket created for foreign order |
| S-06 | Customer | — | Submit with empty subject | Inline validation; form not cleared |
| S-07 | Customer | — | Submit with empty/short description | Inline validation; form not cleared |
| S-08 | Customer | — | Enter long description (>280 chars) and submit | Accepted ≤3000; card shows Show more / Show less; full text preserved |
| S-09 | Customer | — | Double-click Submit rapidly | One ticket (or idempotent replay); button disabled while submitting |
| S-10 | Customer | Existing tickets | Refresh page / logout+login | Requests still listed with same refs |
| S-11 | Admin | Ticket exists | Open `/ops/admin`, find Customer support queue | Sees customer ref, category, order, subject, description |
| S-12 | Admin | Open ticket | Mark in progress; enter customer-visible status note only | Status becomes In progress; **no** second automatic internal-note prompt |
| S-13 | Admin | Any ticket | Click **Add internal note** separately | Status unchanged; note in admin history only |
| S-14 | Customer | After S-12/S-13 | Open ticket history / card | Sees status + support response; **no** internal note text |
| S-15 | Customer | After create/update | Open `/notifications` | `support_created` / `support_updated` cards; no Email/SMS delivery claim |
| S-16 | Customer | 390px width | Review form + mobile nav | Single column; Support appears in mobile nav |
| S-17 | Customer | 390×844 (also 390×667) | Load Support; confirm mobile nav includes Support; scroll form; confirm sticky Submit clears nav and is clickable; no horizontal overflow | Sticky Submit remains usable above mobile nav; no page overflow; history/footer reachable |
| S-18 | Customer | — | Call `PATCH /api/support/admin/{id}` as customer | 403 |
| S-19 | Admin | Long unbroken subject ticket | View card on desktop and ~390px | Subject wraps inside card; card does not force page scroll by itself |
| S-20 | Admin | Closed ticket | Confirm action buttons | Only **Reopen** and **Add internal note**; invalid transitions rejected by API |
| S-21 | Admin / Customer | Closed ticket | Add internal note after close; customer opens history | Status stays Closed; customer never sees the note |
| S-22 | Admin | Status prompt | Cancel the status-update prompt | Notice that update was canceled; ticket unchanged |

---

## Closed-ticket policy (product behavior)

- Lifecycle: Submitted (`open`) → In progress (`in_review`) → Resolved → Closed.
- From **Closed**, the only status transition is **Reopen** → In progress.
- **Add internal note** is allowed on closed tickets without changing status and without notifying the customer.
- Invalid transitions are rejected with HTTP 422 by the API even if the UI is bypassed.

---

## Local setup

1. Start AI API on `127.0.0.1:8001` and Vite on `127.0.0.1:5173`.
2. Do not reset Postgres volumes.
3. Do not use production databases.
4. Record screenshots under your own evidence folder; paste paths into results.
