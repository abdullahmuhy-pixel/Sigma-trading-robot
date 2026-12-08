"""Trade ideas: members publish a call (pair, direction, entry, stop, target), Sigma adds its own read,
and every idea is graded automatically against real prices - the same way Sigma grades its own paper trades.

Honesty rules (they make the track records worth something):
- an idea "at market" opens at the live price when it is posted, never at a price the author types;
- a pending idea (limit/stop) only counts once price actually reaches its entry; unfilled ideas are cancelled;
- once an idea is live it can't be withdrawn or edited - wins and losses both stay on the record;
- both SL and TP inside one candle count as a loss (conservative), and the spread is charged."""
from __future__ import annotations

import logging
import time
from collections import defaultdict

from . import config, db
from .data import market
from .symbols import resolve, tf_seconds

log = logging.getLogger("sigma.ideas")

TIMEFRAMES = ("M15", "H1", "H4", "D1")
CLOSED = ("won", "lost", "expired")
FILL_BARS = 24                 # a pending idea has this many bars of its timeframe to fill
MAX_PER_DAY = 10
MAX_BODY = 2000


class IdeaError(ValueError):
    pass


def markets() -> list[dict]:
    """What members can post ideas on: every JPY/USD/EUR/GBP pair Sigma knows, metals and major crypto."""
    from . import watchlist
    out, seen = [], set()
    for s in watchlist.currency_pairs() + ["XAUUSD", "XAGUSD", "BTCUSD", "ETHUSD", "SOLUSD", "XRPUSD"]:
        try:
            i = resolve(s)
        except Exception:
            continue
        if i.name not in seen:
            seen.add(i.name)
            out.append({"name": i.name, "display": i.display, "class": i.asset_class})
    return out


def _f(x) -> float | None:
    if x in (None, ""):
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        raise IdeaError("Prices must be numbers.")
    if v != v or v <= 0:
        raise IdeaError("Prices must be positive numbers.")
    return v


def validate(d: int, entry: float, sl: float, tp: float, price: float, cost: float, crypto: bool = False) -> float:
    """Checks one idea's levels; returns its reward-to-risk ratio."""
    if d > 0 and not (sl < entry < tp):
        raise IdeaError("For a BUY the stop loss must be below the entry and the take profit above it.")
    if d < 0 and not (tp < entry < sl):
        raise IdeaError("For a SELL the stop loss must be above the entry and the take profit below it.")
    far = 0.06 if crypto else 0.025
    if abs(entry - price) / price > far:
        raise IdeaError(f"The entry is too far from the current price ({price:.5g}). Keep it within {far:.1%}.")
    risk = abs(entry - sl)
    if risk < 2 * cost:
        raise IdeaError("The stop loss is too tight - it's inside the spread. Give the trade some room.")
    if risk / entry > (0.15 if crypto else 0.05):
        raise IdeaError("The stop loss is unrealistically far from the entry.")
    rr = abs(tp - entry) / risk
    if not 0.5 <= rr <= 10:
        raise IdeaError(f"Reward-to-risk is {rr:.2f}. Keep it between 0.5 and 10.")
    return round(rr, 2)


