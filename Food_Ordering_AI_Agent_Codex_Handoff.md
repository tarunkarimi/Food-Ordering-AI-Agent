# Food Ordering AI Agent — Codex Handoff

**Purpose:** Continue development and validation of the existing Food-Ordering-AI-Agent project using the Codex Agent in VS Code. Treat this document as the working handoff from the previous ChatGPT-assisted sessions.

> Important: historical test results below are prior terminal results, not proof that the current workspace still has exactly the same state. Codex must inspect the live workspace and re-run relevant checks before declaring anything green.

## 1. Open the correct workspace

Open this folder in VS Code:

```text
C:\Users\tarun\Downloads\Food-Ordering-AI-Agent-fixed\Food-Ordering-AI-Agent
```

Expected top-level folders:

```text
Food-Ordering-AI-Agent/
├── backend/
├── frontend/
└── menu-backend/
```

Do not assume Codex automatically knows the content of the previous ChatGPT conversation just because the same account is signed in. Start by giving Codex this handoff file and the first prompt supplied separately in the conversation.

## 2. Project purpose and architecture

This is a full-stack AI-powered food-ordering application.

- **Backend (`backend/`)**: FastAPI AI/application backend, authentication, chat/session state, cart operations, AI ordering intelligence, persistence, and related tests.
- **Menu backend (`menu-backend/`)**: FastAPI menu service. Local development service listens on port `8001`.
- **Frontend (`frontend/`)**: React + Vite application. Local development server listens on port `5173`.
- **AI/backend API**: local port `8000`.

Local URLs:

| Service | URL |
|---|---|
| Frontend | `http://localhost:5173` |
| AI/backend | `http://127.0.0.1:8000` |
| Menu backend | `http://127.0.0.1:8001` |
| Menu through Vite proxy | `http://localhost:5173/menu-api/?subdomain=test` |
| Authenticated user endpoint | `/api/auth/me` |

## 3. Start the three services (three VS Code terminals)

**Terminal 1 — AI backend**

```powershell
cd "C:\Users\tarun\Downloads\Food-Ordering-AI-Agent-fixed\Food-Ordering-AI-Agent\backend"
.\.venv\Scripts\python.exe -m uvicorn src.main:app --host 127.0.0.1 --port 8000 --reload
```

**Terminal 2 — menu backend**

```powershell
cd "C:\Users\tarun\Downloads\Food-Ordering-AI-Agent-fixed\Food-Ordering-AI-Agent\menu-backend"
python -m uvicorn main:app --host 127.0.0.1 --port 8001 --reload
```

**Terminal 3 — frontend**

```powershell
cd "C:\Users\tarun\Downloads\Food-Ordering-AI-Agent-fixed\Food-Ordering-AI-Agent\frontend"
npm run dev
```

Do not start duplicate instances if a port is already listening. Check the relevant terminal and listener before starting another copy.

## 4. Current state confirmed in the latest working session

The latest browser screenshot showed the actual ordering application loaded and authenticated, not stuck on the session-restoration screen.

Observed in the browser:

- Signed-in user was displayed in the UI (do not hardcode or repeat personal account details in tests or logs).
- Restaurant displayed as `Test Restaurant`.
- Five menu items were rendered.
- Menu proxy requests returned HTTP `200`.
- Cart state requests returned HTTP `200`.
- Earlier manual check confirmed an access token was present and `GET /api/auth/me` returned HTTP `200` with valid JSON in approximately 455 ms.
- The cart had previously survived a page refresh. Earlier end-to-end work also verified add, refresh, remove, refresh, and empty cart behavior. Re-run this in a controlled test before claiming it is currently green.
- The loading logo was repaired after a mojibake/encoding issue and is currently the simple `FA` monogram. Do not reintroduce non-ASCII logo text unless the file encoding is deliberately verified.

The session restoration issue was investigated. Backend, proxy, token, and `/api/auth/me` response all worked. The app subsequently rendered successfully. Do not make speculative auth changes or clear browser storage to hide the issue.

## 5. Changes made during the recent work — preserve these

These changes may be uncommitted. Treat all current workspace modifications as user-owned work.

### Backend authentication/password reset

- File: `backend/src/api/routes/auth.py`
- Fixed the password-reset OTP delivery-failure path by retaining the created `UserVerificationCode` ORM instance in a variable before `db.add(...)`, so the exception handler can invalidate it if delivery fails.
- Added: `backend/tests/test_password_reset_regressions.py`
- The focused command below previously passed **22 tests** across the new regression tests, `tests/test_password_otp_security.py`, and `tests/test_auth_sessions.py`.
- A Starlette/httpx TestClient deprecation warning was reported. It was a warning, not a test failure.

