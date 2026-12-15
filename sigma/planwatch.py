"""Plan watch: Sigma keeps an eye on running trades and waiting orders and says when the price action has
turned against the plan - so the trader can consider closing the trade or cancelling the order.

Watched: members' practice trades (each member is told on their own devices and in their alerts) and Sigma's
own signals in the Setups feed (an update is posted to the feed for everyone who saw the signal).

Rules - each fires once per trade:
  waiting orders (limit / stop, not filled yet)
    stop_broken   price traded through the stop level before the order filled -> the setup is invalid
    ran_away      price ran >= 60% of the way to the target without filling, then gave back half of that move
                  -> a fill now would come from a reversal, not the planned pullback
    target_hit    price reached the target without filling -> the move already happened
  open trades
    giveback      the trade was >= 1R in profit (or 60% of the way to target) and has fallen back to <= +0.25R
                  -> momentum is reversing: consider closing or moving the stop to breakeven
    ema_break     after being >= 0.5R in profit, two candles in a row closed on the wrong side of the 20 EMA
                  -> short-term trend turning against the trade
  both
    read_flipped  a fresh Sigma read of the market (on a new candle) now points the other way with >= 58%
                  -> the plan has changed

Everything is worded as analysis: 'consider', never an instruction. Nothing is closed automatically."""
from __future__ import annotations

import logging
import time

from . import db
from .data import market

log = logging.getLogger("sigma.planwatch")

FLIP_P = 0.58                   # how sure a fresh opposite read must be
RAN_AWAY_REACH, RAN_AWAY_BACK = 0.6, 0.5
GIVEBACK_PEAK_R, GIVEBACK_LEFT_R = 1.0, 0.25
EMA_PEAK_R = 0.5
EVERY = 300                     # seconds between runs
MAX_READS = 6                   # fresh analyses per run (they fetch data)
_last_run = 0.0

TEXT = {
    "stop_broken": ("cancel", "price went through your stop level ({sl}) before the order filled - the setup is no longer valid"),
    "ran_away": ("cancel", "price moved most of the way to the target without filling and is now coming back - a fill now "
                 "would likely be into a reversal, not the planned pullback"),
    "target_hit": ("cancel", "price already reached the target area ({tp}) without filling - the move has happened"),
    "giveback": ("close", "the trade was up {peak:.1f}R and has given most of it back (now {now:+.1f}R) - momentum is "
                 "reversing; consider closing or moving the stop to breakeven"),
    "ema_break": ("close", "after being in profit, two {tf} candles closed on the wrong side of the 20 EMA - the short-term "
                  "trend is turning against the trade"),
    "news_soon": (None, "high-impact news in {mins} min: {ccy} {event} - spreads widen and price can jump through stops and "
                  "entries; consider closing, moving the stop or cancelling until it's out"),
    "read_flipped": (None, "Sigma's fresh read of {sym} {tf} now points the other way ({dir}, {p:.0%}) - the plan has changed"),
}


# ------------------------------------------------------------------------------------------- the rules
def _ema(xs: list[float], n: int = 20) -> list[float | None]:
    out: list[float | None] = [None] * len(xs)
    if len(xs) < n:
        return out
    e = sum(xs[:n]) / n
    out[n - 1] = e
    a = 2 / (n + 1)
    for i in range(n, len(xs)):
        e = a * xs[i] + (1 - a) * e
        out[i] = e
    return out


def check(t: dict, bars, tf_closes: list[float] | None = None, fresh: dict | None = None) -> list[str]:
    """Which rules a trade breaks now. `bars`: candles since the order was placed (high/low/close);
    `tf_closes`: recent closed candles on the trade's own timeframe; `fresh`: a new Sigma read of the market."""
    d, entry, sl, tp = t["direction"], t["entry"], t["sl"], t["tp"]
    out: list[str] = []
    if bars is not None and len(bars):
        hi, lo, last = bars["high"].max(), bars["low"].min(), float(bars["close"].iloc[-1])
        if t["status"] == "pending":
            p0 = t.get("placed_price") or entry
            if (d > 0 and lo <= sl) or (d < 0 and hi >= sl):
                out.append("stop_broken")
            elif (d > 0 and hi >= tp) or (d < 0 and lo <= tp):
                out.append("target_hit")
            else:
                reach = abs(tp - p0)
                fav = (hi - p0) if d > 0 else (p0 - lo)
                now = d * (last - p0)
                if reach > 0 and fav >= RAN_AWAY_REACH * reach and fav - now >= RAN_AWAY_BACK * fav:
                    out.append("ran_away")
        elif t["status"] == "open":
            risk = abs(entry - (t.get("plan_sl") or sl)) or 1e-12
            peak = ((hi - entry) if d > 0 else (entry - lo)) / risk
            now = d * (last - entry) / risk
            to_tp = abs(tp - entry) / risk
            if (peak >= GIVEBACK_PEAK_R or (to_tp and peak >= 0.6 * to_tp)) and now <= GIVEBACK_LEFT_R:
                out.append("giveback")
            if peak >= EMA_PEAK_R and tf_closes and len(tf_closes) >= 22:
                e = _ema(tf_closes)
                c1, c2, e1, e2 = tf_closes[-1], tf_closes[-2], e[-1], e[-2]
                if (d > 0 and c1 < e1 and c2 < e2) or (d < 0 and c1 > e1 and c2 > e2):
                    out.append("ema_break")
    if fresh and fresh.get("direction") and fresh["direction"] != d and (fresh.get("p") or 0) >= FLIP_P:
        out.append("read_flipped")
    return out