def create(user_id: str, data: dict) -> dict:
    from .engine import cost_in_price, is_closed_now
    if not user_id:
        raise IdeaError("Sign in with your Sigma account to post ideas.")
    try:
        inst = resolve(str(data.get("symbol") or ""))
    except Exception:
        inst = None
    if not inst or inst.name not in {m["name"] for m in markets()}:
        raise IdeaError("Ideas can be posted on forex pairs, gold, silver and major crypto.")
    tf = str(data.get("timeframe") or "H1").upper()
    if tf not in TIMEFRAMES:
        raise IdeaError("Timeframe must be M15, H1, H4 or D1.")
    side = str(data.get("direction") or "").upper()
    if side not in ("BUY", "SELL"):
        raise IdeaError("Choose BUY or SELL.")
    d = 1 if side == "BUY" else -1
    body = str(data.get("body") or "").strip()
    if len(body) > MAX_BODY:
        raise IdeaError(f"Keep the write-up under {MAX_BODY} characters.")
    now = time.time()
    from . import plans
    plan = plans.current()
    cap = plans.PLANS[plan]["ideas"]
    n = db.q1("SELECT COUNT(*) n FROM ideas WHERE user_id=? AND created_at>?", (user_id, now - 86400))
    if n and n["n"] >= cap:
        more = "" if plan == "platinum" else " Upgrade for more."
        raise IdeaError(f"{plans.PLANS[plan]['name']} includes {cap} ideas a day.{more}")
    live = db.q1("SELECT COUNT(*) n FROM ideas WHERE user_id=? AND symbol=? AND status IN ('pending','open')",
                 (user_id, inst.name))
    if live and live["n"] >= 3:
        raise IdeaError(f"You already have 3 live ideas on {inst.name}. Let one play out first.")
    if is_closed_now(inst.name):
        raise IdeaError(f"{inst.name} is closed right now - post when the market opens.")
    try:
        price = market.last_price(inst.name, max_age=5)
    except Exception:
        raise IdeaError("Couldn't get a live price for this market. Try again in a moment.")
    sl, tp, want = _f(data.get("sl")), _f(data.get("tp")), _f(data.get("entry"))
    if sl is None or tp is None:
        raise IdeaError("Set a stop loss and a take profit.")
    if want is None or abs(want - price) / price < 0.0002:
        entry, order, status, fill_by = price, "MARKET", "open", None
    else:
        entry, status, fill_by = want, "pending", now + FILL_BARS * tf_seconds(tf)
        order = ("LIMIT" if (entry - price) * d < 0 else "STOP")
    rr = validate(d, entry, sl, tp, price, cost_in_price(inst, price), inst.asset_class == "crypto")
    hold = config.MAX_HOLD_BARS * tf_seconds(tf)
    row = {"user_id": user_id, "created_at": now, "symbol": inst.name, "timeframe": tf, "direction": d,
           "order_type": order, "entry": entry, "sl": sl, "tp": tp, "ref_price": price, "rr": rr,
           "body": body or None, "status": status, "fill_by": fill_by,
           "opened_at": now if status == "open" else None, "expires_at": (fill_by or now) + hold}
    row["id"] = db.insert("ideas", row)
    from . import members
    members.spawn(sigma_read, row["id"])
    return row


def sigma_read(idea_id: int) -> None:
    """Sigma's own independent read of the same market and timeframe, stored next to the idea."""
    t = db.q1("SELECT * FROM ideas WHERE id=?", (idea_id,))
    if not t:
        return
    try:
        from . import engine
        res = engine.analyze(t["symbol"], t["timeframe"], source="idea", journal=False, open_trade=False)
    except Exception as e:
        log.warning("sigma read for idea %s: %s", idea_id, e)
        return
    d, sd, sig = t["direction"], res.get("direction") or 0, bool(res.get("is_signal"))
    p = res.get("p_long") if d > 0 else res.get("p_short")      # Sigma's odds for THIS idea's side
    side = "BUY" if d > 0 else "SELL"
    if sig and sd == d:
        note = f"Sigma agrees - it has a {side} signal here."
    elif sig:
        note = f"Sigma disagrees - it has a {'BUY' if sd > 0 else 'SELL'} signal here."
    else:
        note = "Sigma has no strong signal here right now."
    if p:
        note += f" It rates this {side} at {p:.0%}."
    notes = [str(n) for n in (res.get("notes") or [])][:2]
    if notes:
        note += " " + "; ".join(notes)
    db.update("ideas", idea_id, {"sigma_dir": sd if sig else 0, "sigma_prob": p, "sigma_note": note[:400]})


def withdraw(user_id: str, idea_id: int) -> None:
    t = db.q1("SELECT user_id, status FROM ideas WHERE id=?", (idea_id,))
    if not t or t["user_id"] != user_id:
        raise IdeaError("Not your idea.")
    if t["status"] != "pending":
        raise IdeaError("Only ideas that haven't been triggered yet can be withdrawn - live ideas stay on the record.")
    db.update("ideas", idea_id, {"status": "withdrawn", "closed_at": time.time()})


