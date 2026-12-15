"""Member accounts (Supabase Auth).

The app signs people in with Supabase (email + password, or Google once switched on). The browser keeps
the Supabase access token in the `sigma_at` cookie, so every request - including plain download links -
carries it. The server checks a token by asking Supabase who it belongs to, and remembers the answer
for a few minutes so this costs one call per token, not per request.

Access while Sigma is being turned into a community (SIGNUPS_OPEN=false, the default):
  - the owner (OWNER_EMAIL) gets everything and is made an admin;
  - anyone else can create an account and their profile, and is placed on the waitlist.
"""
from __future__ import annotations

import hashlib
import logging
import threading
import time

from . import config, db
from .data.http import _session

log = logging.getLogger("sigma.auth")

COOKIE = "sigma_at"
TTL = 300
_cache: dict[str, tuple[float, dict | None]] = {}
_lock = threading.Lock()


def _key(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def enabled() -> bool:
    return bool(config.SUPABASE_URL and config.SUPABASE_KEY)


def verify(token: str | None) -> dict | None:
    """The signed-in member for a Supabase access token: {id, email, role, access} or None."""
    if not token or not enabled():
        return None
    k, now = _key(token), time.time()
    with _lock:
        hit = _cache.get(k)
        if hit and hit[0] > now:
            return hit[1]
    user = None
    try:
        r = _session.get(f"{config.SUPABASE_URL}/auth/v1/user", timeout=10,
                         headers={"apikey": config.SUPABASE_KEY, "Authorization": f"Bearer {token}"})
        if r.status_code == 200:
            js = r.json()
            user = describe(js.get("id"), (js.get("email") or "").lower())
    except Exception as e:
        log.warning("token check failed: %s", e)
        return None                       # don't cache a network failure
    with _lock:
        _cache[k] = (now + (TTL if user else 30), user)
        if len(_cache) > 5000:
            for kk in [kk for kk, (exp, _) in _cache.items() if exp < now]:
                _cache.pop(kk, None)
    return user


_open_cache = {"t": 0.0, "v": False}


def community_open() -> bool:
    """One switch for everything: SIGNUPS_OPEN in Render, or the 'community_open' setting you flip in the app."""
    if config.SIGNUPS_OPEN:
        return True
    now = time.time()
    if now - _open_cache["t"] > 60:
        try:
            r = db.q1("SELECT value FROM public.app_settings WHERE key = 'community_open'")
            v = r["value"] if r else False
            _open_cache.update(t=now, v=(v is True or str(v).lower() == "true"))
        except Exception:
            _open_cache.update(t=now)
    return _open_cache["v"]


def set_community_open(flag: bool) -> bool:
    db.execute("UPDATE public.app_settings SET value = ?::jsonb, updated_at = now() WHERE key = 'community_open'",
               ("true" if flag else "false",))
    _open_cache.update(t=time.time(), v=flag)
    with _lock:
        _cache.clear()                      # everyone's access is re-checked
    return flag


_owner_seen = {"id": None}


def _remember_owner(uid: str) -> None:
    """Remember which member profile is the owner's: the owner's own phones are registered as 'owner'
    (no user id), and notifications for the owner's profile must reach them too."""
    if _owner_seen["id"] == uid:
        return
    try:
        if db.kv_get("owner_uid") != uid:
            db.kv_set("owner_uid", uid)
        _owner_seen["id"] = uid
    except Exception as e:
        log.debug("owner uid: %s", e)


def describe(uid: str | None, email: str) -> dict | None:
    if not uid:
        return None
    owner = bool(config.OWNER_EMAIL) and email == config.OWNER_EMAIL
    prof = None
    try:
        prof = db.q1("SELECT username, display_name, role, plan, country, extract(epoch from plan_until) plan_until "
                     "FROM public.profiles WHERE id = ?", (uid,))
        if owner and prof and prof.get("role") != "admin":
            db.execute("UPDATE public.profiles SET role = 'admin', is_verified = true WHERE id = ?", (uid,))
            prof["role"] = "admin"
    except Exception as e:
        log.debug("profile lookup: %s", e)
    if owner:
        _remember_owner(uid)
    role = "admin" if owner else (prof or {}).get("role", "member")
    access = "full" if (owner or role in ("admin", "moderator") or community_open()) else "waitlist"
    return {"id": uid, "email": email, "owner": owner, "role": role, "access": access,
            "username": (prof or {}).get("username"), "display_name": (prof or {}).get("display_name"),
            "plan": (prof or {}).get("plan", "free"), "country": (prof or {}).get("country"), "plan_until": (float(prof["plan_until"]) if prof and prof.get("plan_until") is not None else None)}


def from_request(headers, cookies) -> dict | None:
    h = headers.get("authorization") or ""
    token = h[7:] if h.lower().startswith("bearer ") else cookies.get(COOKIE)
    return verify(token)


def forget(token: str | None) -> None:
    if token:
        with _lock:
            _cache.pop(_key(token), None)
