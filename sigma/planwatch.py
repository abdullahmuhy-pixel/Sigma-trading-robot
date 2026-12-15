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
    level_broken  a candle of the trade's timeframe CLOSED through the level the signal relied on (support or
                  resistance, or the swing that formed a divergence) -> the reason for the trade no longer holds
    news_soon     high-impact news within 45 min, medium-impact within 20 min, for the market's currencies
    weekend       within 2 hours of the Friday close, for markets that stop for the weekend (gap risk)
  open trades, also
    tp_reached    TP1..TPn short of the final target was reached -> protect the trade (breakeven, lock, partial)
    trend_flipped the trend the signal relied on flipped (20 EMA crossed the 50 EMA against the trade)
Every watched trade is checked every 3 minutes, with a fresh Sigma read of its market on every new candle.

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
EVERY = 180                     # seconds between runs
MAX_READS = 200                 # fresh analyses per run: every watched market (each is read once per new candle)
NEWS_MID_MIN = 20               # warn this many minutes before a medium-impact event
WEEKEND_WARN_H = 2              # warn this many hours before the Friday close
FRIDAY_CLOSE_UTC = 21           # forex, metals, indices: the week ends around 21:00-22:00 UTC on Friday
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
    "news_soon": (None, "{impact}-impact news in {mins} min: {ccy} {event} - spreads widen and price can jump through stops and "
                  "entries; consider closing, moving the stop or cancelling until it's out"),
    "tp_reached": (None, "{tpname} ({tpprice}, +{tpr:g}R) has been reached - time to protect the trade"),
    "level_broken": ("close", "a {tf} candle closed at {close}, through the {lvlname} at {level} that this trade was built on"),
    "trend_flipped": ("close", "the {tf} trend this trade relied on has flipped: the 20 EMA ({e20}) crossed "
                      "{crossdir} the 50 EMA ({e50})"),
    "weekend": (None, "the market closes for the weekend at {closeat} - price can open on Sunday night with a gap "
                "straight past your stop or entry"),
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


def tp_ladder(t: dict) -> list[dict]:
    """TP1..TPn at the analysis's R multiples, short of the trade's own final target (that one closes it)."""
    from . import config
    risk = abs(t["entry"] - (t.get("plan_sl") or t["sl"])) or 1e-12
    reward = abs(t["tp"] - t["entry"]) / risk
    return [{"name": f"TP{i}", "r": r, "price": t["entry"] + t["direction"] * r * risk}
            for i, r in enumerate(sorted(config.TP_LEVELS), 1) if r < reward - 0.05]


def thesis(a: dict | None, d: int) -> dict:
    """What the signal behind a trade relied on, from its saved analysis: the level it leaned on (support
    for a buy, resistance for a sell, or the swing that formed a divergence) and whether trend was a reason."""
    if not a:
        return {}
    comps = a.get("components") or {}
    ctx = ((a.get("features") or {}).get("context")) or {}
    out: dict = {}
    if comps.get("divergence", 0) * d > 0 and ctx.get("last_swing_low" if d > 0 else "last_swing_high"):
        out["level"] = float(ctx["last_swing_low" if d > 0 else "last_swing_high"])
        out["level_name"] = "swing " + ("low" if d > 0 else "high") + " that formed the divergence"
    elif comps.get("levels", 0) * d > 0 and ctx.get("nearest_support" if d > 0 else "nearest_resistance"):
        out["level"] = float(ctx["nearest_support" if d > 0 else "nearest_resistance"])
        out["level_name"] = "support" if d > 0 else "resistance"
    elif ctx.get("last_swing_low" if d > 0 else "last_swing_high"):
        out["level"] = float(ctx["last_swing_low" if d > 0 else "last_swing_high"])
        out["level_name"] = "last swing " + ("low" if d > 0 else "high")
    out["trend"] = comps.get("trend", 0) * d > 0.3 or comps.get("htf_trend", 0) * d > 0.3
    return out


