"""Weekend Review: open on Saturdays and Sundays only (in the app's display time zone).

Three parts:
- Market recap (everyone): how each big market's week went - range, change, levels broken - plus Sigma's
  signals that week and a grade of last weekend's plan.
- Next week's plan (everyone sees the levels; Gold/Platinum see all markets): trend, Sigma's read, last
  week's high/low/close, weekly pivots and if-then scenarios. Built once per weekend and shared.
- Your week (Gold/Platinum): your practice trades and graded ideas - stats, by session/market/side, your
  notes, against your previous 4 weeks - with one short AI write-up and two rules for next week. Made once
  per member per weekend and saved, so it can't be regenerated over and over.

On weekdays everything is locked (the API returns only when it opens)."""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import config, db

log = logging.getLogger("sigma.weekend")

MARKETS = ["XAUUSD", "EURUSD", "GBPUSD", "USDJPY", "GBPJPY", "EURJPY", "BTCUSD"]
FREE_PLAN_MARKETS = 2          # free members see the plan for the first two markets (gold and EURUSD)


class Locked(Exception):
    pass


def _tz():
    try:
        return ZoneInfo(config.DISPLAY_TZ or "UTC")
    except Exception:
        return ZoneInfo("UTC")


def is_open(now: float | None = None) -> bool:
    return datetime.fromtimestamp(now or time.time(), _tz()).weekday() >= 5      # Saturday 5, Sunday 6


