# Profile Tab â€” Manual Testing Guide

**Page:** `http://localhost:5173/profile`
**Customer:** `manual-customer@example.test`
**Password:** local synthetic password used by the manual stack (the temporary synthetic password entered when starting the local manual testing stack)
**Optional isolation user:** a second verified synthetic customer (do not use production identities)

Fill **Actual result**, **Pass/Fail**, and **Notes/evidence** during execution.

| Test ID | Feature | Preconditions | Role | Steps | Expected result | Actual result | Pass/Fail | Notes/evidence |
|---------|---------|---------------|------|-------|-----------------|---------------|-----------|----------------|
| P-01 | Auth gate | Logged out | Customer | Open `/profile` | Login screen; no account prefs visible | | | |
| P-02 | Account identity | Logged in as manual-customer | Customer | Open Profile | Account shows that userâ€™s email (or name); no tokens/secrets | | | |
| P-03 | Empty preferences | User with no prefs (or cleared DB row) | Customer | Open Profile | Empty-state copy under saved preferences | | | |
| P-04 | Save cuisine | Logged in | Customer | Enter cuisine; Save | Success message; saved list shows cuisine | | | |
| P-05 | Save spice / dietary / meal / notes | Logged in | Customer | Fill all fields; Save | All appear in saved list | | | |
| P-06 | Persistence | After P-05 | Customer | Hard refresh Profile | Values remain | | | |
| P-07 | Empty save | Form cleared / all blank | Customer | Click Save with no values | Error: enter at least one preference; no server write | | | |
| P-08 | Max length | Logged in | Customer | Paste >100 chars cuisine (or use API) | UI truncates at maxLength; API 422 if forced | | | |
| P-09 | Load failure retry | Force API failure if possible | Customer | Break prefs GET then Try again | Error + retry recovers | | | |
| P-10 | Rewards inactive | Loyalty not configured | Customer | View Rewards card | `0` available points + inactive loyalty message | | | |
| P-11 | Sign out | Logged in on Profile | Customer | Click Sign out | Login gate; prefs APIs 401 with old token | | | |
| P-12 | Back after logout | After P-11 | Customer | Browser Back | No other userâ€™s / own prefs content exposed without login | | | |
| P-13 | User isolation | Two synthetic customers | Customer | Save distinct cuisine per user; switch accounts | Each sees only own prefs | | | |
| P-14 | Mobile 390Ã—844 | Width 390, height 844 | Customer | Scroll form; check nav + Save | Profile in mobile nav; Save reachable/clickable; no horizontal overflow; footer reachable | | | |
| P-15 | Desktop layout | â‰¥1100px width | Customer | View Profile | Account column + preferences column; no overflow | | | |
| P-16 | Unauthorized API | No token | API | `GET /api/preferences` | 401 | | | |
| P-17 | Assistant uses prefs | Prefs saved; Assistant available | Customer | Ask for recommendations | Prefs influence ranking when provider path uses them (note provider limits) | | | |

## Notes

- Do not mark Pass from code inspection alone.
- Do not award loyalty points solely to test Rewards.
- Prefer disposable synthetic accounts only.
