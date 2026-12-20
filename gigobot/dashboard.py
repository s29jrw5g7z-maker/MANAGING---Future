"""FastAPI dashboard and JSON API for GIGO BOT v2. Token names go to the page as text only."""
from __future__ import annotations

import hmac
import json
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from . import blocklist, callout, db, honesty, memory, velocity, wallets
from .config import CONFIG

PAGE = Path(__file__).with_name("dashboard.html")
COOKIE = "gigo_key"
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
MIN_TOKEN_LEN = 16
app = FastAPI(title="GIGO BOT v2", docs_url=None, redoc_url=None)


def bind_problem(cfg=None) -> str | None:
    cfg = cfg or CONFIG
    if cfg.dashboard_host in LOOPBACK:
        return None
    if not cfg.dashboard_token or len(cfg.dashboard_token) < MIN_TOKEN_LEN:
        return (
            f"GIGO_DASHBOARD_HOST={cfg.dashboard_host} maakt het dashboard bereikbaar van buitenaf. "
            f"Zet eerst GIGO_DASHBOARD_TOKEN (minstens {MIN_TOKEN_LEN} tekens)."
        )
    return None


def _token_ok(given: str) -> bool:
    token = CONFIG.dashboard_token
    return bool(token) and hmac.compare_digest(given.encode(), token.encode())


def authorized(request: Request) -> bool:
    if not CONFIG.dashboard_token:
        host = (request.client.host if request.client else "") or ""
        return host in LOOPBACK or host in ("testclient",)
    given = request.query_params.get("key") or request.cookies.get(COOKIE) or ""
    return _token_ok(given)


def controls_ok(request: Request) -> bool:
    if not authorized(request):
        return False
    if CONFIG.dashboard_token and request.headers.get("X-Gigo") != "1":
        return False
    return True


@app.on_event("startup")
def _startup() -> None:
    db.init_db()
    memory.init_memory()


@app.get("/healthz")
def healthz():
    return {"ok": True, "mode": "live" if CONFIG.live_globally else "paper"}


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    if not authorized(request):
        return HTMLResponse("<p>Login nodig. Open /?key=TOKEN</p>", status_code=401)
    if request.query_params.get("key") and CONFIG.dashboard_token:
        resp = RedirectResponse("/", status_code=303)
        resp.set_cookie(COOKIE, request.query_params["key"], httponly=True, samesite="strict")
        return resp
    return HTMLResponse(PAGE.read_text(encoding="utf-8"))


@app.get("/api/state")
def state(request: Request):
    if not authorized(request):
        return JSONResponse({"error": "login"}, status_code=401)
    return {
        "mode": "live" if CONFIG.live_globally else "paper",
        "velocity_enabled": velocity.enabled(),
        "wallets": wallets.list_wallets(),
        "blocklist": blocklist.list_mints(),
        "memory": memory.load_records() if _memory_ok() else [],
        "memory_ok": _memory_ok(),
        "positions": db.rows("SELECT * FROM positions WHERE status='open'"),
        "events": db.rows("SELECT * FROM events ORDER BY id DESC LIMIT 40"),
        "trades": db.rows("SELECT * FROM trades ORDER BY id DESC LIMIT 30"),
        "callouts": db.rows("SELECT * FROM callouts ORDER BY id DESC LIMIT 20"),
        "paused_until": db.get_setting("desk_paused_until", "0"),
        "stops": {
            "hard_stop_pct": CONFIG.stop_loss_pct,
            "trail_activate_pct": CONFIG.trail_activate_pct,
            "trail_drop_pct": CONFIG.trail_drop_pct,
        },
        "mega_warning": wallets.MEGA_WARNING,
        "wallet_list_empty": len(wallets.list_wallets()) == 0,
    }


def _memory_ok() -> bool:
    try:
        memory.load_records()
        return True
    except memory.MemoryReadError:
        return False


@app.get("/api/honesty")
async def honesty_view(request: Request):
    if not authorized(request):
        return JSONResponse({"error": "login"}, status_code=401)
    return await honesty.evaluate()


@app.post("/api/wallets")
async def wallet_add(request: Request):
    if not controls_ok(request):
        return JSONResponse({"error": "login"}, status_code=401)
    body = await request.json()
    err = wallets.add(
        str(body.get("address") or ""),
        str(body.get("label") or ""),
        str(body.get("tier") or "small"),
        bool(body.get("confirm_mega")),
    )
    return JSONResponse({"ok": err is None, "error": err, "wallets": wallets.list_wallets()}, status_code=200 if err is None else 400)


@app.post("/api/wallets/remove")
async def wallet_remove(request: Request):
    if not controls_ok(request):
        return JSONResponse({"error": "login"}, status_code=401)
    body = await request.json()
    ok = wallets.remove(str(body.get("address") or ""))
    return {"ok": ok, "wallets": wallets.list_wallets()}


@app.post("/api/wallets/enable")
async def wallet_enable(request: Request):
    if not controls_ok(request):
        return JSONResponse({"error": "login"}, status_code=401)
    body = await request.json()
    err = wallets.set_enabled(str(body.get("address") or ""), bool(body.get("enabled")), bool(body.get("confirm_mega")))
    return JSONResponse({"ok": err is None, "error": err, "wallets": wallets.list_wallets()}, status_code=200 if err is None else 400)


@app.post("/api/wallets/live")
async def wallet_live(request: Request):
    if not controls_ok(request):
        return JSONResponse({"error": "login"}, status_code=401)
    body = await request.json()
    err = wallets.set_live(str(body.get("address") or ""), bool(body.get("live_enabled")))
    return JSONResponse({"ok": err is None, "error": err, "wallets": wallets.list_wallets()}, status_code=200 if err is None else 400)


@app.post("/api/velocity")
async def velocity_toggle(request: Request):
    if not controls_ok(request):
        return JSONResponse({"error": "login"}, status_code=401)
    body = await request.json()
    velocity.set_enabled(bool(body.get("on")))
    return {"ok": True, "velocity_enabled": velocity.enabled()}


@app.post("/api/blocklist")
async def blocklist_add(request: Request):
    if not controls_ok(request):
        return JSONResponse({"error": "login"}, status_code=401)
    body = await request.json()
    if body.get("action") == "remove":
        err = blocklist.remove(str(body.get("mint") or ""))
    else:
        err = blocklist.add(str(body.get("mint") or ""), str(body.get("reason") or "manual"))
    return JSONResponse({"ok": err is None, "error": err, "blocklist": blocklist.list_mints()}, status_code=200 if err is None else 400)


@app.get("/api/memory")
def memory_view(request: Request):
    if not authorized(request):
        return JSONResponse({"error": "login"}, status_code=401)
    try:
        return {"ok": True, "records": memory.load_records()}
    except memory.MemoryReadError as exc:
        return JSONResponse({"ok": False, "decision": "SKIP", "error": str(exc)}, status_code=503)


@app.get("/api/callouts")
def callouts_view(request: Request):
    if not authorized(request):
        return JSONResponse({"error": "login"}, status_code=401)
    return {"callouts": db.rows("SELECT * FROM callouts ORDER BY id DESC LIMIT 50"), "autopost": CONFIG.callout_autopost}


def serve() -> None:
    import uvicorn

    problem = bind_problem()
    if problem:
        raise SystemExit(problem)
    db.init_db()
    memory.init_memory()
    uvicorn.run(app, host=CONFIG.dashboard_host, port=CONFIG.dashboard_port, log_level="info")
