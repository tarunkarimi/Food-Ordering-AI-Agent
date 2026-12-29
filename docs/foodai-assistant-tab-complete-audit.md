# FoodAI Assistant Tab — Complete Product Audit

**Scope:** Customer `/assistant` only (chat UX, LangGraph agent, menu-grounded replies, tenant isolation).
**Date:** 2026-12-29
**Environments:** Frontend `127.0.0.1:5173`, AI/auth `8001`, Menu `8002`
**Browser account:** local E2E customer
**Git / GitHub / deploy / `auth-live.txt` / private `.env` overwrite:** not touched.

---

## A. Screenshot element inventory

Route: `/assistant` · Active restaurant: **Hotel Shadab**

| # | Element | Status | Notes |
|---|---------|--------|-------|
| 1 | FoodAI logo / nav | Working | Shared chrome |
| 2 | FoodAI / Explore / Favorites / etc. | Working | Assistant route not always labelled “FoodAI” in mobile nav; desktop has Ask FoodAI footer |
| 3 | Active restaurant identity | Working | Hero kicker `FOODAI · HOTEL SHADAB` |
| 4 | Cart count | Working | Tenant-scoped |
| 5 | Account menu | Working | Shared |
| 6 | Hero “What sounds good?” | Working | Demo/empty-aware supporting copy |
| 7 | Assistant welcome panel | Working | Icon, heading, description |
| 8 | Suggested prompts (3) | Working | Submit via `onSend`; disabled while sending |
| 9 | Conversation / greeting | Working | Restaurant-aware; resets on restaurant switch |
| 10 | Message bubbles | Working | Plain text (React-escaped; no HTML) |
| 11 | Typing indicator | Working | `aria-label="FoodAI is responding"` |
| 12 | Message input | Working | Placeholder, maxLength 2000, Enter submit |
| 13 | Send button | Working | Disabled when empty/sending |
| 14 | Delivery address / review panels | Working | Existing checkout UX when tools request |
| 15 | Footer links | Working | Shared |
| 16 | Mobile bottom nav | Working with limitations | Can intercept mid-viewport clicks on short panes |

**Counts:** Working 15 · Limited 1 · Broken 0 · Missing 0 · Blocked 0 · Inventoried 16

---

## B. Frontend architecture

```
/assistant
→ App route page "assistant"
→ AssistantPage(restaurant, restaurantMetadata, messages, onSend=sendMessage)
→ POST /api/chats/orders { session_id, restaurant_name, subdomain, user_message }
→ SSE stream → normalizeAssistantContent → append assistant message
→ syncCartFromAI
```

| Concern | File |
|---------|------|
| Page UI | `frontend/src/pages/CustomerPages.jsx` `AssistantPage` |
| Send / stream | `frontend/src/App.jsx` `sendMessage` |
| Greeting / switch reset | `App.jsx` `buildAssistantGreeting` + `assistantRestaurantRef` |
| Auth | Cookie session via `apiRequest` / fetch credentials |

---

## C. API mapping

| Endpoint | Role |
|----------|------|
| `POST /api/chats/orders` | Authenticated SSE chat turn |
| `GET /api/chats/state` | Cart/state sync for restaurant |
| `POST /api/chats/cart/*` | Manual cart mutations |
| `PATCH /api/chats/delivery-address` | Secure address form |

Request (`ChatRequest`): `user_message`, `session_id`, `restaurant_name`, `subdomain`
Auth: `get_current_session` — user id from server session, never from client body.
Thread id: `user:{id}:session:{session}:restaurant:{subdomain}`

---

## D. LangGraph flow

```
START → chatbot ⇄ tools (tools_condition)
MemorySaver checkpointer (in-process)
```

Nodes: `chatbot` (`src/agents/nodes/chatbot.py`), `tools` (`tool_node.py`)
State: `OrderState` (messages via `add_messages`, cart, restaurant, delivery fields, `user_id`)
Tools include: `get_menu`, cart ops, order/reorder, preferences, personalized + advanced recommendations.

When Gemini is overloaded/unavailable or the catalog is empty, chatbot uses a **menu-grounded fallback** instead of inventing dishes.

---

## E. LLM provider

- Provider: Google Gemini via `ChatGoogleGenerativeAI`
- Model env: `FOODAI_GEMINI_MODEL` (default flash alias) with fallbacks
- Temperature: 0 · retries/timeout from config
- Placeholder / short keys treated as unconfigured
- Live observation this pass: Gemini overloaded → deterministic menu fallback used
- Deterministic provider available via `FOODAI_TEST_PROVIDER=deterministic`

---

## F. Hotel Shadab empty-menu behaviour

| Check | Result |
|-------|--------|
| UI hero / welcome | Discovery listing; will not invent dishes |
| Initial greeting | Names Hotel Shadab; empty/demo honesty |
| “What do you recommend?” | `Hotel Shadab does not currently have any dishes… cannot invent recommendations` |
| No silent restaurant switch | Thread + subdomain scoped |

---

## G. Suggested prompts / NL examples (evidence)

| Prompt | Restaurant | Outcome |
|--------|------------|---------|
| What do you recommend? | Hotel Shadab | Honest empty catalog |
| Show me vegetarian options. | Test Restaurant | Masala Dosa, Paneer Butter Masala, Veg Fried Rice (live prices) |
| Suggest something under 200 vegetarian | Test Restaurant | Same three veg dishes all ≤ ₹180 |
| Gemini busy path | Test | Fallback label explains live model busy; menu-matched |

---

