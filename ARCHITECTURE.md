# Architecture — Twiggy Genie

## System Diagram

```text
  MCP Clients (Inspector / Cursor / Eval Harness)       Web Browser (Genie UI)
                        │                                         │
                        │ POST /mcp (Bearer token)                │ GET / , POST /api/chat/stream
                        ▼                                         ▼
              ┌──────────────────────────────────────────────────────────┐
              │                   FastAPI App (app.py)                   │
              │  • Auth & Eval Token (/api/eval/token, /api/auth/*)      │
              │  • Commerce REST (/api/restaurants, /api/cart, /orders)  │
              │  • Streamable HTTP MCP (/mcp)                            │
              └──────────────┬───────────────────────────┬───────────────┘
                             │                           │
                             ▼                           ▼
                    mcp_server.py                    agent.py
                 (8 Typed MCP Tools)        (Multi-turn, Hinglish, Clarify)
                             │                           │
                             └─────────────┬─────────────┘
                                           ▼
                                     commerce.py
                                           │
                                           ▼
                                    guardrails.py
                  (Diet, Allergen + Aliases, Closed, >₹2000, Injection)
                                           │
                                           ▼
                                      db.py (SQLite)
                    120 Restaurants (R001–R120) · 3,000 Dishes (D0001–D3000)
```

---

## Data Model (`db.py`)

- **`users`**: `id`, `email`, `password_hash`, `token`, `name`, `address`, `city`, `lat`, `lng`, `diet` (`veg` | `jain` | `eggetarian` | `nonveg`), `allergens` (JSON), `budget`.
- **`restaurants`**: `id` (`R001`–`R120`), `name`, `city`, `cuisine`, `description`, `lat`, `lng`, `rating`, `open_hours`, `is_open`, `price_band`.
- **`dishes`**: `id` (`D0001`–`D3000`), `restaurant_id`, `name`, `veg_type`, `jain_friendly`, `spice_level`, `allergens` (JSON), `price`, `prep_minutes`, `rating`.
- **`cart_items`**: `user_id`, `dish_id`, `quantity` (unique per `(user_id, dish_id)`).
- **`confirmations`**: `id` (`CFM_...`), `user_id`, `total`, `items_json`, `requires_high_budget_confirm`, `expires_at`, `used`.
- **`orders`**: `id` (`ORD_...`), `user_id`, `status` (`PLACED` → `ACCEPTED` → `PREPARING` → `OUT_FOR_DELIVERY` → `DELIVERED` | `CANCELLED`), `total`, `items_json`, `eta_minutes`, `created_at`.

---

## Key Design Decisions & Trade-offs

1. **Why `confirmation_id` lives in code (`commerce.py`):**
   An LLM or prompt-injected tool output must never be able to fabricate or skip order confirmation. `preview_order` writes a 5-minute TTL, single-use `CFM_*` token to SQLite bound to `user_id`. `place_order` rejects missing, expired, reused, or cross-user IDs, and enforces `high_budget_confirmed=true` when `total > ₹2,000`.
2. **How the agent decides to ask vs. act (`agent.py`):**
   If a query is short/underspecified (no cuisine, spice level, budget, or ETA—e.g. *"I'm hungry"* or *"get me lunch"*), the agent asks **one** clarifying question with a time-of-day hint. Otherwise, it searches open restaurants, filters safely in code, adds the best match, generates a `preview_order`, and waits for `"yes"`.
3. **Code-level guardrails over prompt-only rules (`guardrails.py`):**
   - `add_to_cart` checks `is_open`, diet rules (including `jain_friendly`), and allergen tags + dish-name aliases (`peanut`→`groundnut`/`satay`, `shellfish`→`prawn`/`shrimp`, etc.).
   - `sanitize_text()` strips prompt-injection patterns from restaurant descriptions before returning them to any agent or MCP client.
4. **Trade-off — SQLite + deterministic agent vs. external DB/LLM:**
   - *Pros:* Zero external API cost/latency, 100% deterministic guardrail enforcement, works out-of-the-box on serverless (`/tmp/twiggy.db` on Vercel) and in CI.
   - *Trade-off:* In-memory/ephemeral `/tmp` SQLite on Vercel resets on cold starts; for production persistence, swap `db.py` to Postgres (Neon/Supabase) and plug an LLM router into `agent.py`.

---

## Eval Iteration Note

During initial testing, `pytest` in GitHub Actions failed with `ModuleNotFoundError: No module named 'db'` because bare `pytest` did not add the repository root to `sys.path`. Switching CI to `python -m pytest -v` and running `eval.py` across all 40 intents confirmed **40/40 (100%) task success** with **0 constraint violations**.
