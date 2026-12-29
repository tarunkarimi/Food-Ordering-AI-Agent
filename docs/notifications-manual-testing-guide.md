# Notifications — Manual Testing Guide

Use the local manual stack (`scripts/start-manual-testing.ps1`) or an already-running disposable environment.
**Do not send real Email/SMS. Do not use production databases. Do not touch `auth-live.txt`.**

Login identity (synthetic): `manual-customer@example.test` with the temporary password set at manual-stack startup.

---

## Scenarios

| Test ID | Role | Preconditions | Steps | Expected |
|---------|------|---------------|-------|----------|
| N-M01 | Customer | Signed in | Open `/notifications` | Preferences + history load; no crash |
| N-M02 | Customer | Empty or filtered inbox | Disable in-app, save, refresh | Non-critical hidden; critical still listed if present |
| N-M03 | Customer | Verified email optional | Toggle Email, Save | Persists after refresh; if unverified → clear error |
| N-M04 | Customer | Unverified phone | Enable SMS, Save | 422-style error; no success toast |
| N-M05 | Customer | Place COD or online order | Complete checkout | “Order received” appears unread |
| N-M06 | Customer | Online unpaid → sandbox pay success | Complete test payment | “Payment confirmed” unread |
| N-M07 | Customer | Force payment failure (test adapter) | Fail payment | “Payment needs attention” |
| N-M08 | Restaurant partner | Accept/prepare customer order | Partner lifecycle | Customer sees preparing/ready updates |
| N-M09 | Customer | Confirmed/paid cancellable order | Cancel order | “Order cancelled”; refund notify if paid |
| N-M10 | Customer | Unread present | Mark as read; refresh | Stays read; unread count drops |
| N-M11 | Customer | Multiple unread | Mark all as read | All read; badge cleared |
| N-M12 | Customer | Notification with order_id | View order | Opens `/orders/{id}` |
| N-M13 | Customer | Email enabled, local mode | Trigger event; check admin delivery health if admin | Delivery `skipped` / no real SMTP |
| N-M14 | Customer | SMS enabled blocked or skipped | Same | No real Twilio charge |
| N-M15 | Customer B | Customer A has notifications | Login as other user | Cannot see A’s notifications |
| N-M16 | Customer | Replay same event key | Re-checkout idempotent path / duplicate hook | Single notification row |
| N-M17 | Customer | 390px width | Scroll preferences + cards | No horizontal overflow; controls usable |
| N-M18 | Customer | Rapid Save clicks | Toggle + mash Save | One successful save; button disables while saving |

Record Actual / Pass-Fail in `notifications-manual-test-results.md`.
