"""Practice trading: members place their own paper trades from a trade ticket, and the closed ones build a
track record PipsTribe can vouch for.

Why it can be trusted
  - market orders fill at PipsTribe's live price (never a price the member types), the spread is charged;
  - limit / stop orders fill only when real prices reach them;
  - stops and targets are resolved against real candles by the same monitor as Sigma's own trades;
  - a trade can't be edited after it fills except to move the stop or target, can't be deleted,
    and closing by hand uses the live price;
  - resetting the demo balance doesn't touch the record.

Results are in R (multiples of the amount risked), so a small and a large account compare fairly."""
from __future__ import annotations

import time
from collections import defaultdict

from . import config, db
from .data import market
from .symbols import resolve

MAX_LIVE = 20                   # open + pending practice trades per member
HOLD_DAYS = 30                  # an open trade with no stop/target hit is closed at the market after this
FILL_DAYS = 7                   # an unfilled limit / stop order is cancelled after this
TIMEFRAMES = ("M5", "M15", "H1", "H4", "D1")
CLOSED = ("won", "lost", "expired")
MIN_RANKED = 10                 # closed trades needed to appear on the practice leaderboard


class PracticeError(ValueError):
    pass


def _num(x, what: str, required: bool = True) -> float | None:
    if x in (None, ""):
        if required:
            raise PracticeError(f"Set the {what}.")
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        raise PracticeError(f"The {what} must be a number.")
    if v != v or v <= 0:
        raise PracticeError(f"The {what} must be a positive number.")
    return v


def _check_levels(d: int, entry: float, sl: float, tp: float, price: float, cost: float, wide: bool) -> float:
    if d > 0 and not (sl < entry < tp):
        raise PracticeError("For a BUY the stop loss goes below the entry and the take profit above it.")
    if d < 0 and not (tp < entry < sl):
        raise PracticeError("For a SELL the stop loss goes above the entry and the take profit below it.")
    far = 0.08 if wide else 0.03
    if abs(entry - price) / price > far:
        raise PracticeError(f"The entry is too far from the current price ({price:.5g}) - keep it within {far:.0%}.")
    risk = abs(entry - sl)
    if risk < 2 * cost:
        raise PracticeError("The stop loss is inside the spread - give the trade more room.")
    if risk / entry > (0.2 if wide else 0.06):
        raise PracticeError("The stop loss is unrealistically far from the entry.")
    rr = abs(tp - entry) / risk
    if not 0.3 <= rr <= 20:
        raise PracticeError(f"Reward-to-risk is {rr:.2f} - keep it between 0.3 and 20.")
    return round(rr, 2)


def _mine(uid: str, trade_id: int) -> dict:
    t = db.q1("SELECT t.*, a.source a_source, a.sl plan_sl FROM trades t LEFT JOIN analyses a ON a.id=t.analysis_id WHERE t.id=?",
              (trade_id,))
    if not t or t.get("user_id") != uid or t.get("a_source") != "manual":
        raise PracticeError("Trade not found.")
    return t


def _price(symbol: str) -> float:
    try:
        return market.last_price(symbol, max_age=5)
    except Exception:
        raise PracticeError("Couldn't get a live price for this market - try again in a moment.")


def _sigma_ref(uid: str, aid, symbol: str, d: int, entry: float | None) -> int | None:
    """The Sigma analysis this order copies, if it really does: same market, same side, same entry
    (market orders fill at today's price, so only the side is checked). Anything else counts as the member's own plan."""
    try:
        aid = int(aid)
    except (TypeError, ValueError):
        return None
    a = db.q1("SELECT * FROM analyses WHERE id=?", (aid,))
    if not a or a.get("source") in ("manual", "watch", "backtest") or a.get("symbol") != symbol or int(a.get("direction") or 0) != d:
        return None
    if a.get("user_id") not in (None, uid):
        return None
    if entry is not None and a.get("entry") and abs(float(a["entry"]) - entry) > abs(entry) * 1e-6:
        return None
    return aid


