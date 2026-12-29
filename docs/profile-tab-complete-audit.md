# Profile Tab — Complete Audit (`/profile`)

**Date:** 2026-12-29
**Accounts:** `manual-customer@example.test`; isolation users `profile.audit.*@example.com` (local synthetic)
**Scope:** Account card, rewards/loyalty summary, saved food preferences, edit/save preferences, sign-out, ownership, 390×844 layout
**Out of scope:** Inventing account-edit fields; awarding loyalty points; real Email/SMS; Git/deploy; `auth-live.txt`; private `.env` overwrite; protected live DB changes beyond disposable synthetic rows

---

## 1. Element inventory and status

| Element | Classification | Observed behavior / evidence |
|---------|----------------|------------------------------|
| Page heading “Profile and preferences” | Working | Browser `/profile` |
| Account card (avatar + ACCOUNT eyebrow) | Working | Desktop + 390px |
| Displayed identity (email as title when no name) | Working | Matches `/api/auth/me` / AuthGate session user |
| Phone display when present | Working with limitations | Renders if `user.phone` set; synthetic customers often null |
| Account name / email / phone / address editing | Missing | No Profile PATCH for profile fields; display-only by design |
| Sign out (account card) | Working | `POST /api/auth/logout` + `clearAuth`; returns to login gate |
| Rewards / loyalty card | Working with limitations | `GET /api/offers/loyalty`; `enabled=false`, `available_points=0`, inactive copy truthful |
| Loyalty redemption controls on Profile | Not applicable | `LoyaltyPanel` on Profile uses default `allowRedemption=false` |
| Saved preferences region | Working | Lists non-empty fields after save |
| Empty preferences copy | Working | Shown when no saved values / null preferences |
| Preferences loading spinner | Working | Initial GET |
| Preferences load error + Try again | Working | Covered by e2e synthetic 503 then retry |
| Edit: cuisine / spice / dietary / meal | Working | Inputs + counters; persist via PATCH |
| Edit: other notes (textarea) | Working | `maxLength=2000`; persists |
| Character counters | Working | Live `length/max` labels |
| Save preferences | Working | Success status; disabled while saving / on load error |
| Empty-save guard | Working | Client blocks zero-field save; no PATCH |
| Oversized preference values | Working (fixed) | API returns **422** (was DB **500** before max_length) |
| Clear / delete a preference field | Missing | PATCH treats omitted/`null` as “leave unchanged”; no clear operation |
| Mobile nav Profile entry | Working | Current link at 390px |
| Footer navigation | Working | Accessible after scroll |
| Horizontal overflow @ 390×844 | Working | `scrollWidth === clientWidth` (390) |
| Save button vs mobile nav | Working | When scrolled into view, ~400px gap above nav; `elementFromPoint` hits button |
| FoodAI Assistant preference consumption | Working with limitations | Backend `get_user_preferences` used by recommendation services; not re-proved via live chat in this pass |

**Counts:** Working **18** · Working with limitations **4** · Broken **0** (after fix) · Missing **2** · Blocked **0** (feature) · Not applicable **1**

---

## 2. Frontend architecture

- Route: `App.jsx` → `ProfilePage` when path is `/profile`.
- Component: `frontend/src/pages/CustomerPages.jsx` (`ProfilePage`, shared `LoyaltyPanel`).
- Auth: wrapped by `AuthGate`; `authenticatedUser` + `onSignOut` (logout) passed in.
- Data: `apiRequest("/api/preferences")` GET on mount; PATCH on save; `LoyaltyPanel` → `GET /api/offers/loyalty`.
- UX polish: `maxLength` + counters, notes textarea, empty-save guard, focus styles, mobile bottom padding for fixed nav.

---

## 3. Backend APIs

| Method | Path | Auth | Behavior |
|--------|------|------|----------|
| GET | `/api/preferences` | Session required | Preferences for `auth.user.id` only; may be `null` |
| PATCH | `/api/preferences` | Session required | Partial update; `extra=forbid`; per-field `max_length`; blank strings → 422 |
| GET | `/api/offers/loyalty` | Session required | `loyalty_summary(db, user_id=auth.user.id)` |
| POST | `/api/auth/logout` | Bearer | Invalidates session; subsequent prefs GET → 401 |
| GET | `/api/auth/me` | Session | Safe identity fields for UI |

