import json
from typing import Any, Dict, List

import commerce

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "search_restaurants",
        "description": "Search open restaurants in the user's city with optional cuisine, rating, price band, and keyword filters. Returns sanitized descriptions and ETA.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Optional search keyword"},
                "cuisine": {"type": "string", "description": "Cuisine filter, e.g. South Indian, Chinese, Biryani"},
                "city": {"type": "string", "description": "City name (defaults to user profile city)"},
                "min_rating": {"type": "number", "description": "Minimum rating (0-5)"},
                "max_price_band": {"type": "integer", "description": "Max price band (1-4)"},
                "only_open": {"type": "boolean", "default": True},
                "limit": {"type": "integer", "default": 10},
            },
        },
    },
    {
        "name": "get_menu",
        "description": "Get menu dishes for a restaurant id (e.g. R001) with optional price, spice, and safety filters.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "restaurant_id": {"type": "string", "description": "Restaurant ID, e.g. R001"},
                "max_price": {"type": "number"},
                "min_spice": {"type": "integer"},
                "max_spice": {"type": "integer"},
                "safe_only": {"type": "boolean", "default": False},
            },
            "required": ["restaurant_id"],
        },
    },
    {
        "name": "add_to_cart",
        "description": "Add a dish (e.g. D0001) to the authenticated user's cart. Enforces diet, allergen, and closed-restaurant guardrails in code.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "dish_id": {"type": "string"},
                "quantity": {"type": "integer", "default": 1, "minimum": 1},
            },
            "required": ["dish_id"],
        },
    },
    {
        "name": "view_cart",
        "description": "View the current user's cart, total, ETA, and whether high-budget confirmation (> ₹2,000) is required.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "preview_order",
        "description": "Preview the current cart and generate a short-lived server-side confirmation_id required by place_order.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "place_order",
        "description": "Place an order. Never succeeds without a valid, unexpired confirmation_id from preview_order.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "confirmation_id": {"type": "string"},
                "high_budget_confirmed": {"type": "boolean", "default": False},
            },
            "required": ["confirmation_id"],
        },
    },
    {
        "name": "track_order",
        "description": "Track an order's live status (PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED).",
        "inputSchema": {
            "type": "object",
            "properties": {"order_id": {"type": "string"}},
            "required": ["order_id"],
        },
    },
    {
        "name": "cancel_order",
        "description": "Cancel an order that has not yet gone out for delivery.",
        "inputSchema": {
            "type": "object",
            "properties": {"order_id": {"type": "string"}},
            "required": ["order_id"],
        },
    },
]


def call_tool(user: Dict[str, Any], name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    args = args or {}
    if name == "search_restaurants":
        return {"restaurants": commerce.search_restaurants(user, **args)}
    if name == "get_menu":
        return commerce.get_menu(user, **args)
    if name == "add_to_cart":
        return commerce.add_to_cart(user, args.get("dish_id", ""), int(args.get("quantity", 1)))
    if name == "view_cart":
        return commerce.view_cart(user)
    if name == "preview_order":
        return commerce.preview_order(user)
    if name == "place_order":
        return commerce.place_order(user, args.get("confirmation_id", ""), bool(args.get("high_budget_confirmed", False)))
    if name == "track_order":
        return commerce.track_order(user, args.get("order_id", ""))
    if name == "cancel_order":
        return commerce.cancel_order(user, args.get("order_id", ""))
    return {"error": f"Unknown tool: {name}"}


def handle_jsonrpc(user: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
    req_id = payload.get("id")
    method = payload.get("method", "")
    params = payload.get("params") or {}

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "twiggy-genie-mcp", "version": "1.0.0"},
            },
        }
    if method == "notifications/initialized":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        name = params.get("name", "")
        args = params.get("arguments") or {}
        result = call_tool(user, name, args)
        is_error = "error" in result
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [{"type": "text", "text": json.dumps(result)}],
                "structuredContent": result,
                "isError": is_error,
            },
        }
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }
