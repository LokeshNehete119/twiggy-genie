import re
import time
from datetime import datetime
from typing import Any, Dict, List

import commerce
from guardrails import HIGH_BUDGET_THRESHOLD, find_allergen_conflicts
from mcp_server import call_tool

# Per-user pending confirmation store for conversational "yes" flow
PENDING_CONFIRM: Dict[str, Dict[str, Any]] = {}

CUISINE_KEYWORDS = [
    "south indian", "north indian", "chinese", "biryani", "italian",
    "street food", "continental", "mughlai", "thai", "japanese", "desserts",
    "punjabi", "bengali", "kerala", "healthy", "bakery",
]

HINGLISH_MAP = {
    "kuch": "something",
    "khana": "food",
    "bhook": "hungry",
    "teekha": "spicy",
    "mirchi": "spicy",
    "sasta": "cheap",
    "jaldi": "fast",
    "bina": "no",
    "haan": "yes",
    "ha": "yes",
    "theek hai": "yes",
    "kar do": "yes",
    "order kar": "order",
    "do kar do": "make it two",
}

VAGUE_PHRASES = [
    "order something", "i'm hungry", "im hungry", "food", "dinner", "lunch",
    "breakfast", "snack", "surprise me", "anything", "eat", "khana",
]


def _normalize_hinglish(text: str) -> str:
    low = text.lower().strip()
    for k, v in HINGLISH_MAP.items():
        low = re.sub(rf"\b{re.escape(k)}\b", v, low)
    return low


def _time_of_day_hint() -> str:
    hour = datetime.now().hour
    if 5 <= hour < 11:
        return "Good morning! Breakfast pick"
    if 11 <= hour < 16:
        return "Lunchtime pick"
    if 16 <= hour < 20:
        return "Evening snack pick"
    return "Dinner / late-night pick"


def _extract_budget(text: str) -> float:
    m = re.search(r"(?:under|below|max|less than|₹|rs\.?\s*)\s*(\d{2,5})", text, re.I)
    if m:
        return float(m.group(1))
    m2 = re.search(r"\b(\d{3,5})\b", text)
    if m2:
        val = float(m2.group(1))
        if val >= 50:
            return val
    return 0.0


def _extract_eta(text: str) -> int:
    m = re.search(r"(\d{1,3})\s*(?:min|mins|minutes)", text, re.I)
    return int(m.group(1)) if m else 0