def set_watch(uid: str, trade_id: int, on: bool) -> dict:
    """Switches plan watch on or off for one running practice trade. Raises plans.PlanLimit if the plan doesn't cover it."""
    from . import planwatch, plans
    t = db.q1("SELECT t.*, a.source a_source FROM trades t JOIN analyses a ON a.id=t.analysis_id WHERE t.id=?", (trade_id,))
    from . import members
    owner = members.current() is None          # the owner counts as the platform: their analyses carry no user id
    mine_manual = t and t.get("a_source") == "manual" and t.get("user_id") == uid
    # the paper trade Sigma opened from your own analysis (the owner's analyses are kept without a user id)
    mine_analysis = t and t.get("a_source") == "chat" and (t.get("user_id") == uid or (t.get("user_id") is None and owner))
    if not (mine_manual or mine_analysis):
        raise PracticeError("Trade not found.")
    if mine_analysis:
        t["sigma_ref"] = t.get("sigma_ref") or t["analysis_id"]      # it IS Sigma's plan: Gold covers it
    if t["status"] not in ("open", "pending"):
        raise PracticeError("This trade has finished.")
    if on:
        msg = planwatch.why_not(plans.current(), bool(t.get("sigma_ref")))
        if msg:
            raise plans.PlanLimit(msg, planwatch.need(plans.current(), bool(t.get("sigma_ref"))))
    db.execute("UPDATE trades SET watch=? WHERE id=?", (int(bool(on)), trade_id))
    return {"id": trade_id, "watch": bool(on), "from_sigma": bool(t.get("sigma_ref"))}


def place(uid: str, data: dict) -> dict:
    """Opens a practice trade. Market orders fill at the live price now; limit / stop orders wait for it."""
    from .engine import cost_in_price, is_closed_now
    from . import account
    if not uid:
        raise PracticeError("Sign in to place practice trades.")
    sym = str(data.get("symbol") or "").strip()
    if not sym or len(sym) > 24:
        raise PracticeError("Choose a market.")
    try:
        inst = resolve(sym)
    except Exception:
        raise PracticeError("Unknown market.")
    side = str(data.get("side") or data.get("direction") or "").upper()
    if side not in ("BUY", "SELL"):
        raise PracticeError("Choose BUY or SELL.")
    d = 1 if side == "BUY" else -1
    kind = str(data.get("kind") or "market").lower()
    if kind not in ("market", "limit", "stop"):
        raise PracticeError("Order type must be market, limit or stop.")
    tf = str(data.get("timeframe") or "H1").upper()
    if tf not in TIMEFRAMES:
        tf = "H1"
    live = db.q1("SELECT COUNT(*) n FROM trades t JOIN analyses a ON a.id=t.analysis_id WHERE t.user_id=? "
                 "AND a.source='manual' AND t.status IN ('open','pending')", (uid,))
    if live and live["n"] >= MAX_LIVE:
        raise PracticeError(f"You have {MAX_LIVE} practice trades running - close one first.")
    if is_closed_now(inst.name):
        raise PracticeError(f"{inst.name} is closed right now - place it when the market opens.")
    price = _price(inst.name)
    sl, tp = _num(data.get("sl"), "stop loss"), _num(data.get("tp"), "take profit")
    if kind == "market":
        entry, status, fill_by, order = price, "open", None, side
    else:
        entry = _num(data.get("entry"), "entry price")
        if kind == "limit" and (entry - price) * d >= 0:
            raise PracticeError(f"A {side} LIMIT must be {'below' if d > 0 else 'above'} the current price ({price:.5g}).")
        if kind == "stop" and (entry - price) * d <= 0:
            raise PracticeError(f"A {side} STOP must be {'above' if d > 0 else 'below'} the current price ({price:.5g}).")
        status, fill_by, order = "pending", time.time() + FILL_DAYS * 86400, f"{side} {kind.upper()}"
    wide = inst.asset_class in ("crypto", "synthetic", "stock", "index")
    rr = _check_levels(d, entry, sl, tp, price, cost_in_price(inst, price), wide)
    note = str(data.get("note") or "").strip()[:280] or None
    sigma_ref = _sigma_ref(uid, data.get("sigma_analysis"), inst.name, d, entry if kind != "market" else None)
    watch = 0
    if data.get("watch"):
        from . import planwatch, plans
        watch = int(planwatch.need(plans.current(), bool(sigma_ref)) is None)
    now = time.time()
    s = account.settings()
    bal = account.balance()
    risk_amount = round(bal * s["risk_pct"] / 100, 2)
    risk = abs(entry - sl)
    aid = db.insert("analyses", {"created_at": now, "symbol": inst.name, "timeframe": tf, "source": "manual",
                                 "price": price, "direction": d, "entry": entry, "sl": sl, "tp": tp, "is_signal": 0})
    row = {"user_id": uid, "analysis_id": aid, "symbol": inst.name, "timeframe": tf, "source": "practice",
           "origin": "user", "direction": d, "entry": entry, "sl": sl, "tp": tp, "opened_at": now,
           "expires_at": (fill_by or now) + HOLD_DAYS * 86400, "status": status, "order_type": order,
           "fill_by": fill_by, "demo": 1, "risk_amount": risk_amount,
           "units": round(risk_amount / risk, 6) if risk else None, "note": note,
           "watch": watch, "sigma_ref": sigma_ref}
    row["id"] = db.insert("trades", row)
    return {**row, "rr": rr, "price": price}