def check(t: dict, bars, tf_closes: list[float] | None = None, fresh: dict | None = None,
          why: dict | None = None) -> list[str]:
    """Which rules a trade breaks now, most important first. `bars`: candles since the order was placed
    (high/low/close); `tf_closes`: recent closed candles on the trade's own timeframe; `fresh`: a new Sigma
    read of the market; `why`: what the signal relied on (see thesis)."""
    d, entry, sl, tp = t["direction"], t["entry"], t["sl"], t["tp"]
    out: list[str] = []
    why = why or {}
    # the reasons behind the trade: checked on CLOSED candles of its timeframe, so a wick doesn't count
    if tf_closes and why.get("level") is not None and t["status"] in ("open", "pending"):
        since = t.get("_closes_since_open") or tf_closes[-1:]
        if any((c < why["level"]) if d > 0 else (c > why["level"]) for c in since):
            out.append("level_broken")
    if tf_closes and why.get("trend") and len(tf_closes) >= 52 and t["status"] == "open":
        e20, e50 = _ema(tf_closes)[-1], _ema(tf_closes, 50)[-1]
        if e20 is not None and e50 is not None and ((d > 0 and e20 < e50) or (d < 0 and e20 > e50)):
            p20, p50 = _ema(tf_closes[:-1])[-1], _ema(tf_closes[:-1], 50)[-1]
            if p20 is not None and p50 is not None and not ((d > 0 and p20 < p50) or (d < 0 and p20 > p50)):
                out.append("trend_flipped")          # only the moment it crosses, not a trend that was already against it
    if bars is not None and len(bars) and t["status"] == "open":
        hi, lo = bars["high"].max(), bars["low"].min()
        best = hi if d > 0 else lo
        reached = [x for x in tp_ladder(t) if (best - x["price"]) * d >= 0]
        if reached:
            out.append(f"tp_reached:{reached[-1]['name']}")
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


def weekend_close(t: dict, now: float) -> float | None:
    """The Friday close time if it is within WEEKEND_WARN_H hours (markets that stop for the weekend only)."""
    from datetime import datetime, timedelta, timezone
    from .symbols import resolve
    try:
        if resolve(t["symbol"]).asset_class in ("crypto", "synthetic", "basket"):
            return None
    except Exception:
        return None
    dt = datetime.fromtimestamp(now, timezone.utc)
    if dt.weekday() != 4:
        return None
    close = datetime(dt.year, dt.month, dt.day, FRIDAY_CLOSE_UTC, tzinfo=timezone.utc)
    left = (close - dt).total_seconds()
    return close.timestamp() if 0 < left <= WEEKEND_WARN_H * 3600 else None


def message(t: dict, reason: str, fresh: dict | None = None, peak: float = 0, now: float = 0,
            extra: str = "") -> tuple[str, str]:
    kind, text = TEXT[reason.split(":")[0]]
    if kind is None:
        kind = "cancel" if t["status"] == "pending" else "close"
    order = t.get("order_type") or ("BUY" if t["direction"] > 0 else "SELL")
    p = (fresh or {}).get("p") or 0
    ev = (fresh or {}).get("event") or {}
    info = (fresh or {}).get("info") or {}
    body = text.format(sl=t["sl"], tp=t["tp"], tf=t.get("timeframe") or "", sym=t["symbol"], peak=peak, now=now,
                       dir="BUY" if (fresh or {}).get("direction", 0) > 0 else "SELL", p=p,
                       mins=max(0, int(ev.get("minutes") or 0)), ccy=ev.get("currency", ""), event=ev.get("title", ""),
                       impact=(ev.get("impact") or "high").lower(), **{k: info.get(k, 0 if k == "tpr" else "") for k in (
                           "tpname", "tpprice", "tpr", "close", "lvlname", "level", "e20", "e50", "crossdir", "closeat")})
    what = "cancelling the order" if kind == "cancel" else "closing the trade"
    title = f"Plan watch: {t['symbol']} {order} - consider {what}"
    r = reason.split(":")[0]
    if r == "tp_reached":
        title = f"Plan watch: {t['symbol']} {order} - {info.get('tpname', 'TP')} reached, consider protecting the trade"
    elif r == "weekend":
        title = f"Plan watch: {t['symbol']} {order} - weekend close at {info.get('closeat', '')}, consider {what}"
    elif r == "news_soon":
        title = (f"Plan watch: {t['symbol']} {order} - {(ev.get('currency') or '') + ' '}news in "
                 f"{max(0, int(ev.get('minutes') or 0))} min, consider {what}").replace("-  news", "- news")
    return title, (body[0].upper() + body[1:] + "." + (("\n\n" + extra) if extra else "")
                   + "\n\nAnalysis, not advice - your decision.")