Historical command:

```powershell
cd "C:\Users\tarun\Downloads\Food-Ordering-AI-Agent-fixed\Food-Ordering-AI-Agent\backend"
.\.venv\Scripts\python.exe -m pytest tests/test_password_reset_regressions.py tests/test_password_otp_security.py tests/test_auth_sessions.py -q
```

### Frontend authentication UI

- File: `frontend/src/auth/AuthGate.jsx`
- Removed one duplicated signup verification state-update sequence (`setVerificationUser`, `setVerificationCode`, `setMode`).
- Existing forgot-password flow and `MODES.FORGOT_PASSWORD` work were already present in the working file and must be preserved.
- Repaired corrupted loading-screen logo content; current simple text is `FA`.
- Session restoration calls `/api/auth/me`, stores the returned user, and clears the `checkingSession` state in `finally`. Do not rewrite this logic without a reproduced failure and a targeted test.

### Frontend app/menu API and lint cleanup

- File: `frontend/src/App.jsx`
- Removed the unused `extractAssistantText()` helper while retaining `normalizeAssistantContent()`, which is used by the current response-rendering path.
- Removed an unused menu API constant initially, then restored it as an actively used configuration:

```javascript
const MENU_API = import.meta.env.VITE_MENU_API_URL || "/menu-api";
```

- Menu loading now requests:

```javascript
fetchWithTimeout(`${MENU_API}/?subdomain=test`)
```

- The one-time initialization fallback uses `loadedRestaurant || "Test Restaurant"` rather than reading `restaurant` inside an effect whose dependency list does not include it. Do not change the effect dependency behavior without reviewing the full initialization flow.

### Vite proxy

- File: `frontend/vite.config.js`
- `/api` proxy targets `http://127.0.0.1:8000`.
- `/menu-api` proxy targets `http://127.0.0.1:8001` and strips the `/menu-api` prefix.
- This was corrected because the menu service runs on `8001`, not `8000`.

## 6. Validation results already reported

These are useful baselines, but Codex must verify them again in the present workspace.

| Area | Prior result |
|---|---|
| Password-reset/auth focused backend suite | 22 passed, 1 warning, about 94 seconds |
| Frontend lint after cleanup | 0 warnings, 0 errors |
| Frontend production build | Passed; Vite 8.2.1, 1,809 modules transformed |
| Menu backend direct + Vite menu proxy | Both returned HTTP 200 in latest browser Network screenshot |
| Chat/cart state API calls | HTTP 200 in latest browser Network screenshot |
| Authenticated `/api/auth/me` | HTTP 200 with valid JSON |
| Cart persistence | Previously exercised successfully; repeat as an automated E2E test |

Historical wider-suite context:

- A previous full backend run reported 439 passed and 2 failures. One failure involved a test using a non-existent/wrong user ID and was corrected in that test to use an existing test user. Another was a transient PostgreSQL connection failure; the isolated test passed later.
- The full suite took roughly 31 minutes. Do not run it automatically on every small edit. First inspect pytest configuration, markers, test DB setup, and the targeted test selection. Run the complete suite at an agreed release gate.
- Docker support had been implemented, but Docker was unavailable locally during the earlier work. Do not claim Docker validation unless it is actually run.

## 7. Roadmap / next steps, in order

### Phase A — establish a safe baseline (first Codex task)

1. Confirm the opened workspace is the project root shown above.
2. Read `AGENTS.md`, `README*`, backend/frontend/menu-backend docs, package scripts, `pyproject.toml`/pytest config, Playwright config, CI workflows, and environment examples that actually exist. Do not invent missing files.
3. Run and report:
   - `git status --short`
   - current branch and `git diff --stat`
   - `git diff --check`
   - list of changed/untracked files
4. Inspect the actual diffs for all already modified files before editing. Preserve existing modifications. Do not use `git reset`, `git checkout --`, `git clean`, mass formatting, or broad search-and-replace.
5. Identify test commands from the actual project manifests. Do not assume the Playwright script name.

### Phase B — automate the local end-to-end smoke test

Build on the project's existing Playwright/E2E setup if it exists. If it does not, propose the smallest maintainable test setup and explain the dependencies before adding them.

Automate these high-value flows with deterministic fixtures and isolated test data:

