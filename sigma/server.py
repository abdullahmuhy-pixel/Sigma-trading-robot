"""HTTP API + web UI.  Run:  python -m sigma  (then open http://localhost:8000)"""
from __future__ import annotations

import hashlib
import json
import hmac
import logging
import threading
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel

from . import agent, backtest, config, db, engine, learning, paper, scheduler, watchlist
from .data import market, news
from .symbols import resolve

log = logging.getLogger("sigma")
app = FastAPI(title="PipsTribe")
STATIC = __import__("pathlib").Path(__file__).parent / "static"


@app.on_event("startup")
def _startup():
    db.connect()
    if config.RUN_SCHEDULER:
        scheduler.start()


# ------------------------------------------------------------------ login --
PUBLIC = {"/login", "/api/login", "/manifest.webmanifest", "/sw.js", "/icon-192.png", "/icon-512.png", "/favicon.ico",
          "/apple-touch-icon.png", "/api/health", "/api/public-config", "/api/me", "/session.js", "/api/logout",
          "/api/billing/webhook", "/api/public/plans", "/api/public/sigma-record", "/offline.html",
          "/terms", "/privacy", "/risk", "/guidelines", "/refunds", "/delete-account", "/site", "/", "/app/login",
          "/community", "/profiles", "/analysis", "/weekend-review", "/practice", "/scorecard", "/plans", "/get-the-app", "/faq", "/about",
          "/sitemap.xml", "/robots.txt", "/contact", "/api/public/support"}
PUBLIC_PREFIXES = ("/brand/", "/.well-known/")
LEGAL = {"/terms": "terms", "/privacy": "privacy", "/risk": "risk", "/guidelines": "guidelines",
         "/refunds": "refunds", "/delete-account": "delete-account"}
WAITLIST_OK = {"/api/me", "/api/logout", "/waitlist", "/app/waitlist"}
COOKIE = "sigma_auth"


def auth_token() -> str:
    return hmac.new(config.APP_PASSWORD.encode(), b"sigma-device-login", hashlib.sha256).hexdigest()


def is_authorised(cookie: str | None, header: str | None = None) -> bool:
    if not config.APP_PASSWORD:
        return True
    tok = auth_token()
    return any(v and hmac.compare_digest(v, tok) for v in (cookie, header))


@app.middleware("http")
async def require_login(request: Request, call_next):
    from starlette.concurrency import run_in_threadpool
    from . import auth
    path = request.url.path
    if config.MOVED_TO and path != "/api/health":
        # this server has moved: send every visitor (and installed app) to the new address, same page
        q = ("?" + request.url.query) if request.url.query else ""
        return RedirectResponse(config.MOVED_TO + path + q, status_code=308 if request.method not in ("GET", "HEAD") else 301)
    request.state.user = None
    if auth.enabled():
        request.state.user = await run_in_threadpool(auth.from_request, request.headers, request.cookies)
    u = request.state.user
    # the old device password still lets the owner in while everyone moves to accounts
    legacy = bool(config.APP_PASSWORD) and is_authorised(request.cookies.get(COOKIE), request.headers.get("x-sigma-token"))
    if path in PUBLIC or path.startswith(PUBLIC_PREFIXES) or legacy or (u and u["access"] == "full") or (not auth.enabled() and is_authorised(None)):
        from . import members
        runner = None if legacy else u
        if runner and not runner.get("owner") and members.owner_path(path):
            return JSONResponse({"detail": "owner only"}, status_code=403)
        tok = members.set_current(runner)
        tzt = members.set_tz(request.headers.get("x-tz") or request.query_params.get("tz"))
        try:
            return await call_next(request)
        finally:
            members._tz.reset(tzt)
            members.reset(tok)
    if u and path in WAITLIST_OK:
        return await call_next(request)
    if path.startswith("/api/"):
        return JSONResponse({"detail": "waitlist" if u else "login required"}, status_code=403 if u else 401)
    # the app lives under /app/ (its own sign-in page too, so the installed app never leaves its scope)
    inapp = path.startswith("/app")
    src = request.query_params.get("source")
    q = f"?source={src}" if src in ("play", "appstore") else ""
    return RedirectResponse(("/app/waitlist" if inapp else "/waitlist") if u else (("/app/login" if inapp else "/login") + q))


@app.get("/api/public-config")
def public_config():
    """What the browser needs to talk to Supabase Auth (the publishable key is meant to be public)."""
    from . import auth
    return {"supabase_url": config.SUPABASE_URL, "supabase_key": config.SUPABASE_KEY, "accounts": auth.enabled(),
            "signups_open": config.SIGNUPS_OPEN, "legacy_password": bool(config.APP_PASSWORD)}


@app.get("/api/me")
def me(request: Request):
    u = getattr(request.state, "user", None)
    if not u:
        raise HTTPException(401, "not signed in")
    return u


@app.get("/api/safety")
def safety_get(request: Request):
    """Whether this member has acknowledged the community safety warning (kept on their account)."""
    uid = _user(request)["id"]
    try:
        r = db.q1("SELECT safety_ack_at FROM public.profiles WHERE id = ?::uuid", (uid,))
        return {"ack": bool(r and r.get("safety_ack_at"))}
    except Exception:
        return {"ack": False}


@app.post("/api/safety")
def safety_ack(request: Request):
    uid = _user(request)["id"]
    try:
        db.execute("UPDATE public.profiles SET safety_ack_at = now() WHERE id = ?::uuid AND safety_ack_at IS NULL", (uid,))
    except Exception:
        pass
    return {"ack": True}


@app.get("/groups.js")
def groups_js():
    return FileResponse(STATIC / "groups.js", media_type="application/javascript")


@app.get("/plans.js")
def plans_js():
    return FileResponse(STATIC / "plans.js", media_type="application/javascript")


@app.get("/ideas.js")
def ideas_js():
    return FileResponse(STATIC / "ideas.js", media_type="application/javascript")


@app.get("/community.js")
def community_js():
    return FileResponse(STATIC / "community.js", media_type="application/javascript")


# the app's other scripts (one route for all of them; only these names are served)
APP_SCRIPTS = {"practice.js", "chart-tools.js", "indicators.js", "share-card.js", "dm.js", "tour.js", "calendar.js", "search.js", "weekend.js", "support.js"}


@app.get("/js/{name}")
def app_script(name: str):
    if name not in APP_SCRIPTS:
        raise HTTPException(404, "not found")
    return FileResponse(STATIC / name, media_type="application/javascript", headers={"Cache-Control": "no-cache"})


@app.get("/session.js")
def session_js():
    return FileResponse(STATIC / "session.js", media_type="application/javascript")


@app.post("/api/logout")
def logout(request: Request):
    from . import auth
    auth.forget(request.cookies.get(auth.COOKIE))
    r = JSONResponse({"ok": True})
    r.delete_cookie(auth.COOKIE, path="/")
    r.delete_cookie(COOKIE, path="/")
    return r


@app.get("/waitlist")
@app.get("/app/waitlist")
def waitlist_page():
    return FileResponse(STATIC / "waitlist.html")


class LoginIn(BaseModel):
    password: str


@app.post("/api/login")
def login(body: LoginIn):
    if not config.APP_PASSWORD or hmac.compare_digest(body.password, config.APP_PASSWORD):
        r = JSONResponse({"ok": True})
        if config.APP_PASSWORD:
            r.set_cookie(COOKIE, auth_token(), max_age=400 * 86400, httponly=True, samesite="lax",
                         secure=False)
        return r
    time.sleep(1)  # slow down guessing
    raise HTTPException(401, "wrong password")


@app.get("/login")
@app.get("/app/login")
def login_page():
    return FileResponse(STATIC / "login.html")


@app.get("/api/health")
def health():
    return {"ok": True, "db": db.backend()}


# ------------------------------------------------------------- app shell --
@app.get("/")
def website(source: str | None = None):
    """The public website - for everyone, signed in or not. The app is at /app/ (so an installed app
    doesn't take over links to the website). Old installs and store builds that open /?source=... go to the app."""
    if source in ("pwa", "play", "appstore"):
        return RedirectResponse("/app/" + (f"?source={source}" if source != "pwa" else ""))
    return _site_page("/")


def _site_page(path: str):
    from . import website
    return HTMLResponse(website.render(path), headers={"Cache-Control": "no-cache"})


def _site_route(path: str):
    def handler():
        return _site_page(path)
    handler.__name__ = "site_" + (path.strip("/").replace("-", "_") or "home")
    return handler


