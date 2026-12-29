# Local manual acceptance testing

This guide uses synthetic data only. It launches the existing repository-labeled PostgreSQL disposable container (`food_ordering_ci`, loopback port 55432), migrates it, and starts local services. It never uses production credentials or sends external email/SMS. Do not point these scripts at a personal or production database.

## Start, access and stop

Prerequisites: Windows PowerShell, Docker Desktop running with the repository's `postgres:16` image available, Python 3.12 backend virtual environment at `backend/.venv` (including menu service dependencies), Node/npm, and frontend packages in `frontend/node_modules`. Both migration chains and services use the backend virtual environment so they target one verified Python toolchain. If missing, install the project dependencies using the repository README procedures before starting.

From the repository root run:

```powershell
./scripts/start-manual-testing.ps1
```

Enter a temporary password of at least 12 characters when prompted. The password is applied only to the five synthetic local identities and is not saved. The startup script prints these URLs after health checks:

| Service | URL |
|---|---|
| Web application | http://127.0.0.1:5173 |
| Application API health/readiness | http://127.0.0.1:8001/health and http://127.0.0.1:8001/ready |
| Menu API health/readiness | http://127.0.0.1:8002/health and http://127.0.0.1:8002/ready |

Login identities (all use the password entered at startup): `manual-customer@example.test`, `manual-restaurant@example.test`, `manual-grocery@example.test`, `manual-delivery@example.test`, `manual-admin@example.test`. Roles are customer, restaurant owner/partner scoped to `manual-restaurant`, grocery owner/partner scoped to `manual-grocery`, approved delivery partner, and administrator respectively. All identities and products are clearly synthetic. The administrator assignment is only attached to the synthetic admin identity.

Signup verification in this local workflow uses `OTP_LOCAL_DELIVERY=true` (development only). Codes are written to `%LOCALAPPDATA%\Temp\foodai-manual-test\otp-mailbox.json` and are never returned by the public API or written to application logs. Production rejects this flag. When real SMTP/Twilio credentials are configured they take precedence over the local mailbox.

Seeded browsing data includes multiple products and menu items, one unavailable grocery product, inventory quantities, and `ask_customer` substitution policies. The existing `test` restaurant fixture remains available. Orders, support requests, notifications and financial records should be created through the application workflows during the test; seed setup does not fabricate historical orders or financial totals.

Stop only the service processes started by this workflow:

```powershell
./scripts/stop-manual-testing.ps1
```

To stop its disposable PostgreSQL service too, add `-StopDatabase`. The script checks the recorded process ID, executable and repository working directory before stopping any process.

Reset is destructive to the designated disposable database only. It requires both explicit switches and verifies the container label, health and loopback port before applying migration downgrade/upgrade:

```powershell
./scripts/reset-manual-testing.ps1 -ConfirmReset -Confirm
```

It does not remove repository files, test results or artifacts. After reset, rerun the startup script to seed identities and catalog data.

## Payment sandbox

The menu service is configured for deterministic Razorpay test mode locally, with no provider keys. Use the UI's test/simulate payment flows for success, failure and pending states; no real money is moved. Verify the resulting order/payment state after refresh and try repeating verification to confirm idempotency. Use the refund action and inspect pending, successful and failed refund outcomes through the actual UI/API supported by the configured test provider. The AI assistant requires an owner-provided Google API key to exercise live model responses; without it, use the standard browse/cart/checkout UI journeys.

External Razorpay checkout requires owner-provided **sandbox** key ID, key secret and webhook secret configured only in a private local process environment. Do not put credentials in this guide, source, shell history or screenshots. A valid signature/webhook test requires sandbox credentials. Without them, verify initiation, deterministic local transitions, duplicate event behavior, and refund state transitions through the local test adapter only. Never use production keys, live mode or a real payment instrument.

## Test cases

Record each result in [manual-test-results.md](manual-test-results.md). All cases start as Not tested.

