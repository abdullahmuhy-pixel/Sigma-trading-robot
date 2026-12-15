"""The Platinum weekly outlook: every Sunday afternoon Sigma writes the week ahead (using its own analyses
and the economic calendar) and posts it in the 'weekly-outlook' room, which only Platinum members can read."""
from __future__ import annotations

import logging
import time

from . import db

log = logging.getLogger("sigma.outlook")

ROOM = "weekly-outlook"
MARKETS = "gold (XAUUSD), EURUSD, GBPUSD, USDJPY, GBPJPY, EURJPY and BTCUSD"


def _week() -> str:
    return time.strftime("%G-W%V", time.gmtime())


def due(now: float | None = None) -> bool:
    t = time.gmtime(now or time.time())
    return t.tm_wday == 6 and t.tm_hour >= 15 and (db.kv_get("outlook_week") or "") != time.strftime("%G-W%V", t)


def prompt() -> str:
    return (f"Write the PipsTribe Weekly Outlook for the week starting {time.strftime('%d %B %Y', time.gmtime(time.time() + 86400))}. "
            f"Use your tools: analyse {MARKETS} on D1 and H4, and check the economic calendar for this week's high-impact events. "
            "For each market give: the bias (bullish / bearish / range) and why in one line, the key support and resistance "
            "levels, and what would change your mind. Then list the week's high-impact events with day and time (UTC). "
            "End with one line on risk: which day looks most volatile. Plain text, short lines, no tables, under 450 words. "
            "This is market education, not financial advice - say so once in the last line.")


def chunks(text: str, size: int = 1900) -> list[str]:
    out, cur = [], ""
    for para in text.split("\n"):
        if len(cur) + len(para) + 1 > size and cur:
            out.append(cur.rstrip())
            cur = ""
        while len(para) > size:
            out.append(para[:size])
            para = para[size:]
        cur += para + "\n"
    if cur.strip():
        out.append(cur.rstrip())
    return out


def publish(text: str) -> int:
    """Post as the owner's community profile (the server writes directly; members can't post in this room)."""
    who = db.q1("SELECT id::text id FROM public.profiles WHERE role='admin' ORDER BY created_at LIMIT 1")
    if not who:
        raise RuntimeError("no admin profile to post the outlook as")
    n = 0
    for part in chunks(text):
        db.execute("INSERT INTO public.messages (room_id, user_id, body) VALUES (?, ?::uuid, ?)", (ROOM, who["id"], part))
        n += 1
    return n


def run() -> dict:
    from . import agent
    db.kv_set("outlook_week", _week())          # mark first so a slow or failed run never double-posts
    from . import engine
    tok = engine.NO_TRADES.set(True)          # the outlook is a report: its analyses never open paper trades
    try:
        r = agent.chat(prompt(), session="outlook")
    finally:
        engine.NO_TRADES.reset(tok)
    text = (r.get("reply") or "").strip()
    if not text:
        raise RuntimeError("empty outlook")
    title = f"🗓️ Weekly outlook · week of {time.strftime('%d %b', time.gmtime(time.time() + 86400))}\n\n"
    if "not financial advice" not in text.lower():
        text += "\n\nAnalysis and education only - not financial advice. Trading carries a high risk of loss."
    return {"posted": publish(title + text), "chars": len(text)}


def check() -> None:
    """Called from the monitor loop."""
    if db.backend() != "postgres" or not due():
        return
    from . import members
    members.spawn(_safe)


def _safe():
    try:
        log.info("weekly outlook: %s", run())
    except Exception as e:
        log.warning("weekly outlook failed: %s", e)
