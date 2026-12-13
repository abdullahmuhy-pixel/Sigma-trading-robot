"""Which phone notifications someone wants, and quiet hours.

Kinds: signals (Sigma's market scan), price (their price alerts), watch (plan watch on their trades),
trades (their demo trades filling/closing), groups (trade ideas posted in their groups).
Quiet hours hold back every kind except price alerts - those were set on purpose for a level.
Anything held back still appears in the app's alerts; only the phone notification is skipped."""
from __future__ import annotations

import re
from datetime import datetime
from zoneinfo import ZoneInfo

from . import db, members

KINDS = {"signals": "Sigma's market scan setups", "price": "Your price alerts", "watch": "Plan watch on your trades",
         "trades": "Your demo trades filling and closing", "groups": "Trade ideas in your groups",
         "social": "Comments, reposts, mentions and new followers",
         "following": "New ideas from traders you follow",
         "weekend": "Weekend Review is open (Saturday morning)",
         "support": "Replies in your Help & support chat"}
DEFAULT = {"kinds": {k: True for k in KINDS}, "quiet": {"on": False, "from": "22:00", "to": "07:00"}, "tz": None}
QUIET_EXEMPT = {"price"}


def _key(uid: str | None) -> str:
    return f"notif:{uid or 'platform'}"


def get(uid: str | None = None, _current: bool = True) -> dict:
    uid = uid if uid is not None or not _current else members.uid()
    p = db.kv_get(_key(uid)) or {}
    return {"kinds": {**DEFAULT["kinds"], **(p.get("kinds") or {})}, "quiet": {**DEFAULT["quiet"], **(p.get("quiet") or {})},
            "tz": p.get("tz")}


def _hhmm(v, fallback: str) -> str:
    v = str(v or "")
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", v)
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else fallback


def save(data: dict) -> dict:
    cur = get()
    kinds = {k: bool((data.get("kinds") or {}).get(k, cur["kinds"][k])) for k in KINDS}
    q = data.get("quiet") or {}
    quiet = {"on": bool(q.get("on", cur["quiet"]["on"])), "from": _hhmm(q.get("from"), cur["quiet"]["from"]),
             "to": _hhmm(q.get("to"), cur["quiet"]["to"])}
    p = {"kinds": kinds, "quiet": quiet, "tz": members.tz()}       # quiet hours in the zone of the device that set them
    db.kv_set(_key(members.uid()), p)
    return p


def in_quiet(p: dict, now: datetime | None = None) -> bool:
    q = p["quiet"]
    if not q.get("on"):
        return False
    try:
        tz = ZoneInfo(p.get("tz") or members.tz())
    except Exception:
        tz = ZoneInfo("UTC")
    now = (now or datetime.now(tz)).astimezone(tz)
    m = now.hour * 60 + now.minute
    a = int(q["from"][:2]) * 60 + int(q["from"][3:])
    b = int(q["to"][:2]) * 60 + int(q["to"][3:])
    if a == b:
        return False
    return a <= m < b if a < b else (m >= a or m < b)


def allowed(kind: str | None, now: datetime | None = None) -> bool:
    """For the person Sigma is working for right now (members.run_as around each send)."""
    if not kind:
        return True
    p = get()
    if not p["kinds"].get(kind, True):
        return False
    return kind in QUIET_EXEMPT or not in_quiet(p, now)
