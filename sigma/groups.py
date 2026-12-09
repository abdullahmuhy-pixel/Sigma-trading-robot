"""Member groups (like Telegram groups), built on community rooms.

Gold members can run a public group, Platinum members public and private groups (invite code only).
The owner and moderators can do everything. Each group has its own paper-trading record: trades the
group's admins post are graded automatically (see ideas.py, room_id) and groups are ranked by win rate.

Chat, replies, reports and moderation are the community rooms' own (Supabase Realtime + database rules).
Membership is only ever written here, by the server, after the plan and invite checks."""
from __future__ import annotations

import re
import secrets
import time

from . import db, ideas, plans

MIN_RANKED = 5                  # graded trades a group needs before it is ranked
LIMITS = {"free": {"public": 0, "private": 0, "total": 0},
          "gold": {"public": 1, "private": 0, "total": 1},
          "platinum": {"public": 3, "private": 3, "total": 3}}
MAX_PRIVATE_MEMBERS = 500
FREE_OFFICIAL = 2              # official groups a Free member can join (on top of General)


class GroupError(ValueError):
    pass


# Channels a group can have (Discord-style). The group's own room is always its main "chat".
CHANNELS = {
    "announcements": ("announcements", "📣", "News from the group's admins.", True),
    "intro": ("introduce-yourself", "👋", "Say hi: where you trade from, your markets and your style.", False),
    "analysis": ("share-analysis", "📊", "Your charts and reads - explain your reasoning.", False),
    "setups": ("trade-setups", "🎯", "Setups you're watching: entry, stop, target and why.", False),
    "wins": ("share-wins", "🏆", "Trades that worked - and what you did right.", False),
    "failed": ("failed-setups", "💥", "Trades that failed. No shame - this is where the learning is.", False),
    "media": ("selfies-and-lifestyle", "📸", "Your setup, your desk, your trading life.", False),
    "voice": ("voice-notes", "🎙️", "Talk it through - record a voice note.", False),
    "education": ("learning-and-questions", "📚", "Questions, books, courses and resources.", False),
    "news": ("news-and-events", "📰", "Market news and the economic calendar.", False),
    "offtopic": ("off-topic", "☕", "Anything that isn't trading.", False),
}
DEFAULT_CHANNELS = ["announcements", "intro", "analysis", "setups", "wins", "failed"]
MAX_CHANNELS = 20


def _pg() -> bool:
    return db.backend() == "postgres"


def T(name: str) -> str:
    """public.rooms / public.group_members on Postgres (the community schema), plain names in tests."""
    return f"public.{name}" if _pg() else name


def U() -> str:
    return "?::uuid" if _pg() else "?"


def _code() -> str:
    return "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8))


def _now_sql() -> str:
    return "now()" if _pg() else "CURRENT_TIMESTAMP"


def role(room: str, uid: str | None) -> str | None:
    if not uid:
        return None
    r = db.q1(f"SELECT role FROM {T('group_members')} WHERE room_id=? AND user_id={U()}", (room, uid))
    return r["role"] if r else None


def get_room(room: str) -> dict | None:
    return db.q1(f"SELECT * FROM {T('rooms')} WHERE id=? AND kind='group'", (room,))


def _staff(user: dict) -> bool:
    return bool(user.get("owner") or user.get("role") in ("admin", "moderator"))


def _admin(user: dict, room: str) -> dict:
    g = get_room(room)
    if not g:
        raise GroupError("Group not found.")
    if not (_staff(user) or role(room, user.get("id")) in ("owner", "admin")):
        raise GroupError("Only the group's admins can do that.")
    return g


def _mod(user: dict, room: str) -> dict:
    """Owner, admins and the moderators they appointed."""
    g = get_room(room)
    if not g:
        raise GroupError("Group not found.")
    if not (_staff(user) or role(room, user.get("id")) in ("owner", "admin", "moderator")):
        raise GroupError("Only the group's moderators can do that.")
    return g


def _clean(text: str | None, n: int) -> str | None:
    t = (text or "").strip()
    return t[:n] if t else None


# ---------------------------------------------------------------- create / edit