def message(t: dict, reason: str, fresh: dict | None = None, peak: float = 0, now: float = 0) -> tuple[str, str]:
    kind, text = TEXT[reason.split(":")[0]]
    if kind is None:
        kind = "cancel" if t["status"] == "pending" else "close"
    order = t.get("order_type") or ("BUY" if t["direction"] > 0 else "SELL")
    p = (fresh or {}).get("p") or 0
    ev = (fresh or {}).get("event") or {}
    body = text.format(sl=t["sl"], tp=t["tp"], tf=t.get("timeframe") or "", sym=t["symbol"], peak=peak, now=now,
                       dir="BUY" if (fresh or {}).get("direction", 0) > 0 else "SELL", p=p,
                       mins=max(0, int(ev.get("minutes") or 0)), ccy=ev.get("currency", ""), event=ev.get("title", ""))
    what = "cancelling the order" if kind == "cancel" else "closing the trade"
    title = f"Plan watch: {t['symbol']} {order} - consider {what}"
    return title, (body[0].upper() + body[1:] + ". Analysis, not advice - your decision.")


# ------------------------------------------------------------------------------------------- running it
def _bars(t: dict, now: float):
    from .practice import _bars as pbars
    since = t["placed_at"] if t["status"] == "pending" else t["opened_at"]
    try:
        return pbars(t["symbol"], since, now)
    except Exception as e:
        log.debug("bars %s: %s", t["symbol"], e)
        return None


def _seen(tid: int) -> list[str]:
    return db.kv_get(f"planwatch:{tid}") or []


def _read(symbol: str, tf: str, budget: list[int]) -> dict | None:
    """Sigma's fresh read of a market, once per new closed candle (cached)."""
    from . import engine
    key = f"planwatch:read:{symbol}:{tf}"
    c = db.kv_get(key)
    try:
        bar = float(market.closed_candles(symbol, tf, 3).index[-1].timestamp())
    except Exception:
        return c
    if c and c.get("bar") == bar:
        return c
    if budget[0] <= 0:
        return None
    budget[0] -= 1
    try:
        r = engine.analyze(symbol, tf, source="watch", journal=False, open_trade=False)
        c = {"bar": bar, "direction": r["direction"], "p": float(r.get("probability") or 0)}
        db.kv_set(key, c)
        return c
    except Exception as e:
        log.warning("plan watch read %s %s: %s", symbol, tf, e)
        return None


def need(plan: str, from_sigma: bool) -> str | None:
    """Which plan a member needs to have a trade watched, or None if theirs already covers it.
    Free: none. Gold: trades copied from a Sigma analysis. Platinum: those and their own trade plans."""
    if plan == "platinum":
        return None
    if plan == "gold":
        return None if from_sigma else "platinum"
    return "gold" if from_sigma else "platinum"


def why_not(plan: str, from_sigma: bool) -> str | None:
    n = need(plan, from_sigma)
    if n is None:
        return None
    if n == "gold":
        return "Plan watch is part of Gold and Platinum - Sigma keeps an eye on the trade and tells you if the price action turns."
    if plan == "gold":
        return ("On Gold, plan watch covers trades you copied from Sigma's analyses. Watching your own trade plans is part of Platinum.")
    return ("Plan watch is part of Gold (for trades from Sigma's analyses) and Platinum (for those and your own trade plans).")


