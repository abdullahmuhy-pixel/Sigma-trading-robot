"""Deleting a member's account (required by Google Play and the App Store, and a right under POPIA/NDPA).

What goes: sign-in, profile, messages, memberships, groups they own (cascade in the community schema),
personal ideas and likes, alerts, saved analyses, chats, demo trades, settings, usage, push devices.
What stays: payment records (tax law), and trades they posted in OTHER people's groups - anonymised
(user_id 'deleted') so those groups' rankings stay honest. An active subscription is cancelled first.
Their uploaded photos/voice notes are removed by the app (Storage API) before it calls this."""
from __future__ import annotations

import logging

from . import db

log = logging.getLogger("sigma.accounts")
GONE = "deleted"


def delete(uid: str) -> dict:
    if not uid or uid == GONE:
        raise ValueError("no account")
    out: dict = {}
    try:                                       # stop renewals first; the payment history stays
        from . import billing
        sub = db.q1("SELECT status FROM subscriptions WHERE user_id=?", (uid,))
        if sub and sub["status"] in ("active", "failed"):
            billing.cancel(uid)
            out["subscription"] = "cancelled"
    except Exception as e:
        log.warning("cancel subscription for %s: %s", uid, e)
    try:                                       # a connected MT5 account: remove it from MetaApi too
        from . import live_accounts
        live_accounts.disconnect(uid)
    except Exception as e:
        log.warning("live account for %s: %s", uid, e)
    owned: list[str] = []
    if db.backend() == "postgres":
        owned = [r["id"] for r in db.q("SELECT id FROM public.rooms WHERE kind='group' AND owner_id=?::uuid", (uid,))]
    # trades in groups they don't own keep the group's record honest, without their identity
    if owned:
        marks = ",".join("?" * len(owned))
        db.execute(f"DELETE FROM ideas WHERE user_id=? AND (room_id IS NULL OR room_id IN ({marks}))", (uid, *owned))
        db.execute(f"DELETE FROM ideas WHERE room_id IN ({marks})", tuple(owned))     # the group is going away
    else:
        db.execute("DELETE FROM ideas WHERE user_id=? AND room_id IS NULL", (uid,))
    db.execute("UPDATE ideas SET user_id=?, body=NULL, closed_by=NULL WHERE user_id=?", (GONE, uid))
    for table in ("idea_likes", "usage", "push_subs", "alerts", "saved_analyses", "subscriptions"):
        db.execute(f"DELETE FROM {table} WHERE user_id=?", (uid,))
    db.execute("UPDATE payments SET user_id=? WHERE user_id=?", (GONE, uid))     # kept for tax, no longer linked
    db.execute("DELETE FROM trades WHERE user_id=?", (uid,))
    db.execute("DELETE FROM analyses WHERE user_id=?", (uid,))
    db.execute("DELETE FROM chat WHERE session LIKE ?", (f"u:{uid}%",))
    db.execute("DELETE FROM kv WHERE key LIKE ?", (f"u:{uid}:%",))
    if db.backend() == "postgres":
        # profile, messages, memberships, owned groups + channels, reports: ON DELETE CASCADE
        db.execute("DELETE FROM auth.users WHERE id=?::uuid", (uid,))
    try:
        from . import auth
        with auth._lock:
            auth._cache.clear()
    except Exception:
        pass
    out["deleted"] = True
    return out
