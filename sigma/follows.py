"""Following, Instagram-style: anyone signed in can follow any trader (one-way, no approval).

- A profile shows Followers and Following counts; tapping either lists the people, each with a Follow button.
- The Ideas feed gets a Following tab: ideas and reposts from the traders you follow.
- When someone follows you, you get an alert (kind 'social'). When a trader you follow posts a new idea,
  you get a phone notification (kind 'following') - both can be turned off under Notifications.
- Blocking works both ways: a blocked pair can't follow each other, and existing follows between them
  are hidden from counts and lists."""
from __future__ import annotations

import re
import time

from . import db

RATE = (60, 3600)                 # at most 60 follows an hour per member (stops follow-spam bots)
MAX_FANOUT = 2000                 # phone notifications per new idea
_MENTION = re.compile(r"(?<![\w@])@([A-Za-z0-9_]{3,30})")


class FollowError(ValueError):
    pass


def _pg() -> bool:
    return db.backend() == "postgres"


def _block_sql(a: str, b: str) -> str:
    """SQL condition: no block either way between columns a and b (postgres only; '' elsewhere)."""
    if not _pg():
        return ""
    return (f" AND NOT EXISTS (SELECT 1 FROM public.user_blocks k WHERE (k.blocker::text={a} AND k.blocked::text={b}) "
            f"OR (k.blocker::text={b} AND k.blocked::text={a}))")


def blocked_either(a: str, b: str) -> bool:
    if not _pg() or a == b:
        return False
    try:
        return bool(db.q1("SELECT 1 x FROM public.user_blocks WHERE (blocker::text=? AND blocked::text=?) "
                          "OR (blocker::text=? AND blocked::text=?)", (a, b, b, a)))
    except Exception:
        return False


def counts(uid: str) -> dict:
    fr = db.q1("SELECT COUNT(*) n FROM follows f WHERE f.followee=?" + _block_sql("f.follower", "f.followee"), (uid,))["n"]
    fg = db.q1("SELECT COUNT(*) n FROM follows f WHERE f.follower=?" + _block_sql("f.follower", "f.followee"), (uid,))["n"]
    return {"followers": fr, "following": fg}


def relation(viewer: str | None, uid: str) -> dict:
    if not viewer or viewer == uid:
        return {"i_follow": False, "follows_me": False, "me": viewer == uid}
    rows = db.q("SELECT follower FROM follows WHERE (follower=? AND followee=?) OR (follower=? AND followee=?)",
                (viewer, uid, uid, viewer))
    who = {r["follower"] for r in rows}
    return {"i_follow": viewer in who, "follows_me": uid in who, "me": False}


def summary(viewer: str | None, uid: str) -> dict:
    return {**counts(uid), **relation(viewer, uid)}


def ids_following(uid: str) -> list[str]:
    return [r["followee"] for r in db.q("SELECT f.followee FROM follows f WHERE f.follower=?"
                                         + _block_sql("f.follower", "f.followee"), (uid,))]


def toggle(viewer: dict, username: str) -> dict:
    from . import ideas
    me = viewer["id"]
    p = ideas.user_by_name(username)
    if not p:
        raise FollowError("No trader with that username.")
    uid = p["id"]
    if uid == me:
        raise FollowError("You can't follow yourself.")
    if db.q1("SELECT 1 x FROM follows WHERE follower=? AND followee=?", (me, uid)):
        db.execute("DELETE FROM follows WHERE follower=? AND followee=?", (me, uid))
        return {**counts(uid), "i_follow": False}
    if blocked_either(me, uid):
        raise FollowError("You can't follow this trader.")
    n, secs = RATE
    if db.q1("SELECT COUNT(*) n FROM follows WHERE follower=? AND created_at>?", (me, time.time() - secs))["n"] >= n:
        raise FollowError("You've followed a lot of traders in the last hour - try again later.")
    db.execute("INSERT OR IGNORE INTO follows (follower, followee, created_at) VALUES (?,?,?)", (me, uid, time.time()))
    _tell_followed(me, uid)
    return {**counts(uid), "i_follow": True}


def _tell_followed(me: str, uid: str) -> None:
    """'@x started following you' - once a day per pair, so follow/unfollow toggling can't spam."""
    key = f"fnote:{me}:{uid}"
    last = (db.kv_get(key) or {}).get("t", 0)
    if time.time() - last < 86400:
        return
    db.kv_set(key, {"t": time.time()})
    from . import ideas, members, push
    p = ideas.profiles([me]).get(me) or {}
    name = p.get("username") or "a trader"
    title = f"@{name} started following you"
    db.insert("alerts", {"created_at": time.time(), "symbol": "", "title": title, "body": "Tap to see their profile.",
                         "kind": "social", "user_id": uid})
    try:
        with members.run_as({"id": uid, "owner": False}):
            push.notify(title, "Tap to see their profile.", f"/app/#@{name}", tag=f"follow-{me}", kind="social")
    except Exception:
        pass


