"""Invite friends: one free week of Gold for every friend who joins and gets started.

- Each member has a fixed invite code; the link is /app/login?mode=up&ref=CODE (the website's ?ref= works too).
- A new account (under 7 days old) can claim one referrer, never itself.
- The referral counts once the friend has run a Sigma analysis and placed a paper trade, and at least
  a day has passed - so empty sign-ups earn nothing. Up to 12 rewarded friends a year.
- The reward: Free members get 7 days of Gold (added to any Gold they already have); paying members get
  7 days added to their current period, so their next renewal starts a week later."""
from __future__ import annotations

import logging
import secrets
import string
import time

from . import db

log = logging.getLogger("sigma.referrals")

DAYS = 7
MAX_PER_YEAR = 12
MIN_AGE_H = 24
NEW_ACCOUNT_DAYS = 7
EVERY = 3600
_last = 0.0


class ReferralError(ValueError):
    pass


def code_for(uid: str) -> str:
    c = db.kv_get(f"refcode:{uid}")
    if c:
        return c
    alphabet = string.ascii_uppercase.replace("O", "").replace("I", "") + "23456789"
    while True:
        c = "".join(secrets.choice(alphabet) for _ in range(7))
        if not db.kv_get(f"refowner:{c}"):
            break
    db.kv_set(f"refowner:{c}", uid)
    db.kv_set(f"refcode:{uid}", c)
    return c


def _account_age_days(uid: str) -> float | None:
    if db.backend() != "postgres":
        return None
    try:
        r = db.q1("SELECT extract(epoch from created_at) t FROM public.profiles WHERE id=?::uuid", (uid,))
        return (time.time() - float(r["t"])) / 86400 if r and r.get("t") else None
    except Exception:
        return None


def claim(uid: str, code: str) -> dict:
    code = str(code or "").strip().upper()[:16]
    owner = db.kv_get(f"refowner:{code}") if code else None
    if not owner:
        raise ReferralError("That invite code isn't valid.")
    if owner == uid:
        raise ReferralError("You can't use your own invite code.")
    if db.q1("SELECT id FROM referrals WHERE referred_id=?", (uid,)):
        return {"ok": True, "already": True}
    age = _account_age_days(uid)
    if age is not None and age > NEW_ACCOUNT_DAYS:
        raise ReferralError("Invite codes are for new accounts.")
    db.insert("referrals", {"referrer_id": owner, "referred_id": uid, "code": code, "created_at": time.time(), "status": "pending"})
    return {"ok": True}


def qualified(r: dict, now: float) -> bool:
    uid = r["referred_id"]
    return (now - r["created_at"] >= MIN_AGE_H * 3600
            and bool(db.q1("SELECT 1 x FROM analyses WHERE user_id=? AND source!='manual' LIMIT 1", (uid,)))
            and bool(db.q1("SELECT 1 x FROM trades WHERE user_id=? AND source='practice' LIMIT 1", (uid,))))


def _profile(uid: str) -> dict:
    """{'plan', 'until'} as stored (until None = no expiry)."""
    if db.backend() != "postgres":
        return {"plan": "free", "until": None}
    r = db.q1("SELECT plan, extract(epoch from plan_until) u FROM public.profiles WHERE id=?::uuid", (uid,)) or {}
    return {"plan": r.get("plan") or "free", "until": float(r["u"]) if r.get("u") is not None else None}


def reward(uid: str, now: float | None = None) -> dict:
    from . import billing
    now = now or time.time()
    add = DAYS * 86400
    p = _profile(uid)
    active = p["plan"] != "free" and (p["until"] is None or p["until"] > now)
    if active and p["until"] is None:
        return {"plan": p["plan"], "until": None, "note": "no expiry - nothing to add"}
    if active:
        plan, until = p["plan"], p["until"] + add
        sub = db.q1("SELECT * FROM subscriptions WHERE user_id=?", (uid,))
        if sub and sub.get("paid_until"):
            db.execute("UPDATE subscriptions SET paid_until=? WHERE user_id=?", (float(sub["paid_until"]) + add, uid))
    else:
        plan, until = "gold", now + add
    billing.set_profile_plan(uid, plan, until)
    return {"plan": plan, "until": until}


def run_once(now: float | None = None) -> int:
    now = now or time.time()
    n = 0
    for r in db.q("SELECT * FROM referrals WHERE status='pending'"):
        try:
            if not qualified(r, now):
                continue
            year = db.q1("SELECT COUNT(*) n FROM referrals WHERE referrer_id=? AND status='rewarded' AND rewarded_at>?",
                         (r["referrer_id"], now - 365 * 86400))["n"]
            if year >= MAX_PER_YEAR:
                db.execute("UPDATE referrals SET status='capped' WHERE id=?", (r["id"],))
                continue
            reward(r["referrer_id"], now)
            db.execute("UPDATE referrals SET status='rewarded', rewarded_at=? WHERE id=?", (now, r["id"]))
            _tell(r["referrer_id"])
            n += 1
        except Exception as e:
            log.warning("referral %s: %s", r.get("id"), e)
    return n


def _tell(uid: str) -> None:
    from . import members, push
    title, body = "A friend joined PipsTribe", f"Thanks for inviting them - you've got {DAYS} more days of Gold."
    db.insert("alerts", {"created_at": time.time(), "title": title, "body": body, "kind": "referral", "user_id": uid})
    with members.run_as({"id": uid, "owner": False}):
        push.notify(title, body, "/app/#me", tag="referral")


def mine(uid: str) -> dict:
    rows = db.q("SELECT status, COUNT(*) n FROM referrals WHERE referrer_id=? GROUP BY status", (uid,))
    by = {r["status"]: r["n"] for r in rows}
    return {"code": code_for(uid), "joined": sum(by.values()), "rewarded": by.get("rewarded", 0),
            "pending": by.get("pending", 0), "days_earned": by.get("rewarded", 0) * DAYS, "days_each": DAYS,
            "max_per_year": MAX_PER_YEAR}


def maybe_run() -> int:
    global _last
    if time.time() - _last < EVERY:
        return 0
    _last = time.time()
    return run_once()
