"""Price alerts: "tell me when gold reaches 2,400".

A member picks a market and a level; the side (from above or from below) comes from where price is when the
alert is set. Every pass looks at the 1-minute candles since the alert was set or last checked, so a quick
spike through the level still counts even if it happened between two checks.
Limits come from the plan (active alerts at once); alerts expire after 30 days."""
from __future__ import annotations

import logging
import time

from . import db, members, plans
from .data import market

log = logging.getLogger("sigma.pricealerts")

KEEP_DAYS = 30
EVERY = 30                 # seconds between passes
_last = 0.0


class AlertError(ValueError):
    pass


def _resolve(symbol: str):
    from .symbols import resolve
    try:
        return resolve(symbol)
    except Exception:
        raise AlertError("Unknown market.")


def mine(uid: str | None) -> list[dict]:
    cond = "user_id = ?" if uid else "user_id IS NULL"
    return db.q(f"SELECT * FROM price_alerts WHERE {cond} AND (status = 'active' OR triggered_at > ?) "
                "ORDER BY status = 'active' DESC, created_at DESC LIMIT 200", ((uid,) if uid else ()) + (time.time() - 7 * 86400,))


def create(uid: str | None, symbol: str, price, note: str | None = None) -> dict:
    sym = str(symbol or "").strip()
    if not sym or len(sym) > 24:
        raise AlertError("Choose a market.")
    inst = _resolve(sym)
    try:
        level = float(price)
    except (TypeError, ValueError):
        raise AlertError("Enter the price for the alert.")
    if not level > 0:
        raise AlertError("Enter the price for the alert.")
    try:
        now_px = market.last_price(inst.name, max_age=30)
    except Exception:
        raise AlertError("Couldn't get a live price for this market - try again in a moment.")
    if abs(level - now_px) <= abs(now_px) * 1e-6:
        raise AlertError("That's the current price - choose a level above or below it.")
    if abs(level - now_px) > abs(now_px) * 0.5:
        raise AlertError("That level is more than 50% away from the current price - check the number.")
    cap = plans.limits()["price_alerts"]
    cond = "user_id = ?" if uid else "user_id IS NULL"
    n = db.q1(f"SELECT COUNT(*) n FROM price_alerts WHERE {cond} AND status = 'active'", (uid,) if uid else ())["n"]
    if n >= cap:
        plan = plans.current()
        up = plans.ORDER[min(plans.rank(plan) + 1, 2)]
        more = f" {plans.PLANS[up]['name']} allows {plans.PLANS[up]['price_alerts']}." if up != plan else ""
        raise plans.PlanLimit(f"You have {cap} active price alerts, the most on {plans.PLANS[plan]['name']} - "
                              f"delete one first.{more}", up)
    now = time.time()
    row = {"user_id": uid, "symbol": inst.name, "above": int(level > now_px), "price": level,
           "note": (str(note or "").strip()[:140] or None), "created_at": now, "expires_at": now + KEEP_DAYS * 86400,
           "status": "active"}
    row["id"] = db.insert("price_alerts", row)
    return {**row, "current": now_px}


def cancel(uid: str | None, alert_id: int) -> dict:
    a = db.q1("SELECT * FROM price_alerts WHERE id = ?", (alert_id,))
    if not a or a.get("user_id") != uid:
        raise AlertError("Alert not found.")
    if a["status"] == "active":
        db.execute("UPDATE price_alerts SET status = 'cancelled' WHERE id = ?", (alert_id,))
    else:
        db.execute("DELETE FROM price_alerts WHERE id = ?", (alert_id,))
    return {"id": alert_id, "deleted": True}


def hit(a: dict, bars) -> float | None:
    """The price that touched the level, or None."""
    if bars is None or not len(bars):
        return None
    if a["above"]:
        m = float(bars["high"].max())
        return m if m >= a["price"] else None
    m = float(bars["low"].min())
    return m if m <= a["price"] else None


def _fmt(x: float) -> str:
    return f"{x:,.2f}" if abs(x) >= 100 else f"{x:.5g}"


def _tell(a: dict, px: float) -> None:
    from . import push
    word = "rose to" if a["above"] else "fell to"
    title = f"Price alert: {a['symbol']} {word} {_fmt(a['price'])}"
    body = (a["note"] + " - " if a.get("note") else "") + f"{a['symbol']} reached your level of {_fmt(a['price'])}."
    db.insert("alerts", {"created_at": time.time(), "symbol": a["symbol"], "title": title, "body": body,
                         "kind": "price", "user_id": a.get("user_id")})
    with members.run_as({"id": a["user_id"], "owner": False} if a.get("user_id") else None):
        push.notify(title, body, "/app/#chart", tag=f"price-{a['id']}", kind="price")


def run_once(now: float | None = None) -> int:
    now = now or time.time()
    db.execute("UPDATE price_alerts SET status = 'expired' WHERE status = 'active' AND expires_at < ?", (now,))
    rows = db.q("SELECT * FROM price_alerts WHERE status = 'active'")
    by_sym: dict[str, list[dict]] = {}
    for a in rows:
        by_sym.setdefault(a["symbol"], []).append(a)
    from .practice import _bars
    sent = 0
    for sym, alerts in by_sym.items():
        try:
            since = min(a["created_at"] for a in alerts)
            bars = _bars(sym, since, now)
        except Exception as e:
            log.debug("price alerts %s: %s", sym, e)
            continue
        ts = bars.index.map(lambda x: x.timestamp())
        for a in alerts:
            b = bars[ts + 60 > a["created_at"]]          # only candles from when the alert was set
            px = hit(a, b)
            if px is None:
                continue
            db.execute("UPDATE price_alerts SET status='triggered', triggered_at=?, triggered_price=? WHERE id=?",
                       (now, px, a["id"]))
            try:
                _tell(a, px)
                sent += 1
            except Exception as e:
                log.warning("price alert %s: %s", a["id"], e)
    return sent


def maybe_run() -> int:
    global _last
    if time.time() - _last < EVERY:
        return 0
    _last = time.time()
    return run_once()