## H. Chat input

- Empty submit blocked; send disabled without text
- Enter submits form; single-line input (no Shift+Enter newline)
- `maxLength={2000}`; autocomplete off
- Duplicate sends blocked by `sending` guard
- Messages preserved on failure; error assistant bubble shown

---

## I. Menu retrieval / recommendations

- Tools call menu-backend `GET /?subdomain=` with envelope tenant check
- `get_menu` returns explicit empty envelope (`item_count: 0`, `listing_type`, do-not-invent message)
- Fallback filters: explicit vegetarian / non-veg flags, budget parsing, word-boundary token match
- Fixed: `"veg" in "non-veg"` / `"vegetarian" in "non-vegetarian"` false positives

---

## J. Tenant isolation

| Mechanism | Status |
|-----------|--------|
| Frontend greeting reset on subdomain change | Working |
| LangGraph thread includes `:restaurant:{subdomain}` | Working |
| Menu fetch requires matching subdomain | Working |
| Cross-restaurant cart no longer aborts chat | Working (empty in-graph cart for mismatch) |
| Persistent cart still restaurant-owned | Working (mismatch surfaced on cart/state routes) |

---

## K. Conversation memory

- Checkpointer: in-process `MemorySaver` (not durable across AI process restart)
- Thread namespaced by user + session + restaurant
- Optional DB AI memory preferences for authenticated users (treated as data, not instructions)
- Frontend history resets when restaurant changes
- No cross-customer thread sharing (`user:{id}:…`)

---

## L. Response presentation / safety

- Bubbles render plain text only (no `dangerouslySetInnerHTML`)
- Tool JSON not shown as customer HTML
- Stream strips unverified order-success claims
- System prompt forbids inventing menu/prices and exposing secrets

---

## M. Cart from FoodAI

- AI tools can mutate cart when customer asks; prices from menu backend
- Manual Explore cart remains available
- Chat does not auto-place orders; checkout requires explicit confirm flow
- No payments exercised

---

## N. Security findings

| Topic | Finding |
|-------|---------|
| AuthZ | Session-derived user id |
| Tenant menu | Envelope subdomain match |
| Prompt injection | Catalog/memory marked as data in prompts |
| Cart mismatch | Chat continues; does not reassign other restaurant cart |
| Secrets | Not logged in UI; keys not exposed in this audit |

---

## O. Loading / errors

| Case | Behaviour |
|------|-----------|
| Sending | Typing dots + disabled prompts/input |
| Empty catalog | Immediate grounded message (no long Gemini wait) |
| Gemini overload | Menu fallback with disclosure |
| Cart persist failure | Logged; reply still returned |
| Unexpected stream error | Assistant error bubble; prior messages kept |

---

## P. Visual / responsive

- Two-column workspace (welcome + conversation); stacks on narrow widths via existing CSS
- Sticky mobile nav can cover controls on short panes (shared limitation)
- Focus styles on chat input container

---

## Q. Defects fixed

| Defect | Fix |
|--------|-----|
| Generic greeting ignored restaurant / empty demo | `buildAssistantGreeting` + demo/empty copy |
| Conversation mixed across restaurants | Frontend reset + restaurant-scoped thread ids |
| Empty catalog waited on Gemini / could invent | Early empty-catalog reply + `get_menu` empty envelope |
| Cross-restaurant cart aborted all chat | Soft-skip cart load for Q&A |
| Cart persist FK killed replies | Persist wrapped in try/except |
| Fallback labelled chicken as vegetarian | Exact diet flags + word-boundary tokens; budget filter |
| Disabled-AI path skipped menu answers | Menu fallback when key missing |

---

## R. Files changed

- `backend/src/agents/nodes/chatbot.py`
- `backend/src/agents/tools/cart.py`
- `backend/src/api/routes/chats.py`
- `backend/src/services/chat_cart.py`
- `backend/src/services/chat_agent.py`
- `backend/tests/test_menu_search_fallback_empty.py`
- `frontend/src/App.jsx`
- `frontend/src/pages/CustomerPages.jsx`
- `frontend/tests/assistantEmptyMenu.test.js`
- `docs/foodai-assistant-tab-complete-audit.md`
- `docs/cross-tab-pending-issues.md`

Home / Restaurants / Favorites / Explore product surfaces not reopened except shared `App.jsx` / `CustomerPages.jsx` required for Assistant.

---

## S. Automated / browser evidence

```text
pytest tests/test_menu_search_fallback_empty.py -q
→ 3 passed

node --test tests/assistantEmptyMenu.test.js
→ 2 passed
```

Browser / live API:

- Hotel Shadab recommend → honest empty catalog message
- Test vegetarian → three veg dishes with live ₹ prices
- Test veg under ₹200 → same set (all ≤ 180)
- Importing full chatbot pytest suite remains **blocked** here by `DatabaseSafetyConfigurationError` (same host policy as Favorites)

---

## T. Remaining manual / optional

1. Full Gemini-success path when provider not overloaded
2. Follow-up pronoun resolution under live Gemini (`Does it contain paneer?`)
3. Prompt-injection red-team script in disposable DB env
4. Desktop-width pixel pass; Playwright / production build
5. Clear-cart UX when state API returns restaurant mismatch (400) while chatting

---

## Status totals

| Status | Count |
|--------|------:|
| Working | 15 |
| Working with limitations | 1 |
| Broken | 0 |
| Missing | 0 |
| Blocked | 0 (import pytest suite env blocked; live + source tests green) |
| **Elements inventoried** | **16** |