# ------------------------------------------------------------------------------------------- the details
def _p(x: float) -> str:
    """A price the way traders read it."""
    a = abs(x)
    return f"{x:,.2f}" if a >= 100 else f"{x:.3f}" if a >= 10 else f"{x:.5f}"


def _clock(ts: float) -> str:
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from . import config
    return datetime.fromtimestamp(ts, ZoneInfo(config.DISPLAY_TZ)).strftime("%H:%M")


def detail(t: dict, reason: str, bars, tf_df, fresh: dict | None = None, peak: float = 0, now: float = 0) -> str:
    """The concrete follow-up: which candle did what, the exact close that would confirm the warning,
    when that candle closes, and the levels for each option (close, breakeven stop, tighter stop)."""
    from .symbols import tf_seconds
    r = reason.split(":")[0]
    d, entry, sl, tp = t["direction"], t["entry"], t["sl"], t["tp"]
    buy = d > 0
    tf = t.get("timeframe") or "H1"
    side = "buy" if buy else "sell"
    lines: list[str] = []
    last = float(bars["close"].iloc[-1]) if bars is not None and len(bars) else None
    c = e = swing = back = nxt = None
    if tf_df is not None and len(tf_df) >= 3:
        closes = [float(x) for x in tf_df["close"]]
        c, prev = closes[-1], closes[-2]
        ema = _ema(closes)
        e = ema[-1]
        recent = tf_df.iloc[-5:]
        swing = float(recent["low"].min() if buy else recent["high"].max())     # where the trade's support is
        back = float(recent["high"].max() if buy else recent["low"].min())      # where the move would resume
        nxt = tf_df.index[-1].timestamp() + 2 * tf_seconds(tf)                   # the forming candle closes then
    when = f"the {tf} candle that closes at {_clock(nxt)}" if nxt else f"the next {tf} candle"
    under, over = ("below", "above") if buy else ("above", "below")
    be = f"move the stop to breakeven ({_p(entry)}) so it can't turn into a loss"

    if t["status"] == "open":
        if last is not None:
            lines.append(f"Where it stands: price {_p(last)} ({now:+.1f}R). Entry {_p(entry)}, stop {_p(sl)}, target {_p(tp)}.")
        if r == "ema_break" and c is not None and e is not None:
            lines.append(f"What happened: the last two {tf} candles closed at {_p(prev)} and {_p(c)}, both {under} the 20 EMA "
                         f"({_p(e)}). In a {side} the price should hold {over} it.")
            lines.append(f"What to watch: if {when} also closes {under} {_p(e)}, the trend has turned - consider closing. "
                         f"If it closes back {over} {_p(e)}, the {side} is holding - keep it, but {be}.")
            if swing is not None and last is not None and (swing < last if buy else swing > last) and (swing - sl) * d > 0:
                lines.append(f"Tighter option: put the stop just {under} the last 5 candles' {'low' if buy else 'high'} ({_p(swing)}).")
        elif r == "giveback":
            best = entry + d * peak * abs(entry - (t.get("plan_sl") or sl))
            lines.append(f"What happened: the trade reached {_p(best)} (+{peak:.1f}R) and has fallen back to {now:+.1f}R.")
            if swing is not None:
                lines.append(f"What to watch: if {when} closes {under} {_p(swing)} (the {'lowest low' if buy else 'highest high'} "
                             f"of the last 5 {tf} candles), the pullback is becoming a reversal - consider closing. "
                             f"If it closes {over} {_p(back)}, the move is resuming.")
            lines.append(f"Your options: close now and keep {now:+.1f}R, or {be}, or close half and move the stop on the rest.")
        elif r == "read_flipped":
            lines.append(f"What happened: on the {tf} candle that just closed ({_p(c) if c is not None else '-'}), "
                         f"Sigma's new read points {'SELL' if buy else 'BUY'} - the opposite of your trade.")
            if swing is not None:
                lines.append(f"What to watch: if {when} closes {under} {_p(swing)}, the reversal is confirmed - consider closing. "
                             f"If it closes {over} {_p(back)}, your {side} is back in control.")
            if now > 0:
                lines.append(f"While it's {now:+.1f}R in profit, you can {be}.")
        elif r == "tp_reached":
            ladder = tp_ladder(t)
            name = reason.split(":")[1] if ":" in reason else ladder[0]["name"]
            i = next((k for k, x in enumerate(ladder) if x["name"] == name), 0)
            x = ladder[i] if ladder else {"price": tp, "r": 1}
            lines.append(f"What happened: price reached {name} at {_p(x['price'])} (+{x['r']:g}R) on the way to your "
                         f"target {_p(tp)}.")
            lock = (f"move the stop to {ladder[i - 1]['name']} ({_p(ladder[i - 1]['price'])}) to lock in "
                    f"+{ladder[i - 1]['r']:g}R" if i > 0 else be)
            lines.append(f"Your options: {lock}; or close part of the trade (for example half) here and let the rest run "
                         f"to {_p(tp)}; or leave it as planned.")
            nxt_tp = ladder[i + 1] if i + 1 < len(ladder) else {"name": "your target", "price": tp}
            lines.append(f"What to watch: the next level is {nxt_tp['name']} at {_p(nxt_tp['price'])}. If {when} closes back "
                         f"{under} {_p(x['price'])}, the push is fading - protecting the profit matters more than the target.")
        elif r == "level_broken":
            info = (fresh or {}).get("info") or {}
            lines.append(f"What happened: this trade was based on the {info.get('lvlname', 'key level')} at {info.get('level', '')}. "
                         f"A {tf} candle has closed at {info.get('close', '')}, on the wrong side of it, so that reason no longer holds.")
            lines.append(f"What to watch: if {when} closes back {over} {info.get('level', '')}, it was a false break and the "
                         f"trade can stay. If it doesn't, consider closing before the stop ({_p(sl)}) is hit.")
        elif r == "trend_flipped":
            info = (fresh or {}).get("info") or {}
            lines.append(f"What happened: part of the reason for this {side} was the {tf} trend. The 20 EMA has now crossed "
                         f"{info.get('crossdir', '')} the 50 EMA ({info.get('e20', '')} vs {info.get('e50', '')}).")
            lines.append(f"What to watch: if {when} closes back {over} {info.get('e50', '')}, the trend may recover. "
                         + (f"While it's {now:+.1f}R in profit, you can {be}." if now > 0 else
                            "If it doesn't, consider closing - the trade has lost one of its main reasons."))
        elif r == "weekend":
            info = (fresh or {}).get("info") or {}
            lines.append(f"Why it matters: nothing trades over the weekend, so news builds up and Sunday's first price can be "
                         f"far from Friday's last - a stop at {_p(sl)} can be filled much worse than planned.")
            lines.append(f"Your options: close before {info.get('closeat', 'the close')}" + (f" and keep {now:+.1f}R" if now > 0 else "")
                         + (f", or {be}" if now > 0 else "") + ", or keep it and accept the gap risk.")
        elif r == "news_soon":
            ev = (fresh or {}).get("event") or {}
            at = f" at {_clock(ev['time'])}" if ev.get("time") else ""
            lines.append(f"The release{at} can spike price through your stop ({_p(sl)}) with slippage.")
            if now > 0:
                lines.append(f"Your options: close before it and keep {now:+.1f}R, or {be}, or close half.")
            elif swing is not None:
                lines.append(f"Your options: close before it, or keep the trade and accept the stop at {_p(sl)}; "
                             f"the closest structure is {_p(swing)}.")
    else:   # a waiting order
        lines.append(f"Your order: {t.get('order_type') or side.upper()} at {_p(entry)}, stop {_p(sl)}, target {_p(tp)}"
                     + (f". Price now {_p(last)}." if last is not None else "."))
        if r == "stop_broken" and bars is not None and len(bars):
            ext = float(bars["low"].min() if buy else bars["high"].max())
            lines.append(f"What happened: price reached {_p(ext)}, through your stop, before the order filled. "
                         f"The idea the order was built on has failed - cancel it and wait for a new analysis.")
        elif r == "ran_away" and bars is not None and len(bars):
            ext = float(bars["high"].max() if buy else bars["low"].min())
            lines.append(f"What happened: price went to {_p(ext)} without coming back to your entry, and is now "
                         f"turning back towards it. A fill now would {'buy into a fall' if buy else 'sell into a rise'}.")
            if back is not None:
                lines.append(f"What to watch: keep the order only if {when} closes {over} {_p(back)}; otherwise consider cancelling.")
        elif r == "target_hit":
            lines.append("What happened: the move reached your target without filling - the opportunity has passed. "
                         "Consider cancelling.")
        elif r == "read_flipped" and swing is not None:
            lines.append(f"What to watch: if {when} closes {under} {_p(swing)}, cancel. If it closes {over} {_p(back)}, the plan is back on.")
        elif r == "news_soon":
            lines.append("A waiting order can be filled by the news spike itself - consider cancelling until it's out.")
        elif r == "level_broken":
            info = (fresh or {}).get("info") or {}
            lines.append(f"What happened: the order was built on the {info.get('lvlname', 'key level')} at {info.get('level', '')}, "
                         f"and a {tf} candle has closed at {info.get('close', '')}, through it. Consider cancelling - "
                         f"if it fills now, it fills against a broken level.")
        elif r == "weekend":
            lines.append("A waiting order can be filled by Sunday's opening gap at a worse price - consider cancelling and "
                         "placing it again next week.")
    out = "\n\n".join(lines)          # the app shows alerts as markdown: one paragraph each, labels in bold
    for label in ("Where it stands:", "What happened:", "What to watch:", "Your options:", "Tighter option:", "Your order:"):
        out = out.replace(label, f"**{label}**")
    return out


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
        push.notify(title, body.replace("**", ""), url, tag=f"watch-{t['id']}-{reason}", kind="watch")


