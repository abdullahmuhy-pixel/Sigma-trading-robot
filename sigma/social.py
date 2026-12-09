"""Trade ideas as social posts: comments, reposts and share links (likes live in ideas.like).

- Anyone signed in can comment on or repost an idea they can see: personal ideas and trades in public groups.
  Trades in private groups stay inside the group (comments yes, for members; reposts no).
- Comments go through the same anti-scam rules as the community chat: no outside links (TradingView chart
  links are fine), no phone numbers or WhatsApp/Telegram handles, no 'account management' or money requests.
- A repost puts the idea back at the top of the community feed (and on the reposter's profile) with
  "@name reposted" and an optional note; tapping Repost again takes it back.
- The idea's author is told about new comments and reposts (in-app alert + phone notification, kind 'social')."""
from __future__ import annotations

import re
import time

from . import db

MAX_COMMENT = 500
MAX_NOTE = 280
RATE = (8, 60)                # at most 8 comments a minute per member


class SocialError(ValueError):
    pass


_LINK = re.compile(r"(https?://|www\.|\b[a-z0-9-]+\.(com|net|org|io|co|me|ly|gg|xyz|info|biz|link|site|online|app)\b|t\.me/|wa\.me/)", re.I)
_SAFE = re.compile(r"https?://(www\.)?(tradingview\.com|tvc\.tradingview\.com|s3\.tradingview\.com)/\S*", re.I)
_PHONE = re.compile(r"\+?\d[\d\s().-]{8,}\d")
_SCAM = re.compile(r"\b(whats\s?app|telegram|signal app|inbox me|dm me|text me|account manag\w*|manage your (account|funds|money)|"
                   r"invest(ment)? (plan|with me|package)|guaranteed (profit|return)|double your|send (me )?(money|usdt|btc|funds)|"
                   r"(usdt|btc|bitcoin|wallet) address|recovery (expert|agent)|binary options? expert)\b", re.I)


def check_text(body: str) -> str | None:
    """Why this text can't be posted, or None."""
    t = _SAFE.sub(" ", body)
    if _LINK.search(t):
        return "Links aren't allowed in comments (TradingView chart links are fine)."
    if _PHONE.search(t):
        return "Phone numbers aren't allowed - keep contact inside PipsTribe."
    if _SCAM.search(t):
        return ("That looks like a request to move off PipsTribe or to handle money - not allowed. "
                "PipsTribe staff will never ask you for money.")
    return None


def _idea(idea_id: int) -> dict:
    t = db.q1("SELECT * FROM ideas WHERE id=? AND hidden=0 AND status<>'withdrawn'", (idea_id,))
    if not t:
        raise SocialError("Idea not found.")
    return t


def can_see(t: dict, viewer: dict | None) -> bool:
    """Personal ideas and public-group trades: everyone signed in. Private-group trades: that group's members."""
    if not t.get("room_id"):
        return True
    from . import groups, ideas
    if t["room_id"] in ideas._public_rooms():
        return True
    try:
        groups.detail(viewer, t["room_id"])
        return True
    except Exception:
        return False


def _blocked(author: str, uid: str) -> bool:
    if db.backend() != "postgres" or author == uid:
        return False
    try:
        return bool(db.q1("SELECT 1 x FROM public.user_blocks WHERE blocker::text=? AND blocked::text=?", (author, uid)))
    except Exception:
        return False


def _tell(t: dict, actor: str, kind: str, text: str = "") -> None:
    if t["user_id"] == actor:
        return
    from . import ideas, members, push
    p = ideas.profiles([actor]).get(actor) or {}
    who = "@" + (p.get("username") or "a trader")
    title = f"{who} {'commented on' if kind == 'comment' else 'reposted'} your {t['symbol']} idea"
    body = (text[:140] if text else "Tap to see it.")
    db.insert("alerts", {"created_at": time.time(), "symbol": t["symbol"], "title": title, "body": body,
                         "kind": "social", "user_id": t["user_id"]})
    with members.run_as({"id": t["user_id"], "owner": False}):
        push.notify(title, body, f"/app/#idea/{t['id']}", tag=f"idea-{t['id']}", kind="social")


def _count(idea_id: int) -> None:
    c = db.q1("SELECT COUNT(*) n FROM idea_comments WHERE idea_id=? AND deleted=0", (idea_id,))["n"]
    r = db.q1("SELECT COUNT(*) n FROM idea_reposts WHERE idea_id=?", (idea_id,))["n"]
    db.update("ideas", idea_id, {"comments": c, "reposts": r})