for _p in ("/community", "/profiles", "/analysis", "/weekend-review", "/practice", "/scorecard", "/plans", "/get-the-app", "/faq", "/about", "/contact"):
    app.get(_p)(_site_route(_p))


@app.get("/robots.txt")
def robots_txt():
    return Response(f"User-agent: *\nAllow: /\nDisallow: /app/\nDisallow: /api/\nSitemap: {config.PUBLIC_URL}/sitemap.xml\n", media_type="text/plain")


@app.get("/sitemap.xml")
def sitemap_xml():
    from . import website
    return Response(website.sitemap(), media_type="application/xml")


@app.get("/site")
def website_alias():
    return RedirectResponse("/")


@app.get("/app")
def app_bare():
    return RedirectResponse("/app/")


@app.get("/app/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/sw.js")
def service_worker():
    return FileResponse(STATIC / "sw.js", media_type="application/javascript")


@app.get("/icon-192.png")
def icon192():
    return FileResponse(STATIC / "icon-192.png")


@app.get("/icon-512.png")
def icon512():
    return FileResponse(STATIC / "icon-512.png")


@app.get("/apple-touch-icon.png")
def apple_icon():
    return FileResponse(STATIC / "apple-touch-icon.png")


BRAND_FILES = {"favicon-48.png": "image/png", "maskable-192.png": "image/png", "maskable-512.png": "image/png",
               "logo-256.png": "image/png", "icon.svg": "image/svg+xml"}


@app.get("/favicon.ico")
def favicon():
    return FileResponse(STATIC / "favicon-48.png", media_type="image/png")


@app.get("/brand/{name}")
def brand_file(name: str):
    if name not in BRAND_FILES:
        raise HTTPException(404, "not found")
    return FileResponse(STATIC / name, media_type=BRAND_FILES[name], headers={"Cache-Control": "public, max-age=604800"})


# ------------------------------------------------------------------- chat --
class ImageIn(BaseModel):
    media_type: str
    data: str  # base64


def _plan_limit(e) -> HTTPException:
    """402 = the plan doesn't include this; the app shows an upgrade prompt."""
    return HTTPException(402, {"message": str(e), "need": getattr(e, "need", "gold")})


class ChatIn(BaseModel):
    message: str = ""
    session: str = "default"
    images: list[ImageIn] = []


@app.post("/api/chat")
def chat(body: ChatIn):
    imgs = [i.model_dump() for i in body.images if i.media_type in ("image/png", "image/jpeg", "image/webp", "image/gif")]
    if sum(len(i["data"]) for i in imgs) > 20_000_000:
        raise HTTPException(413, "images too large")
    from . import plans
    try:
        if imgs:
            plans.need("images", "Chart screenshot analysis is part of Gold.")
        plans.use("chat")
    except plans.PlanLimit as e:
        raise _plan_limit(e)
    try:
        return agent.chat(body.message, body.session, images=imgs or None)
    except Exception as e:
        log.exception("chat")
        raise HTTPException(500, str(e))


@app.get("/api/chat/history")
def chat_history(session: str = "default", limit: int = 60, after_id: int = 0):
    """Shared by every device: poll with after_id to receive messages sent elsewhere."""
    from . import members
    session = members.chat_session(session)
    if after_id:
        return db.q("SELECT id, role, content, created_at FROM chat WHERE session=? AND id>? ORDER BY id",
                    (session, after_id))
    return db.q("SELECT id, role, content, created_at FROM chat WHERE session=? ORDER BY id DESC LIMIT ?",
                (session, limit))[::-1]


@app.get("/api/my-trades")
def my_trades(limit: int = 100):
    return {"summary": learning.performance("live", origin="user"),
            "trades": _my_user_trades(limit)}


def _my_user_trades(limit: int) -> list[dict]:
    from . import members
    cond, params = members.mine("user_id")
    return db.q(f"SELECT * FROM trades WHERE origin='user' AND {cond} ORDER BY id DESC LIMIT ?", (*params, limit))


class ReviewIn(BaseModel):
    symbol: str
    timeframe: str = "H1"
    direction: str
    entry: float
    stop_loss: float
    take_profit: float | None = None
    note: str = ""


@app.post("/api/review")
def review_trade(body: ReviewIn):
    """Sigma checks a member's trade plan and shows its own plan next to it (analysis, not advice)."""
    from . import members, plans, review
    if members.is_member():
        try:
            plans.use("analysis")
        except plans.PlanLimit as e:
            raise _plan_limit(e)
    try:
        out = review.review_trade(**body.model_dump())
        if isinstance(out, dict) and out.get("error"):
            raise HTTPException(400, out["error"])
        return out
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(400, str(e))


class ChartReviewIn(BaseModel):
    symbol: str
    timeframe: str = "H1"
    drawings: list = []


@app.post("/api/chart/review")
def chart_review(body: ChartReviewIn):
    """Check my chart: Sigma reads your drawings against its own analysis (counts as one chart analysis)."""
    from . import chart_review as cr, members, plans
    if len(body.drawings) > 200:
        raise HTTPException(400, "Too many drawings.")
    if not cr.describe(body.drawings):
        raise HTTPException(400, "Draw something first - a line, a zone or a position - then ask Sigma to check it.")
    if members.is_member():
        try:
            plans.use("analysis")
        except plans.PlanLimit as e:
            raise _plan_limit(e)
    try:
        return cr.review(body.symbol, body.timeframe, body.drawings)
    except cr.ReviewError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        log.warning("chart review: %s", e)
        raise HTTPException(400, "Sigma couldn't check the chart right now - try again in a minute.")


@app.get("/api/analyze")
def analyze(symbol: str, timeframe: str = "H1", deep: bool = True):
    from . import plans
    note = None
    try:
        plans.use("analysis")
        if deep:
            try:
                plans.use("deep")
            except plans.PlanLimit as e:
                deep, note = False, str(e)       # still analyse - the quick way - and say why
    except plans.PlanLimit as e:
        raise _plan_limit(e)
    try:
        if note:
            r = agent.save_result(agent.compact(engine.analyze(symbol, timeframe, source="chat")), symbol, "chart")
            return {**r, "plan_note": note}
        if deep:
            from . import deep as deep_mod
            r = deep_mod.analyze(symbol, timeframe, source="chat")
            return agent.save_result({**agent.compact(r), "deep": r["deep"]}, symbol, "chart")
        return agent.save_result(agent.compact(engine.analyze(symbol, timeframe, source="chat")), symbol, "chart")
    except Exception as e:
        raise HTTPException(400, str(e))