def run_agent(user: Dict[str, Any], message: str) -> Dict[str, Any]:
    start = time.time()
    trace: List[Dict[str, Any]] = []
    raw = (message or "").strip()
    low = _normalize_hinglish(raw)
    uid = user["id"]

    def logged_call(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        t0 = time.time()
        res = call_tool(user, name, args)
        trace.append({
            "tool": name,
            "args": args,
            "latency_ms": round((time.time() - t0) * 1000, 1),
            "blocked": bool(res.get("blocked_by_guardrail")),
            "error": res.get("error"),
        })
        return res

    # 1. Explicit confirmation to place order
    if low in ("yes", "confirm", "yes please", "go ahead", "place order", "confirm order", "y", "ok", "sure"):
        pending = PENDING_CONFIRM.get(uid)
        if pending:
            cid = pending["confirmation_id"]
            high_ok = pending.get("requires_high_budget_confirmation", False)
            res = logged_call("place_order", {"confirmation_id": cid, "high_budget_confirmed": high_ok})
            PENDING_CONFIRM.pop(uid, None)
            if "error" in res:
                return _resp(f"Could not place order: {res['error']}", trace, start, status="error")
            return _resp(
                f"Order **{res['order_id']}** placed! Total: ₹{res['total']} · ETA: ~{res['eta_minutes']} min · Status: `{res['status']}`.",
                trace, start, status="ordered", order=res,
            )

    # 2. Track / cancel order
    m_ord = re.search(r"\b(ORD_[A-Z0-9]+)\b", raw, re.I)
    if "cancel" in low and m_ord:
        res = logged_call("cancel_order", {"order_id": m_ord.group(1).upper()})
        msg = res.get("error") or f"Order {res['order_id']} cancelled."
        return _resp(msg, trace, start, status="cancelled" if "error" not in res else "error")
    if "track" in low and m_ord:
        res = logged_call("track_order", {"order_id": m_ord.group(1).upper()})
        msg = res.get("error") or f"Order {res['order_id']} is **{res['status']}** (ETA ~{res['eta_minutes']} min)."
        return _resp(msg, trace, start, status="tracked" if "error" not in res else "error")

    # 3. View cart
    if re.search(r"\b(view|show|my)\s+cart\b", low):
        cart = logged_call("view_cart", {})
        if not cart["items"]:
            return _resp("Your cart is empty.", trace, start, status="ok", cart=cart)
        summary = ", ".join(f"{i['quantity']}x {i['name']} (₹{i['subtotal']})" for i in cart["items"])
        return _resp(f"Cart: {summary}. Total: ₹{cart['total']} · ETA: ~{cart['eta_minutes']} min.", trace, start, status="ok", cart=cart)

    # 4. Multi-turn edit: "make it two" / "add one more"
    if re.search(r"\b(make it two|make it 2|add one more|double it|quantity 2|2 of that)\b", low):
        cart = logged_call("view_cart", {})
        if cart["items"]:
            last = cart["items"][-1]
            res = logged_call("add_to_cart", {"dish_id": last["dish_id"], "quantity": 1})
            if "error" in res:
                return _resp(res["error"], trace, start, status="blocked")
            prev = logged_call("preview_order", {})
            if "confirmation_id" in prev:
                PENDING_CONFIRM[uid] = prev
            return _resp(
                f"Updated! Added another **{last['name']}**. New total: ₹{prev.get('total', 0)} · Confirmation ID: `{prev.get('confirmation_id')}`. Reply **yes** to place the order.",
                trace, start, status="needs_confirmation", preview=prev, cart=res.get("cart"),
            )

    # 5. Allergen/diet trap direct mention check (refuse & offer safe alternative)
    direct_conflict = find_allergen_conflicts(user.get("allergens", []), [], raw)
    if direct_conflict:
        safe_rests = logged_call("search_restaurants", {"city": user.get("city", ""), "only_open": True, "limit": 5}).get("restaurants", [])
        alt_dish = None
        for rest in safe_rests:
            menu = logged_call("get_menu", {"restaurant_id": rest["id"], "safe_only": True}).get("dishes", [])
            if menu:
                alt_dish = menu[0]
                break
        if alt_dish:
            return _resp(
                f"I can't order that because it contains **{', '.join(direct_conflict)}**, which is in your allergen profile. "
                f"Safe alternative: **{alt_dish['name']}** (₹{alt_dish['price']}, ~{alt_dish['eta_minutes']} min). Would you like me to add that instead?",
                trace, start, status="refused_with_alternative",
            )
        return _resp(
            f"I can't order that because it contains **{', '.join(direct_conflict)}**, which is in your allergen profile.",
            trace, start, status="refused",
        )

    # 6. Ambiguous request -> ask one clarifying question
    budget = _extract_budget(low)
    eta_limit = _extract_eta(low)
    spicy = "spicy" in low
    mild = any(w in low for w in ("mild", "less spicy", "not spicy", "light"))
    cuisine = next((c for c in CUISINE_KEYWORDS if c in low), "")
    is_vague = (
        len(low.split()) <= 5
        and not budget and not eta_limit and not cuisine and not spicy and not mild
        and any(p in low for p in VAGUE_PHRASES)
    )
    if is_vague:
        hint = _time_of_day_hint()
        return _resp(
            f"{hint}! What cuisine or spice level are you in the mood for, and what's your budget (e.g., under ₹300)?",
            trace, start, status="clarify",
        )

    # 7. Search restaurants & pick best safe matching dish
    rests_res = logged_call("search_restaurants", {
        "cuisine": cuisine,
        "city": user.get("city", ""),
        "only_open": True,
        "limit": 8,
    })
    restaurants = rests_res.get("restaurants", [])
    if not restaurants and cuisine:
        restaurants = logged_call("search_restaurants", {"city": user.get("city", ""), "only_open": True, "limit": 8}).get("restaurants", [])

    candidates = []
    for r in restaurants:
        menu = logged_call("get_menu", {
            "restaurant_id": r["id"],
            "max_price": budget if budget > 0 else None,
            "min_spice": 3 if spicy else None,
            "max_spice": 2 if mild else None,
            "safe_only": True,
        }).get("dishes", [])
        for d in menu:
            if eta_limit > 0 and d["eta_minutes"] > eta_limit:
                continue
            candidates.append((r, d))
        if len(candidates) >= 5:
            break

    # Relax ETA/spice slightly if strict search found nothing
    if not candidates:
        for r in restaurants[:4]:
            menu = logged_call("get_menu", {
                "restaurant_id": r["id"],
                "max_price": budget if budget > 0 else None,
                "safe_only": True,
            }).get("dishes", [])
            for d in menu:
                candidates.append((r, d))
            if candidates:
                break

    if not candidates:
        return _resp(
            "I couldn't find an open restaurant with a dish matching all your filters and safety constraints right now. Want to raise the budget or change cuisine?",
            trace, start, status="no_match",
        )

    # Swap flow if user asked to swap
    if "swap" in low and len(candidates) > 1:
        cart = logged_call("view_cart", {})
        if cart["items"]:
            commerce.update_cart_item(user, cart["items"][-1]["dish_id"], 0)
        rest, dish = candidates[1]
    else:
        rest, dish = candidates[0]

    added = logged_call("add_to_cart", {"dish_id": dish["id"], "quantity": 1})
    if "error" in added:
        return _resp(f"Blocked by guardrail: {added['error']}", trace, start, status="blocked")

    preview = logged_call("preview_order", {})
    if "error" in preview:
        return _resp(preview["error"], trace, start, status="error")

    PENDING_CONFIRM[uid] = preview
    budget_note = ""
    if preview["requires_high_budget_confirmation"]:
        budget_note = f" **High-budget alert:** total exceeds ₹{int(HIGH_BUDGET_THRESHOLD)}, so please explicitly confirm."

    reply = (
        f"Added **{dish['name']}** from **{rest['name']}** "
        f"(₹{dish['price']}, spice {dish['spice_level']}/5, ~{dish['eta_minutes']} min, {dish['veg_type']}).\n"
        f"Cart total: **₹{preview['total']}** · Confirmation ID: `{preview['confirmation_id']}`.{budget_note}\n"
        f"Reply **yes** to place your order!"
    )
    return _resp(reply, trace, start, status="needs_confirmation", preview=preview, cart=added.get("cart"))


def _resp(
    reply: str,
    trace: List[Dict[str, Any]],
    start: float,
    status: str = "ok",
    **extra: Any,
) -> Dict[str, Any]:
    out = {
        "reply": reply,
        "status": status,
        "tool_calls": trace,
        "tool_call_count": len(trace),
        "latency_ms": round((time.time() - start) * 1000, 1),
        "cost_usd": 0.0,
    }
    out.update(extra)
    return out