# ------------------------------------------------------------------ comments
def comments(idea_id: int, viewer: dict | None) -> list[dict]:
    t = _idea(idea_id)
    if not can_see(t, viewer):
        raise SocialError("Idea not found.")
    from . import ideas
    rows = db.q("SELECT * FROM idea_comments WHERE idea_id=? AND deleted=0 ORDER BY id LIMIT 300", (idea_id,))
    people = ideas.profiles(r["user_id"] for r in rows)
    me = (viewer or {}).get("id")
    staff = bool(viewer and (viewer.get("owner") or viewer.get("role") in ("admin", "moderator")))
    out = []
    for r in rows:
        p = people.get(r["user_id"]) or {}
        out.append({"id": r["id"], "body": r["body"], "created_at": r["created_at"],
                    "can_delete": bool(me and (me == r["user_id"] or me == t["user_id"] or staff)),
                    "author": {"id": r["user_id"], "username": p.get("username") or "trader", "display_name": p.get("display_name"),
                               "avatar_url": p.get("avatar_url"), "role": p.get("role") or "member",
                               "is_verified": bool(p.get("is_verified")), "plan": p.get("plan") or "free"}})
    return out


def comment(viewer: dict, idea_id: int, body: str) -> dict:
    uid = viewer["id"]
    t = _idea(idea_id)
    if not can_see(t, viewer):
        raise SocialError("Idea not found.")
    body = re.sub(r"\n{3,}", "\n\n", str(body or "").strip())
    if not body:
        raise SocialError("Write a comment first.")
    if len(body) > MAX_COMMENT:
        raise SocialError(f"Keep comments under {MAX_COMMENT} characters.")
    if _blocked(t["user_id"], uid):
        raise SocialError("You can't comment on this trader's ideas.")
    why = check_text(body)
    if why:
        raise SocialError(why)
    n, secs = RATE
    if db.q1("SELECT COUNT(*) n FROM idea_comments WHERE user_id=? AND created_at>?", (uid, time.time() - secs))["n"] >= n:
        raise SocialError("Slow down - try again in a minute.")
    cid = db.insert("idea_comments", {"idea_id": idea_id, "user_id": uid, "body": body, "created_at": time.time()})
    _count(idea_id)
    _tell(t, uid, "comment", body)
    from . import follows
    told = follows.mention(uid, t, body, can_see)
    return {"id": cid, "mentioned": told}


def delete_comment(viewer: dict, comment_id: int) -> dict:
    c = db.q1("SELECT * FROM idea_comments WHERE id=? AND deleted=0", (comment_id,))
    if not c:
        raise SocialError("Comment not found.")
    t = db.q1("SELECT user_id FROM ideas WHERE id=?", (c["idea_id"],)) or {}
    staff = viewer.get("owner") or viewer.get("role") in ("admin", "moderator")
    if viewer["id"] not in (c["user_id"], t.get("user_id")) and not staff:
        raise SocialError("You can only delete your own comments, or comments on your own idea.")
    db.execute("UPDATE idea_comments SET deleted=1 WHERE id=?", (comment_id,))
    _count(c["idea_id"])
    return {"ok": True}


# ------------------------------------------------------------------ reposts
def repost(viewer: dict, idea_id: int, note: str | None = None) -> dict:
    """Toggles a repost. Only ideas everyone can see (personal ideas, public-group trades) can be reposted."""
    uid = viewer["id"]
    t = _idea(idea_id)
    from . import ideas
    if t.get("room_id") and t["room_id"] not in ideas._public_rooms():
        raise SocialError("Trades in private groups stay inside the group.")
    if t["user_id"] == uid:
        raise SocialError("You can't repost your own idea - share it instead.")
    if db.q1("SELECT 1 x FROM idea_reposts WHERE idea_id=? AND user_id=?", (idea_id, uid)):
        db.execute("DELETE FROM idea_reposts WHERE idea_id=? AND user_id=?", (idea_id, uid))
        _count(idea_id)
        return {"reposted": False, "reposts": db.q1("SELECT reposts FROM ideas WHERE id=?", (idea_id,))["reposts"]}
    note = (str(note or "").strip()[:MAX_NOTE]) or None
    if note:
        why = check_text(note)
        if why:
            raise SocialError(why)
    if _blocked(t["user_id"], uid):
        raise SocialError("You can't repost this trader's ideas.")
    db.execute("INSERT OR IGNORE INTO idea_reposts (idea_id, user_id, note, created_at) VALUES (?,?,?,?)",
               (idea_id, uid, note, time.time()))
    _count(idea_id)
    _tell(t, uid, "repost", note or "")
    return {"reposted": True, "reposts": db.q1("SELECT reposts FROM ideas WHERE id=?", (idea_id,))["reposts"]}


def reposts_between(newest: float | None, oldest: float, user_id=None, limit: int = 60) -> list[dict]:
    """Reposts made in a time window (for weaving into a feed page), optionally only by one member."""
    where, args = ["r.created_at>=?"], [oldest]
    if newest is not None:
        where.append("r.created_at<?"); args.append(newest)
    if isinstance(user_id, (list, tuple, set)):
        ids = list(user_id) or [""]
        where.append(f"r.user_id IN ({','.join('?' * len(ids))})"); args.extend(ids)
    elif user_id:
        where.append("r.user_id=?"); args.append(user_id)
    return db.q("SELECT r.idea_id, r.user_id, r.note, r.created_at FROM idea_reposts r JOIN ideas i ON i.id=r.idea_id "
                f"WHERE {' AND '.join(where)} AND i.hidden=0 AND i.status<>'withdrawn' ORDER BY r.created_at DESC LIMIT ?",
                (*args, limit))
