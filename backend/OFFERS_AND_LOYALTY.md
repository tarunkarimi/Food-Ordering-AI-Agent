# Offers and loyalty

## Customer APIs

All customer routes require an authenticated session and scope data to the
authenticated user:

- `GET /api/offers` lists active platform offers and offers scoped to the
  restaurant currently in the customer's saved cart.
- `POST /api/offers/validate` accepts a coupon code, loyalty points, or both.
  It reads current menu prices and returns an authoritative preview; it does
  not create a reservation. The optional `Idempotency-Key` header lets a
  retry preview reuse the same unexpired loyalty reservation.
- `GET /api/offers/loyalty` returns the caller's available balance,
  configuration flags, and recent ledger entries.
- `POST /api/cart/checkout` accepts optional `coupon_code` and
  `loyalty_points`. The API recalculates both adjustments against live menu
  prices and reserves coupon usage and points using the checkout idempotency
  key before calling the menu-order service.

Coupon codes are case-insensitive. Percentage and fixed-amount discounts are
supported, with minimum subtotal, optional maximum discount, validity window,
restaurant scope, first-confirmed-order eligibility, global redemption limits,
and per-customer limits. Coupon usage is reserved against the idempotency key
and finalized only after the menu service confirms an order. The reservation
snapshots the item subtotal and computed discount so an active retry keeps the
same checkout price if campaign terms change; released or expired reservations
are revalidated before they can be used again.

## Loyalty redemption

Redemption is enabled only when the singleton loyalty configuration has a
positive points-to-currency ratio, minimum, per-order maximum, and maximum
eligible-order percentage. Points must be positive whole numbers, meet the
minimum, remain within the per-order and percentage limits, and be covered by
the authenticated customer's posted balance after other active reservations.
The coupon discount is deducted first; the loyalty percentage cap applies to
that remaining eligible subtotal. Decimal arithmetic is used for all money.

Checkout serializes spending for one customer by locking that customer's
database row. An idempotent reservation temporarily holds the requested
points for up to 15 minutes. A definite downstream 4xx releases it; an
ambiguous timeout keeps it available to a retry with the same checkout key,
or until expiry. A successful checkout posts one negative loyalty-ledger
entry and marks the reservation redeemed in the checkout reconciliation
transaction. Replays use the same reservation and cannot post a second debit.
The customer balance is never accepted from the browser.

The ledger is append-only in application workflows: redemption, earning, and
reversal operations add uniquely referenced transactions rather than editing
prior entries. The reservation record is mutable operational state and is not
the audit ledger.

## Price breakdown and unsupported charges

The preview and confirmed checkout report item subtotal, coupon-eligible
subtotal, coupon discount, loyalty discount, redeemed points, and final total.
Both discounts are checked against the live item subtotal and the final total
cannot be negative. The menu service independently validates item prices and
the combined discounts before persisting the order.

This checkout has no delivery-fee or tax calculation. Neither a fee nor a
zero-valued delivery/tax line is represented as a priced charge. Free-delivery
campaigns cannot be activated or applied until a genuine delivery-fee
calculation exists.

## Campaign administration

The promotion service supports create, edit, activation/deactivation, coupon
code, discount, validity, minimum/maximum, redemption-limit, and
platform/restaurant-scope rules. Its functions require an internal
`PromotionAdminPrincipal` carrying `promotion:manage`.

The application currently has no trusted admin role/permission provider.
There is deliberately no public campaign-management API and no way to
construct an admin principal from a customer session. The service is a
protected foundation only; connecting it to a real administrator identity and
authorization workflow is deferred until that architecture exists.

## Loyalty earning lifecycle

`award_completed_order_points` is a reusable idempotent service. It checks
both the supplied event status and the persisted order status, accepts only
verified `completed` or `delivered` orders, and writes one ledger entry per
order. It must be invoked by a trusted lifecycle event consumer, not by an
order request or customer endpoint.

The current order lifecycle records `confirmed` or `cancelled`; it does not
emit a genuine completed/delivered event. Therefore earning is not wired to
production order flow and no points are awarded on order creation,
confirmation, or payment attempts. The event producer/consumer integration
remains dependent on Batch 9's order-lifecycle work.

## AI assistant

The assistant may list offers, check coupon eligibility, and read the
customer's loyalty balance. These tools are read-only; the assistant cannot
apply offers or spend points.

## Verification

From `backend`, run the isolated service tests:

```powershell
python -m pytest tests/test_promotions_service.py -q
```

From `menu-backend`, run the menu API and storage tests:

```powershell
python -m pytest test_main.py -q
```

Authenticated API, checkout, locking, and migration checks use the repository's
guarded disposable PostgreSQL workflow from the project root:

```powershell
.\scripts\test-postgres.ps1 -Action RunDbTests
```

Verify the designated container, loopback binding, database identity, and
password authentication before database operations. Preserve the existing
container and volume; if the container was stopped before the test, stop it
again afterward. Do not use production database credentials or resources.