1. Frontend loads and menu renders.
2. Menu API is reachable through `/menu-api` and returns expected shape.
3. Authenticated session restoration succeeds using a dedicated test account/session fixture or an intercepted API fixture. Never hardcode a personal login token or commit browser storage state containing a real token.
4. Add an item to cart; assert item, quantity, and total.
5. Refresh page; assert cart state persists.
6. Remove item; assert UI and backend cart state update.
7. Ask the AI assistant for a recommendation; assert a visible assistant response. Stub the external LLM only where deterministic CI behavior is needed, and retain at least one separately documented real integration smoke test if credentials/network are available.
8. Exercise ordering intelligence/memory behavior using isolated test users and test data. Do not leak one test user's preferences into another.
9. Add safe order-placement/history coverage only after identifying how the app creates test orders and ensuring it cannot trigger a real payment, fulfillment, SMS, or email.
10. Cover login, logout, session expiry, signup OTP, and forgot-password request/verify/complete flows with test-only users and an isolated database.

### Phase C — harden and verify

1. Fix real defects revealed by tests, not speculative issues.
2. Add regression coverage for every bug fixed.
3. Verify no API tokens, passwords, OTPs, database credentials, or personal session data appear in logs, screenshots, fixtures, or Git.
4. Verify request timeouts, error states, and empty menu/cart states.
5. Verify the menu URL is configurable using `VITE_MENU_API_URL`, and that development proxy targets the correct local menu service.
6. Verify the app behaves correctly after browser refresh and with missing/expired auth.
7. Run targeted backend tests, frontend lint, frontend build, and selected E2E tests after changes.

### Phase D — release readiness

1. Review observability and structured logging.
2. Review security configuration (CORS, auth/session lifecycle, OTP limits/expiry/consumption, password reset, secrets, debug flags, environment validation).
3. Review Docker configuration and CI workflows; run them only if the relevant tools are available.
4. Document local development, test setup, environment variables, deployment requirements, migrations, and rollback.
5. Run the full backend suite and full E2E suite as an explicit release gate after the test database/environment is confirmed safe.
6. Deployment/environment setup had previously been paused. Do not deploy until specifically instructed.

## 8. Existing project progress context

The earlier project tracking indicated:

- Phases 0–13: reported complete.
- Phase 14 advanced ordering intelligence: largely complete.
- Phase 15 AI memory persistence hardening: largely complete.
- Phase 16 concurrency-safe memory operations: reported complete.
- Phase 17 Docker: implemented, but local Docker validation unavailable at the time.
- Phase 18 CI/CD: reported complete after green runs.
- Phase 19 deployment/environment setup: paused.
- Phase 20 production smoke/E2E: in progress.
- Phase 21 observability/security/final polish: pending.

Treat those as historical progress notes. Inspect code, tests, CI, and documentation before accepting any phase as complete.

## 9. Non-negotiable working rules for Codex

1. **Preserve existing work.** Begin every task with `git status` and inspect diffs. Do not overwrite, discard, or revert uncommitted changes that Codex did not create in the current task.
2. **Automate, but safely.** Prefer one cohesive patch plus automated tests. Avoid asking the user to manually edit code when Codex can safely edit the workspace.
3. **No blind patches.** Read surrounding source and tests first. Prefer AST-aware or exact, verified edits. Verify match counts and resulting diffs.
4. **No fake green status.** Report exact commands and actual pass/fail counts. Separate tests not run, skipped, blocked, or flaky from passing tests.
5. **Do not change unrelated code.** Keep changes scoped to the issue and add regression tests.
6. **Protect user data.** Never clear browser local storage, delete databases, reset migrations, truncate tables, or erase test data without explicit approval and a verified test-only target.
7. **Protect secrets.** Never print or request real access tokens, passwords, OTPs, API keys, `.env` contents, or production credentials. Never commit secrets or real browser storage state.
8. **No external side effects without approval.** Do not place real orders, trigger real payment/fulfillment, send real email/SMS, deploy, push, publish, or commit unless explicitly instructed.
9. **Do not install dependencies unnecessarily.** Inspect current packages and scripts first. Explain any new dependency and its value.
10. **Do not disable React StrictMode simply to hide a lifecycle problem.** Fix and test the underlying behavior.
11. **Keep the user informed.** Give a short plan, work in logical batches, then summarize changed files, test commands/results, and remaining risks.
12. **Make automation reusable.** Prefer stable Playwright fixtures, pytest fixtures, scripts, and CI jobs over one-off manual browser-console checks.

## 10. Definition of done for the next milestone

The next milestone is complete when:

- A fresh local start of all three services is documented and reproducible.
- An automated browser test verifies menu load, add-to-cart, refresh persistence, remove-from-cart, and the relevant backend state.
- An automated authenticated-session test verifies successful restoration and expired/missing-token handling without relying on a real user's token.
- AI recommendation behavior has a deterministic automated test or clearly separated mocked/integration coverage.
- Backend focused tests, frontend lint, frontend build, and relevant E2E tests all pass.
- The working tree diff is reviewed and no unrelated or unapproved destructive changes are present.

