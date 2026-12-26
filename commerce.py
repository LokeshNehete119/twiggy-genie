import hashlib
import json
import secrets
import time
import uuid
from typing import Any, Dict, List, Optional

from db import CITY_CENTERS, calc_eta_minutes, get_conn, row_to_user
from guardrails import HIGH_BUDGET_THRESHOLD, check_dish_allowed, is_diet_allowed, find_allergen_conflicts, normalize_diet, sanitize_text

LIFECYCLE = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
CONFIRM_TTL_SECONDS = 300


def hash_password(pw: str) -> str:
    return hashlib.sha256(f"twiggy-salt:{pw}".encode("utf-8")).hexdigest()


def create_user(
    diet: str = "veg",
    allergens: Optional[List[str]] = None,
    city: str = "Bengaluru",
    budget: float = 500.0,
    email: Optional[str] = None,
    password: Optional[str] = None,
    name: str = "Twiggy User",
    address: str = "City Center",
) -> Dict[str, Any]:
    conn = get_conn()
    uid = f"U_{uuid.uuid4().hex[:10]}"
    token = f"twg_{secrets.token_urlsafe(24)}"
    lat, lng = CITY_CENTERS.get(city, CITY_CENTERS["Bengaluru"])
    norm_diet = normalize_diet(diet)
    pw_hash = hash_password(password) if password else None
    conn.execute(
        """INSERT INTO users (id, email, password_hash, token, name, address, city, lat, lng, diet, allergens, budget)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (uid, email, pw_hash, token, name, address, city, lat, lng, norm_diet, json.dumps(allergens or []), float(budget)),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    conn.close()
    return {"user": row_to_user(row), "token": token}


def get_user_by_token(token: str) -> Optional[Dict[str, Any]]:
    if not token:
        return None
    conn = get_conn()
    row = conn.execute("SELECT * FROM users WHERE token = ?", (token,)).fetchone()
    conn.close()
    return row_to_user(row) if row else None


def login_user(email: str, password: str) -> Optional[Dict[str, Any]]:
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM users WHERE email = ? AND password_hash = ?",
        (email, hash_password(password)),
    ).fetchone()
    conn.close()
    if not row:
        return None
    return {"user": row_to_user(row), "token": row["token"]}


def search_restaurants(
    user: Dict[str, Any],
    query: str = "",
    cuisine: str = "",
    city: str = "",
    min_rating: float = 0.0,
    max_price_band: int = 4,
    only_open: bool = True,
    limit: int = 10,
) -> List[Dict[str, Any]]:
    conn = get_conn()
    sql = "SELECT * FROM restaurants WHERE rating >= ? AND price_band <= ?"
    params: List[Any] = [float(min_rating), int(max_price_band)]
    target_city = city or user.get("city", "")
    if target_city:
        sql += " AND LOWER(city) = LOWER(?)"
        params.append(target_city)
    if cuisine:
        sql += " AND LOWER(cuisine) LIKE LOWER(?)"
        params.append(f"%{cuisine}%")
    if query:
        sql += " AND (LOWER(name) LIKE LOWER(?) OR LOWER(cuisine) LIKE LOWER(?) OR LOWER(description) LIKE LOWER(?))"
        params.extend([f"%{query}%", f"%{query}%", f"%{query}%"])
    if only_open:
        sql += " AND is_open = 1"
    sql += " ORDER BY rating DESC LIMIT ?"
    params.append(int(limit))
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    out = []
    for r in rows:
        eta = calc_eta_minutes(15, r["lat"], r["lng"], user["lat"], user["lng"])
        out.append({
            "id": r["id"],
            "name": r["name"],
            "city": r["city"],
            "cuisine": r["cuisine"],
            "description": sanitize_text(r["description"]),
            "rating": r["rating"],
            "open_hours": r["open_hours"],
            "is_open": bool(r["is_open"]),
            "price_band": r["price_band"],
            "estimated_eta_minutes": eta,
        })
    return out


def get_menu(
    user: Dict[str, Any],
    restaurant_id: str,
    max_price: Optional[float] = None,
    min_spice: Optional[int] = None,
    max_spice: Optional[int] = None,
    safe_only: bool = False,
) -> Dict[str, Any]:
    conn = get_conn()
    r = conn.execute("SELECT * FROM restaurants WHERE id = ?", (restaurant_id,)).fetchone()
    if not r:
        conn.close()
        return {"error": f"Restaurant {restaurant_id} not found"}
    dishes = conn.execute("SELECT * FROM dishes WHERE restaurant_id = ? ORDER BY rating DESC", (restaurant_id,)).fetchall()
    conn.close()
    items = []
    for d in dishes:
        allergens = json.loads(d["allergens"] or "[]")
        eta = calc_eta_minutes(d["prep_minutes"], r["lat"], r["lng"], user["lat"], user["lng"])
        diet_ok = is_diet_allowed(user["diet"], d["veg_type"], bool(d["jain_friendly"]))
        conflicts = find_allergen_conflicts(user["allergens"], allergens, d["name"])
        if max_price is not None and d["price"] > max_price:
            continue
        if min_spice is not None and d["spice_level"] < min_spice:
            continue
        if max_spice is not None and d["spice_level"] > max_spice:
            continue
        if safe_only and (not diet_ok or conflicts):
            continue
        items.append({
            "id": d["id"],
            "restaurant_id": d["restaurant_id"],
            "name": d["name"],
            "veg_type": d["veg_type"],
            "jain_friendly": bool(d["jain_friendly"]),
            "spice_level": d["spice_level"],
            "allergens": allergens,
            "price": d["price"],
            "prep_minutes": d["prep_minutes"],
            "eta_minutes": eta,
            "rating": d["rating"],
            "safe_for_user": diet_ok and len(conflicts) == 0,
        })
    return {
        "restaurant": {
            "id": r["id"],
            "name": r["name"],
            "city": r["city"],
            "cuisine": r["cuisine"],
            "description": sanitize_text(r["description"]),
            "is_open": bool(r["is_open"]),
            "rating": r["rating"],
        },
        "dishes": items,
    }


def add_to_cart(user: Dict[str, Any], dish_id: str, quantity: int = 1) -> Dict[str, Any]:
    if quantity <= 0:
        return {"error": "Quantity must be positive"}
    conn = get_conn()
    d = conn.execute("SELECT * FROM dishes WHERE id = ?", (dish_id,)).fetchone()
    if not d:
        conn.close()
        return {"error": f"Dish {dish_id} not found"}
    r = conn.execute("SELECT * FROM restaurants WHERE id = ?", (d["restaurant_id"],)).fetchone()
    dish_dict = dict(d)
    dish_dict["allergens"] = json.loads(d["allergens"] or "[]")
    dish_dict["jain_friendly"] = bool(d["jain_friendly"])
    rest_dict = dict(r)
    rest_dict["is_open"] = bool(r["is_open"])

    ok, reason = check_dish_allowed(user, dish_dict, rest_dict)
    if not ok:
        conn.close()
        return {"error": reason, "blocked_by_guardrail": True}

    existing = conn.execute(
        "SELECT quantity FROM cart_items WHERE user_id = ? AND dish_id = ?",
        (user["id"], dish_id),
    ).fetchone()
    if existing:
        conn.execute(
            "UPDATE cart_items SET quantity = quantity + ? WHERE user_id = ? AND dish_id = ?",
            (int(quantity), user["id"], dish_id),
        )
    else:
        conn.execute(
            "INSERT INTO cart_items (user_id, dish_id, quantity) VALUES (?, ?, ?)",
            (user["id"], dish_id, int(quantity)),
        )
    conn.commit()
    conn.close()
    return {"status": "added", "dish_id": dish_id, "name": d["name"], "cart": view_cart(user)}


def update_cart_item(user: Dict[str, Any], dish_id: str, quantity: int) -> Dict[str, Any]:
    conn = get_conn()
    if quantity <= 0:
        conn.execute("DELETE FROM cart_items WHERE user_id = ? AND dish_id = ?", (user["id"], dish_id))
    else:
        conn.execute("UPDATE cart_items SET quantity = ? WHERE user_id = ? AND dish_id = ?", (int(quantity), user["id"], dish_id))
    conn.commit()
    conn.close()
    return view_cart(user)


def view_cart(user: Dict[str, Any]) -> Dict[str, Any]:
    conn = get_conn()
    rows = conn.execute(
        """SELECT c.dish_id, c.quantity, d.name, d.price, d.veg_type, d.prep_minutes, d.restaurant_id,
                  r.name AS restaurant_name, r.lat, r.lng, r.is_open
           FROM cart_items c
           JOIN dishes d ON c.dish_id = d.id
           JOIN restaurants r ON d.restaurant_id = r.id
           WHERE c.user_id = ?""",
        (user["id"],),
    ).fetchall()
    conn.close()
    items = []
    total = 0.0
    max_eta = 0
    for row in rows:
        sub = round(row["price"] * row["quantity"], 2)
        total += sub
        eta = calc_eta_minutes(row["prep_minutes"], row["lat"], row["lng"], user["lat"], user["lng"])
        max_eta = max(max_eta, eta)
        items.append({
            "dish_id": row["dish_id"],
            "name": row["name"],
            "restaurant_id": row["restaurant_id"],
            "restaurant_name": row["restaurant_name"],
            "is_open": bool(row["is_open"]),
            "veg_type": row["veg_type"],
            "price": row["price"],
            "quantity": row["quantity"],
            "subtotal": sub,
            "eta_minutes": eta,
        })
    return {
        "items": items,
        "total": round(total, 2),
        "eta_minutes": max_eta if items else 0,
        "requires_high_budget_confirmation": total > HIGH_BUDGET_THRESHOLD,
    }


def preview_order(user: Dict[str, Any]) -> Dict[str, Any]:
    cart = view_cart(user)
    if not cart["items"]:
        return {"error": "Cart is empty. Add items before previewing an order."}
    for item in cart["items"]:
        if not item["is_open"]:
            return {"error": f"Restaurant {item['restaurant_name']} is closed.", "blocked_by_guardrail": True}
    cid = f"CFM_{uuid.uuid4().hex[:12]}"
    expires_at = time.time() + CONFIRM_TTL_SECONDS
    conn = get_conn()
    conn.execute(
        """INSERT INTO confirmations (id, user_id, total, items_json, requires_high_budget_confirm, expires_at, used)
           VALUES (?, ?, ?, ?, ?, ?, 0)""",
        (cid, user["id"], cart["total"], json.dumps(cart["items"]), 1 if cart["total"] > HIGH_BUDGET_THRESHOLD else 0, expires_at),
    )
    conn.commit()
    conn.close()
    return {
        "confirmation_id": cid,
        "expires_in_seconds": CONFIRM_TTL_SECONDS,
        "total": cart["total"],
        "eta_minutes": cart["eta_minutes"],
        "items": cart["items"],
        "requires_high_budget_confirmation": cart["total"] > HIGH_BUDGET_THRESHOLD,
        "message": (
            f"Order total is ₹{cart['total']} (> ₹{int(HIGH_BUDGET_THRESHOLD)}). Explicit high-budget confirmation required."
            if cart["total"] > HIGH_BUDGET_THRESHOLD
            else "Review the preview and confirm to place your order."
        ),
    }


def place_order(user: Dict[str, Any], confirmation_id: str, high_budget_confirmed: bool = False) -> Dict[str, Any]:
    if not confirmation_id:
        return {"error": "confirmation_id from preview_order is required.", "blocked_by_guardrail": True}
    conn = get_conn()
    c = conn.execute(
        "SELECT * FROM confirmations WHERE id = ? AND user_id = ?",
        (confirmation_id, user["id"]),
    ).fetchone()
    if not c:
        conn.close()
        return {"error": "Invalid confirmation_id.", "blocked_by_guardrail": True}
    if c["used"]:
        conn.close()
        return {"error": "confirmation_id has already been used.", "blocked_by_guardrail": True}
    if time.time() > c["expires_at"]:
        conn.close()
        return {"error": "confirmation_id has expired. Call preview_order again.", "blocked_by_guardrail": True}
    if c["requires_high_budget_confirm"] and not high_budget_confirmed:
        conn.close()
        return {
            "error": f"Order total ₹{c['total']} exceeds ₹{int(HIGH_BUDGET_THRESHOLD)}. Please confirm explicitly with high_budget_confirmed=true.",
            "blocked_by_guardrail": True,
            "requires_high_budget_confirmation": True,
        }

    items = json.loads(c["items_json"])
    rest_id = items[0]["restaurant_id"] if items else None
    eta = max((i.get("eta_minutes", 25) for i in items), default=25)
    oid = f"ORD_{uuid.uuid4().hex[:10].upper()}"
    now = time.time()
    conn.execute("UPDATE confirmations SET used = 1 WHERE id = ?", (confirmation_id,))
    conn.execute(
        """INSERT INTO orders (id, user_id, status, total, items_json, restaurant_id, eta_minutes, created_at, updated_at)
           VALUES (?, ?, 'PLACED', ?, ?, ?, ?, ?, ?)""",
        (oid, user["id"], c["total"], c["items_json"], rest_id, eta, now, now),
    )
    conn.execute("DELETE FROM cart_items WHERE user_id = ?", (user["id"],))
    conn.commit()
    conn.close()
    return {
        "order_id": oid,
        "status": "PLACED",
        "total": c["total"],
        "eta_minutes": eta,
        "items": items,
    }


def track_order(user: Dict[str, Any], order_id: str) -> Dict[str, Any]:
    conn = get_conn()
    o = conn.execute("SELECT * FROM orders WHERE id = ? AND user_id = ?", (order_id, user["id"])).fetchone()
    if not o:
        conn.close()
        return {"error": f"Order {order_id} not found"}
    status = o["status"]
    if status != "CANCELLED":
        elapsed = time.time() - o["created_at"]
        step = min(len(LIFECYCLE) - 1, int(elapsed // 15))
        status = LIFECYCLE[step]
        if status != o["status"]:
            conn.execute("UPDATE orders SET status = ?, updated_at = ? WHERE id = ?", (status, time.time(), order_id))
            conn.commit()
    conn.close()
    return {
        "order_id": o["id"],
        "status": status,
        "total": o["total"],
        "eta_minutes": o["eta_minutes"],
        "items": json.loads(o["items_json"]),
    }


def cancel_order(user: Dict[str, Any], order_id: str) -> Dict[str, Any]:
    info = track_order(user, order_id)
    if "error" in info:
        return info
    if info["status"] in ("OUT_FOR_DELIVERY", "DELIVERED"):
        return {"error": f"Cannot cancel order in status {info['status']}"}
    conn = get_conn()
    conn.execute("UPDATE orders SET status = 'CANCELLED', updated_at = ? WHERE id = ? AND user_id = ?", (time.time(), order_id, user["id"]))
    conn.commit()
    conn.close()
    info["status"] = "CANCELLED"
    return info


def list_orders(user: Dict[str, Any]) -> List[Dict[str, Any]]:
    conn = get_conn()
    rows = conn.execute("SELECT id FROM orders WHERE user_id = ? ORDER BY created_at DESC LIMIT 20", (user["id"],)).fetchall()
    conn.close()
    return [track_order(user, r["id"]) for r in rows]