def like(user_id: str, idea_id: int) -> dict:
    if not db.q1("SELECT id FROM ideas WHERE id=? AND hidden=0", (idea_id,)):
        raise IdeaError("Idea not found.")
    if True:
        if db.q1("SELECT 1 x FROM idea_likes WHERE idea_id=? AND user_id=?", (idea_id, user_id)):
            db.execute("DELETE FROM idea_likes WHERE idea_id=? AND user_id=?", (idea_id, user_id))
            on = False
        else:
            db.execute("INSERT OR IGNORE INTO idea_likes (idea_id, user_id, created_at) VALUES (?,?,?)",
                       (idea_id, user_id, time.time()))
            on = True
        n = db.q1("SELECT COUNT(*) n FROM idea_likes WHERE idea_id=?", (idea_id,))["n"]
        db.update("ideas", idea_id, {"likes": n})
    return {"liked": on, "likes": n}


# ---------------------------------------------------------------- grading

def grade_once() -> list[dict]:
    """Fill pending ideas, then resolve live ones that hit SL/TP or ran out of time."""
    from . import paper
    from .engine import cost_in_price
    now = time.time()
    for t in db.q("SELECT * FROM ideas WHERE status='pending'"):
        try:
            bars = market.candles(t["symbol"], "M1", min(int((now - t["created_at"]) / 60) + 3, 5000))
        except Exception as e:
            log.debug("idea %s pending: %s", t["id"], e)
            if now >= t["fill_by"]:
                db.update("ideas", t["id"], {"status": "cancelled", "closed_at": now})
            continue
        ts = bars.index.map(lambda x: x.timestamp())
        bars = bars[(ts + 60 > t["created_at"]) & (ts < t["fill_by"])]
        hit = paper.fill_index(t["direction"], t["order_type"], t["entry"], bars)
        if hit:
            i, px = hit
            ft = bars.index[i].timestamp()
            # a gap can fill at a better price; the stop and target stay exactly where the author put them
            db.update("ideas", t["id"], {"status": "open", "opened_at": ft, "entry": px,
                                         "expires_at": ft + config.MAX_HOLD_BARS * tf_seconds(t["timeframe"])})
        elif now >= t["fill_by"]:
            db.update("ideas", t["id"], {"status": "cancelled", "closed_at": now})
    closed = []
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for t in db.q("SELECT * FROM ideas WHERE status='open'"):
        groups[(t["symbol"], paper._resolution_tf(t["timeframe"], now - t["opened_at"]))].append(t)
    for (sym, rtf), items in groups.items():
        need = int((now - min(t["opened_at"] for t in items)) / tf_seconds(rtf)) + 3
        try:
            bars = market.candles(sym, rtf, min(max(need, 5), 5000))
        except Exception as e:
            log.debug("ideas %s: %s", sym, e)
            continue
        inst = resolve(sym)
        for t in items:
            sub = bars[bars.index.map(lambda x: x.timestamp() + tf_seconds(rtf)) > t["opened_at"]]
            cost_r = cost_in_price(inst, t["entry"]) / max(abs(t["entry"] - t["sl"]), 1e-12)
            out = paper.simulate(t["direction"], t["entry"], t["sl"], t["tp"], sub, t["expires_at"], cost_r,
                                 breakeven_r=0)
            if out is None and now >= t["expires_at"] and len(sub):
                px = float(sub["close"].iloc[-1])
                out = {"status": "expired", "exit_price": px, "closed_at": now,
                       "r_multiple": t["direction"] * (px - t["entry"]) / abs(t["entry"] - t["sl"]) - cost_r}
            if out:
                upd = {k: out[k] for k in ("status", "exit_price", "closed_at")}
                upd["r_multiple"] = round(out["r_multiple"], 2)
                db.update("ideas", t["id"], upd)
                closed.append({**t, **upd})
    return closed


# ---------------------------------------------------------------- reading

def profiles(ids) -> dict:
    ids = [i for i in set(ids) if i]
    if not ids or db.backend() != "postgres":
        return {}
    try:
        rows = db.q("SELECT id::text id, username, display_name, avatar_url, role, is_verified, country, "
                    "CASE WHEN plan_until IS NULL OR plan_until > now() THEN plan ELSE 'free' END plan "
                    "FROM public.profiles WHERE id::text IN (" + ",".join("?" * len(ids)) + ")", tuple(ids))
        return {r["id"]: r for r in rows}
    except Exception as e:
        log.debug("profiles: %s", e)
        return {}


def user_by_name(username: str) -> dict | None:
    if db.backend() != "postgres":
        return None
    try:
        return db.q1("SELECT id::text id, username, display_name, avatar_url, role, is_verified, country, bio, "
                     "experience, markets, created_at::text joined FROM public.profiles WHERE lower(username)=lower(?)",
                     (username,))
    except Exception:
        return None


