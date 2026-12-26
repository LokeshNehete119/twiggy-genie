# Architecture — Twiggy Genie

```text
Browser / MCP Client (Claude Desktop, Cursor, MCP Inspector, Eval Harness)
        │
        ├── GET /                    → static/index.html (Chat + Tool Trace + Live Cart + Order Tracking)
        ├── POST /api/eval/token     → Fresh isolated user + Bearer token
        ├── POST /api/chat(/stream)  → agent.py (Genie Agent)
        ├── REST /api/*              → commerce.py (Commerce API)
        └── POST /mcp                → mcp_server.py (Streamable HTTP JSON-RPC 2.0)
                                              │
                                              ▼
                                        guardrails.py (Code-level Diet, Allergen, Budget, Injection checks)
                                              │
                                              ▼
                                           db.py (SQLite seeded from 120 restaurants & 3,000 dishes)
```

## Key Design Decisions

1. **Why `confirmation_id` lives in code:** The LLM cannot hallucinate or bypass confirmation. `preview_order` writes a 5-minute TTL, single-use confirmation token to SQLite scoped to `user_id`; `place_order` rejects missing, expired, reused, or cross-user IDs.
2. **Ask vs. Act:** If a request is ambiguous (e.g., short/vague with no cuisine, spice, budget, or ETA), the agent asks one clarifying question with a time-of-day hint. Otherwise, it searches safe options, adds the best match, previews the order, and waits for `"yes"`.
3. **Dataset IDs preserved:** `R001`–`R120` and `D0001`–`D3000` are loaded verbatim into SQLite.