def create(user: dict, name: str, description: str = "", visibility: str = "public", locked: bool = False,
           rules: str = "", icon: str = "", channels: list[str] | None = None) -> dict:
    uid = user.get("id")
    if not uid:
        raise GroupError("Sign in with your PipsTribe account to create a group.")
    name = (name or "").strip()
    if not 3 <= len(name) <= 40:
        raise GroupError("Give the group a name of 3-40 characters.")
    if visibility not in ("public", "private"):
        raise GroupError("A group is public or private.")
    plan = plans.effective(user)
    have = db.q(f"SELECT visibility FROM {T('rooms')} WHERE kind='group' AND owner_id={U()}", (uid,))
    if not _staff(user):
        lim = LIMITS[plan]
        if lim["total"] == 0:
            raise plans.PlanLimit("Creating groups is part of Gold (public) and Platinum (public and private).", "gold")
        if lim[visibility] == 0:
            raise plans.PlanLimit("Private groups are part of Platinum.", "platinum")
        if len(have) >= lim["total"] or sum(h["visibility"] == visibility for h in have) >= lim[visibility]:
            more = " Platinum lets you run 3." if plan == "gold" else ""
            raise plans.PlanLimit(f"{plans.PLANS[plan]['name']} includes {lim['total']} group"
                                  f"{'s' if lim['total'] > 1 else ''}.{more}", "platinum")
    if db.q1(f"SELECT id FROM {T('rooms')} WHERE kind='group' AND lower(name)=lower(?)", (name,)):
        raise GroupError("There's already a group with that name.")
    slug = "g-" + (re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:18] or "group") + "-" + secrets.token_hex(2)
    db.execute(f"INSERT INTO {T('rooms')} (id, name, description, kind, icon, sort, locked, min_plan, owner_id, "
               f"visibility, invite_code, rules) VALUES (?,?,?,'group',?,500,?,'free',{U()},?,?,?)",
               (slug, name, _clean(description, 300), (icon or "👥")[:4], bool(locked), uid, visibility, _code(),
                _clean(rules, 1000)))
    db.execute(f"INSERT INTO {T('group_members')} (room_id, user_id, role) VALUES (?, {U()}, 'owner')", (slug, uid))
    for i, key in enumerate(DEFAULT_CHANNELS if channels is None else channels):
        if key in CHANNELS:
            _insert_channel(slug, key, i + 1)
    return detail(user, slug)


def _insert_channel(room: str, key: str, sort: int, name: str | None = None, icon: str | None = None,
                    locked: bool | None = None) -> str:
    if key in CHANNELS:
        n, ic, desc, lk = CHANNELS[key]
        cid = f"{room}--{key}"
    else:                                             # a custom channel
        n = re.sub(r"[^a-z0-9-]+", "-", (name or "").lower()).strip("-")[:30]
        if len(n) < 2:
            raise GroupError("Give the channel a name of at least 2 letters.")
        ic, desc, lk, key = (icon or "#")[:4], None, False, "custom"
        cid = f"{room}--c-{n[:20]}-{secrets.token_hex(2)}"
    if db.q1(f"SELECT id FROM {T('rooms')} WHERE id=?", (cid,)):
        raise GroupError("The group already has that channel.")
    db.execute(f"INSERT INTO {T('rooms')} (id, name, description, kind, icon, sort, locked, min_plan, parent_id, "
               f"channel_type) VALUES (?,?,?,'channel',?,?,?,'free',?,?)",
               (cid, n, desc, ic, sort, bool(lk if locked is None else locked), room, key))
    return cid


def channels(room: str) -> list[dict]:
    return db.q(f"SELECT id, name, description, icon, sort, locked, channel_type FROM {T('rooms')} "
                f"WHERE parent_id=? ORDER BY sort, id", (room,))


def add_channel(user: dict, room: str, key: str = "", name: str = "", icon: str = "", locked: bool = False) -> list[dict]:
    _admin(user, room)
    have = channels(room)
    if len(have) >= MAX_CHANNELS:
        raise GroupError(f"A group can have {MAX_CHANNELS} channels.")
    _insert_channel(room, key if key in CHANNELS else "custom", max([c["sort"] or 0 for c in have] or [0]) + 1,
                    name, icon, locked if key not in CHANNELS else None)
    return channels(room)


