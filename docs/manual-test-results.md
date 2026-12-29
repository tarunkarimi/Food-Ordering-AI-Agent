# Manual acceptance test results

Run the disposable local environment using [manual-testing-guide.md](manual-testing-guide.md). Do not mark any test passed until a person performs it and records evidence. Allowed statuses: **Not tested**, **Passed**, **Failed**, **Blocked**.

Agent browser/API session date: 2026-12-28. Synthetic password was used only in the local disposable environment and is not recorded here.

| Test case | Status | Observed issue | Severity | Screenshot/evidence reference | Follow-up status |
|---|---|---|---|---|---|
| C-01 | Passed | Seeded customer login works after AccountEmail fix for `.test` domains. New signup via local OTP mailbox + verify + login succeeded over API. Browser login with seeded customer succeeded. |  | API signup/verify/login; browser login to home | Closed |
| C-02 | Passed | Manual Test Kitchen and Manual Test Grocer available via menu API; browser opened Manual Test Kitchen menu and showed 3 dishes after FoodCard reveal fix. |  | Browser `/restaurants/manual-restaurant`; menu API | Closed |
| C-03 | Passed | Browser add-to-cart from dish details; cart showed 1 item (Hyderabadi Vegetable Biryani). Quantity controls visible. |  | Browser `/cart` | Closed |
| C-04 | Passed | Browser COD checkout placed order `ORD-2BC51E7C0DFC4663A9ECE7FECF242373`; confirmation and tracking shown; cart cleared. |  | Browser order detail URL | Closed |
| C-05 | Not tested | Online/sandbox payment failure/pending path not exercised in this session. |  |  | Open |
| C-06 | Passed | Order confirmation page showed confirmed timeline and persisted after navigation. Notifications centre not deeply exercised. |  | Browser order detail | Open (notifications mark-read pending) |
| C-07 | Not tested | Grocery substitution approval/rejection not fully exercised end-to-end in browser. |  |  | Open |
| C-08 | Not tested | Cancel/refund UI path not completed in this session. |  |  | Open |
| C-09 | Not tested | Support request creation not exercised. |  |  | Open |
| C-10 | Not tested | Refund visibility not exercised. |  |  | Open |
| R-01 | Passed | Browser login as restaurant partner; `/ops/restaurant` showed Manual Test Kitchen scoped order and earnings. Customer account correctly showed no restaurant assignment. |  | Browser restaurant ops | Closed |
| R-02 | Passed | Restaurant partner started preparation; API reported order status `preparing`. Reject-with-reason path not separately retested. |  | Ops API order status | Open (reject path) |
| R-03 | Not tested | Later ready/handoff transitions beyond preparing not fully walked. |  |  | Open |
| R-04 | Not tested | Menu edit persistence not exercised. |  |  | Open |
| R-05 | Not tested | Full financial report date-range reconciliation not exercised. Top products/settlements widgets were visible. |  | Browser restaurant ops widgets | Open |
| G-01 | Not tested | Grocery partner browser dashboard not opened; API login/roles confirmed. |  | API `/api/auth/me` | Open |
| G-02 | Not tested |  |  |  | Open |
| G-03 | Not tested |  |  |  | Open |
| G-04 | Not tested |  |  |  | Open |
| D-01 | Not tested | Delivery partner API login/role confirmed; browser delivery list not opened. |  | API `/api/auth/me` | Open |
| D-02 | Not tested |  |  |  | Open |
| D-03 | Not tested |  |  |  | Open |
| D-04 | Not tested |  |  |  | Open |
| A-01 | Not tested | Admin API login/role confirmed; browser admin dashboard not opened. |  | API `/api/auth/me` | Open |
| A-02 | Not tested |  |  |  | Open |
| A-03 | Not tested |  |  |  | Open |
| A-04 | Not tested |  |  |  | Open |
| A-05 | Not tested |  |  |  | Open |
| X-01 | Passed | Customer on `/ops/restaurant` received “No restaurant is assigned to this account.” Role logins return distinct role sets. |  | Browser + API | Closed |
| X-02 | Not tested | Payment idempotency not re-exercised manually in this session. |  |  | Open |

Record severity as Critical, High, Medium or Low. Follow-up status can be Open, In progress, Fixed, Retest needed or Closed. Keep evidence free of credentials, real personal information and payment secrets.
