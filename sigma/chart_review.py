"""Check my chart: Sigma reads the member's own drawings (lines, zones, trendlines, Fibonacci, position boxes,
notes) together with its fresh analysis of the same market, and says where they agree, where the plan is at
risk, and which levels are worth an alert. It never changes Sigma's own model or trades anything."""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone

from . import config

log = logging.getLogger("sigma.chart_review")
MAX_DRAWINGS = 40
KINDS = {"h": "horizontal line", "trend": "trend line", "ray": "ray", "fib": "Fibonacci retracement",
         "rect": "zone (rectangle)", "pos": "position box", "text": "note"}


class ReviewError(Exception):
    pass


def _num(v):
    try:
        f = float(v)
        return f if f == f and abs(f) < 1e12 else None
    except (TypeError, ValueError):
        return None


def _pt(p: dict | None):
    if not isinstance(p, dict):
        return None
    t, price = _num(p.get("t")), _num(p.get("p"))
    return (t, price) if price is not None else None


def _when(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%d %b %H:%M UTC") if t else "?"


def describe(drawings: list) -> list[str]:
    """Plain-English lines for the model, numbered so the answer can refer to them."""
    out = []
    for i, d in enumerate((drawings or [])[:MAX_DRAWINGS], 1):
        if not isinstance(d, dict) or d.get("type") not in KINDS:
            continue
        k = d["type"]
        if k == "h" and _num(d.get("p")) is not None:
            out.append(f"#{i} horizontal line at {_num(d['p']):.6g}")
        elif k in ("trend", "ray", "fib", "rect"):
            a, b = _pt(d.get("a")), _pt(d.get("b"))
            if not a or not b:
                continue
            if k == "rect":
                out.append(f"#{i} zone from {min(a[1], b[1]):.6g} to {max(a[1], b[1]):.6g} ({_when(min(a[0] or 0, b[0] or 0))} to {_when(max(a[0] or 0, b[0] or 0))})")
            elif k == "fib":
                out.append(f"#{i} Fibonacci from {a[1]:.6g} ({_when(a[0])}) to {b[1]:.6g} ({_when(b[0])})")
            else:
                out.append(f"#{i} {KINDS[k]} from {a[1]:.6g} at {_when(a[0])} to {b[1]:.6g} at {_when(b[0])}"
                           + (" (extends to the right)" if k == "ray" else ""))
        elif k == "pos":
            a, sl, tp = _pt(d.get("a")), _num(d.get("sl")), _num(d.get("tp"))
            if not a or sl is None or tp is None:
                continue
            side = "BUY" if tp > a[1] else "SELL"
            risk = abs(a[1] - sl)
            rr = abs(tp - a[1]) / risk if risk else 0
            out.append(f"#{i} {side} position: entry {a[1]:.6g}, stop {sl:.6g}, target {tp:.6g} (reward/risk {rr:.1f})")
        elif k == "text":
            a = _pt(d.get("a"))
            txt = re.sub(r"\s+", " ", str(d.get("text") or ""))[:200]
            if a and txt:
                out.append(f"#{i} note at {a[1]:.6g}: \"{txt}\"")
    return out


def _sigma_side(res: dict) -> dict:
    ctx = res.get("context") or {}
    keep = {k: ctx.get(k) for k in ("ema20", "ema50", "ema200", "rsi", "nearest_support", "nearest_resistance",
                                     "last_swing_high", "last_swing_low", "pivots", "fib", "structure")}
    keep["levels"] = (ctx.get("levels") or [])[:8]
    return {"symbol": res.get("display") or res.get("symbol"), "timeframe": res.get("timeframe"), "price": res.get("price"),
            "atr": res.get("atr"), "regime": res.get("regime"), "sigma_side": "BUY" if res.get("direction", 0) > 0 else "SELL",
            "sigma_plan": {"order": (res.get("plan") or {}).get("order_type"), "entry": res.get("entry"), "stop": res.get("sl"),
                           "target": res.get("tp"), "win_chance": res.get("probability"), "is_signal": res.get("is_signal"),
                           "why_not_signal": res.get("blocked_reason")},
            "components": {k: round(v, 2) for k, v in (res.get("components") or {}).items()},
            "notes": (res.get("notes") or [])[:8], "context": keep}


PROMPT = """You are Sigma, PipsTribe's chart analyst. A trader drew on their {sym} {tf} chart and asks you to check it.

Their drawings:
{drawings}

Your own fresh analysis of the same chart (numbers are facts - use them, do not invent others):
{sigma}

Facts from Sigma's track record to respect: trading WITH the higher-timeframe trend on a pullback has worked best;
chasing the entry timeframe against the higher one has lost; a stop placed inside a zone or right at an obvious level
is often taken out by a normal retest - beyond the level by a small buffer (about 0.2-0.5 ATR) is safer.

Reply with JSON only, no other text:
{{"summary": "2-3 sentences: overall, does their chart read the market the way your analysis does?",
  "points": [{{"drawing": <number of the drawing or null>, "verdict": "agrees" | "caution" | "conflict", "text": "one or two concrete sentences with prices"}}],
  "alerts": [{{"price": <number>, "why": "short reason, e.g. 'break of your trend line support'"}}]}}
Rules: 2-6 points, most important first; mention a drawing by its number; say where a level of theirs matches one of
yours (support/resistance, pivot, swing, EMA, Fibonacci) and where it doesn't; if they drew a position, judge its
entry, stop and target against your levels and the ATR. At most 3 alerts, at prices that matter for their plan.
This is analysis, not advice: suggest ("consider"), never instruct."""


def review(symbol: str, timeframe: str, drawings: list) -> dict:
    from . import agent, engine
    lines = describe(drawings)
    if not lines:
        raise ReviewError("Draw something first - a line, a zone or a position - then ask Sigma to check it.")
    if not config.ANTHROPIC_API_KEY:
        raise ReviewError("Sigma's AI isn't configured on this server.")
    res = engine.analyze(symbol, timeframe, source="chat", journal=False, open_trade=False)
    prompt = PROMPT.format(sym=res.get("display") or symbol, tf=timeframe, drawings="\n".join(lines),
                           sigma=json.dumps(_sigma_side(res), default=str))
    resp = agent._client().messages.create(model=config.CLAUDE_MODEL, max_tokens=1200,
                                           messages=[{"role": "user", "content": prompt}])
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    data = parse(text)
    data["sigma"] = {"side": "BUY" if res.get("direction", 0) > 0 else "SELL", "entry": res.get("entry"),
                     "stop": res.get("sl"), "target": res.get("tp"), "win_chance": res.get("probability"),
                     "support": (res.get("context") or {}).get("nearest_support"),
                     "resistance": (res.get("context") or {}).get("nearest_resistance")}
    data["drawings"] = len(lines)
    return data


def parse(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    try:
        d = json.loads(m.group(0)) if m else {}
    except Exception:
        d = {}
    pts = []
    for p in (d.get("points") or [])[:6]:
        if isinstance(p, dict) and p.get("text"):
            v = p.get("verdict") if p.get("verdict") in ("agrees", "caution", "conflict") else "caution"
            dn = p.get("drawing")
            pts.append({"drawing": dn if isinstance(dn, int) else None, "verdict": v, "text": str(p["text"])[:400]})
    alerts = []
    for a in (d.get("alerts") or [])[:3]:
        if isinstance(a, dict) and _num(a.get("price")) is not None:
            alerts.append({"price": _num(a["price"]), "why": str(a.get("why") or "")[:120]})
    summary = str(d.get("summary") or "").strip()[:600]
    if not summary and not pts:
        summary = text[:600] or "Sigma couldn't read the chart this time - try again."
    return {"summary": summary, "points": pts, "alerts": alerts}
