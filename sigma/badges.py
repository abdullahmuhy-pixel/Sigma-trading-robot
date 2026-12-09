"""Badges members unlock. Every badge is worked out from the verified record (graded ideas and group trades),
the profile and the groups - nothing is self-declared, so a badge always means the same thing."""
from __future__ import annotations

import time
from collections import defaultdict

from . import db

CLOSED = ("won", "lost", "expired", "closed")
TOTM_MIN = 5                      # graded trades in a month to be considered for Trader of the month
_cache: dict = {"t": 0, "totm": {}}

CATALOGUE = [
    # id, icon, name, how to earn
    ("verified_live", "✅", "Verified live account", "A real-money MT5 account connected and verified (Platinum)"),
    ("first_call", "🎯", "First call", "Post your first trade idea"),
    ("graded_10", "📊", "Ten graded", "10 ideas graded"),
    ("graded_50", "📈", "Fifty graded", "50 ideas graded"),
    ("graded_100", "💯", "Centurion", "100 ideas graded"),
    ("streak_3", "🔥", "Hot hand", "3 winning trades in a row"),
    ("streak_5", "☄️", "On fire", "5 winning trades in a row"),
    ("streak_10", "⚡", "Unstoppable", "10 winning trades in a row"),
    ("sharpshooter", "🏹", "Sharpshooter", "60%+ win rate over at least 20 graded trades"),
    ("home_run", "🚀", "Home run", "A single trade of +3R or more"),
    ("green_month", "🟢", "Green month", "A month with 5+ graded trades that ended in profit"),
    ("trader_of_month", "👑", "Trader of the month", "Best total R of the month (5+ graded trades)"),
    ("top_10", "🏅", "Top 10", "In the top 10 of the 30-day leaderboard"),
    ("in_sync", "🤖", "In sync with Sigma", "10 graded ideas where Sigma's own read agreed"),
    ("group_founder", "🏗️", "Group founder", "Start a group"),
    ("community_builder", "🏟️", "Community builder", "Run a group with 100+ members"),
    ("early_member", "🌱", "Early member", "Joined PipsTribe before the public launch"),
    ("gold_member", "🥇", "Gold member", "Gold plan"),
    ("platinum_member", "💎", "Platinum member", "Platinum plan"),
    ("team", "🛡️", "PipsTribe team", "PipsTribe admin or moderator"),
]
EARLY_UNTIL = time.mktime((2027, 3, 1, 0, 0, 0, 0, 0, 0))


def _month(ts: float) -> str:
    return time.strftime("%Y-%m", time.gmtime(ts))


def streaks(graded: list[dict]) -> tuple[int, int]:
    """(best, current) run of consecutive winning trades, in the order they closed."""
    best = cur = 0
    for t in sorted(graded, key=lambda x: x.get("closed_at") or 0):
        cur = cur + 1 if (t.get("r_multiple") or 0) > 0 else 0
        best = max(best, cur)
    return best, cur


def traders_of_the_month(now: float | None = None) -> dict[str, list[str]]:
    """{user_id: ['2026-11', ...]} for every finished month (cached for 10 minutes)."""
    now = now or time.time()
    if now - _cache["t"] < 600 and _cache["totm"] is not None and not db.backend() == "sqlite":
        return _cache["totm"]
    rows = db.q("SELECT user_id, r_multiple, closed_at FROM ideas WHERE hidden=0 AND closed_at IS NOT NULL "
                "AND status IN ('won','lost','expired','closed')")
    by: dict[tuple, list] = defaultdict(list)
    this_month = _month(now)
    for r in rows:
        m = _month(r["closed_at"])
        if m != this_month and r["user_id"] != "deleted":
            by[(m, r["user_id"])].append(r.get("r_multiple") or 0)
    best: dict[str, tuple] = {}
    for (m, u), rs in by.items():
        if len(rs) < TOTM_MIN:
            continue
        score = (round(sum(rs), 4), sum(x > 0 for x in rs) / len(rs))
        if m not in best or score > best[m][1]:
            best[m] = (u, score)
    out: dict[str, list[str]] = defaultdict(list)
    for m, (u, _) in sorted(best.items()):
        out[u].append(m)
    _cache.update(t=now, totm=dict(out))
    return dict(out)