def run_once(now: float | None = None, reads: int = MAX_READS) -> int:
    """One pass over every watched trade. Returns how many warnings went out."""
    now = now or time.time()
    budget = [reads]
    sent = 0
    for t in _allowed(watched()):
        try:
            seen = _seen(t["id"])
            bars = _bars(t, now)
            tf_closes, tf_df = None, None
            try:
                from .symbols import tf_seconds
                tf_df = market.closed_candles(t["symbol"], t["timeframe"], 60)
                tf_closes = [float(x) for x in tf_df["close"]]
                since = t["opened_at"] if t["status"] == "open" else (t.get("placed_at") or t["opened_at"])
                t["_closes_since_open"] = [float(c) for ts, c in zip(tf_df.index, tf_df["close"])
                                           if ts.timestamp() + tf_seconds(t["timeframe"]) > since]
            except Exception:
                tf_df = None
            why = thesis(_signal_of(t), t["direction"])
            if why.get("level") is not None and not ((why["level"] - t["sl"]) * t["direction"] > 0
                                                     and (t["entry"] - why["level"]) * t["direction"] > 0):
                why.pop("level")             # only a level between the stop and the entry can fail before the stop does
            fresh = _read(t["symbol"], t["timeframe"], budget)
            new = [r for r in check(t, bars, tf_closes, fresh, why) if r not in seen]
            ev = news_soon(t, now)
            if ev and f"news_soon:{int(ev['time'])}" not in seen:
                new.append(f"news_soon:{int(ev['time'])}")
                fresh = {**(fresh or {}), "event": ev}
            wk = weekend_close(t, now)
            if wk and f"weekend:{int(wk)}" not in seen:
                new.append(f"weekend:{int(wk)}")
            if not new:
                continue
            new.sort(key=lambda r: PRIORITY.get(r.split(":")[0], 50))
            fresh = {**(fresh or {}), "info": _info(t, new[0], tf_closes, why, wk)}
            reason = new[0]                       # one message at a time - the most important comes first
            peak = nowr = 0.0
            if bars is not None and len(bars) and t["status"] == "open":
                risk = abs(t["entry"] - (t.get("plan_sl") or t["sl"])) or 1e-12
                d = t["direction"]
                peak = ((bars["high"].max() - t["entry"]) if d > 0 else (t["entry"] - bars["low"].min())) / risk
                nowr = d * (float(bars["close"].iloc[-1]) - t["entry"]) / risk
            try:
                extra = detail(t, reason, bars, tf_df, fresh, peak, nowr)
            except Exception as e:
                log.debug("plan watch detail %s: %s", t.get("id"), e)
                extra = ""
            title, body = message(t, reason, fresh, peak, nowr, extra)
            _tell(t, reason, title, body)
            told = [reason]
            if reason.startswith("tp_reached:"):           # reaching TP2 also settles TP1
                n = int(reason.split("TP")[-1])
                told += [f"tp_reached:TP{i}" for i in range(1, n)]
            db.kv_set(f"planwatch:{t['id']}", seen + [r for r in told if r not in seen])   # the rest go out next run
            sent += 1
        except Exception as e:
            log.warning("plan watch trade %s: %s", t.get("id"), e)
    return sent