def _public(t: dict, people: dict, liked: set) -> dict:
    p = people.get(t["user_id"]) or {}
    return {**{k: t[k] for k in ("id", "created_at", "symbol", "timeframe", "order_type", "entry", "sl", "tp",
                                  "rr", "body", "status", "opened_at", "closed_at", "exit_price", "r_multiple",
                                  "sigma_dir", "sigma_prob", "sigma_note", "likes", "ref_price")},
            "direction": "BUY" if t["direction"] > 0 else "SELL", "liked": t["id"] in liked,
            "author": {"id": t["user_id"], "username": p.get("username") or "trader",
                       "display_name": p.get("display_name"), "avatar_url": p.get("avatar_url"),
                       "role": p.get("role") or "member", "is_verified": bool(p.get("is_verified")),
                       "country": p.get("country"), "plan": p.get("plan") or "free"}}


def feed(viewer: str | None, *, user_id: str | None = None, symbol: str | None = None, status: str | None = None,
         before: int | None = None, limit: int = 30) -> list[dict]:
    where, args = ["hidden=0", "status<>'withdrawn'"], []
    if user_id:
        where.append("user_id=?"); args.append(user_id)
    if symbol:
        where.append("symbol=?"); args.append(resolve(symbol).name)
    if status == "live":
        where.append("status IN ('pending','open')")
    elif status == "closed":
        where.append("status IN ('won','lost','expired')")
    if before:
        where.append("id<?"); args.append(before)
    rows = db.q(f"SELECT * FROM ideas WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT ?",
                (*args, max(1, min(limit, 100))))
    liked = set()
    if viewer and rows:
        liked = {r["idea_id"] for r in db.q(
            "SELECT idea_id FROM idea_likes WHERE user_id=? AND idea_id IN (" + ",".join("?" * len(rows)) + ")",
            (viewer, *[r["id"] for r in rows]))}
    people = profiles(r["user_id"] for r in rows)
    return [_public(r, people, liked) for r in rows]


def stats(rows: list[dict]) -> dict:
    done = [r for r in rows if r["status"] in CLOSED]
    wins = [r for r in done if (r.get("r_multiple") or 0) > 0]
    total = sum(r.get("r_multiple") or 0 for r in done)
    with_sigma = [r for r in done if r.get("sigma_dir") == r["direction"]]
    return {"ideas": len(rows), "closed": len(done), "live": sum(r["status"] in ("pending", "open") for r in rows),
            "wins": len(wins), "win_rate": round(len(wins) / len(done), 3) if done else None,
            "total_r": round(total, 2), "avg_r": round(total / len(done), 2) if done else None,
            "best_r": round(max((r.get("r_multiple") or 0) for r in done), 2) if done else None,
            "sigma_agreed": len(with_sigma)}


def trader(username: str, viewer: str | None) -> dict | None:
    p = user_by_name(username)
    if not p:
        return None
    rows = db.q("SELECT * FROM ideas WHERE user_id=? AND hidden=0 AND status<>'withdrawn'", (p["id"],))
    month = [r for r in rows if r["created_at"] > time.time() - 30 * 86400]
    return {"profile": p, "all_time": stats(rows), "last_30d": stats(month),
            "ideas": feed(viewer, user_id=p["id"], limit=30)}


def leaderboard(days: int = 30, min_closed: int = 3) -> list[dict]:
    since = time.time() - days * 86400
    rows = db.q("SELECT * FROM ideas WHERE hidden=0 AND created_at>? AND status IN ('won','lost','expired')", (since,))
    by: dict[str, list] = defaultdict(list)
    for r in rows:
        by[r["user_id"]].append(r)
    board = [{"user_id": u, **stats(rs)} for u, rs in by.items() if len(rs) >= min_closed]
    board.sort(key=lambda s: (s["total_r"], s["win_rate"] or 0), reverse=True)
    board = board[:50]
    people = profiles(b["user_id"] for b in board)
    for i, b in enumerate(board, 1):
        p = people.get(b["user_id"]) or {}
        b.update(rank=i, plan=p.get("plan") or "free", username=p.get("username") or "trader", display_name=p.get("display_name"),
                 avatar_url=p.get("avatar_url"), country=p.get("country"), is_verified=bool(p.get("is_verified")))
    return board
