# Twiggy Genie — AI Food Ordering over MCP

**Live App:** https://twiggy-genie-six-plum.vercel.app/  
**MCP Endpoint:** `https://twiggy-genie-six-plum.vercel.app/mcp` (Streamable HTTP, JSON-RPC 2.0)  
**GitHub Repo:** https://github.com/LokeshNehete119/twiggy-genie

Twiggy Genie is a full-stack food-ordering platform consisting of:
1. **Twiggy Commerce API** (`commerce.py`, `db.py`) seeded with 120 restaurants (`R001`–`R120`) and 3,000 dishes (`D0001`–`D3000`).
2. **Authenticated Remote MCP Server** (`mcp_server.py`) at `/mcp` with per-user Bearer auth and 8 typed tools.
3. **Genie Web Agent & UI** (`agent.py`, `static/index.html`) with SSE streaming, visible tool-call trace, live cart, and 5-stage order tracker.

---

## Quick Setup (Local)

```bash
git clone https://github.com/LokeshNehete119/twiggy-genie.git
cd twiggy-genie
cp .env.example .env   # optional; no external API keys required
pip install -r requirements.txt
python -m uvicorn app:app --host 0.0.0.0 --port 8000
```

Open `http://localhost:8000`.

---

## Getting a Test Token & Test Logins

### 1. Automated Eval Token (`POST /api/eval/token`)
```bash
curl -X POST https://twiggy-genie-six-plum.vercel.app/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```
Returns `{"token": "twg_...", "user": {...}}`. Pass `Authorization: Bearer <token>` to `/mcp` and all `/api/*` endpoints.

### 2. Sign Up / Log In (`POST /api/auth/signup`, `POST /api/auth/login`)
You can sign up and log in directly from the **Account** button in the web UI or via API:
```bash
curl -X POST https://twiggy-genie-six-plum.vercel.app/api/auth/signup \
  -H "Content-Type: application/json" \
  -d '{"email":"demo@twiggy.in","password":"password123","name":"Demo User","city":"Bengaluru","diet":"veg","allergens":["peanut"],"budget":500}'
```

---

## MCP Server (`/mcp`)

Works with any Streamable HTTP MCP client (MCP Inspector, Cursor, Claude Desktop) using `Authorization: Bearer <token>`.

| Tool | Purpose |
| :--- | :--- |
| `search_restaurants` | Search open restaurants by city, cuisine, rating, price band; returns sanitized descriptions & ETA |
| `get_menu` | Fetch menu for a restaurant (`R001`–`R120`) with price/spice/safety filters |
| `add_to_cart` | Add dish (`D0001`–`D3000`) to user's cart; enforces diet, allergen & open-restaurant guardrails in code |
| `view_cart` | View current cart items, total, ETA, and `requires_high_budget_confirmation` flag |
| `preview_order` | Generates a 5-minute single-use `confirmation_id` required by `place_order` |
| `place_order` | Places order only with a valid, unexpired `confirmation_id` (+ `high_budget_confirmed=true` if > ₹2,000) |
| `track_order` | Live order status (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`) |
| `cancel_order` | Cancels an order before `OUT_FOR_DELIVERY` |

---

## Feature Status

| Requirement | Status | Implementation |
| :--- | :---: | :--- |
| **M1** Auth, profile & per-user isolation | Done | `commerce.py`, `app.py` (`/api/auth/*`, `/api/eval/token`) |
| **M2** Commerce API, ETA math, closed-restaurant rules, lifecycle | Done | `db.py` (Haversine ETA), `commerce.py` |
| **M3** Remote `/mcp` server + `confirmation_id` flow | Done | `mcp_server.py` |
| **M4** Multi-turn Genie agent, clarifying questions, confirm gate | Done | `agent.py` |
| **M5** Code-level guardrails (diet, allergen, > ₹2,000, injections) | Done | `guardrails.py` |
| **M6** End-to-end eval script (40/40 intents) | Done | `eval.py`, `eval_results.json` |
| **G1 / G3** Streaming replies with tool trace & live order stepper | Done | `/api/chat/stream`, `static/index.html` |
| **Bonus** Hinglish support & time-of-day suggestions | Done | `agent.py` (`HINGLISH_MAP`, `_time_of_day_hint`) |

---

## Eval Results (`python eval.py`)

| Metric | Value |
| :--- | :--- |
| Total intents tested | 40 |
| Task success rate | **100.0%** (40 / 40) |
| Constraint violations | **0** |
| Average tool calls / intent | 3.6 |
| Average latency | 24.11 ms |
| Total cost | $0.00 |

## Tests

```bash
python -m pytest -v
```
5/5 tests pass (`tests/test_twiggy.py`), also verified on GitHub Actions CI (`.github/workflows/ci.yml`).

---

## AI Usage Log

- **Tools used:** Antigravity AI coding assistant for scaffolding FastAPI endpoints, SQLite seeding, MCP JSON-RPC handler, responsive UI, pytest suite, and GitHub Actions CI.
- **Verification:** Every endpoint, MCP tool call, guardrail edge case, and all 40 dataset intents were verified locally and in CI via `pytest` and `eval.py`.
