import json
import math
import os
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data" / "twiggy_genie_v1"
DB_PATH = Path("/tmp/twiggy.db") if os.environ.get("VERCEL") else (BASE_DIR / "twiggy.db")

CITY_CENTERS = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db() -> None:
    conn = get_conn()
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            email TEXT UNIQUE,
            password_hash TEXT,
            token TEXT UNIQUE NOT NULL,
            name TEXT DEFAULT 'Twiggy User',
            address TEXT DEFAULT 'City Center',
            city TEXT DEFAULT 'Bengaluru',
            lat REAL DEFAULT 12.9716,
            lng REAL DEFAULT 77.5946,
            diet TEXT DEFAULT 'veg',
            allergens TEXT DEFAULT '[]',
            budget REAL DEFAULT 500.0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS restaurants (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            city TEXT NOT NULL,
            cuisine TEXT NOT NULL,
            description TEXT DEFAULT '',
            lat REAL NOT NULL,
            lng REAL NOT NULL,
            rating REAL NOT NULL,
            open_hours TEXT NOT NULL,
            is_open INTEGER NOT NULL,
            price_band INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS dishes (
            id TEXT PRIMARY KEY,
            restaurant_id TEXT NOT NULL,
            name TEXT NOT NULL,
            veg_type TEXT NOT NULL,
            jain_friendly INTEGER NOT NULL,
            spice_level INTEGER NOT NULL,
            allergens TEXT DEFAULT '[]',
            price REAL NOT NULL,
            prep_minutes INTEGER NOT NULL,
            rating REAL NOT NULL,
            FOREIGN KEY (restaurant_id) REFERENCES restaurants(id)
        );

        CREATE TABLE IF NOT EXISTS cart_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            dish_id TEXT NOT NULL,
            quantity INTEGER NOT NULL CHECK(quantity > 0),
            UNIQUE(user_id, dish_id),
            FOREIGN KEY (user_id) REFERENCES users(id),
            FOREIGN KEY (dish_id) REFERENCES dishes(id)
        );

        CREATE TABLE IF NOT EXISTS confirmations (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            total REAL NOT NULL,
            items_json TEXT NOT NULL,
            requires_high_budget_confirm INTEGER DEFAULT 0,
            expires_at REAL NOT NULL,
            used INTEGER DEFAULT 0,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS orders (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            status TEXT NOT NULL,
            total REAL NOT NULL,
            items_json TEXT NOT NULL,
            restaurant_id TEXT,
            eta_minutes INTEGER,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
        """
    )

    count = cur.execute("SELECT COUNT(*) FROM restaurants").fetchone()[0]
    if count == 0:
        r_path = DATA_DIR / "restaurants.json"
        d_path = DATA_DIR / "dishes.json"
        if r_path.exists() and d_path.exists():
            restaurants = json.loads(r_path.read_text(encoding="utf-8"))
            dishes = json.loads(d_path.read_text(encoding="utf-8"))
            cur.executemany(
                """INSERT INTO restaurants
                   (id, name, city, cuisine, description, lat, lng, rating, open_hours, is_open, price_band)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        r["id"], r["name"], r["city"], r["cuisine"],
                        r.get("description", ""), r["lat"], r["lng"],
                        r["rating"], r["open_hours"], 1 if r["is_open"] else 0,
                        r["price_band"],
                    )
                    for r in restaurants
                ],
            )
            cur.executemany(
                """INSERT INTO dishes
                   (id, restaurant_id, name, veg_type, jain_friendly, spice_level, allergens, price, prep_minutes, rating)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        d["id"], d["restaurant_id"], d["name"], d["veg_type"],
                        1 if d.get("jain_friendly") else 0, d["spice_level"],
                        json.dumps(d.get("allergens", [])), d["price"],
                        d["prep_minutes"], d["rating"],
                    )
                    for d in dishes
                ],
            )
    conn.commit()
    conn.close()


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def calc_eta_minutes(prep_minutes: int, r_lat: float, r_lng: float, u_lat: float, u_lng: float) -> int:
    dist = haversine_km(r_lat, r_lng, u_lat, u_lng)
    travel = max(5, round(dist * 3.0))
    return int(prep_minutes + travel)


def row_to_user(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "email": row["email"],
        "name": row["name"],
        "address": row["address"],
        "city": row["city"],
        "lat": row["lat"],
        "lng": row["lng"],
        "diet": row["diet"],
        "allergens": json.loads(row["allergens"] or "[]"),
        "budget": row["budget"],
    }