def _mine_or_analysis(uid: str, trade_id: int) -> dict:
    """A practice trade of yours, or the paper trade Sigma opened from your own analysis."""
    from . import members
    t = db.q1("SELECT t.*, a.source a_source, a.sl plan_sl FROM trades t LEFT JOIN analyses a ON a.id=t.analysis_id WHERE t.id=?",
              (trade_id,))
    if t and t.get("a_source") == "chat" and t.get("origin") == "robot" and (
            t.get("user_id") == uid or (t.get("user_id") is None and members.current() is None)):
        return t
    return _mine(uid, trade_id)


def close(uid: str, trade_id: int) -> dict:
    """Closes an open practice trade at the live price (spread charged), or cancels a pending order.
    Also closes the paper trade Sigma opened from your own analysis: it is marked 'closed' (not won or
    lost), so a hand-closed trade never teaches the robot or counts on its scorecard."""
    t = _mine_or_analysis(uid, trade_id)
    analysis = t.get("a_source") == "chat"
    now = time.time()
    if t["status"] == "pending":
        upd = {"status": "cancelled", "closed_at": now}
        db.update("trades", trade_id, upd)
        return {**t, **upd}
    if t["status"] != "open":
        raise PracticeError("This trade is already closed.")
    px = _price(t["symbol"])
    r = result_r(t, px)
    upd = {"status": "closed" if analysis else ("won" if r > 0 else "lost"), "exit_price": px, "r_multiple": r,
           "closed_at": now, "lesson": f"Closed by hand at {px:.5g}."}
    db.update("trades", trade_id, upd)
    return {**t, **upd}


def modify(uid: str, trade_id: int, sl=None, tp=None) -> dict:
    """Moves the stop or target of a running trade. The R result stays measured against the ORIGINAL risk,
    so moving the stop can't inflate the record."""
    t = _mine(uid, trade_id)
    if t["status"] not in ("open", "pending"):
        raise PracticeError("Only running trades can be changed.")
    nsl, ntp = _num(sl, "stop loss", False), _num(tp, "take profit", False)
    upd = {}
    d = t["direction"]
    if t["status"] == "open":
        px = _price(t["symbol"])
        if nsl is not None:
            if (px - nsl) * d <= 0:
                raise PracticeError(f"The stop must stay {'below' if d > 0 else 'above'} the current price ({px:.5g}).")
            upd["sl"] = nsl
        if ntp is not None:
            if (ntp - px) * d <= 0:
                raise PracticeError(f"The target must stay {'above' if d > 0 else 'below'} the current price ({px:.5g}).")
            upd["tp"] = ntp
    else:   # pending: the levels are still a plan
        if nsl is not None:
            if (t["entry"] - nsl) * d <= 0:
                raise PracticeError("The stop loss is on the wrong side of the entry.")
            upd["sl"] = nsl
        if ntp is not None:
            if (ntp - t["entry"]) * d <= 0:
                raise PracticeError("The take profit is on the wrong side of the entry.")
            upd["tp"] = ntp
    if not upd:
        raise PracticeError("Nothing to change.")
    if t["status"] == "pending":     # still a plan: the risk is measured from the new levels
        db.update("analyses", t["analysis_id"], {k: v for k, v in upd.items()})
    db.update("trades", trade_id, upd)
    return {**t, **upd}


