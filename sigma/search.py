"""Community search: find traders (by username or display name) and groups (by name or description).

People: exact/prefix username matches first, then by follower count. Anyone blocked either way is left out.
Groups: public and official groups, plus private groups the viewer is already in - private groups
they aren't in never show up (those are joined with an invite link or code)."""
from __future__ import annotations

import re

from . import db

LIMIT = 20


def _norm(q: str) -> str:
    q = (q or "").strip().lstrip("@#")
    return re.sub(r"[%_\\]", "", q)[:40]


def people(q: str, viewer: str | None, limit: int = LIMIT) -> list[dict]:
    from . import follows, ideas
    q = _norm(q)
    if len(q) < 2 or db.backend() != "postgres":
        return []
    like = f"%{q.lower()}%"
    blocks = ("" if not viewer else
              " AND NOT EXISTS (SELECT 1 FROM public.user_blocks k WHERE (k.blocker::text=? AND k.blocked=p.id) "
              "OR (k.blocked::text=? AND k.blocker=p.id))")
    args = [like, like] + ([viewer, viewer] if viewer else []) + [q.lower(), q.lower() + "%"]
    rows = db.q("SELECT p.id::text id, p.username, p.display_name, p.avatar_url, p.role, p.is_verified, p.country, "
                "CASE WHEN p.plan_until IS NULL OR p.plan_until > now() THEN p.plan ELSE 'free' END plan "
                "FROM public.profiles p WHERE p.username IS NOT NULL AND (lower(p.username) LIKE ? OR lower(coalesce(p.display_name,'')) LIKE ?)"
                + blocks + " ORDER BY (lower(p.username)=?) DESC, (lower(p.username) LIKE ?) DESC, p.username LIMIT 60", tuple(args))
    if not rows:
        return []
    ids = [r["id"] for r in rows]
    mark = ",".join("?" * len(ids))
    fol = {r["followee"]: r["n"] for r in db.q(f"SELECT followee, COUNT(*) n FROM follows WHERE followee IN ({mark}) GROUP BY followee", tuple(ids))}
    mine = set()
    if viewer:
        mine = {r["followee"] for r in db.q(f"SELECT followee FROM follows WHERE follower=? AND followee IN ({mark})", (viewer, *ids))}
    exact = q.lower()
    rows.sort(key=lambda r: (r["username"].lower() != exact, not r["username"].lower().startswith(exact), -fol.get(r["id"], 0)))
    return [{**ideas._who(r["id"], {r["id"]: r}), "followers": fol.get(r["id"], 0), "i_follow": r["id"] in mine,
             "me": r["id"] == viewer} for r in rows[:limit]]


def groups(q: str, viewer: str | None, limit: int = LIMIT) -> list[dict]:
    from . import groups as G
    q = _norm(q)
    if len(q) < 2:
        return []
    like = f"%{q.lower()}%"
    my = G._mine(viewer)
    vis = "(visibility='public' OR official"
    args: list = [like, like]
    if my:
        vis += f" OR id IN ({','.join('?' * len(my))})"
        args.extend(my)
    vis += ")"
    rows = db.q(f"SELECT * FROM {G.T('rooms')} WHERE kind='group' AND (lower(name) LIKE ? OR lower(coalesce(description,'')) LIKE ?) "
                f"AND {vis} LIMIT 60", tuple(args))
    out = [G._card(g, viewer, my) for g in rows]
    exact = q.lower()
    out.sort(key=lambda g: (not g["name"].lower().startswith(exact), not g["official"], -(g["members"] or 0)))
    return out[:limit]


def search(q: str, viewer: str | None, kind: str = "all") -> dict:
    q2 = _norm(q)
    if len(q2) < 2:
        return {"q": q2, "people": [], "groups": [], "short": True}
    return {"q": q2, "people": people(q2, viewer) if kind in ("all", "people") else [],
            "groups": groups(q2, viewer) if kind in ("all", "groups") else []}
