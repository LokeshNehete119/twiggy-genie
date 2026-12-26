# Twiggy Genie — AI Food Ordering over MCP

Twiggy Genie is a full-stack food-ordering commerce backend, authenticated remote **MCP (Model Context Protocol)** server (Streamable HTTP at `/mcp`), and web-based **Genie** chat agent.

## Quick Start

```bash
pip install -r requirements.txt
uvicorn app:app --host 0.0.0.0 --port 8000
```

Open `http://localhost:8000` for the Genie web app.

## Getting a Test Token (Required Eval Contract)

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

Use the returned `token` as `Authorization: Bearer <token>` on `/mcp` and all REST endpoints.

## MCP Server (`/mcp`)

Exposes 8 typed tools over JSON-RPC 2.0 Streamable HTTP:
1. `search_restaurants`
2. `get_menu`
3. `add_to_cart`
4. `view_cart`
5. `preview_order` (returns server-side expiring `confirmation_id`)
6. `place_order` (requires valid, unexpired `confirmation_id` from `preview_order`)
7. `track_order`
8. `cancel_order`

## Code-Level Guardrails (`guardrails.py`)

- **Allergen enforcement:** Blocks dishes matching user allergens by metadata tag or dish-name alias (`peanut`, `shellfish`, `dairy`, `gluten`, `nut`, `soy`, `egg`).
- **Diet enforcement:** Strictly enforces `veg`, `jain` (`jain_friendly=true`), `eggetarian`, and `nonveg`.
- **Closed restaurants:** `is_open: false` restaurants cannot accept orders.
- **High-budget gate:** Orders over ₹2,000 require explicit `high_budget_confirmed: true`.
- **Prompt injection defense:** Sanitizes untrusted instructions in restaurant descriptions.
- **Per-user isolation:** Carts, confirmation IDs, and orders are scoped strictly to the authenticated user ID.

## Bonus Features

- **Hinglish support** (`teekha`, `bina`, `haan`, `kar do`, `khana`, etc.)
- **Time-of-day suggestions** for ambiguous queries

## Eval Results (`python eval.py`)

| Metric | Value |
| :--- | :--- |
| Total intents tested | 40 |
| Task success rate | 100.0% (40/40) |
| Constraint violations | 0 |
| Avg tool calls / intent | 3.6 |
| Avg latency | 24.11 ms |
| Total cost | $0.00 |

## Tests

```bash
pytest -v
```