@app.get("/api/admin/backup")
def admin_backup():
    from fastapi.responses import Response
    from . import backup
    blob = backup.export()
    name = f"sigma-backup-{time.strftime('%Y-%m-%d-%H%M')}.json.gz"
    return Response(blob, media_type="application/gzip",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


@app.post("/api/admin/restore")
async def admin_restore(request: Request, confirm: str = ""):
    from . import backup
    if confirm != "REPLACE":
        raise HTTPException(400, "Restoring replaces everything in the current database: confirm=REPLACE is required.")
    blob = await request.body()
    if not blob:
        raise HTTPException(400, "No backup file received.")
    try:
        return backup.restore(blob)
    except ValueError as e:
        raise HTTPException(400, str(e))


SNAPSHOT = ["EURUSD", "GBPUSD", "USDJPY", "XAUUSD", "XAGUSD", "GBPJPY", "BTCUSD", "ETHUSD"]


@app.get("/api/snapshot")
def snapshot():
    """Home screen: price and change since the daily open for the main markets (cached a minute)."""
    from .data import market
    from .data.http import cached
    from .symbols import resolve

    def load():
        out = []
        for sym in SNAPSHOT:
            try:
                d = market.candles(sym, "D1", 3)
                last = float(market.last_price(sym))
                op = float(d["open"].iloc[-1])
                out.append({"symbol": sym, "name": resolve(sym).display, "price": last,
                            "change_pct": round(100 * (last / op - 1), 2) if op else None})
            except Exception as e:
                out.append({"symbol": sym, "name": sym, "price": None, "error": str(e)[:80]})
        return out
    return {"markets": cached("home_snapshot", 60, load), "at": time.time()}


@app.get("/api/admin/community")
def community_state():
    from . import auth
    return {"open": auth.community_open(), "env_forced": config.SIGNUPS_OPEN}


class CommunityIn(BaseModel):
    open: bool


@app.post("/api/admin/community")
def community_switch(body: CommunityIn):
    from . import auth
    return {"open": auth.set_community_open(body.open)}


def _staff(request: Request) -> dict:
    u = getattr(request.state, "user", None)
    legacy = u is None                      # owner on the device password
    if not legacy and not (u.get("owner") or u.get("role") in ("admin", "moderator")):
        raise HTTPException(403, "moderators only")
    return u or {"id": None, "owner": True}


class BanIn(BaseModel):
    user_id: str
    days: float | None = 1                  # None = permanently
    message_id: int | None = None           # also remove this message


@app.post("/api/mod/ban")
def mod_ban(body: BanIn, request: Request):
    me_ = _staff(request)
    target = db.q1("SELECT id, role FROM public.profiles WHERE id = ?::uuid", (body.user_id,))
    if not target:
        raise HTTPException(404, "member not found")
    if target["role"] in ("admin", "moderator") and not me_.get("owner"):
        raise HTTPException(403, "only the owner can ban staff")
    until = "infinity" if body.days is None else None
    if until:
        db.execute("UPDATE public.profiles SET banned_until = 'infinity' WHERE id = ?::uuid", (body.user_id,))
    else:
        db.execute("UPDATE public.profiles SET banned_until = now() + make_interval(secs => ?) WHERE id = ?::uuid",
                   (float(body.days) * 86400, body.user_id))
    if body.message_id:
        db.execute("UPDATE public.messages SET deleted_at = now(), deleted_by = ?::uuid WHERE id = ?",
                   (me_.get("id"), body.message_id))
    return {"ok": True}


@app.post("/api/mod/unban")
def mod_unban(body: BanIn, request: Request):
    _staff(request)
    db.execute("UPDATE public.profiles SET banned_until = NULL WHERE id = ?::uuid", (body.user_id,))
    return {"ok": True}


class RoleIn(BaseModel):
    user_id: str
    role: str


@app.post("/api/admin/role")
def admin_role(body: RoleIn):
    """Owner makes a member a moderator (or back)."""
    if body.role not in ("member", "moderator"):
        raise HTTPException(400, "role must be member or moderator")
    db.execute("UPDATE public.profiles SET role = ? WHERE id = ?::uuid AND role <> 'admin'", (body.role, body.user_id))
    from . import auth
    with auth._lock:
        auth._cache.clear()
    return {"ok": True}


@app.get("/api/admin/learning")
def admin_learning():
    """Owner: the model's state and the pullback trial."""
    m = learning.model()
    meta = m.meta or {}
    return {"trial": learning.trial_stats(), "test_factors": learning.factor_trial(), "model": {
        "version": meta.get("version"), "fitted_at": meta.get("fitted_at"), "trades": meta.get("n_live"),
        "effective_trades": meta.get("n_effective"), "calibration_slope": round((meta.get("calib") or [0, 0])[1], 2),
        "weights": m.weights()},
        "gates": {"min_probability": config.MIN_PROBABILITY, "min_expectancy_r": config.MIN_EXPECTANCY_R}}


@app.get("/api/admin/exit-replay")
def admin_exit_replay():
    return db.kv_get("exit_replay") or {"status": "not run"}


@app.post("/api/admin/exit-replay")
def admin_exit_replay_run():
    from . import exit_replay
    return {"started": exit_replay.start_once(force=True)}


@app.get("/api/admin/members")
def admin_members(q: str = "", show: str = "all"):
    """Owner: find members, see who is banned or on the staff."""
    import time as _t
    where, params = ["TRUE"], []
    if q.strip():
        where.append("(username::text ILIKE ? OR display_name ILIKE ?)")
        params += [f"%{q.strip()[:40]}%"] * 2
    if show == "banned":
        where.append("banned_until > now()")
    elif show == "staff":
        where.append("role IN ('admin','moderator')")
    elif show == "paid":
        where.append("plan IN ('gold','platinum')")
    rows = db.q("SELECT id::text id, username::text username, display_name, role, plan, country, "
                "extract(epoch from created_at) joined, extract(epoch from banned_until) banned_until, "
                "extract(epoch from plan_until) plan_until FROM public.profiles WHERE " + " AND ".join(where) +
                " ORDER BY created_at DESC LIMIT 60", tuple(params))
    now = _t.time()
    for r in rows:
        r["banned"] = bool(r.get("banned_until") and float(r["banned_until"]) > now)
    total = db.q1("SELECT COUNT(*) n FROM public.profiles")["n"]
    return {"members": rows, "total": total}


@app.get("/api/saved")
def saved_list(hours: float = 24):
    """Analyses you ran recently, newest first, with what happened to their paper trade."""
    from . import members
    cond, params = members.mine("s.user_id")
    rows = db.q("SELECT s.id, s.created_at, s.symbol, s.code, s.timeframe, s.direction, s.order_type, s.is_signal, "
                "s.probability, s.entry, s.via, s.trade_id, t.status trade_status, t.r_multiple "
                "FROM saved_analyses s LEFT JOIN trades t ON t.id=s.trade_id "
                f"WHERE s.created_at >= ? AND {cond} ORDER BY s.created_at DESC LIMIT 100",
                (time.time() - min(max(hours, 1), 168) * 3600, *params))
    return {"items": rows}


@app.get("/api/saved/{sid}")
def saved_get(sid: int):
    from . import members
    cond, params = members.mine("user_id")
    r = db.q1(f"SELECT * FROM saved_analyses WHERE id=? AND {cond}", (sid, *params))
    if not r:
        raise HTTPException(404, "That analysis is older than 7 days or was removed.")
    out = json.loads(r["payload"])
    t = db.q1("SELECT status, r_multiple, exit_price FROM trades WHERE id=?", (r["trade_id"],)) if r["trade_id"] else None
    return {**out, "saved_id": r["id"], "saved_at": r["created_at"], "code": r["code"], "trade_now": t}


@app.get("/api/analyses/{aid}/plan")
def analysis_plan(aid: int):
    """The levels of one analysis or signal, to draw it on the chart."""
    from . import members
    vis, params = members.visible("a")
    r = db.q1(f"SELECT a.id, a.symbol, a.timeframe, a.direction, a.entry, a.sl, a.tp, a.bar_time, a.created_at, a.is_signal, "
              f"a.probability, t.order_type FROM analyses a LEFT JOIN trades t ON t.analysis_id=a.id WHERE a.id=? AND {vis}",
              (aid, *params))
    if not r:
        raise HTTPException(404, "Analysis not found.")
    return r


@app.get("/api/symbols")
def symbols(q: str = "", market: str = ""):
    """Every Deriv instrument, grouped in the UI by market."""
    from .data import deriv_catalog
    items = deriv_catalog.search(q, market, limit=2000)
    if not items:  # Deriv unreachable: fall back to the built-in list
        from .symbols import SYNTHETICS
        items = [{"symbol": s, "name": resolve(s).display, "market_label": "Watchlist", "open": True}
                 for s in watchlist.get()["symbols"]] + \
                [{"symbol": k, "name": v, "market_label": "Synthetic indices", "open": True}
                 for k, v in SYNTHETICS.items() if k not in watchlist.get()["symbols"]]
    return items


@app.get("/api/resolve")
def resolve_symbol(symbol: str):
    """Deriv code for the chart's live price stream."""
    i = resolve(symbol)
    return {"name": i.name, "display": i.display, "deriv": i.deriv, "asset_class": i.asset_class}


@app.get("/api/candles")
def candles(symbol: str, timeframe: str = "H1", count: int = 300):
    try:
        df = market.candles(symbol, timeframe, count)
    except Exception as e:
        raise HTTPException(400, str(e))
    vol = "volume" in df and float(df["volume"].fillna(0).sum()) > 0     # only sources with real volume (crypto)
    return [{"time": int(t.timestamp()), "open": r.open, "high": r.high, "low": r.low, "close": r.close,
             **({"volume": float(r.volume)} if vol else {})} for t, r in df.iterrows()]


@app.get("/api/signals")
def signals(limit: int = 50, all: bool = False):
    from . import members
    vis, params = members.visible("a")
    sql = ("SELECT a.*, t.status, t.r_multiple, t.id trade_id, t.order_type, t.demo FROM analyses a "
           f"LEFT JOIN trades t ON t.analysis_id=a.id WHERE a.source!='backtest' AND {vis}")
    if members.is_member():   # robot signals are shown as the member's plan allows (their own analyses always)
        from . import plans
        pc, pp = plans.signal_filter("a")
        sql += f" AND (a.user_id=? OR ({pc}))"
        params = [*params, members.uid(), *pp]
    if not all:
        sql += " AND a.is_signal=1"
    return [db.decode(r) for r in db.q(sql + " ORDER BY a.created_at DESC LIMIT ?", (*params, limit))]


@app.get("/api/trades")
def trades(status: str | None = None, signals_only: bool = False, limit: int = 100):
    from . import members
    vis, vparams = members.visible("a")
    sql = ("SELECT t.*, a.is_signal, a.probability FROM trades t JOIN analyses a ON a.id=t.analysis_id "
           f"WHERE t.source='live' AND t.origin='robot' AND {vis}")
    params: list = [*vparams]
    if status:
        sql += " AND t.status=?"
        params.append(status)
    if signals_only:
        sql += " AND a.is_signal=1"
    return db.q(sql + " ORDER BY t.opened_at DESC LIMIT ?", (*params, limit))


@app.get("/api/performance")
def performance():
    return {
        "live_signals": learning.performance("live", True),
        "your_trades": learning.performance("live", origin="user"),
        "live_all": learning.performance("live", False),
        "backtest_signals": learning.performance("backtest", True),
        "equity_live_signals": _equity("live", True),
        "by_symbol": db.q("SELECT t.symbol, COUNT(*) n, AVG(t.r_multiple) exp_r, SUM(CASE WHEN t.r_multiple>0 THEN 1 ELSE 0 END)*1.0/COUNT(*) win "
                          "FROM trades t JOIN analyses a ON a.id=t.analysis_id WHERE t.source='live' AND t.origin='robot' "
                          "AND t.status!='open' AND t.r_multiple IS NOT NULL AND a.is_signal=1 GROUP BY t.symbol ORDER BY exp_r DESC"),
    }


def _equity(source: str, signals_only: bool):
    rows = db.q("SELECT t.closed_at, t.r_multiple FROM trades t JOIN analyses a ON a.id=t.analysis_id "
                "WHERE t.source=? AND t.origin='robot' AND t.r_multiple IS NOT NULL AND t.status!='open'" + (" AND a.is_signal=1" if signals_only else "") +
                " ORDER BY t.closed_at", (source,))
    eq, out = 0.0, []
    for r in rows:
        eq += r["r_multiple"]
        out.append({"t": r["closed_at"], "equity_r": eq})
    return out


@app.get("/api/learning")
def learning_state():
    rep = agent.learning_report()
    rep["weight_history"] = db.kv_get("weight_history", [])[-60:]
    return rep


@app.post("/api/learning/reset")
def learning_reset():
    learning.reset_model()
    return {"ok": True}


class BacktestIn(BaseModel):
    symbol: str
    timeframe: str = "H1"
    bars: int = 3000


@app.post("/api/backtest")
def run_backtest(body: BacktestIn):
    def job():
        try:
            backtest.run(body.symbol, body.timeframe, body.bars)
        except Exception as e:
            backtest.progress()[f"{resolve(body.symbol).name}:{body.timeframe.upper()}"] = {"status": f"error: {e}"}
    threading.Thread(target=job, daemon=True).start()
    return {"started": True}


@app.get("/api/backtest/progress")
def backtest_progress():
    return backtest.progress()


class ScanIn(BaseModel):
    timeframe: str = "H1"


@app.post("/api/scan")
def scan_now(body: ScanIn):
    threading.Thread(target=scheduler.scan, args=(body.timeframe.upper(),), daemon=True).start()
    return {"started": True}


@app.get("/api/account")
def demo_account():
    from . import account
    return account.summary()


class AccountIn(BaseModel):
    start_balance: float | None = None
    currency: str | None = None
    risk_pct: float | None = None
    reset: bool = False
    markets: list[str] | None = None


@app.post("/api/account")
def demo_account_settings(body: AccountIn):
    from . import account
    try:
        account.update_settings(**body.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))
    return account.summary(with_prices=False)


