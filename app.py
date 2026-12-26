import asyncio
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

import agent
import commerce
import db
import mcp_server

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="Twiggy Genie", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup() -> None:
    db.init_db()


db.init_db()


def require_user(authorization: Optional[str] = Header(default=None)) -> Dict[str, Any]:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Bearer token")
    token = authorization.split(" ", 1)[1].strip()
    user = commerce.get_user_by_token(token)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid token")
    return user


# --- Pydantic Models ---
class EvalTokenReq(BaseModel):
    diet: str = "veg"
    allergens: List[str] = Field(default_factory=list)
    city: str = "Bengaluru"
    budget: float = 500.0


class SignupReq(BaseModel):
    email: str
    password: str
    name: str = "Twiggy User"
    address: str = "City Center"
    city: str = "Bengaluru"
    diet: str = "veg"
    allergens: List[str] = Field(default_factory=list)
    budget: float = 500.0


class LoginReq(BaseModel):
    email: str
    password: str


class CartAddReq(BaseModel):
    dish_id: str
    quantity: int = 1


class CartUpdateReq(BaseModel):
    dish_id: str
    quantity: int


class ChatReq(BaseModel):
    message: str


# --- Required Contract: Eval Token ---
@app.post("/api/eval/token")
def eval_token(req: EvalTokenReq) -> Dict[str, Any]:
    res = commerce.create_user(
        diet=req.diet,
        allergens=req.allergens,
        city=req.city,
        budget=req.budget,
        name="Eval User",
    )
    return {"token": res["token"], "user": res["user"]}


# --- Auth & Profile ---
@app.post("/api/auth/signup")
def signup(req: SignupReq) -> Dict[str, Any]:
    try:
        return commerce.create_user(
            diet=req.diet,
            allergens=req.allergens,
            city=req.city,
            budget=req.budget,
            email=req.email,
            password=req.password,
            name=req.name,
            address=req.address,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Signup failed: {exc}")


@app.post("/api/auth/login")
def login(req: LoginReq) -> Dict[str, Any]:
    res = commerce.login_user(req.email, req.password)
    if not res:
        raise HTTPException(status_code=401, detail="Invalid email or password")
    return res


@app.get("/api/profile")
def profile(user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    return user


# --- Commerce API ---
@app.get("/api/restaurants")
def list_restaurants(
    query: str = "",
    cuisine: str = "",
    city: str = "",
    min_rating: float = 0.0,
    max_price_band: int = 4,
    only_open: bool = True,
    user: Dict[str, Any] = Depends(require_user),
) -> Dict[str, Any]:
    return {"restaurants": commerce.search_restaurants(user, query, cuisine, city, min_rating, max_price_band, only_open)}


@app.get("/api/restaurants/{restaurant_id}/menu")
def restaurant_menu(
    restaurant_id: str,
    max_price: Optional[float] = None,
    safe_only: bool = False,
    user: Dict[str, Any] = Depends(require_user),
) -> Dict[str, Any]:
    return commerce.get_menu(user, restaurant_id, max_price=max_price, safe_only=safe_only)


@app.get("/api/cart")
def get_cart(user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    return commerce.view_cart(user)


@app.post("/api/cart")
def post_cart(req: CartAddReq, user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    res = commerce.add_to_cart(user, req.dish_id, req.quantity)
    if "error" in res:
        raise HTTPException(status_code=400, detail=res["error"])
    return res


@app.patch("/api/cart")
def patch_cart(req: CartUpdateReq, user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    return commerce.update_cart_item(user, req.dish_id, req.quantity)


@app.post("/api/orders/preview")
def order_preview(user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    res = commerce.preview_order(user)
    if "error" in res:
        raise HTTPException(status_code=400, detail=res["error"])
    return res


@app.post("/api/orders/place")
def order_place(payload: Dict[str, Any], user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    res = commerce.place_order(user, payload.get("confirmation_id", ""), bool(payload.get("high_budget_confirmed", False)))
    if "error" in res:
        raise HTTPException(status_code=400, detail=res["error"])
    return res


@app.get("/api/orders")
def get_orders(user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    return {"orders": commerce.list_orders(user)}


@app.get("/api/orders/{order_id}")
def get_order(order_id: str, user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    return commerce.track_order(user, order_id)


@app.post("/api/orders/{order_id}/cancel")
def post_cancel_order(order_id: str, user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    return commerce.cancel_order(user, order_id)


@app.get("/api/orders/{order_id}/stream")
async def stream_order(order_id: str, user: Dict[str, Any] = Depends(require_user)):
    async def event_gen():
        for _ in range(10):
            info = commerce.track_order(user, order_id)
            yield f"data: {json.dumps(info)}\n\n"
            if info.get("status") in ("DELIVERED", "CANCELLED") or "error" in info:
                break
            await asyncio.sleep(5)
    return StreamingResponse(event_gen(), media_type="text/event-stream")


# --- Genie Agent Chat (Standard + SSE Streaming) ---
@app.post("/api/chat")
def chat(req: ChatReq, user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    res = agent.run_agent(user, req.message)
    res["cart"] = commerce.view_cart(user)
    return res


@app.post("/api/chat/stream")
async def chat_stream(req: ChatReq, user: Dict[str, Any] = Depends(require_user)):
    async def gen():
        res = agent.run_agent(user, req.message)
        for tc in res.get("tool_calls", []):
            yield f"event: tool\ndata: {json.dumps(tc)}\n\n"
            await asyncio.sleep(0.05)
        res["cart"] = commerce.view_cart(user)
        yield f"event: message\ndata: {json.dumps(res)}\n\n"
    return StreamingResponse(gen(), media_type="text/event-stream")


# --- MCP Streamable HTTP Endpoint ---
@app.post("/mcp")
async def mcp_endpoint(request: Request, user: Dict[str, Any] = Depends(require_user)):
    payload = await request.json()
    if isinstance(payload, list):
        return JSONResponse([mcp_server.handle_jsonrpc(user, p) for p in payload])
    return JSONResponse(mcp_server.handle_jsonrpc(user, payload))


@app.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")