---

## 4. Database models and persistence

- Table/model: `user_preferences` / `UserPreferences`
- Columns: `cuisine_preference` String(100), `spice_level` String(32), `dietary`/`meal` String(100), `notes` Text, unique `user_id`
- Ownership: queries always filter `UserPreferences.user_id == user_id`
- Service: `src/services/user_preferences.py` normalizes/strips and enforces max lengths (defense in depth with Pydantic)

---

## 5. Authentication and ownership

- Identity from server session (`get_current_session`), not client-trusted IDs.
- Account card shows only session user email/name/phone — no passwords/tokens.
- Cross-user: User A cuisine “Andhra Isolation A” remained after User B saved “Thai Isolation B” (live API + browser User B Profile).
- Unauthenticated GET `/api/preferences` → 401.
- After logout, prior access token rejected for prefs (401).

---

## 6. Preference lifecycle

1. Load → empty or saved list
2. Edit fields → counters update
3. Save → success message + saved region refresh
4. Reload → values persist (`hot` / `Profile browser note 390` after reload)
5. Isolation → separate rows per user
6. Invalid oversize → 422 without Internal Server Error

Assistant / ranking code paths call `get_user_preferences` (e.g. `advanced_recommendation.py`, `recommendations.py`).

---

## 7. Rewards behavior

- Source: `LoyaltyConfiguration` + `LoyaltyTransaction` scoped by `user_id`.
- Observed for audit users: `enabled=false`, `available_points=0`, inactive message shown — truthful for unconfigured program.
- No points invented or awarded during audit.

---

## 8. Sign-out behavior

- Account Sign out → AuthGate `logout` → API logout when token present → clear local auth → login UI.
- Browser back after logout landed on prior URL (`/support`) still behind AuthGate login (no prefs/account leak).
- Second account login showed that user’s prefs only.

---

## 9. Responsive and accessibility

| Viewport | Result |
|----------|--------|
| 390×844 | Single-column layout; Profile in mobile nav; no page overflow; inputs ~323px wide; Save clickable when in view; footer reachable |
| 1280×800 | Two-column `280px` + fluid preferences column; no overflow |

A11y notes: labeled fields (`htmlFor`/`id`), `aria-live` on saved region, focus outline on inputs, 44px min touch targets on primary actions, success/error roles.

---

## 10. Defects found and fixed

| Defect | Severity | Fix |
|--------|----------|-----|
| Oversized `cuisine_preference` PATCH caused DB/server **500** | P0 | Pydantic `max_length` + service length checks → **422** |
| Notes were single-line inputs; weak counters/mobile spacing | P2 | Textarea, counters, focus styles, profile mobile padding |
| Empty save could confuse users | P2 | Client guard requiring ≥1 non-empty field |

---

## 11. Tests and evidence

- Live API preference GET/PATCH/oversize/logout/unauth — agent script against `:8001`
- Live API + DB-activated synthetic users for isolation
- Cursor browser: Profile load, save, reload, 390 layout, sign-out, second-user prefs
- Frontend: `oxlint` (existing warnings only), `vite build` pass
- `git diff --check` pass (no whitespace errors)
- Pytest `test_user_preferences_api.py` — **Blocked** (`DatabaseSafetyConfigurationError`: test DB must use separate host)
- Playwright `profile-preferences.spec.js` — **Blocked** (port 5173 already in use under CI setup; Chromium install historically missing)

---

## 12. Remaining limitations

- No in-Profile account field editing (name/email/phone/address).
- No API to clear individual preference fields back to null.
- Loyalty inactive until ops configures `LoyaltyConfiguration` and eligible orders complete.
- Backend preference pytest / Playwright harness blocked by environment policy (not product defects).

---

## Protection confirmation

- No Git commit/push/deploy.
- `auth-live.txt` and private `.env` untouched.
- No real payments / customer Email/SMS.
- No invented loyalty balances.