@app.get("/api/alerts")
def get_alerts(after_id: int = 0):
    from . import alerts
    return alerts.since(after_id)


@app.get("/api/goals")
def goal_plan():
    from . import goals
    return goals.plan()


class GoalIn(BaseModel):
    balance: float
    currency: str = "USD"
    target: float
    period: str = "week"
    risk_pct: float | None = None
    trades_per_day: int | None = None


@app.post("/api/goals")
def set_goal(body: GoalIn):
    from . import goals
    try:
        goals.set_goal(**body.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))
    return goals.plan()


@app.get("/api/journal")
def signal_journal(limit: int = 150):
    from . import journal
    return {"accuracy": journal.call_accuracy(), "signal_accuracy": journal.call_accuracy(signals_only=True),
            "orders": journal.order_stats(cache_seconds=0), "entries": journal.recent(limit)}


@app.get("/api/sessions")
def session_schedule():
    from . import sessions
    return sessions.schedule()


class SessionIn(BaseModel):
    session: str
    pairs: list[str] | None = None
    enabled: bool | None = None


@app.post("/api/sessions")
def session_update(body: SessionIn):
    from . import sessions
    try:
        sessions.update(body.session, body.pairs, body.enabled)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return sessions.schedule()


class SessionScanIn(BaseModel):
    session: str


@app.post("/api/sessions/scan")
def session_scan_now(body: SessionScanIn):
    from . import sessions
    if body.session not in sessions.SESSIONS:
        raise HTTPException(400, "unknown session")
    threading.Thread(target=sessions.scan, args=(body.session,), daemon=True).start()
    return {"started": True}


@app.get("/api/push/key")
def push_key():
    from . import push
    return {"public_key": push.public_key()}


class PushSubIn(BaseModel):
    subscription: dict
    device: str = ""


@app.post("/api/push/subscribe")
def push_subscribe(body: PushSubIn):
    from . import push
    try:
        push.subscribe(body.subscription, body.device)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "devices": len(push.subscriptions())}


class PushUnsubIn(BaseModel):
    endpoint: str


@app.post("/api/push/unsubscribe")
def push_unsubscribe(body: PushUnsubIn):
    from . import push
    push.unsubscribe(body.endpoint)
    return {"ok": True}


@app.post("/api/push/test")
def push_test():
    from . import push
    try:
        return push.send_all("🔔 PipsTribe notifications are on",
                             "You'll get opportunity alerts here even when the app is closed.", url="/app/#markets",
                             tag="sigma-test")
    except Exception as e:
        raise HTTPException(500, f"push failed: {e}")


@app.get("/api/watchlist")
def get_watchlist():
    return watchlist.get()


class WatchlistIn(BaseModel):
    symbols: list[str] | None = None
    add: list[str] | None = None
    remove: list[str] | None = None
    timeframes: list[str] | None = None
    enabled: bool | None = None
    preset: str | None = None            # fx_metals | focus


@app.post("/api/watchlist")
def edit_watchlist(body: WatchlistIn):
    try:
        if body.preset:
            watchlist.preset(body.preset)
        if body.symbols is not None:
            watchlist.set_symbols(body.symbols)
        if body.add:
            watchlist.add(body.add)
        if body.remove:
            watchlist.remove(body.remove)
        if body.timeframes is not None:
            watchlist.set_timeframes(body.timeframes)
        if body.enabled is not None:
            watchlist.set_enabled(body.enabled)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return watchlist.get()


@app.get("/api/bot")
def bot_status():
    from .autobot import bot
    return bot.status()


class BotIn(BaseModel):
    action: str | None = None              # start | stop | stop_close | reset | relearn
    account: str | None = None             # paper | deriv
    symbols: list[str] | None = None
    daily_target: float | None = None
    daily_loss_pct: float | None = None
    max_drawdown_pct: float | None = None
    risk_scalp_pct: float | None = None
    risk_short_pct: float | None = None
    max_open_risk_pct: float | None = None
    scalp_tp: float | None = None
    scalp_tp_auto: bool = False
    paper_start_balance: float | None = None
    confirm_live: str | None = None        # must be exactly "I UNDERSTAND THE RISK"