# ------------------------------------------------------------------------------------- monitor
def monitor_once() -> int:
    """Fills pending practice orders when real prices reach them and closes open ones at their stop or
    target (stop first if both are inside one candle), or at the market after HOLD_DAYS. Returns closes."""
    from . import paper
    now = time.time()
    rows = db.q("SELECT t.*, a.sl plan_sl FROM trades t JOIN analyses a ON a.id=t.analysis_id "
                "WHERE t.source='practice' AND t.status IN ('pending','open')")
    closed = 0
    for t in rows:
        try:
            closed += _step(t, now, paper)
        except Exception as e:
            import logging
            logging.getLogger("sigma.practice").warning("practice %s: %s", t["id"], e)
    return closed


def _bars(symbol: str, since: float, now: float):
    age = now - since
    tf = "M1" if age < 3 * 86400 else ("M5" if age < 15 * 86400 else "M15")
    from .symbols import tf_seconds
    n = min(int(age / tf_seconds(tf)) + 3, 5000)
    bars = market.candles(symbol, tf, max(n, 5))
    ts = bars.index.map(lambda x: x.timestamp())
    return bars[ts + tf_seconds(tf) > since]


def _step(t: dict, now: float, paper) -> int:
    d = t["direction"]
    if t["status"] == "pending":
        bars = _bars(t["symbol"], t["opened_at"], now)
        bars = bars[bars.index.map(lambda x: x.timestamp()) < (t["fill_by"] or now)]
        kind = "STOP" if "STOP" in (t["order_type"] or "") else "LIMIT"
        hit = paper.fill_index(d, kind, t["entry"], bars) if len(bars) else None
        if hit:
            i, px = hit
            ft = bars.index[i].timestamp()
            upd = {"status": "open", "entry": px, "opened_at": ft, "expires_at": ft + HOLD_DAYS * 86400}
            db.update("trades", t["id"], upd)
            t = {**t, **upd}
        elif now >= (t["fill_by"] or now + 1):
            db.update("trades", t["id"], {"status": "cancelled", "closed_at": now})
            return 0
        else:
            return 0
    bars = _bars(t["symbol"], t["opened_at"], now)
    for ts, b in bars.iterrows():
        x = ts.timestamp()
        if x >= t["expires_at"]:
            break
        hi, lo = float(b["high"]), float(b["low"])
        hit_sl = lo <= t["sl"] if d > 0 else hi >= t["sl"]
        # in the candle the trade opened in we can't know whether the high came before or after the fill,
        # so only the stop counts there (conservative) - the target needs a later candle
        hit_tp = (hi >= t["tp"] if d > 0 else lo <= t["tp"]) and x > t["opened_at"]
        if hit_sl or hit_tp:
            px = t["sl"] if hit_sl else t["tp"]
            r = result_r(t, px)
            db.update("trades", t["id"], {"status": "won" if r > 0 else "lost", "exit_price": px,
                                          "r_multiple": r, "closed_at": x})
            return 1
    if now >= t["expires_at"] and len(bars):
        px = float(bars["close"].iloc[-1])
        db.update("trades", t["id"], {"status": "expired", "exit_price": px, "r_multiple": result_r(t, px),
                                      "closed_at": now})
        return 1
    return 0


# ------------------------------------------------------------------------------------- the record
def _rows(uid: str, since: float | None = None) -> list[dict]:
    sql = ("SELECT t.*, a.entry plan_entry, a.sl plan_sl FROM trades t JOIN analyses a ON a.id=t.analysis_id "
           "WHERE t.user_id=? AND a.source='manual' AND t.status IN ('won','lost','expired') "
           "AND t.r_multiple IS NOT NULL")
    args: list = [uid]
    if since:
        sql += " AND t.closed_at>?"
        args.append(since)
    return db.q(sql + " ORDER BY t.closed_at", args)


def risk_of(t: dict) -> float:
    """The risk the member took when the trade filled: entry to the ORIGINAL stop. Moving the stop
    later (to breakeven, into profit, or further away) never changes what 1R means for this trade."""
    plan = t.get("plan_sl")
    return abs(t["entry"] - (plan if plan else t["sl"])) or 1e-12


def result_r(t: dict, exit_price: float) -> float:
    from .engine import cost_in_price
    risk = risk_of(t)
    cost_r = cost_in_price(resolve(t["symbol"]), t["entry"]) / risk
    return round(t["direction"] * (exit_price - t["entry"]) / risk - cost_r, 3)


def graded_r(t: dict) -> float:
    return t.get("r_multiple") or 0.0


