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

Campaign administration is exposed only through authenticated,
database-backed `administrator` role assignments:

- `GET /api/operations/admin/campaigns` lists campaigns, redemption counts,
  and recent mutation-audit records.
- `POST /api/operations/admin/campaigns` creates an inactive campaign.
- `PATCH /api/operations/admin/campaigns/{id}` edits campaign terms.
- `PATCH /api/operations/admin/campaigns/{id}/activation` activates or
  deactivates it.
- `GET /api/operations/admin/stats` returns high-level order/campaign/
  redemption counts.

The campaign fields include coupon code, percentage/flat discount, active
window, minimum order, maximum discount, global and per-customer limits,
first-order eligibility, and platform/restaurant ownership. Free-delivery
campaigns cannot be activated while checkout has no real delivery-fee
calculation. Every create, edit, activate, and deactivate action writes an
audit record in the same database transaction as its campaign mutation.

Roles live in `user_role_assignments`; customers are implicit and receive no
operations permissions. `restaurant_partner` assignments require an exact
restaurant subdomain. Delivery-partner and administrator assignments are
global. There is intentionally no public role-grant API. A trusted operator
must verify the account and restaurant before provisioning assignments using
the application database's controlled administrative access. Do not grant a
role based on a client-supplied claim. The API re-reads active assignments on
each request and scopes restaurant orders to the assigned tenant.

## Loyalty earning lifecycle

`award_completed_order_points` is a reusable idempotent service. It checks
both the supplied event status and the persisted order status, accepts only
verified `completed` or `delivered` orders, and writes one ledger entry per
order. It is now called only after an authorized delivery partner records the
`delivered` transition and the menu-order service confirms that transition.
The customer and menu services persist idempotent lifecycle events; retries
use the original `Idempotency-Key` to reconcile a menu-service success if the
main-backend transaction did not commit. The loyalty entry is committed with
the main-backend delivery event. Order creation, restaurant acceptance, and
unverified payment attempts do not earn points.

There is no payment verification or refund lifecycle in this release. A
delivered event is an authenticated delivery-partner attestation, not a
payment-provider confirmation.

## Order lifecycle, fulfilment, and tracking

The menu backend owns persistent order status and locks each order row for a
transition. The main backend verifies the session's active role, tenant scope,
and allowed transition before calling the menu backend with its private
service key. Only the server-to-server lifecycle route is exposed by the menu
service.

Supported transitions:

- Customer: `confirmed` to `cancelled` (legacy cancellation is also written
  into the lifecycle ledger).
- Restaurant partner: `confirmed` to `preparing` or `rejected`, then
  `preparing` to `ready_for_pickup`.
- Delivery partner: claim `ready_for_pickup`, accept the assignment, mark
  `picked_up`, `out_for_delivery`, and finally `delivered`.

The delivery assignment has a unique order constraint, and claim transitions
lock the order before inserting the assignment. Only the assigned partner may
advance it. The delivery dashboard hides a customer's address until the order
is assigned to that partner. Restaurant dashboards are scoped to their
assigned subdomains. The customer's order-detail endpoint returns an
append-only status timeline for orders owned by that customer. PostgreSQL
concurrency behavior still requires validation against an authorized isolated
database.

Review eligibility remains tied to persisted `completed`/`delivered` order
status and existing ownership/duplicate-review constraints. Loyalty awards
are idempotent and recorded in the existing ledger.

The main and menu databases cannot share one ACID transaction. The workflow
uses a local lifecycle outbox and sends the same idempotency key when
synchronizing with the menu service; expired processing leases can be
reclaimed by the worker. Delivery across the two databases is eventual and
has not been verified against PostgreSQL in this environment. It does not
claim distributed two-phase commit.

## AI assistant

The assistant may list offers, check coupon eligibility, and read the
customer's loyalty balance. These tools are read-only; the assistant cannot
apply offers or spend points.

## Verification

From `backend`, run the isolated service tests:

```powershell
python -m pytest tests/test_promotions_service.py tests/test_operations_service.py -q
```

From `menu-backend`, run the API/unit tests:

```powershell
python -m pytest test_main.py -q
```

Authenticated API, checkout, migration-upgrade/downgrade, and PostgreSQL
concurrency checks use the repository's guarded disposable PostgreSQL workflow
from the project root:

```powershell
.\scripts\test-postgres.ps1 -Action RunDbTests
```

This workflow verifies the designated container, loopback binding, database
identity, and password authentication; upgrades and round-trips both new
migrations; runs backend/menu tests and menu PostgreSQL persistence tests; and
restores the container to its original running/stopped state. It never uses
production database credentials or resources. Frontend checks are:

```powershell
cd frontend
npm run lint
npm run build
npm run test:checkout-state
```

Batch 9 feature status: persistent trusted roles, restaurant/delivery
dashboards, customer tracking, campaign administration, and delivered-order
loyalty earning are implemented. Role assignments still require trusted
operator provisioning; there is no self-service role management or payment/
refund integration.