@app.post("/api/bot")
def bot_control(body: BotIn):
    from .autobot import bot, review
    try:
        f = body.model_dump(exclude={"action", "confirm_live", "scalp_tp_auto"}, exclude_none=True)
        if body.account and body.account != "paper":
            if (body.confirm_live or "").strip().upper() != "I UNDERSTAND THE RISK":
                raise ValueError('Live trading needs the confirmation phrase "I UNDERSTAND THE RISK".')
            from .autobot import brokers
            brokers.get(body.account).balance()          # proves the connection works before switching
            f["live_confirmed"] = True
        elif body.account == "paper":
            f["live_confirmed"] = False
        if body.scalp_tp_auto:
            s = bot.settings(); s["scalp_tp"] = None; db.kv_set("bot_settings", {k: s[k] for k in bot.DEFAULTS})
        if bot.settings()["running"] and body.account and body.account != bot.settings()["account"]:
            raise ValueError("Stop the bot before switching accounts.")
        if f:
            bot.update_settings(**f)
            if "daily_loss_pct" in f or "max_drawdown_pct" in f:
                bot.refresh_risk_soon()
        if body.action == "start":
            bot.start()
        elif body.action in ("stop", "stop_close"):
            bot.stop(close_positions=body.action == "stop_close")
        elif body.action == "reset":
            bot.reset(body.paper_start_balance)
        elif body.action == "relearn":
            review.relearn()
        return bot.status(light=True)           # instant answer; the page refreshes the numbers itself
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(502, f"broker: {e}")
    return bot.status()


@app.get("/api/bot/trades")
def bot_trades(limit: int = 100, account: str | None = None):
    from .autobot import bot, review
    acct = account or bot.settings()["account"]
    rows = db.q("SELECT * FROM bot_trades WHERE account=? AND status='closed' ORDER BY closed_at DESC LIMIT ?",
                (acct, min(limit, 500)))
    return {"trades": rows, "stats": review.stats(acct), "learning": review.learning()}


@app.get("/api/report/trades.pdf")
def trades_report(days: int | None = None):
    from fastapi.responses import Response
    from . import plans, report_pdf
    try:
        plans.need("pdf", "PDF trade reports are part of Gold.")
    except plans.PlanLimit as e:
        raise _plan_limit(e)
    pdf = report_pdf.build(days if days and days > 0 else None)
    stamp = time.strftime("%Y-%m-%d")
    name = f"sigma-paper-trades-{stamp}{'-' + str(days) + 'd' if days else ''}.pdf"
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


@app.get("/api/trade-alerts")
def trade_alerts_get():
    from . import trade_alerts
    return {"settings": trade_alerts.settings(), "real_account": trade_alerts.real_account()}


class TradeAlertsIn(BaseModel):
    enabled: bool | None = None
    opened: bool | None = None
    filled: bool | None = None
    breakeven: bool | None = None
    closed: bool | None = None
    real_balance: float | None = None
    currency: str | None = None
    risk_pct: float | None = None


@app.post("/api/trade-alerts")
def trade_alerts_set(body: TradeAlertsIn):
    from . import trade_alerts
    try:
        trade_alerts.update_settings(**body.model_dump(exclude_none=True))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return trade_alerts_get()


@app.get("/api/copy")
def copy_status():
    from . import copytrade
    return copytrade.status()


class CopyIn(BaseModel):
    action: str | None = None            # start | stop | stop_close | reset
    account: str | None = None           # paper | deriv
    risk_pct: float | None = None
    max_open: int | None = None
    daily_loss_pct: float | None = None
    copy_mode: str | None = None         # all | signals
    trail_start_r: float | None = None
    trail_distance_r: float | None = None
    paper_start_balance: float | None = None
    confirm_live: str | None = None


@app.post("/api/copy")
def copy_control(body: CopyIn):
    from . import copytrade
    try:
        s = copytrade.settings()
        f = body.model_dump(exclude={"action", "confirm_live"}, exclude_none=True)
        if "copy_mode" in f:
            f["copy"] = f.pop("copy_mode")
        if body.account and body.account != s["account"] and s["running"]:
            raise ValueError("Stop copy trading before switching accounts.")
        if body.account and body.account != "paper":
            if (body.confirm_live or "").strip().upper() != "I UNDERSTAND THE RISK":
                raise ValueError('Copying to a real account needs the phrase "I UNDERSTAND THE RISK".')
            from .autobot import brokers
            brokers.DerivBroker().balance()           # proves the token works before switching
            f["live_confirmed"] = True
        elif body.account == "paper":
            f["live_confirmed"] = False
        if f:
            copytrade.update_settings(**f)
        if body.action == "start":
            copytrade.start()
        elif body.action in ("stop", "stop_close"):
            copytrade.stop(close_all=body.action == "stop_close")
        elif body.action == "reset":
            copytrade.reset_paper(body.paper_start_balance)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(502, f"broker: {e}")
    return copytrade.status(light=True)


@app.get("/api/sources")
def data_sources():
    from .data import sources
    return sources.check_all()


@app.get("/api/events")
def events_ahead(symbol: str, hours: float = 24):
    """High- and medium-impact economic events for one market: the chart's news strip and the trade ticket."""
    from .analysis import sentiment
    return {"events": sentiment.ahead(symbol, max(1.0, min(hours, 72)))}


@app.get("/api/calendar")
def calendar():
    return news.calendar()


@app.get("/api/status")
def status():
    return {"time": time.time(), "tz": config.DISPLAY_TZ, "database": db.backend(), "database_mb": db.size_mb(),
            "login_enabled": bool(config.APP_PASSWORD), "watchlist": watchlist.get(), "scheduler": scheduler.state,
            "open_trades": len(paper.open_positions()),
            "keys": {"anthropic": bool(config.ANTHROPIC_API_KEY), "twelvedata": bool(config.TWELVEDATA_API_KEY),
                     "fred": bool(config.FRED_API_KEY), "finnhub": bool(config.FINNHUB_API_KEY),
                     "alphavantage": bool(config.ALPHAVANTAGE_API_KEY),
                     "myfxbook": bool(config.MYFXBOOK_EMAIL and config.MYFXBOOK_PASSWORD),
                     "ig_sentiment": bool(config.IG_API_KEY and config.IG_USERNAME and config.IG_PASSWORD)},
            "model": learning.model().meta}


# ---------------------------------------------------------------- community ideas, traders, leaderboard

def _account(request: Request) -> str:
    u = getattr(request.state, "user", None)
    if not u or not u.get("id"):
        raise HTTPException(403, "Sign in with your PipsTribe account to do this.")
    return u["id"]


def _viewer(request: Request) -> str | None:
    u = getattr(request.state, "user", None)
    return u.get("id") if u else None


class IdeaIn(BaseModel):
    symbol: str
    timeframe: str = "H1"
    direction: str
    entry: float | None = None          # empty = at the live market price
    sl: float
    tp: float
    body: str = ""
    room_id: str | None = None          # post as a group paper trade (group admins)


@app.get("/api/ideas")
def ideas_feed(request: Request, symbol: str | None = None, status: str | None = None, mine: bool = False,
               before: int | None = None, room: str | None = None, following: bool = False):
    from . import groups, ideas
    uid = _viewer(request)
    if room:      # a group's trades: public groups for everyone, private ones for members only
        _group_call(groups.detail, getattr(request.state, "user", None), room)
    try:
        return ideas.feed(uid, user_id=uid if mine else None, symbol=symbol or None, status=status,
                          before=before, room=room, following=following)
    except Exception as e:
        raise HTTPException(400, str(e))


@app.post("/api/ideas/{idea_id}/close")
def ideas_close(idea_id: int, request: Request):
    from . import ideas
    try:
        ideas.close_now(getattr(request.state, "user", None), idea_id)
    except ideas.IdeaError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.post("/api/ideas/{idea_id}/open")
def ideas_open(idea_id: int, request: Request):
    from . import ideas
    try:
        ideas.open_now(getattr(request.state, "user", None), idea_id)
    except ideas.IdeaError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.post("/api/ideas")
def ideas_post(body: IdeaIn, request: Request):
    from . import ideas
    uid = _account(request)
    try:
        row = ideas.create(uid, body.model_dump())
    except ideas.IdeaError as e:
        raise HTTPException(400, str(e))
    if row.get("room_id"):
        return ideas.feed(uid, room=row["room_id"], limit=1)[0]
    return ideas.feed(uid, user_id=uid, limit=1)[0] if row.get("id") else row


@app.post("/api/ideas/{idea_id}/withdraw")
def ideas_withdraw(idea_id: int, request: Request):
    from . import ideas
    try:
        ideas.withdraw(_account(request), idea_id)
    except ideas.IdeaError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


