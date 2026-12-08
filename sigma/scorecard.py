"""Sigma's public scorecard: how the signals Sigma posts for everyone actually did.

Only Sigma's own signals count (the market scan and session scans - never members' analyses or trades).
Each signal is paper-traded at real prices with the spread charged: limit/stop orders only count once price
reaches the entry, and results are in R (1R = the distance to the original stop). Nothing is hand-picked:
every graded signal in the period is in the numbers."""
from __future__ import annotations

import time

from . import db, learning

MIN_SHOWN = 20             # below this, the page says it's early days instead of quoting a win rate
_cache: dict = {}


def _rows(since: float) -> list[dict]:
    return db.q("SELECT t.symbol, t.timeframe, t.order_type, t.direction, t.opened_at, t.closed_at, t.r_multiple, t.status "
                "FROM trades t JOIN analyses a ON a.id = t.analysis_id "
                "WHERE t.origin = 'robot' AND t.source = 'live' AND t.user_id IS NULL AND a.is_signal = 1 "
                "AND t.r_multiple IS NOT NULL AND t.status IN ('won','lost','expired','closed') AND t.closed_at >= ? "
                "ORDER BY t.closed_at", (since,))


def _group(rows: list[dict], key) -> list[dict]:
    g: dict[str, list[float]] = {}
    for r in rows:
        g.setdefault(key(r), []).append(r["r_multiple"])
    out = [{"name": k, **{x: v for x, v in learning.summarize(rs).items() if x in ("trades", "win_rate", "expectancy_r", "total_r")}}
           for k, rs in g.items()]
    return sorted(out, key=lambda x: -x["trades"])


def build(days: int | None = 90, now: float | None = None) -> dict:
    now = now or time.time()
    since = now - days * 86400 if days else 0
    rows = _rows(since)
    rs = [r["r_multiple"] for r in rows]
    s = learning.summarize(rs)
    calls = db.q1("SELECT SUM(CASE WHEN call_result='right' THEN 1 ELSE 0 END) r, SUM(CASE WHEN call_result='wrong' THEN 1 ELSE 0 END) w "
                  "FROM analyses WHERE is_signal = 1 AND user_id IS NULL AND source = 'live' AND created_at >= ?", (since,)) or {}
    right, wrong = calls.get("r") or 0, calls.get("w") or 0
    months = _group(rows, lambda r: time.strftime("%Y-%m", time.gmtime(r["closed_at"])))
    eq, curve = 0.0, []
    for r in rows:
        eq += r["r_multiple"]
        curve.append({"t": r["closed_at"], "r": round(eq, 2)})
    return {
        "days": days, "generated_at": now, "enough": s["trades"] >= MIN_SHOWN, "min_shown": MIN_SHOWN,
        "summary": {k: (round(v, 3) if isinstance(v, float) else v) for k, v in s.items()},
        "call_accuracy": (right / (right + wrong)) if right + wrong else None, "calls_graded": right + wrong,
        "by_market": [m for m in _group(rows, lambda r: r["symbol"]) if m["trades"] >= 3],
        "by_timeframe": _group(rows, lambda r: r["timeframe"]),
        "by_month": sorted(months, key=lambda m: m["name"]),
        "curve": curve[-400:],
        "recent": [{**r, "r_multiple": round(r["r_multiple"], 2)} for r in rows[-15:][::-1]],
    }


def public(days: int | None = 90) -> dict:
    """Cached for 10 minutes - it's on the public website."""
    key = days or 0
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    data = build(days)
    _cache[key] = (time.time(), data)
    return data