def for_user(uid: str, profile: dict | None = None, owned_groups: list[dict] | None = None,
             top10: set | None = None, live: dict | None = None) -> list[dict]:
    rows = db.q("SELECT status, r_multiple, closed_at, sigma_dir, direction FROM ideas WHERE user_id=? AND hidden=0 "
                "AND status<>'withdrawn'", (uid,))
    graded = [r for r in rows if r["status"] in CLOSED]
    wins = sum((r.get("r_multiple") or 0) > 0 for r in graded)
    best, _ = streaks(graded)
    months: dict[str, list] = defaultdict(list)
    for r in graded:
        if r.get("closed_at"):
            months[_month(r["closed_at"])].append(r.get("r_multiple") or 0)
    green = [m for m, rs in months.items() if len(rs) >= 5 and sum(rs) > 0]
    synced = sum(1 for r in graded if r.get("sigma_dir") and r["sigma_dir"] == r["direction"])
    totm = traders_of_the_month().get(uid, [])
    p = profile or {}
    plan = p.get("plan") or "free"
    owned = owned_groups or []
    joined = p.get("created_at")
    try:
        joined_ts = float(joined) if joined is not None and not isinstance(joined, str) else (
            time.mktime(time.strptime(str(joined)[:10], "%Y-%m-%d")) if joined else None)
    except Exception:
        joined_ts = None
    n, g = len(rows), len(graded)
    earned = {
        "verified_live": (bool(live and live.get("account_type") == "real"), None),
        "first_call": (n >= 1, f"{min(n, 1)}/1"),
        "graded_10": (g >= 10, f"{min(g, 10)}/10"), "graded_50": (g >= 50, f"{min(g, 50)}/50"),
        "graded_100": (g >= 100, f"{min(g, 100)}/100"),
        "streak_3": (best >= 3, f"best {best}/3"), "streak_5": (best >= 5, f"best {best}/5"),
        "streak_10": (best >= 10, f"best {best}/10"),
        "sharpshooter": (g >= 20 and wins / g >= 0.6, f"{round(100 * wins / g) if g else 0}% over {g}/20"),
        "home_run": (any((r.get("r_multiple") or 0) >= 3 for r in graded), None),
        "green_month": (bool(green), f"{len(green)} so far" if green else None),
        "trader_of_month": (bool(totm), None),
        "top_10": (bool(top10 and uid in top10), None),
        "in_sync": (synced >= 10, f"{min(synced, 10)}/10"),
        "group_founder": (bool(owned), None),
        "community_builder": (any((x.get("members") or 0) >= 100 for x in owned),
                              f"{max([x.get('members') or 0 for x in owned] or [0])}/100" if owned else None),
        "early_member": (joined_ts is not None and joined_ts < EARLY_UNTIL, None),
        "gold_member": (plan == "gold", None), "platinum_member": (plan == "platinum", None),
        "team": (p.get("role") in ("admin", "moderator"), None),
    }
    out = []
    for bid, icon, name, how in CATALOGUE:
        ok, progress = earned[bid]
        if bid in ("gold_member", "platinum_member", "team") and not ok:
            continue                      # plan/staff badges aren't shown as locked goals
        b = {"id": bid, "icon": icon, "name": name, "how": how, "earned": bool(ok), "progress": None if ok else progress}
        if bid == "trader_of_month" and totm:
            b["name"] = f"Trader of the month ×{len(totm)}" if len(totm) > 1 else "Trader of the month"
            b["months"] = [time.strftime("%B %Y", time.strptime(m, "%Y-%m")) for m in totm]
        if bid == "green_month" and green:
            b["count"] = len(green)
        out.append(b)
    return out


def curve(uid: str, room_ok=None) -> list[dict]:
    """Cumulative R over time for the profile chart."""
    rows = db.q("SELECT r_multiple, closed_at FROM ideas WHERE user_id=? AND hidden=0 AND closed_at IS NOT NULL "
                "AND status IN ('won','lost','expired','closed') ORDER BY closed_at", (uid,))
    total, out = 0.0, []
    for r in rows:
        total += r.get("r_multiple") or 0
        out.append({"t": r["closed_at"], "r": round(total, 2)})
    return out