def _social(fn, *a):
    from . import ideas, social
    try:
        return fn(*a)
    except (social.SocialError, ideas.IdeaError) as e:
        raise HTTPException(400, str(e))


def _me(request: Request) -> dict:
    _account(request)
    return request.state.user


@app.get("/api/ideas/{idea_id}/one")
def ideas_one(idea_id: int, request: Request):
    from . import ideas
    return _social(ideas.one, getattr(request.state, "user", None), idea_id)


@app.get("/api/ideas/{idea_id}/comments")
def ideas_comments(idea_id: int, request: Request):
    from . import social
    return {"comments": _social(social.comments, idea_id, getattr(request.state, "user", None))}


@app.post("/api/ideas/{idea_id}/comments")
async def ideas_comment(idea_id: int, request: Request):
    from . import social
    b = await request.json()
    return _social(social.comment, _me(request), idea_id, b.get("body"))


@app.post("/api/ideas/comments/{comment_id}/delete")
def ideas_comment_delete(comment_id: int, request: Request):
    from . import social
    return _social(social.delete_comment, _me(request), comment_id)


@app.post("/api/ideas/{idea_id}/repost")
async def ideas_repost(idea_id: int, request: Request):
    from . import social
    try:
        b = await request.json()
    except Exception:
        b = {}
    return _social(social.repost, _me(request), idea_id, (b or {}).get("note"))


@app.post("/api/ideas/{idea_id}/like")
def ideas_like(idea_id: int, request: Request):
    from . import ideas
    try:
        return ideas.like(_account(request), idea_id)
    except ideas.IdeaError as e:
        raise HTTPException(404, str(e))


@app.post("/api/mod/ideas/{idea_id}/hide")
def ideas_hide(idea_id: int, request: Request, hidden: bool = True):
    _staff(request)
    db.update("ideas", idea_id, {"hidden": 1 if hidden else 0})
    return {"ok": True}


@app.get("/api/traders/{username}")
def trader_page(username: str, request: Request):
    from . import ideas
    t = ideas.trader(username, _viewer(request))
    if not t:
        raise HTTPException(404, "No trader with that username.")
    return t


def _follow(fn, *a):
    from . import follows
    try:
        return fn(*a)
    except follows.FollowError as e:
        raise HTTPException(400, str(e))


@app.post("/api/traders/{username}/follow")
def trader_follow(username: str, request: Request):
    from . import follows
    return _follow(follows.toggle, _me(request), username)


@app.get("/api/traders/{username}/followers")
def trader_followers(username: str, request: Request, before: float | None = None):
    from . import follows
    return _follow(follows.people, username, "followers", _viewer(request), before)


@app.get("/api/traders/{username}/following")
def trader_following(username: str, request: Request, before: float | None = None):
    from . import follows
    return _follow(follows.people, username, "following", _viewer(request), before)


def _ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return (fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "")) or ""


def _support(fn, *a, **k):
    from . import support
    try:
        return fn(*a, **k)
    except support.SupportError as e:
        raise HTTPException(400, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))


@app.get("/api/public/support")
def support_view(request: Request, after: int = 0):
    """Your Help & support chat (members by sign-in; website visitors by the token in X-Support-Token)."""
    from . import support
    return _support(support.view, request.state.user, request.headers.get("x-support-token"), after)


@app.post("/api/public/support")
async def support_send(request: Request):
    from . import support
    b = await request.json()
    from starlette.concurrency import run_in_threadpool
    return await run_in_threadpool(_support, support.send, request.state.user, b.get("body", ""), request.headers.get("x-support-token"),
                                   {"name": b.get("name", ""), "email": b.get("email", "")}, _ip(request), bool(b.get("human")))


@app.get("/api/support/inbox")
def support_inbox(request: Request, status: str = "open"):
    from . import support
    return _support(support.inbox, request.state.user, status)


@app.get("/api/support/thread/{tid}")
def support_thread(request: Request, tid: int):
    from . import support
    return _support(support.staff_thread, request.state.user, tid)


@app.post("/api/support/thread/{tid}/reply")
async def support_reply(request: Request, tid: int):
    from . import support
    b = await request.json()
    return _support(support.staff_reply, request.state.user, tid, b.get("body", ""))


@app.post("/api/support/thread/{tid}/status")
async def support_status(request: Request, tid: int):
    from . import support
    b = await request.json()
    return _support(support.set_status, request.state.user, tid, b.get("status", ""))


@app.get("/api/weekend")
def weekend_page(request: Request):
    """The Weekend Review: open Saturday and Sunday only; on weekdays just says when it opens."""
    from . import weekend
    return weekend.page(getattr(request.state, "user", None))


@app.post("/api/weekend/mine")
def weekend_mine(request: Request):
    """Your own week (Gold/Platinum). Made once per weekend and saved."""
    from . import weekend
    try:
        return weekend.mine(_me(request))
    except weekend.Locked as e:
        raise HTTPException(423, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))


@app.get("/api/search")
def community_search(request: Request, q: str = "", kind: str = "all"):
    from . import search
    return search.search(q, _viewer(request), kind if kind in ("all", "people", "groups") else "all")


@app.get("/api/people/suggested")
def people_suggested(request: Request):
    from . import follows
    return {"people": follows.suggestions(_viewer(request))}


@app.get("/api/leaderboard")
def leaderboard(days: int = 30):
    from . import ideas
    return {"days": days, "min_closed": 3, "rows": ideas.leaderboard(max(1, min(days, 365)))}


@app.get("/api/ideas/markets")
def ideas_markets():
    """Markets members can post ideas on: the same forex, metals and crypto Sigma scans."""
    from . import ideas
    out = ideas.markets()
    return {"markets": out, "timeframes": list(ideas.TIMEFRAMES)}



# ---------------------------------------------------------------- plans & billing

@app.get("/api/plans")
def plans_status(request: Request, currency: str | None = None):
    from . import billing, plans
    out = plans.status(currency)
    out["disclaimer"] = plans.DISCLAIMER
    u = getattr(request.state, "user", None)
    out["subscription"] = billing.mine(u["id"]) if u and u.get("id") else None
    return out


class CheckoutIn(BaseModel):
    plan: str
    period: str = "monthly"
    currency: str | None = None          # the currency the member is viewing prices in


@app.post("/api/billing/checkout")
def billing_checkout(body: CheckoutIn, request: Request):
    from . import billing
    try:
        return billing.checkout(getattr(request.state, "user", None), body.plan, body.period, body.currency)
    except billing.BillingError as e:
        raise HTTPException(400, str(e))


@app.get("/billing/return")
def billing_return(reference: str | None = None, trxref: str | None = None):
    from . import billing
    ref = reference or trxref
    ok = False
    if ref:
        try:
            ok = bool(billing.verify(ref))
        except Exception as e:
            log.warning("verify %s: %s", ref, e)
    return RedirectResponse("/app/?paid=1#plans" if ok else "/app/?paid=0#plans")


@app.post("/api/billing/webhook")
async def billing_webhook(request: Request):
    from starlette.concurrency import run_in_threadpool
    from . import billing
    raw = await request.body()
    try:
        return await run_in_threadpool(billing.webhook, raw, request.headers.get("x-paystack-signature"))
    except billing.BillingError:
        raise HTTPException(401, "bad signature")


@app.post("/api/billing/cancel")
def billing_cancel(request: Request):
    from . import billing
    try:
        return billing.cancel(_account(request))
    except billing.BillingError as e:
        raise HTTPException(400, str(e))


@app.get("/api/billing/card")
def billing_card(request: Request):
    from . import billing
    try:
        return {"url": billing.manage_link(_account(request))}
    except billing.BillingError as e:
        raise HTTPException(400, str(e))


class GrantIn(BaseModel):
    username: str
    plan: str
    days: float | None = 30


@app.post("/api/admin/plan")
def admin_grant(body: GrantIn):
    """Owner: give someone a plan by hand (testers, partners, prizes). days empty = no expiry."""
    from . import billing, ideas
    if body.plan not in ("free", "gold", "platinum"):
        raise HTTPException(400, "plan must be free, gold or platinum")
    p = ideas.user_by_name(body.username.lstrip("@"))
    if not p:
        raise HTTPException(404, "No member with that username.")
    return {**billing.grant(p["id"], body.plan, body.days), "username": p["username"]}