def update_channel(user: dict, room: str, channel: str, locked: bool | None = None, name: str | None = None) -> list[dict]:
    _admin(user, room)
    if not db.q1(f"SELECT id FROM {T('rooms')} WHERE id=? AND parent_id=?", (channel, room)):
        raise GroupError("Channel not found.")
    if locked is not None:
        db.execute(f"UPDATE {T('rooms')} SET locked=? WHERE id=?", (bool(locked), channel))
    if name:
        n = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")[:30]
        if len(n) >= 2:
            db.execute(f"UPDATE {T('rooms')} SET name=? WHERE id=?", (n, channel))
    return channels(room)


def remove_channel(user: dict, room: str, channel: str) -> list[dict]:
    _admin(user, room)
    db.execute(f"DELETE FROM {T('rooms')} WHERE id=? AND parent_id=?", (channel, room))
    return channels(room)


def update(user: dict, room: str, **f) -> dict:
    g = _admin(user, room)
    upd = {}
    if f.get("name") is not None:
        n = f["name"].strip()
        if not 3 <= len(n) <= 40:
            raise GroupError("Give the group a name of 3-40 characters.")
        upd["name"] = n
    if f.get("description") is not None:
        upd["description"] = _clean(f["description"], 300)
    if f.get("rules") is not None:
        upd["rules"] = _clean(f["rules"], 1000)
    if f.get("locked") is not None:
        upd["locked"] = bool(f["locked"])
    if f.get("mod_bot") is not None:
        if g.get("official") and not f["mod_bot"]:
            raise GroupError("PipsTribe's moderation robot always runs in the official groups.")
        upd["mod_bot"] = bool(f["mod_bot"])
    if f.get("allow_links") is not None:
        upd["allow_links"] = bool(f["allow_links"])
    if f.get("icon"):
        upd["icon"] = f["icon"][:4]
    if f.get("visibility") and f["visibility"] != g["visibility"]:
        if f["visibility"] == "private" and not _staff(user) and plans.effective(user) != "platinum":
            raise plans.PlanLimit("Private groups are part of Platinum.", "platinum")
        upd["visibility"] = f["visibility"]
    if upd:
        db.execute(f"UPDATE {T('rooms')} SET {','.join(k + '=?' for k in upd)} WHERE id=?", (*upd.values(), room))
    return detail(user, room)


def delete(user: dict, room: str) -> None:
    g = get_room(room)
    if not g:
        raise GroupError("Group not found.")
    if not (_staff(user) or str(g["owner_id"]) == user.get("id")):
        raise GroupError("Only the group's owner can delete it.")
    if g.get("official") and not _staff(user):
        raise GroupError("Official groups can't be deleted.")
    db.execute(f"DELETE FROM {T('rooms')} WHERE id=?", (room,))


def reset_invite(user: dict, room: str) -> str:
    _admin(user, room)
    code = _code()
    db.execute(f"UPDATE {T('rooms')} SET invite_code=? WHERE id=?", (code, room))
    return code


# ---------------------------------------------------------------- membership

def _add(room: str, uid: str) -> None:
    if role(room, uid):
        return
    db.execute(f"INSERT INTO {T('group_members')} (room_id, user_id, role) VALUES (?, {U()}, 'member')", (room, uid))


def official_joined(uid: str) -> list[str]:
    return [r["room_id"] for r in db.q(
        f"SELECT m.room_id FROM {T('group_members')} m JOIN {T('rooms')} r ON r.id = m.room_id "
        f"WHERE m.user_id={U()} AND r.official AND r.id <> 'general' ORDER BY m.joined_at", (uid,))]


def join(user: dict, room: str) -> dict:
    g = get_room(room)
    if not g:
        raise GroupError("Group not found.")
    if g["visibility"] != "public":
        raise GroupError("This group is private - you need an invite link from its admins.")
    if g.get("official") and room != "general" and not _staff(user) and plans.effective(user) == "free" \
            and not role(room, user["id"]):
        have = official_joined(user["id"])
        if len(have) >= FREE_OFFICIAL:
            raise plans.PlanLimit(f"Free includes {FREE_OFFICIAL} official groups (plus General) - leave one to switch, "
                                  "or get Gold to join them all.", "gold")
    _add(room, user["id"])
    return detail(user, room)


