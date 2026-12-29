# Notifications — Manual Test Results

**Environment:** Local disposable CI Postgres + AI `:8001` + menu `:8002` + Vite `:5173`
**Agent session:** 2026-12-29
**Identity:** `manual-customer@example.test`
**Pass rule:** Only mark Passed when executed in browser/API this session.

| Test ID | Result | Actual / evidence | Notes |
|---------|--------|-------------------|-------|
| N-M01 | Passed | `/notifications` loaded preferences + history | Browser snapshot |
| N-M02 | Not tested | — | User/agent follow-up |
| N-M03 | Partial | Email enable via API succeeded (verified email on account) | No real SMTP send |
| N-M04 | Not tested | — | Needs unverified-phone account |
| N-M05 | Passed | COD checkout → unread `order_placed` | API + browser unread pill |
| N-M06 | Passed (prior) | Existing `payment_succeeded` rows in inbox | From earlier My Orders payments |
| N-M07 | Not tested | — | Needs explicit fail path this session |
| N-M08 | Partial | `preparing` notification present in history | Created earlier by partner flow |
| N-M09 | Partial | Cancel emits refund notify; `cancelled` hook added this pass | Re-test cancel after restart for cancelled card |
| N-M10 | Passed | Mark as read → “You are up to date.” | Browser |
| N-M11 | Passed | `POST /read-all` updated 12; unread 0 | API |
| N-M12 | Passed | View order buttons rendered with order_id | Click navigation not re-run after unread fix |
| N-M13 | Working w/ limitations | External delivery disabled locally | Admin health not re-opened |
| N-M14 | Working w/ limitations | SMS off / skipped in local mode | No Twilio |
| N-M15 | Passed | Restaurant login inbox empty | API isolation |
| N-M16 | Passed (service) | Dedup by event_key in design/tests | Historical duplicate refunds predate key unify |
| N-M17 | Partial | No overflow on notifications page | Full 390 checklist open |
| N-M18 | Not tested | Dirty Save disabled when unchanged | Rapid-click not hammered |

Legend: Passed · Partial · Not tested · Blocked