@app.get("/api/admin/revenue")
def admin_revenue():
    rows = db.q("SELECT plan, period, status, COUNT(*) n FROM subscriptions GROUP BY plan, period, status")
    month = db.q("SELECT currency, SUM(amount) total, COUNT(*) n FROM payments WHERE status='success' AND created_at>? "
                 "GROUP BY currency", (time.time() - 30 * 86400,))
    return {"subscriptions": rows, "last_30_days": month,
            "recent": db.q("SELECT reference, plan, period, amount, currency, created_at FROM payments "
                           "ORDER BY id DESC LIMIT 20")}


@app.post("/api/admin/outlook")
def admin_outlook():
    """Owner: write and post this week's outlook now (normally automatic on Sunday afternoon)."""
    from . import outlook
    try:
        return outlook.run()
    except Exception as e:
        raise HTTPException(400, str(e))


# ---------------------------------------------------------------- groups

def _user(request: Request) -> dict:
    u = getattr(request.state, "user", None)
    if not u or not u.get("id"):
        raise HTTPException(403, "Sign in with your PipsTribe account to do this.")
    return u


def _group_call(fn, *a, **k):
    from . import groups, plans
    try:
        return fn(*a, **k)
    except plans.PlanLimit as e:
        raise _plan_limit(e)
    except groups.GroupError as e:
        raise HTTPException(400, str(e))


class GroupIn(BaseModel):
    name: str | None = None
    description: str | None = None
    visibility: str | None = None
    locked: bool | None = None          # True = only admins can post (a channel)
    rules: str | None = None
    icon: str | None = None
    channels: list[str] | None = None   # channel templates to create with the group
    mod_bot: bool | None = None         # PipsTribe's moderation robot (always on in official groups)
    allow_links: bool | None = None


@app.get("/api/groups")
def groups_list(request: Request, sort: str = "rank", q: str = ""):
    from . import groups
    u = getattr(request.state, "user", None)
    uid = u.get("id") if u else None
    return {"groups": groups.directory(uid, sort, q), "mine": groups.mine(uid) if uid else [],
            "official": groups.official(uid), "free_official": groups.FREE_OFFICIAL,
            "limits": groups.LIMITS, "min_ranked": groups.MIN_RANKED,
            "channel_templates": [{"key": k, "name": v[0], "icon": v[1], "description": v[2], "admins_only": v[3],
                                   "default": k in groups.DEFAULT_CHANNELS} for k, v in groups.CHANNELS.items()]}


@app.post("/api/groups")
def groups_create(body: GroupIn, request: Request):
    from . import groups
    u = _user(request)
    g = _group_call(groups.create, u, body.name or "", body.description or "",
                    body.visibility or "public", bool(body.locked), body.rules or "", body.icon or "", body.channels)
    if body.mod_bot is False or body.allow_links:
        g = _group_call(groups.update, u, g["id"], mod_bot=body.mod_bot, allow_links=body.allow_links)
    return g


@app.get("/api/groups/{room}")
def groups_get(room: str, request: Request):
    from . import groups
    return _group_call(groups.detail, getattr(request.state, "user", None), room)


@app.post("/api/groups/{room}")
def groups_update(room: str, body: GroupIn, request: Request):
    from . import groups
    return _group_call(groups.update, _user(request), room, **body.model_dump(exclude={"channels"}))


@app.post("/api/groups/{room}/delete")
def groups_delete(room: str, request: Request):
    from . import groups
    _group_call(groups.delete, _user(request), room)
    return {"ok": True}


@app.post("/api/groups/{room}/join")
def groups_join(room: str, request: Request):
    from . import groups
    return _group_call(groups.join, _user(request), room)


class CodeIn(BaseModel):
    code: str


@app.post("/api/groups-join")
def groups_join_code(body: CodeIn, request: Request):
    from . import groups
    return _group_call(groups.join_code, _user(request), body.code)


@app.post("/api/groups/{room}/leave")
def groups_leave(room: str, request: Request):
    from . import groups
    _group_call(groups.leave, _user(request), room)
    return {"ok": True}


@app.post("/api/groups/{room}/invite")
def groups_invite(room: str, request: Request):
    from . import groups
    return {"invite_code": _group_call(groups.reset_invite, _user(request), room)}


@app.get("/api/groups/{room}/members")
def groups_members(room: str, request: Request):
    from . import groups
    _group_call(groups.detail, getattr(request.state, "user", None), room)      # private: members only
    return groups.members(room)


class ManageIn(BaseModel):
    user_id: str
    action: str                          # promote | demote | make_mod | unmod | remove


@app.post("/api/groups/{room}/members")
def groups_manage(room: str, body: ManageIn, request: Request):
    from . import groups
    _group_call(groups.manage, _user(request), room, body.user_id, body.action)
    return {"ok": True}



@app.get("/api/groups/{room}/modlog")
def groups_modlog(room: str, request: Request):
    from . import groups
    return _group_call(groups.mod_log, _user(request), room)


@app.get("/api/modlog")
def modlog_all(request: Request):
    """Staff: everything the moderation robot blocked or suspended, across the community."""
    from . import groups
    return _group_call(groups.mod_log, _user(request), None)


class ChannelIn(BaseModel):
    key: str = ""                        # a template key, or empty for a custom channel
    name: str = ""
    icon: str = ""
    locked: bool = False


@app.post("/api/groups/{room}/channels")
def groups_add_channel(room: str, body: ChannelIn, request: Request):
    from . import groups
    return _group_call(groups.add_channel, _user(request), room, body.key, body.name, body.icon, body.locked)


class ChannelEdit(BaseModel):
    locked: bool | None = None
    name: str | None = None
    remove: bool = False


@app.post("/api/groups/{room}/channels/{channel}")
def groups_edit_channel(room: str, channel: str, body: ChannelEdit, request: Request):
    from . import groups
    if body.remove:
        return _group_call(groups.remove_channel, _user(request), room, channel)
    return _group_call(groups.update_channel, _user(request), room, channel, body.locked, body.name)



# ---------------------------------------------------------------- public website: plans + legal pages

@app.get("/api/public/sigma-record")
def public_sigma_record(days: int = 90):
    """Sigma's public scorecard (website and app)."""
    from . import scorecard
    return scorecard.public(days if days in (30, 90, 365) else None)


@app.get("/api/public/plans")
def public_plans(currency: str = "USD", country: str | None = None):
    """Website prices in the visitor's currency (from ?currency=, or ?country= guessed by the browser)."""
    from . import plans, pricing
    cur = (currency if currency and currency.upper() != "AUTO" else pricing.currency_for(country)).upper()
    t = pricing.table(cur)
    cards, feats = plans.catalogue()
    return {"currency": t["currency"], "symbol": t["symbol"], "disclaimer": plans.DISCLAIMER,
            "currencies": sorted(set(pricing.SYMBOLS)), "billing_currencies": t["billing_currencies"],
            "plans": [{"id": p, "name": plans.PLANS[p]["name"], "tagline": plans.PLANS[p]["tagline"],
                       "card": cards[p], **t["plans"][p]} for p in plans.ORDER], "features": feats}


def _legal(name: str):
    from fastapi.responses import HTMLResponse
    from . import legal
    return HTMLResponse(legal.page(name), headers={"Cache-Control": "public, max-age=600"})


def _legal_route(name: str):
    def handler():                      # no parameters: the page name is fixed per route
        return _legal(name)
    handler.__name__ = f"legal_{name.replace('-', '_')}"
    return handler


for _path, _name in LEGAL.items():
    app.get(_path)(_legal_route(_name))


@app.get("/offline.html")
def offline_page():
    return FileResponse(STATIC / "offline.html")



# ---------------------------------------------------------------- account deletion & app-store support

class DeleteIn(BaseModel):
    confirm: str


@app.post("/api/account/delete")
def account_delete(body: DeleteIn, request: Request):
    from . import accounts
    u = _user(request)
    if body.confirm.strip().upper() != "DELETE":
        raise HTTPException(400, "Type DELETE to confirm.")
    if u.get("owner"):
        raise HTTPException(400, "The owner's account can't be deleted from the app.")
    return accounts.delete(u["id"])


@app.get("/.well-known/assetlinks.json")
def assetlinks():
    """Lets the Play Store app (a Trusted Web Activity) open PipsTribe full-screen, without a browser bar.
    ANDROID_SHA256 = the app-signing certificate fingerprint(s) from Play Console, comma-separated."""
    fps = [f.strip() for f in (config.ANDROID_SHA256 or "").split(",") if f.strip()]
    return JSONResponse([{"relation": ["delegate_permission/common.handle_all_urls"],
                          "target": {"namespace": "android_app", "package_name": config.ANDROID_PACKAGE,
                                     "sha256_cert_fingerprints": fps}}])