| ID | Role | Preconditions | Exact steps | Expected result | Actual result | Pass/fail | Notes |
|---|---|---|---|---|---|---|---|
| C-01 | Customer | Services ready | Log in with `manual-customer@example.test`; log out and back in. To exercise a new registration without external providers, register a different synthetic `example.test` identity, then read the code from the local OTP mailbox path printed by `start-manual-testing.ps1` (or `backend/scripts/peek_local_otp.py`) and complete verification. Private SMTP/Twilio sandbox credentials remain the production-like alternative | Seeded account authenticates; invalid credentials are rejected. A new account is created only after local-mailbox or sandbox delivery succeeds | ____ | ____ | ____ |
| C-02 | Customer | Logged in | Browse restaurants, open Manual Test Kitchen, view menu; browse grocery and open Manual Test Grocer | Both business types and seeded available products load with correct prices | ____ | ____ | ____ |
| C-03 | Customer | Logged in; available products | Add multiple menu/grocery products, change quantities, remove one and revisit cart | Cart reflects item, quantity and totals after navigation/refresh | ____ | ____ | ____ |
| C-04 | Customer | Cart has available items | Checkout and complete deterministic test payment | One persisted order is created; payment and order state agree | ____ | ____ | ____ |
| C-05 | Customer | Cart ready | Initiate payment, select failure/pending test result, refresh, retry using supported UI | Failed/pending states are visible; retries do not create duplicate captured charges/orders | ____ | ____ | ____ |
| C-06 | Customer | Existing order | Open order tracking and history; refresh; inspect notification centre and mark one read | Persisted order timeline/history and notification read state survive refresh | ____ | ____ | ____ |
| C-07 | Customer | Grocery order with substitution-capable item | Ask store to substitute an unavailable item; approve proposal, then repeat with rejection | Proposal is visible; approval/rejection records the corresponding order result | ____ | ____ | ____ |
| C-08 | Customer | Eligible not-yet-prepared order | Cancel order through the allowed action; inspect payment/refund status | Cancellation is persisted; refund is shown when applicable and no duplicate refund occurs | ____ | ____ | ____ |
| C-09 | Customer | Logged in and an order exists | Create support request with category, description and order link; open request history | Request is linked to the selected order and only this customer sees it | ____ | ____ | ____ |
| C-10 | Customer | Refund initiated | Open order payment details; refresh after test refund completion/failure | Refund state is visible and agrees with backend payment records | ____ | ____ | ____ |
| R-01 | Restaurant partner | Log in as `manual-restaurant@example.test` | Open partner dashboard and incoming orders | Only `manual-restaurant` scoped data is shown | ____ | ____ | ____ |
| R-02 | Restaurant partner | Restaurant order available | Accept one order; reject another with reason | Each valid transition and customer notification is persisted once | ____ | ____ | ____ |
| R-03 | Restaurant partner | Accepted order | Move order through preparation/ready status | Customer timeline reflects each persisted transition | ____ | ____ | ____ |
| R-04 | Restaurant partner | Logged in | Edit a menu item, add item, change availability, save and refresh | Scoped menu edits persist; another business cannot be changed | ____ | ____ | ____ |
| R-05 | Restaurant partner | Orders and settlements exist | Open sales/earnings, commission and settlement reports; choose date ranges | Totals reconcile to persisted orders and Batch 15 financial ledger/settlements | ____ | ____ | ____ |
| G-01 | Grocery partner | Log in as `manual-grocery@example.test` | Open store dashboard and orders | Only `manual-grocery` operational and financial data is shown | ____ | ____ | ____ |
| G-02 | Grocery partner | Logged in | Change availability/stock for available and unavailable seeded products | Inventory updates persist and unavailable product cannot be checked out | ____ | ____ | ____ |
| G-03 | Grocery partner | Customer grocery order | Propose a substitute, observe customer response and review activity | Proposal/acceptance/rejection is persisted and visible in the order | ____ | ____ | ____ |
| G-04 | Grocery partner | Orders and settlements exist | Review order volume, sales, item performance, earnings and settlements | Report filters and totals use persisted scoped data and ledger records | ____ | ____ | ____ |
| D-01 | Delivery partner | Log in as `manual-delivery@example.test` | Open available assignment list and delivery history | Assignment status and history are shown for authorized partner | ____ | ____ | ____ |
| D-02 | Delivery partner | Assignable order | Accept assignment; update pickup and en-route/delivery status; update location | Allowed transitions are persisted and customer tracking updates | ____ | ____ | ____ |
| D-03 | Delivery partner | Order requires OTP | Complete delivery with displayed customer OTP | Delivery completion is recorded once after valid OTP | ____ | ____ | ____ |
| D-04 | Delivery partner | Assigned order | Use failed-delivery flow and inspect recovery/history/earnings | Failure is recorded and recoverable; metrics and Batch 15 earnings remain consistent | ____ | ____ | ____ |
| A-01 | Administrator | Log in as `manual-admin@example.test` | Open platform operational dashboard | Platform order, restaurant, grocery and delivery summaries load | ____ | ____ | ____ |
| A-02 | Administrator | Payment/refund activity exists | Review payment states, refund states and financial settlements | Operational view matches persisted ledger/provider states | ____ | ____ | ____ |
| A-03 | Administrator | Notifications exist | Review delivery monitoring, retries and failure state | Event status, attempt count and failure visibility are accurate | ____ | ____ | ____ |
| A-04 | Administrator | Support request exists | Open customer request, add resolution note, resolve it and inspect audit trail | Status, resolution and administrator audit history persist | ____ | ____ | ____ |
| A-05 | Administrator | Business data exists | Review business reports and delivery recovery tools | Reports are persisted and admin-only controls are authorized | ____ | ____ | ____ |
| X-01 | Each role | All test identities available | Attempt another customer's support request and another business's scoped endpoint; try customer access to admin view | Requests are denied without leaking protected records | ____ | ____ | ____ |
| X-02 | Customer | Logged in; order exists | Repeat payment verification/refund or replay supported test event | Duplicate operation is idempotent and financial ledger does not double-apply | ____ | ____ | ____ |