# the order warnings go out in when several are due: the plan failing first, opportunities to protect next
PRIORITY = {"stop_broken": 0, "target_hit": 1, "level_broken": 2, "ran_away": 3, "news_soon": 4, "weekend": 5,
            "giveback": 6, "trend_flipped": 7, "ema_break": 8, "tp_reached": 9, "read_flipped": 10}


def _signal_of(t: dict) -> dict | None:
    """The Sigma analysis behind a trade: its own for analysis trades, the copied one for practice trades."""
    aid = t.get("sigma_ref") or (t["analysis_id"] if t.get("a_source") in ("chat", "live", None) and t["source"] != "practice" else None)
    if not aid:
        return None
    try:
        a = db.q1("SELECT components, features FROM analyses WHERE id=?", (aid,))
        return db.decode(a) if a else None
    except Exception:
        return None


def _info(t: dict, reason: str, tf_closes, why: dict, wk: float | None) -> dict:
    r = reason.split(":")[0]
    out: dict = {}
    if r == "tp_reached":
        x = next(x for x in tp_ladder(t) if x["name"] == reason.split(":")[1])
        out.update(tpname=x["name"], tpprice=_p(x["price"]), tpr=x["r"])
    if r == "level_broken" and why.get("level") is not None:
        since = t.get("_closes_since_open") or (tf_closes or [])[-1:]
        brk = [c for c in since if (c < why["level"] if t["direction"] > 0 else c > why["level"])]
        out.update(close=_p(brk[-1]) if brk else "", lvlname=why.get("level_name", "level"), level=_p(why["level"]))
    if r == "trend_flipped" and tf_closes:
        out.update(e20=_p(_ema(tf_closes)[-1]), e50=_p(_ema(tf_closes, 50)[-1]),
                   crossdir="below" if t["direction"] > 0 else "above")
    if r == "weekend" and wk:
        out.update(closeat=_clock(wk))
    return out


def maybe_run() -> int:
    global _last_run
    if time.time() - _last_run < EVERY:
        return 0
    _last_run = time.time()
    return run_once()


NEWS_MIN = 45              # warn this many minutes before a high-impact event


def news_soon(t: dict, now: float) -> dict | None:
    """The next event for this trade's market: high impact within NEWS_MIN minutes, medium within NEWS_MID_MIN."""
    from .analysis import sentiment
    try:
        evs = [e for e in sentiment.ahead(t["symbol"], NEWS_MIN / 60, now, "medium") if e["time"] >= now
               and ((e.get("impact") or "").lower() == "high" or e["time"] - now <= NEWS_MID_MIN * 60)]
    except Exception:
        return None
    return evs[0] if evs else None


def notes(trade_ids: list[int]) -> dict[int, list[str]]:
    """The warnings already given for each trade (to show next to it)."""
    return {i: _seen(i) for i in trade_ids if _seen(i)}