def people(username: str, which: str, viewer: str | None, before: float | None = None, limit: int = 50) -> dict:
    """Followers or following of a trader, newest first, each with whether the viewer follows them."""
    from . import ideas
    p = ideas.user_by_name(username)
    if not p:
        raise FollowError("No trader with that username.")
    uid = p["id"]
    col, other = ("followee", "follower") if which == "followers" else ("follower", "followee")
    where, args = [f"f.{col}=?"], [uid]
    if before:
        where.append("f.created_at<?"); args.append(before)
    rows = db.q(f"SELECT f.{other} uid, f.created_at FROM follows f WHERE {' AND '.join(where)}"
                + _block_sql("f.follower", "f.followee") + " ORDER BY f.created_at DESC LIMIT ?", (*args, limit))
    ids = [r["uid"] for r in rows]
    mine = set()
    if viewer and ids:
        mine = {r["followee"] for r in db.q("SELECT followee FROM follows WHERE follower=? AND followee IN ("
                                             + ",".join("?" * len(ids)) + ")", (viewer, *ids))}
    prof = ideas.profiles(ids)
    out = [{**ideas._who(r["uid"], prof), "since": r["created_at"], "i_follow": r["uid"] in mine,
            "me": r["uid"] == viewer} for r in rows if r["uid"] in prof or not _pg()]
    return {"username": p["username"], "which": which, "people": out,
            "next": rows[-1]["created_at"] if len(rows) == limit else None}


def suggestions(viewer: str | None, limit: int = 8) -> list[dict]:
    """Traders worth following: the 30-day leaderboard first, then the most-followed - minus anyone the viewer
    already follows, has blocked or is blocked by."""
    from . import ideas
    skip = set(ids_following(viewer)) | {viewer} if viewer else set()
    out, seen = [], set()
    for b in ideas.leaderboard(30)[:30]:
        if b["user_id"] not in skip and b["user_id"] not in seen:
            seen.add(b["user_id"])
            out.append({"id": b["user_id"], "why": f"#{b['rank']} on the leaderboard · {b['total_r']:+.1f}R"})
    for r in db.q("SELECT followee, COUNT(*) n FROM follows GROUP BY followee ORDER BY n DESC LIMIT 40"):
        if r["followee"] not in skip and r["followee"] not in seen:
            seen.add(r["followee"])
            out.append({"id": r["followee"], "why": f"{r['n']} follower{'s' if r['n'] != 1 else ''}"})
    if viewer:
        out = [o for o in out if not blocked_either(viewer, o["id"])]
    out = out[:limit]
    prof = ideas.profiles(o["id"] for o in out)
    res = []
    for o in out:
        if _pg() and o["id"] not in prof:
            continue
        c = counts(o["id"])
        res.append({**ideas._who(o["id"], prof), "why": o["why"], "followers": c["followers"], "i_follow": False})
    return res


def notify_followers(t: dict) -> None:
    """Phone notification to followers when a trader posts a new idea everyone can see."""
    from . import ideas, members, push
    if t.get("room_id") and t["room_id"] not in ideas._public_rooms():
        return
    subs = db.q("SELECT DISTINCT f.follower FROM follows f JOIN push_subs p ON p.user_id=f.follower WHERE f.followee=?"
                + _block_sql("f.follower", "f.followee") + f" LIMIT {MAX_FANOUT}", (t["user_id"],))
    if not subs:
        return
    p = ideas.profiles([t["user_id"]]).get(t["user_id"]) or {}
    side = "BUY" if t["direction"] > 0 else "SELL"
    title = f"@{p.get('username') or 'a trader'} posted a {side} idea on {t['symbol']}"
    body = (t.get("body") or f"{t['timeframe']} · R:R 1:{(t.get('rr') or 0):.1f}")[:140]
    for s in subs:
        try:
            with members.run_as({"id": s["follower"], "owner": False}):
                push.notify(title, body, f"/app/#idea/{t['id']}", tag=f"idea-{t['id']}", kind="following")
        except Exception:
            pass


def mention(actor: str, t: dict, body: str, viewer_can_see) -> list[str]:
    """Tell members @mentioned in a comment (up to 5, only if they can see the idea; never the actor;
    the idea's author already gets a comment alert)."""
    from . import ideas, members, push
    names = list(dict.fromkeys(m.lower() for m in _MENTION.findall(body or "")))[:5]
    told = []
    who = (ideas.profiles([actor]).get(actor) or {}).get("username") or "a trader"
    for n in names:
        p = ideas.user_by_name(n)
        if not p or p["id"] in (actor, t["user_id"]) or blocked_either(actor, p["id"]):
            continue
        if not viewer_can_see(t, {"id": p["id"], "role": p.get("role")}):
            continue
        title = f"@{who} mentioned you on a {t['symbol']} idea"
        db.insert("alerts", {"created_at": time.time(), "symbol": t["symbol"], "title": title, "body": body[:140],
                             "kind": "social", "user_id": p["id"]})
        try:
            with members.run_as({"id": p["id"], "owner": False}):
                push.notify(title, body[:140], f"/app/#idea/{t['id']}", tag=f"idea-{t['id']}", kind="social")
        except Exception:
            pass
        told.append(p["username"])
    return told