def stats(rows: list[dict]) -> dict:
    rs = [round(graded_r(t), 3) for t in rows]
    n = len(rs)
    if not n:
        return {"trades": 0, "wins": 0, "win_rate": None, "total_r": 0.0, "avg_r": None, "profit_factor": None,
                "max_drawdown_r": 0.0, "best_r": None, "worst_r": None, "best_streak": 0, "current_streak": 0,
                "since": None, "monthly": {}, "top_symbols": []}
    wins = [r for r in rs if r > 0]
    loss = -sum(r for r in rs if r < 0)
    peak = cum = dd = 0.0
    best = cur = 0
    for r in rs:
        cum += r
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
        cur = cur + 1 if r > 0 else 0
        best = max(best, cur)
    monthly: dict[str, float] = defaultdict(float)
    sym: dict[str, int] = defaultdict(int)
    for t, r in zip(rows, rs):
        monthly[time.strftime("%Y-%m", time.gmtime(t["closed_at"]))] += r
        sym[t["symbol"]] += 1
    return {"trades": n, "wins": len(wins), "win_rate": round(len(wins) / n, 3), "total_r": round(sum(rs), 2),
            "avg_r": round(sum(rs) / n, 2), "profit_factor": round(sum(wins) / loss, 2) if loss else None,
            "max_drawdown_r": round(dd, 2), "best_r": round(max(rs), 2), "worst_r": round(min(rs), 2),
            "best_streak": best, "current_streak": cur, "since": rows[0]["opened_at"],
            "monthly": {k: round(v, 2) for k, v in sorted(monthly.items())},
            "top_symbols": [s for s, _ in sorted(sym.items(), key=lambda x: -x[1])[:5]]}


def is_public(uid: str) -> bool:
    return not db.kv_get(f"practice_hidden:{uid}")


def set_public(uid: str, public: bool) -> None:
    db.kv_set(f"practice_hidden:{uid}", 0 if public else 1)


def record(uid: str) -> dict:
    rows = _rows(uid)
    return {**stats(rows), "last_30d": stats([r for r in rows if r["closed_at"] > time.time() - 30 * 86400]),
            "public": is_public(uid)}


def session_of(ts: float) -> str:
    """The trading session a trade opened in (UTC hours, the usual forex split)."""
    h = time.gmtime(ts).tm_hour
    if 7 <= h < 12:
        return "London"
    if 12 <= h < 16:
        return "London + New York"
    if 16 <= h < 21:
        return "New York"
    return "Asia / off-hours"


def breakdown(uid: str, full: bool = True) -> dict:
    """Where the member's results come from: by market, session, order type, side, and Sigma's plans vs their own.
    Only groups with at least 2 closed trades are shown; 'note' points out the clearest strength and weakness."""
    rows = _rows(uid)
    if not rows:
        return {"groups": {}, "notes": [], "locked": not full}
    keys = {"market": lambda t: t["symbol"], "session": lambda t: session_of(t["opened_at"]),
            "order": lambda t: (t.get("order_type") or "MARKET").split(" ")[-1].replace("BUY", "MARKET").replace("SELL", "MARKET").title(),
            "side": lambda t: "Buy" if t["direction"] > 0 else "Sell",
            "plan": lambda t: "Sigma's analyses" if t.get("sigma_ref") else "Your own plans"}
    out = {}
    for name, key in keys.items():
        g: dict[str, list] = {}
        for t in rows:
            g.setdefault(key(t), []).append(t)
        lines = []
        for k, ts in g.items():
            if len(ts) < 2:
                continue
            st = stats(ts)
            lines.append({"name": k, "trades": st["trades"], "win_rate": st["win_rate"], "avg_r": st["avg_r"], "total_r": st["total_r"]})
        out[name] = sorted(lines, key=lambda x: -x["trades"])
    notes = []
    flat = [(name, l) for name, ls in out.items() for l in ls if l["trades"] >= 5 and name != "plan"]
    if flat:
        best = max(flat, key=lambda x: x[1]["avg_r"])
        worst = min(flat, key=lambda x: x[1]["avg_r"])
        if best[1]["avg_r"] > 0:
            notes.append(f"Strongest: {best[1]['name']} - {best[1]['trades']} trades averaging {best[1]['avg_r']:+.2f}R.")
        if worst[1]["avg_r"] < 0 and worst is not best:
            notes.append(f"Weakest: {worst[1]['name']} - {worst[1]['trades']} trades averaging {worst[1]['avg_r']:+.2f}R. "
                         "Worth reviewing what those trades had in common.")
    if not full:                       # Free: by market only; the rest is part of Gold
        return {"groups": {"market": out["market"]}, "notes": [], "locked": True}
    return {"groups": out, "notes": notes, "locked": False}