def join_code(user: dict, code: str) -> dict:
    g = db.q1(f"SELECT * FROM {T('rooms')} WHERE kind='group' AND invite_code=?", ((code or "").strip().upper(),))
    if not g:
        raise GroupError("That invite link isn't valid any more. Ask the group's admins for a new one.")
    if g["visibility"] == "private" and (g.get("member_count") or 0) >= MAX_PRIVATE_MEMBERS:
        raise GroupError("This group is full.")
    _add(g["id"], user["id"])
    return detail(user, g["id"])


def leave(user: dict, room: str) -> None:
    r = role(room, user.get("id"))
    if r == "owner":
        raise GroupError("You own this group - delete it, or make someone else an admin and ask the PipsTribe team to transfer it.")
    db.execute(f"DELETE FROM {T('group_members')} WHERE room_id=? AND user_id={U()}", (room, user["id"]))


def manage(user: dict, room: str, member: str, action: str) -> None:
    """Owner: chooses admins. Owner and admins: appoint moderators. Moderators: remove ordinary members."""
    _mod(user, room)
    mine = "staff" if _staff(user) else role(room, user["id"])
    target = role(room, member)
    if not target:
        raise GroupError("That person isn't in the group.")
    if target == "owner":
        raise GroupError("The owner can't be changed.")
    if action in ("promote", "demote") and mine not in ("staff", "owner"):
        raise GroupError("Only the owner can choose admins.")
    if action in ("make_mod", "unmod"):
        if mine not in ("staff", "owner", "admin"):
            raise GroupError("Only the owner and admins can appoint moderators.")
        if target == "admin":
            raise GroupError("Admins already moderate the group.")
        db.execute(f"UPDATE {T('group_members')} SET role=? WHERE room_id=? AND user_id={U()}",
                   ("moderator" if action == "make_mod" else "member", room, member))
        return
    if action == "remove" and mine == "moderator" and target != "member":
        raise GroupError("Moderators can only remove members.")
    if action == "promote":
        db.execute(f"UPDATE {T('group_members')} SET role='admin' WHERE room_id=? AND user_id={U()}", (room, member))
    elif action == "demote":
        db.execute(f"UPDATE {T('group_members')} SET role='member' WHERE room_id=? AND user_id={U()}", (room, member))
    elif action == "remove":
        if target == "admin" and not (_staff(user) or role(room, user["id"]) == "owner"):
            raise GroupError("Only the owner can remove an admin.")
        db.execute(f"DELETE FROM {T('group_members')} WHERE room_id=? AND user_id={U()}", (room, member))
    else:
        raise GroupError("Unknown action.")


def members(room: str, limit: int = 200) -> list[dict]:
    rows = db.q(f"SELECT {'user_id::text' if _pg() else 'user_id'} user_id, role, joined_at FROM {T('group_members')} "
                f"WHERE room_id=? ORDER BY CASE role WHEN 'owner' THEN 0 WHEN 'admin' THEN 1 WHEN 'moderator' THEN 2 ELSE 3 END, joined_at "
                f"LIMIT ?", (room, limit))
    people = ideas.profiles(r["user_id"] for r in rows)
    return [{**r, "joined_at": str(r["joined_at"]), **{k: (people.get(r["user_id"]) or {}).get(k)
            for k in ("username", "display_name", "avatar_url", "country", "plan")}} for r in rows]


# ---------------------------------------------------------------- reading

def record(room: str) -> dict:
    rows = db.q("SELECT * FROM ideas WHERE room_id=? AND hidden=0 AND status<>'withdrawn'", (room,))
    s = ideas.stats(rows)
    s["ranked"] = s["closed"] >= MIN_RANKED
    return s