def window(now: float | None = None) -> dict:
    """The week under review (Monday 00:00 to Saturday 00:00, UTC) and when the review opens / closes."""
    now = now or time.time()
    local = datetime.fromtimestamp(now, _tz())
    if local.weekday() >= 5:                                      # this weekend
        sat = (local - timedelta(days=local.weekday() - 5)).replace(hour=0, minute=0, second=0, microsecond=0)
    else:                                                         # weekday: the coming Saturday
        sat = (local + timedelta(days=5 - local.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    opens, closes = sat.timestamp(), (sat + timedelta(days=2)).timestamp()
    mon = sat.date() - timedelta(days=5)                              # the Monday of the week just ended (local calendar)
    start = datetime(mon.year, mon.month, mon.day, tzinfo=ZoneInfo("UTC")).timestamp()
    return {"week": time.strftime("%G-W%V", time.gmtime(start)), "start": start, "end": start + 5 * 86400,
            "opens_at": opens, "closes_at": closes, "open": local.weekday() >= 5}


def _pip(sym: str, price: float) -> float | None:
    return 0.01 if "JPY" in sym else (0.0001 if price < 20 else None)


def _dist(sym: str, x: float, ref: float) -> str:
    p = _pip(sym, ref)
    return f"{x / p:.0f} pips" if p else f"{x / ref * 100:.1f}%"


def _pivots(h: float, l: float, c: float) -> dict:
    p = (h + l + c) / 3
    return {"P": p, "R1": 2 * p - l, "S1": 2 * p - h, "R2": p + (h - l), "S2": p - (h - l)}


# ------------------------------------------------------------------ market recap + shared plan (built once a weekend)
def _market_week(sym: str) -> dict | None:
    from .data import market
    w = market.candles(sym, "W1", 12)
    if w is None or len(w) < 3:
        return None
    last, prev = w.iloc[-1], w.iloc[-2]
    ranges = (w["high"] - w["low"]).iloc[-9:-1]
    rng = float(last.high - last.low)
    avg = float(ranges.mean()) if len(ranges) else rng
    sma10 = float(w["close"].iloc[-10:].mean())
    o, c = float(last.open), float(last.close)
    return {"symbol": sym, "week_start": int(w.index[-1].timestamp()), "open": o, "high": float(last.high), "low": float(last.low), "close": c,
            "change_pct": (c - o) / o * 100, "change": _dist(sym, abs(c - o), o) if c != o else "flat", "up": c >= o,
            "range": _dist(sym, rng, o), "range_vs_avg": rng / avg if avg else 1.0,
            "broke_high": float(last.high) > float(prev.high), "broke_low": float(last.low) < float(prev.low),
            "prev_high": float(prev.high), "prev_low": float(prev.low),
            "trend": "up" if c > sma10 * 1.002 else "down" if c < sma10 * 0.998 else "flat", "sma10": sma10}


def _recap_line(m: dict) -> str:
    move = f"{'up' if m['up'] else 'down'} {m['change']} ({m['change_pct']:+.2f}%)"
    size = "a big week" if m["range_vs_avg"] >= 1.3 else "a quiet week" if m["range_vs_avg"] <= 0.7 else "a normal-sized week"
    broke = ("broke both last week's high and low" if m["broke_high"] and m["broke_low"] else
             "broke above the previous week's high" if m["broke_high"] else
             "broke below the previous week's low" if m["broke_low"] else "stayed inside the previous week's range")
    return f"Closed {move}; range {m['range']} - {size}. It {broke}."


def _sigma_read(sym: str) -> dict:
    """Sigma's daily-chart read, without journaling or opening a paper trade (doesn't touch the scorecard)."""
    from . import engine
    try:
        r = engine.analyze(sym, "D1", source="weekend", journal=False, open_trade=False)
    except Exception as e:
        log.warning("weekend read %s failed: %s", sym, e)
        return {"view": "unavailable"}
    d, p = str(r.get("direction") or "").upper(), r.get("probability")
    edge = p is not None and p >= 0.5 and (r.get("expected_r") or 0) > 0
    side = "buy" if d.startswith(("LONG", "BUY")) else "sell" if d.startswith(("SHORT", "SELL")) else None
    return {"view": (side if edge and side else "no clear edge"), "side": side, "p": p}


def _plan_for(m: dict) -> dict:
    sym, lv = m["symbol"], _pivots(m["high"], m["low"], m["close"])
    read = _sigma_read(sym)
    up_lvl, dn_lvl = lv["R1"], lv["S1"]
    above = sorted((v, n) for n, v in (("R2", lv["R2"]), ("last week's high", m["high"])) if v > up_lvl)
    below = sorted(((v, n) for n, v in (("S2", lv["S2"]), ("last week's low", m["low"])) if v < dn_lvl), reverse=True)
    nxt = lambda xs: ", then ".join(f"{n} {_fmt(sym, v)}" for v, n in xs) or "no nearby level - trail your stop"
    scen = [f"Above {_fmt(sym, up_lvl)} (R1): buyers in control - next: {nxt(above)}.",
            f"Below {_fmt(sym, dn_lvl)} (S1): sellers in control - next: {nxt(below)}.",
            f"Between them: likely a range around the pivot {_fmt(sym, lv['P'])} - wait for a break and a retest."]
    bias = "bullish" if read["view"] == "buy" else "bearish" if read["view"] == "sell" else "neutral"
    return {"symbol": sym, "trend": m["trend"], "bias": bias, "sigma": read,
            "levels": {"last_high": m["high"], "last_low": m["low"], "last_close": m["close"], **lv}, "scenarios": scen}


def _fmt(sym: str, v: float) -> str:
    return f"{v:.2f}" if "JPY" in sym or v >= 20 else f"{v:.5f}"


def _grade(prev_plan: dict | None, weeks: dict) -> list[dict]:
    """Grade last weekend's plan: bias vs how the week actually closed, and whether R1 / S1 were reached."""
    out = []
    for p in (prev_plan or {}).get("markets", []):
        m = weeks.get(p["symbol"])
        if not m:
            continue
        lv = p["levels"]
        hit_r1, hit_s1 = m["high"] >= lv["R1"], m["low"] <= lv["S1"]
        if p["bias"] == "neutral":
            verdict = "no call"
        else:
            verdict = "right" if (p["bias"] == "bullish") == m["up"] else "wrong"
        out.append({"symbol": p["symbol"], "bias": p["bias"], "verdict": verdict, "hit_r1": hit_r1, "hit_s1": hit_s1})
    return out


def _signals(win: dict) -> dict:
    from . import learning, scorecard
    rows = [r for r in scorecard._rows(win["start"]) if r["closed_at"] < win["end"] + 2 * 86400]
    s = learning.summarize([r["r_multiple"] for r in rows]) if rows else {"trades": 0}
    return {"trades": s.get("trades", 0), "win_rate": s.get("win_rate"), "total_r": s.get("total_r"),
            "best": max((r["r_multiple"] for r in rows), default=None)}


def _events(win: dict) -> list[dict]:
    """High-impact news for the coming week (the calendar switches to the new week on Sunday)."""
    from .data import news
    try:
        cal = news.calendar()
    except Exception:
        return []
    return [e for e in cal if e.get("impact") == "High" and e.get("time", 0) >= win["end"] + 86400][:20]


def market_report(now: float | None = None) -> dict:
    """Recap + next-week plan, shared by everyone. Built once per weekend (events refresh on Sunday)."""
    win = window(now)
    key = f"weekend_market:{win['week']}"
    cached = db.kv_get(key)
    if cached and cached.get("markets"):
        if not cached.get("events") and (now or time.time()) - cached.get("events_at", 0) > 3 * 3600:
            cached["events"] = _events(win); cached["events_at"] = now or time.time(); db.kv_set(key, cached)
        return cached
    weeks = {}
    for s in MARKETS:
        try:
            m = _market_week(s)
            if m:
                m["recap"] = _recap_line(m)
                weeks[s] = m
        except Exception as e:
            log.warning("weekend recap %s failed: %s", s, e)
    prev_week = time.strftime("%G-W%V", time.gmtime(win["start"] - 7 * 86400))
    rep = {"week": win["week"], "built_at": now or time.time(), "recap": list(weeks.values()),
           "graded": _grade(db.kv_get(f"weekend_market:{prev_week}"), weeks),
           "signals": _signals(win), "markets": [_plan_for(m) for m in weeks.values()],
           "events": _events(win), "events_at": now or time.time()}
    if rep["markets"]:
        db.kv_set(key, rep)
    return rep


# ------------------------------------------------------------------ your week (Gold / Platinum)
def _my_rows(uid: str, start: float, end: float) -> list[dict]:
    pr = db.q("SELECT t.symbol, t.direction, t.order_type, t.opened_at, t.closed_at, t.r_multiple, t.status, t.reflection "
              "FROM trades t JOIN analyses a ON a.id=t.analysis_id WHERE t.user_id=? AND a.source='manual' "
              "AND t.status IN ('won','lost','expired') AND t.r_multiple IS NOT NULL AND t.closed_at>=? AND t.closed_at<?",
              (uid, start, end))
    ids = db.q("SELECT symbol, direction, order_type, opened_at, closed_at, r_multiple, status, NULL reflection FROM ideas "
               "WHERE user_id=? AND status IN ('won','lost','expired') AND r_multiple IS NOT NULL AND closed_at>=? AND closed_at<? "
               "AND room_id IS NULL", (uid, start, end))
    return [{**r, "kind": "practice"} for r in pr] + [{**r, "kind": "idea"} for r in ids]


def _bare(sym: str) -> str:
    return str(sym or "").replace("frx", "").replace("cry", "").upper()


def my_stats(uid: str, win: dict) -> dict:
    from .practice import session_of
    end = win["end"] + 2 * 86400                                   # include anything closed over the weekend (crypto)
    rows = _my_rows(uid, win["start"], end)
    rs = [r["r_multiple"] for r in rows]

    def group(key):
        g: dict = {}
        for r in rows:
            g.setdefault(key(r), []).append(r["r_multiple"])
        return sorted([{"name": k, "trades": len(v), "wins": sum(1 for x in v if x > 0), "total_r": round(sum(v), 2)}
                       for k, v in g.items()], key=lambda x: -x["trades"])
    prev = []
    for k in range(1, 5):
        pr = _my_rows(uid, win["start"] - k * 7 * 86400, win["start"] - (k - 1) * 7 * 86400)
        prev.append({"trades": len(pr), "total_r": round(sum(r["r_multiple"] for r in pr), 2)})
    days: dict = {}
    for r in rows:
        days[time.strftime("%A", time.gmtime(r["opened_at"] or r["closed_at"]))] = days.get(time.strftime("%A", time.gmtime(r["opened_at"] or r["closed_at"])), 0) + 1
    best = max(rows, key=lambda r: r["r_multiple"], default=None)
    worst = min(rows, key=lambda r: r["r_multiple"], default=None)
    pick = lambda r: r and {"symbol": _bare(r["symbol"]), "side": "buy" if r["direction"] > 0 else "sell", "r": round(r["r_multiple"], 2), "kind": r["kind"]}
    return {"trades": len(rows), "wins": sum(1 for x in rs if x > 0), "losses": sum(1 for x in rs if x <= 0),
            "win_rate": (sum(1 for x in rs if x > 0) / len(rs)) if rs else None, "total_r": round(sum(rs), 2), "avg_r": round(sum(rs) / len(rs), 2) if rs else None,
            "best": pick(best), "worst": pick(worst),
            "by_market": group(lambda r: _bare(r["symbol"])),
            "by_session": group(lambda r: session_of(r["opened_at"] or r["closed_at"])),
            "by_side": group(lambda r: "Buys" if r["direction"] > 0 else "Sells"),
            "busiest_day": max(days.items(), key=lambda x: x[1]) if days else None,
            "notes": [r["reflection"] for r in rows if r.get("reflection")][:6],
            "previous_weeks": prev}


def _write_up(st: dict, plan: dict) -> dict:
    """One short AI write-up from the facts (never invents numbers). Falls back to a plain summary."""
    facts = json.dumps({k: v for k, v in st.items() if k != "previous_weeks"} | {"previous_4_weeks": st["previous_weeks"]})
    focus = [m["symbol"] for m in plan.get("markets", [])]
    prompt = ("You are Sigma, a trading coach in the PipsTribe app. Here are the facts of one member's paper-trading week "
              "(R = multiples of the amount risked). Write JSON only, with keys: summary (2-3 sentences, plain words, "
              "use only these numbers), went_well (one sentence), work_on (one sentence), rules (exactly 2 short, concrete "
              "rules for next week, each under 15 words). Be honest and kind; never promise profits; no financial advice.\n"
              f"Facts: {facts}\nMarkets in next week's plan: {', '.join(focus)}")
    try:
        from .agent import _client
        resp = _client().messages.create(model=config.CLAUDE_MODEL, max_tokens=500, messages=[{"role": "user", "content": prompt}])
        txt = "".join(b.text for b in resp.content if b.type == "text").strip()
        txt = txt[txt.find("{"): txt.rfind("}") + 1]
        out = json.loads(txt)
        rules = [str(x)[:120] for x in (out.get("rules") or [])][:2]
        return {"summary": str(out.get("summary", ""))[:600], "went_well": str(out.get("went_well", ""))[:240],
                "work_on": str(out.get("work_on", ""))[:240], "rules": rules, "ai": True}
    except Exception as e:
        log.warning("weekend write-up failed: %s", e)
        wr = f"{st['win_rate'] * 100:.0f}%" if st["win_rate"] is not None else "-"
        return {"summary": f"You closed {st['trades']} trades this week: {st['wins']} wins, {st['losses']} losses "
                           f"(win rate {wr}), {st['total_r']:+.2f}R in total.", "went_well": "", "work_on": "", "rules": [], "ai": False}


def my_review(user: dict, now: float | None = None) -> dict:
    """The member's own week. Made once per weekend and saved; later visits return the saved copy."""
    win = window(now)
    uid = user["id"]
    saved = db.q1("SELECT body FROM weekend_reviews WHERE user_id=? AND week=?", (uid, win["week"]))
    if saved:
        return {**json.loads(saved["body"]), "saved": True}
    st = my_stats(uid, win)
    if st["trades"] == 0:
        # nothing to review yet - don't save, so trades closed later this weekend (crypto) still count
        return {"week": win["week"], "stats": st, "coach": None, "empty": True}
    rep = market_report(now)
    body = {"week": win["week"], "stats": st, "coach": _write_up(st, rep), "made_at": now or time.time()}
    db.execute("INSERT OR IGNORE INTO weekend_reviews (user_id, week, created_at, body) VALUES (?,?,?,?)",
               (uid, win["week"], now or time.time(), json.dumps(body)))
    return {**body, "saved": False}


# ------------------------------------------------------------------ what the API returns
def page(user: dict | None, now: float | None = None) -> dict:
    from . import plans
    win = window(now)
    base = {"open": win["open"], "week": win["week"], "opens_at": win["opens_at"], "closes_at": win["closes_at"],
            "week_start": win["start"]}
    if not win["open"]:
        return base                                                # locked on weekdays: nothing else
    plan = plans.effective(user) if user else "free"
    paid = plan in ("gold", "platinum")
    rep = market_report(now)
    markets = rep["markets"] if paid else rep["markets"][:FREE_PLAN_MARKETS]
    out = {**base, "plan": plan, "recap": rep["recap"], "graded": rep["graded"], "signals": rep["signals"],
           "markets": markets, "more_markets": 0 if paid else max(0, len(rep["markets"]) - FREE_PLAN_MARKETS),
           "events": rep["events"], "mine": None, "mine_locked": not paid}
    if paid and user and user.get("id"):                          # a review made earlier this weekend (never makes a new one)
        saved = db.q1("SELECT body FROM weekend_reviews WHERE user_id=? AND week=?", (user["id"], win["week"]))
        if saved:
            out["mine"] = {**json.loads(saved["body"]), "saved": True}
    return out


def mine(user: dict, now: float | None = None) -> dict:
    from . import plans
    if not is_open(now):
        raise Locked("The Weekend Review opens on Saturday.")
    if plans.effective(user) not in ("gold", "platinum"):
        raise PermissionError("Your personal weekly review is part of Gold and Platinum.")
    return my_review(user, now)


# ------------------------------------------------------------------ Saturday morning notification
def check(now: float | None = None) -> None:
    """Called from the monitor loop: on Saturday morning build the shared report once and tell everyone it's open."""
    now = now or time.time()
    local = datetime.fromtimestamp(now, _tz())
    if local.weekday() != 5 or local.hour < 7:
        return
    win = window(now)
    if db.kv_get("weekend_told") == win["week"]:
        return
    db.kv_set("weekend_told", win["week"])                         # mark first: never notify twice
    try:
        market_report(now)
    except Exception as e:
        log.warning("weekend report build failed: %s", e)
    from . import members, push
    for r in db.q("SELECT DISTINCT user_id FROM push_subs WHERE user_id IS NOT NULL"):
        try:
            with members.run_as({"id": r["user_id"], "owner": False}):
                push.notify("Your Weekend Review is open", "How last week went, and the plan for next week. Open until Sunday night.",
                            "/app/#weekend", tag=f"weekend-{win['week']}", kind="weekend")
        except Exception as e:
            log.debug("weekend notify %s: %s", r["user_id"], e)