def _full_breakdown() -> bool:
    from . import plans
    return plans.rank(plans.current()) >= plans.rank("gold")


def reflect(uid: str, trade_id: int, text: str) -> dict:
    """The member's own lesson from a finished trade (shown in their history; private)."""
    t = db.q1("SELECT t.*, a.source a_source FROM trades t JOIN analyses a ON a.id=t.analysis_id WHERE t.id=?", (trade_id,))
    from . import members
    owner = members.current() is None          # the owner counts as the platform: their analyses carry no user id
    mine_manual = t and t.get("a_source") == "manual" and t.get("user_id") == uid
    # the paper trade Sigma opened from your own analysis (the owner's analyses are kept without a user id)
    mine_analysis = t and t.get("a_source") == "chat" and (t.get("user_id") == uid or (t.get("user_id") is None and owner))
    if not (mine_manual or mine_analysis):
        raise PracticeError("Trade not found.")
    if mine_analysis:
        t["sigma_ref"] = t.get("sigma_ref") or t["analysis_id"]      # it IS Sigma's plan: Gold covers it
    if t["status"] in ("open", "pending"):
        raise PracticeError("Add what you learned once the trade has finished.")
    text = str(text or "").strip()[:500] or None
    db.execute("UPDATE trades SET reflection=? WHERE id=?", (text, trade_id))
    return {"id": trade_id, "reflection": text}


def public(uid: str) -> dict | None:
    """What other members see on the profile (nothing if hidden or empty)."""
    if not is_public(uid):
        return None
    r = record(uid)
    return r if r["trades"] else None


def mine(uid: str) -> dict:
    """The member's practice trades: running ones and the latest closed, plus their record."""
    rows = db.q("SELECT t.*, a.sl plan_sl FROM trades t JOIN analyses a ON a.id=t.analysis_id "
                "WHERE t.user_id=? AND a.source='manual' ORDER BY t.opened_at DESC LIMIT 100", (uid,))
    from . import planwatch
    warn = planwatch.notes([t["id"] for t in rows if t["status"] in ("open", "pending")])
    for t in rows:
        t["watching"], t["from_sigma"] = bool(t.get("watch")), bool(t.get("sigma_ref"))
        if t["id"] in warn:
            t["warnings"] = [{"reason": r.split(":")[0], "kind": (planwatch.TEXT[r.split(":")[0]][0] or ("cancel" if t["status"] == "pending" else "close"))}
                          for r in warn[t["id"]]]
    return {"running": [t for t in rows if t["status"] in ("open", "pending")],
            "closed": [t for t in rows if t["status"] not in ("open", "pending")][:50],
            "record": record(uid), "breakdown": breakdown(uid, _full_breakdown()), "max_live": MAX_LIVE}


def leaderboard(days: int = 30, min_trades: int = MIN_RANKED) -> list[dict]:
    from . import ideas
    since = time.time() - days * 86400
    rows = db.q("SELECT t.*, a.sl plan_sl FROM trades t JOIN analyses a ON a.id=t.analysis_id "
                "WHERE a.source='manual' AND t.user_id IS NOT NULL AND t.status IN ('won','lost','expired') "
                "AND t.r_multiple IS NOT NULL AND t.closed_at>? ORDER BY t.closed_at", (since,))
    by: dict[str, list] = defaultdict(list)
    for r in rows:
        by[r["user_id"]].append(r)
    board = [{"user_id": u, **{k: v for k, v in stats(rs).items() if k not in ("monthly", "top_symbols")}}
             for u, rs in by.items() if len(rs) >= min_trades and is_public(u)]
    board.sort(key=lambda s: (s["total_r"], s["win_rate"] or 0), reverse=True)
    board = board[:50]
    people = ideas.profiles(b["user_id"] for b in board)
    for i, b in enumerate(board, 1):
        p = people.get(b["user_id"]) or {}
        b.update(rank=i, plan=p.get("plan") or "free", username=p.get("username") or "trader",
                 display_name=p.get("display_name"), avatar_url=p.get("avatar_url"), country=p.get("country"),
                 is_verified=bool(p.get("is_verified")))
    return board