def _card(g: dict, uid: str | None, my: dict) -> dict:
    owner = ideas.profiles([str(g["owner_id"])]).get(str(g["owner_id"])) or {}
    return {"id": g["id"], "name": g["name"], "description": g.get("description"), "icon": g.get("icon") or "👥",
            "visibility": g["visibility"], "locked": bool(g.get("locked")), "members": g.get("member_count") or 0,
            "official": bool(g.get("official")),
            "rules": g.get("rules"), "created_at": str(g.get("created_at") or ""),
            "owner": {"id": str(g["owner_id"]), "username": owner.get("username"), "display_name": owner.get("display_name"),
                      "avatar_url": owner.get("avatar_url"), "plan": owner.get("plan")},
            "my_role": my.get(g["id"]), "record": record(g["id"])}


def _mine(uid: str | None) -> dict:
    if not uid:
        return {}
    return {r["room_id"]: r["role"] for r in
            db.q(f"SELECT room_id, role FROM {T('group_members')} WHERE user_id={U()}", (uid,))}


def directory(uid: str | None, sort: str = "rank", q: str = "") -> list[dict]:
    """Public groups, ranked by win rate (groups with too few graded trades come after the ranked ones)."""
    where, args = "kind='group' AND visibility='public' AND NOT official", []
    if q:
        where += " AND lower(name) LIKE ?"
        args.append(f"%{q.lower().strip()}%")
    rows = db.q(f"SELECT * FROM {T('rooms')} WHERE {where} LIMIT 300", args)
    my = _mine(uid)
    out = [_card(g, uid, my) for g in rows]
    if sort == "members":
        out.sort(key=lambda g: g["members"], reverse=True)
    elif sort == "new":
        out.sort(key=lambda g: g["created_at"], reverse=True)
    else:
        out.sort(key=lambda g: (g["record"]["ranked"], g["record"]["win_rate"] or 0, g["record"]["total_r"]), reverse=True)
        rank = 0
        for g in out:
            if g["record"]["ranked"]:
                rank += 1
                g["rank"] = rank
    return out


def official(uid: str | None) -> list[dict]:
    """PipsTribe's own groups (General, gold and the main pairs), in their fixed order."""
    my = _mine(uid)
    rows = db.q(f"SELECT * FROM {T('rooms')} WHERE kind='group' AND official ORDER BY sort, id")
    return [_card(g, uid, my) for g in rows]


def mine(uid: str) -> list[dict]:
    my = _mine(uid)
    if not my:
        return []
    rows = db.q(f"SELECT * FROM {T('rooms')} WHERE kind='group' AND id IN ({','.join('?' * len(my))})", tuple(my))
    return [_card(g, uid, my) for g in rows]


def detail(user: dict | None, room: str) -> dict:
    g = get_room(room)
    if not g:
        raise GroupError("Group not found.")
    uid = (user or {}).get("id")
    my = _mine(uid)
    staff = bool(user) and _staff(user)
    if g["visibility"] == "private" and room not in my and not staff:
        raise GroupError("This group is private.")
    out = _card(g, uid, my)
    if out["my_role"] in ("owner", "admin") or staff:
        out["invite_code"] = g.get("invite_code")
    out["can_post_trades"] = out["my_role"] in ("owner", "admin") or staff
    out["mod_bot"] = bool(g.get("mod_bot", True)) or bool(g.get("official"))
    out["allow_links"] = bool(g.get("allow_links"))
    out["channels"] = channels(room)
    return out


def mod_log(user: dict, room: str | None = None, limit: int = 60) -> list[dict]:
    """What the moderation robot blocked and who it suspended - a group's own log, or everything for staff."""
    if room:
        _mod(user, room)
        rows = db.q(f"SELECT a.* FROM public.mod_actions a JOIN {T('rooms')} r ON r.id = a.room_id "
                    "WHERE coalesce(r.parent_id, r.id) = ? ORDER BY a.created_at DESC LIMIT ?", (room, limit))
    else:
        if not _staff(user):
            raise GroupError("Staff only.")
        rows = db.q("SELECT * FROM public.mod_actions ORDER BY created_at DESC LIMIT ?", (limit,))
    people = ideas.profiles(str(r["user_id"]) for r in rows if r.get("user_id"))
    return [{**{k: (str(v) if k in ("created_at", "user_id") and v is not None else v) for k, v in r.items()},
             "username": (people.get(str(r.get("user_id"))) or {}).get("username")} for r in rows]