def _allowed(rows: list[dict]) -> list[dict]:
    """Drops practice trades whose owner's plan no longer covers the watch (and switches it off)."""
    from . import ideas, plans
    mine = lambda t: t["source"] == "practice" or (t.get("a_source") == "chat" and t.get("watch"))
    uids = [t["user_id"] for t in rows if mine(t) and t.get("user_id")]
    profs = ideas.profiles(uids) if uids else {}
    out = []
    for t in rows:
        p = profs.get(t.get("user_id")) if mine(t) else None
        from_sigma = bool(t.get("sigma_ref")) or t.get("a_source") == "chat"
        if p is not None and need(plans.effective({"plan": p.get("plan"), "role": p.get("role")}), from_sigma):
            db.execute("UPDATE trades SET watch = 0 WHERE id = ?", (t["id"],))
            continue
        out.append(t)
    return out


def watched() -> list[dict]:
    """Members' running practice trades, paper trades from their own analyses they asked to watch,
    and Sigma's own running signals."""
    return db.q("SELECT t.*, a.price placed_price, a.created_at placed_at, a.sl plan_sl, a.is_signal, a.source a_source FROM trades t "
                "JOIN analyses a ON a.id = t.analysis_id WHERE t.status IN ('open','pending') AND ("
                "(t.source = 'practice' AND t.watch = 1) OR (a.source = 'chat' AND t.watch = 1) "
                "OR (t.origin = 'robot' AND t.demo = 1 AND t.user_id IS NULL AND a.is_signal = 1))")


def _tell(t: dict, reason: str, title: str, body: str) -> None:
    from . import members, push
    now = time.time()
    personal = t["source"] == "practice" or t.get("a_source") == "chat"
    url = "/app/#paper" if personal else "/app/#markets"
    row = {"created_at": now, "analysis_id": t["analysis_id"], "symbol": t["symbol"], "timeframe": t["timeframe"],
           "order_type": t.get("order_type"), "title": title, "body": body,
           "kind": "watch" if personal else "update", "user_id": t.get("user_id")}
    db.insert("alerts", row)
    user = {"id": t["user_id"], "owner": False} if t.get("user_id") else None
    with members.run_as(user):
        push.notify(title, body, url, tag=f"watch-{t['id']}-{reason}", kind="watch")


def run_once(now: float | None = None, reads: int = MAX_READS) -> int:
    """One pass over every watched trade. Returns how many warnings went out."""
    now = now or time.time()
    budget = [reads]
    sent = 0
    for t in _allowed(watched()):
        try:
            seen = _seen(t["id"])
            bars = _bars(t, now)
            tf_closes = None
            if t["status"] == "open":
                try:
                    tf_closes = [float(x) for x in market.closed_candles(t["symbol"], t["timeframe"], 60)["close"]]
                except Exception:
                    tf_closes = None
            fresh = _read(t["symbol"], t["timeframe"], budget)
            new = [r for r in check(t, bars, tf_closes, fresh) if r not in seen]
            ev = news_soon(t, now)
            if ev and f"news_soon:{int(ev['time'])}" not in seen:
                new.append(f"news_soon:{int(ev['time'])}")
                fresh = {**(fresh or {}), "event": ev}
            if not new:
                continue
            reason = new[0]                       # one message at a time - the most important comes first
            peak = nowr = 0.0
            if bars is not None and len(bars) and t["status"] == "open":
                risk = abs(t["entry"] - (t.get("plan_sl") or t["sl"])) or 1e-12
                d = t["direction"]
                peak = ((bars["high"].max() - t["entry"]) if d > 0 else (t["entry"] - bars["low"].min())) / risk
                nowr = d * (float(bars["close"].iloc[-1]) - t["entry"]) / risk
            title, body = message(t, reason, fresh, peak, nowr)
            _tell(t, reason, title, body)
            db.kv_set(f"planwatch:{t['id']}", seen + new)
            sent += 1
        except Exception as e:
            log.warning("plan watch trade %s: %s", t.get("id"), e)
    return sent


def maybe_run() -> int:
    global _last_run
    if time.time() - _last_run < EVERY:
        return 0
    _last_run = time.time()
    return run_once()


NEWS_MIN = 45              # warn this many minutes before a high-impact event


def news_soon(t: dict, now: float) -> dict | None:
    """The next high-impact event for this trade's market within NEWS_MIN minutes, if any."""
    from .analysis import sentiment
    try:
        evs = [e for e in sentiment.ahead(t["symbol"], NEWS_MIN / 60, now, "high") if e["time"] >= now]
    except Exception:
        return None
    return evs[0] if evs else None


def notes(trade_ids: list[int]) -> dict[int, list[str]]:
    """The warnings already given for each trade (to show next to it)."""
    return {i: _seen(i) for i in trade_ids if _seen(i)}
