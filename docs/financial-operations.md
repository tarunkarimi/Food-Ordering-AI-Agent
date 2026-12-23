# Financial operations

Batch 15 adds a server verified payment lifecycle to the menu/order service. It uses a deterministic non-money-moving provider in local development and tests. The Razorpay adapter is restricted to sandbox credentials (`rzp_test_…`) and server-side verification; live provider credentials and live charges are intentionally unsupported.

## Configuration

The menu backend owns payment-provider configuration:

- `PAYMENT_PROVIDER`: `test` locally, `razorpay` for sandbox integration.
- `PAYMENT_MODE`: must be `test` for the Razorpay adapter.
- `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`: sandbox credentials; never put them in frontend `VITE_` variables.
- `RAZORPAY_WEBHOOK_SECRET`: independent provider webhook signing secret.
- `PLATFORM_COMMISSION_RATE`: decimal share in `[0, 1]`; defaults to `0.10`.
- `DELIVERY_PARTNER_EARNING_INR`: fixed earnings per completed delivery; defaults to `35.00`.

Production startup rejects missing or live Razorpay credentials. `menu-backend/.env.example` contains placeholders only. Commission rate and delivery earnings are copied into order or ledger records at transaction time; changing configuration does not rewrite history.

## Payment and refund lifecycle

Online checkout creates a `payment_pending` order and an idempotent provider attempt. That state cannot enter fulfilment. The browser callback only supplies provider identifiers and signature; the server verifies the signature and retrieves the captured provider payment before confirming the order. Signed webhook events are uniquely recorded, amount checked against the persisted attempt, and applied under row locks. Out-of-order failure events cannot reverse a capture.

An attempt expires after 15 minutes. A failed or expired attempt can be retried using a new idempotency key, while the order is eligible for payment for up to 30 minutes. After that, the order is cancelled and its inventory restored. A late capture after cancellation triggers a full provider refund. Customer cancellation of a captured order requests an idempotent full refund. Refunds remain pending until provider confirmation; partial refunds cannot exceed the captured amount less prior pending or completed refunds.

Cash-on-delivery remains available and preserves the existing checkout lifecycle. Payment and refund records live in the menu database. The authenticated backend mirrors order payment metadata and reconciles it on verification, webhook, and customer status refresh.

## Earnings and settlement

Restaurant commission is calculated from the captured `final_total` after recorded discounts, with no tax or delivery charge included because those amounts are not separately priced in this application. The commission rate is snapshotted on the order. Each captured payment produces unique platform capture, platform commission, and restaurant earning ledger rows. Each successful refund adds compensating rows using the same snapshotted rate.

A delivery partner receives the configured flat earning only when the persisted lifecycle reaches `delivered`. The ledger idempotency key is the order ID, so replayed completion cannot duplicate earnings. Administrators can reserve un-settled positive partner balances and record an external payout reference after the payout is confirmed. The application does not send bank payouts.

## Operations and checks

Use `/ops/admin/financials` for payment status, refund requests, ledger entries, settlement reservation, and payout-reference reconciliation. Restaurant and delivery partners can view only their own scoped ledgers at their earnings links. Customers can view attempt and refund status on order details.

Before deploying this code, configure only sandbox credentials, run both database Alembic upgrades, and verify `GET /health` and `GET /ready` on the menu service. Exercise checkout, signed webhook replay, refund reconciliation, and partner role isolation with the local deterministic provider. Do not switch to live credentials: the adapter intentionally blocks them. A live payment environment requires a separately reviewed provider-mode implementation and explicit authorization.