# ---------------------------------------------------------------- MT5 (MetaApi)

@app.get("/api/admin/mt5/status")
def mt5_status():
    """Owner: what's set up on MetaApi - the bot's account and members' verified accounts."""
    from . import config, metaapi
    out = {"token": bool(config.METAAPI_TOKEN), "account_id": bool(config.METAAPI_ACCOUNT_ID), "account": None,
           "members": {"connected": 0, "active": 0}}
    try:
        rows = db.q("SELECT status FROM live_accounts")
        out["members"] = {"connected": len(rows), "active": sum(r["status"] == "active" for r in rows)}
    except Exception:
        pass
    if out["token"] and out["account_id"]:
        try:
            a = metaapi.account(config.METAAPI_ACCOUNT_ID)
            if a:
                out["account"] = {k: a.get(k) for k in ("name", "login", "server", "platform", "state", "connectionStatus",
                                                       "region", "reliability", "type")}
            else:
                out["error"] = "MetaApi has no account with that METAAPI_ACCOUNT_ID."
        except metaapi.MetaApiError as e:
            out["error"] = str(e)
    return out


@app.post("/api/admin/mt5/{action}")
def mt5_switch(action: str):
    """Owner: switch the bot's MetaApi account on (deploy - billed per hour) or off (undeploy)."""
    from . import config, metaapi
    if action not in ("deploy", "undeploy"):
        raise HTTPException(404, "Unknown action.")
    if not (config.METAAPI_TOKEN and config.METAAPI_ACCOUNT_ID):
        raise HTTPException(400, "Add METAAPI_TOKEN and METAAPI_ACCOUNT_ID in Render first.")
    try:
        (metaapi.deploy if action == "deploy" else metaapi.undeploy)(config.METAAPI_ACCOUNT_ID)
    except metaapi.MetaApiError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.get("/api/admin/mt5/test")
def mt5_test():
    """Owner: check the MT5 connection used by the bot and copy trading (no trade is placed)."""
    from .autobot import brokers
    try:
        return brokers.MT5Broker().test()
    except brokers.BrokerError as e:
        raise HTTPException(400, str(e))



# ---------------------------------------------------------------- members' verified live MT5 accounts

def _live_call(fn, *a):
    from . import live_accounts, plans
    try:
        return fn(*a)
    except plans.PlanLimit as e:
        raise _plan_limit(e)
    except live_accounts.LiveError as e:
        raise HTTPException(400, str(e))


@app.get("/api/live")
def live_status(request: Request):
    from . import live_accounts, metaapi
    return {"account": live_accounts.status(_user(request)["id"]), "enabled": metaapi.enabled()}


class LiveIn(BaseModel):
    login: str
    password: str                         # the INVESTOR password - passed to MetaApi, never stored
    server: str


@app.post("/api/live/connect")
def live_connect(body: LiveIn, request: Request):
    from . import live_accounts
    return _live_call(live_accounts.connect, _user(request), body.login, body.password, body.server)


@app.post("/api/live/sync")
def live_sync(request: Request):
    from . import live_accounts, members
    uid = _user(request)["id"]
    r = live_accounts.row(uid)
    if not r:
        raise HTTPException(400, "No connected account.")
    left = (r["last_sync"] or 0) + live_accounts.SYNC_EVERY - time.time()
    if r["status"] == "active" and left > 0:
        raise HTTPException(429, f"Your record is up to date - it syncs once a day. Next sync in about {max(1, round(left / 3600))} h.")
    members.spawn(live_accounts.sync_safe, uid)
    return {"ok": True}


@app.post("/api/live/disconnect")
def live_disconnect(request: Request):
    from . import live_accounts
    live_accounts.disconnect(_user(request)["id"])
    return {"ok": True}


# ---------------------------------------------------------------- practice trading (in-app track record)
def _practice(fn, *a):
    from . import practice
    try:
        return fn(*a)
    except practice.PracticeError as e:
        raise HTTPException(400, str(e))


@app.get("/api/practice")
def practice_mine(request: Request):
    from . import practice
    return practice.mine(_user(request)["id"])


@app.get("/api/practice/price")
def practice_price(symbol: str):
    from .engine import cost_in_price, is_closed_now
    from .symbols import resolve
    try:
        inst = resolve(symbol)
        px = market.last_price(inst.name, max_age=5)
    except Exception:
        raise HTTPException(400, "No live price for this market right now.")
    return {"symbol": inst.name, "price": px, "spread": cost_in_price(inst, px), "closed": bool(is_closed_now(inst.name))}


@app.post("/api/practice/order")
async def practice_order(request: Request):
    from . import practice
    return _practice(practice.place, _user(request)["id"], await request.json())


@app.post("/api/practice/{trade_id}/close")
def practice_close(trade_id: int, request: Request):
    from . import practice
    return _practice(practice.close, _user(request)["id"], trade_id)


@app.post("/api/practice/{trade_id}/modify")
async def practice_modify(trade_id: int, request: Request):
    from . import practice
    b = await request.json()
    return _practice(practice.modify, _user(request)["id"], trade_id, b.get("sl"), b.get("tp"))


@app.post("/api/practice/{trade_id}/reflect")
async def practice_reflect(trade_id: int, request: Request):
    from . import practice
    return _practice(practice.reflect, _user(request)["id"], trade_id, (await request.json()).get("text"))


@app.post("/api/practice/{trade_id}/watch")
async def practice_watch(trade_id: int, request: Request):
    from . import plans, practice
    b = await request.json()
    try:
        return _practice(practice.set_watch, _user(request)["id"], trade_id, bool(b.get("on")))
    except plans.PlanLimit as e:
        raise _plan_limit(e)


def _palert(fn, *a):
    from . import plans, pricealerts
    try:
        return fn(*a)
    except pricealerts.AlertError as e:
        raise HTTPException(400, str(e))
    except plans.PlanLimit as e:
        raise _plan_limit(e)


@app.get("/api/referrals")
def referrals_mine(request: Request):
    from . import referrals
    return referrals.mine(_user(request)["id"])


@app.post("/api/referrals/claim")
async def referrals_claim(request: Request):
    from . import referrals
    try:
        return referrals.claim(_user(request)["id"], (await request.json()).get("code"))
    except referrals.ReferralError as e:
        raise HTTPException(400, str(e))


@app.get("/api/onboarding")
def onboarding_status(request: Request):
    from . import onboarding
    return onboarding.status(_user(request)["id"])


@app.post("/api/onboarding/{what}")
def onboarding_mark(what: str, request: Request):
    from . import onboarding
    return onboarding.mark(_user(request)["id"], what)


@app.get("/api/notifications/prefs")
def notif_prefs():
    from . import notifprefs
    return {**notifprefs.get(), "labels": notifprefs.KINDS}


@app.post("/api/notifications/prefs")
async def notif_prefs_save(request: Request):
    from . import notifprefs
    return {**notifprefs.save(await request.json()), "labels": notifprefs.KINDS}


@app.get("/api/price-alerts")
def price_alerts_list():
    from . import members, plans, pricealerts
    return {"alerts": pricealerts.mine(members.uid()), "limit": plans.limits()["price_alerts"]}


@app.post("/api/price-alerts")
async def price_alerts_create(request: Request):
    from . import members, pricealerts
    b = await request.json()
    return _palert(pricealerts.create, members.uid(), b.get("symbol"), b.get("price"), b.get("note"))


@app.post("/api/price-alerts/{alert_id}/delete")
def price_alerts_delete(alert_id: int):
    from . import members, pricealerts
    return _palert(pricealerts.cancel, members.uid(), alert_id)


@app.post("/api/practice/visibility")
async def practice_visibility(request: Request):
    from . import practice
    b = await request.json()
    practice.set_public(_user(request)["id"], bool(b.get("public")))
    return {"public": bool(b.get("public"))}


@app.get("/api/leaderboard/practice")
def practice_leaderboard(days: int = 30):
    from . import practice
    days = days if days in (7, 30, 90, 365) else 30
    return {"rows": practice.leaderboard(days), "min_trades": practice.MIN_RANKED, "days": days}


@app.get("/api/leaderboard/live")
def live_leaderboard():
    from . import live_accounts
    return {"rows": live_accounts.leaderboard(), "min_trades": live_accounts.MIN_RANKED}
