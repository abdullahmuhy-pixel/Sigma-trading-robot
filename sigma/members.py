"""Who is Sigma working for right now?

Every request runs as one person. The owner (and every background job: scanner, sessions, bot,
learning) runs as "the platform", which keeps all the data Sigma had before accounts existed. A member
runs as themselves, and their personal things are kept apart:

  settings      demo_account, goals, trade_alerts  -> stored under "u:<member id>:<key>"
  chat          their own conversation with Sigma   (chat session "u:<member id>")
  trades        their analyses' paper trades         (trades.user_id)
  saved results, alerts, phone notifications         (user_id columns)

Owner-only areas (auto bot, copy trading, backup, data sources, scanner and session settings) are
refused for members, both in the API and in the chat's tools.
"""
from __future__ import annotations

import contextvars
import threading

_current: contextvars.ContextVar[dict | None] = contextvars.ContextVar("sigma_member", default=None)
_tz: contextvars.ContextVar[str | None] = contextvars.ContextVar("sigma_tz", default=None)

PERSONAL_KEYS = {"demo_account", "goals", "trade_alerts"}
OWNER_PATHS = ("/api/bot", "/api/copy", "/api/admin", "/api/sources", "/api/watchlist", "/api/sessions",
               "/api/backtest", "/api/trade-alerts")
OWNER_TOOLS = {"auto_bot", "copy_trading", "data_sources", "background_watchlist", "trading_sessions",
               "run_backtest", "set_account_goal", "goal_plan", "find_trades_for_goal"}


def set_current(user: dict | None):
    """user = auth.verify(...) result; the owner counts as the platform (None)."""
    return _current.set(None if (not user or user.get("owner")) else user)


def set_tz(name: str | None):
    """The time zone of the device making this request (sent by the app), if it's a real IANA zone."""
    from zoneinfo import ZoneInfo
    ok = None
    if name and len(name) <= 64:
        try:
            ZoneInfo(name)
            ok = name
        except Exception:
            ok = None
    return _tz.set(ok)


def tz() -> str:
    """Where times should be shown for whoever Sigma is working for: their device's zone, else the platform's."""
    from . import config
    return _tz.get() or config.DISPLAY_TZ


def reset(token) -> None:
    _current.reset(token)


def current() -> dict | None:
    return _current.get()


def uid() -> str | None:
    u = _current.get()
    return u["id"] if u else None


def is_member() -> bool:
    return _current.get() is not None


def key(k: str) -> str:
    m = uid()
    return f"u:{m}:{k}" if m and k in PERSONAL_KEYS else k


def chat_session(session: str = "default") -> str:
    m = uid()
    return f"u:{m}" if m else session


def owner_path(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") for p in OWNER_PATHS)


def mine(col: str = "user_id") -> tuple[str, tuple]:
    """SQL condition + params for 'rows belonging to whoever is running'."""
    m = uid()
    return (f"{col} = ?", (m,)) if m else (f"{col} IS NULL", ())


def visible(alias: str = "a") -> tuple[str, tuple]:
    """Analyses anyone may see: Sigma's own (scans, sessions) plus your own chat analyses - never
    another person's private analyses."""
    cond, params = mine(f"{alias}.user_id")
    return f"({alias}.source <> 'chat' OR {cond})", params


def spawn(fn, *args) -> threading.Thread:
    """A background thread that keeps acting for the same person (plain threads forget who that is)."""
    ctx = contextvars.copy_context()
    t = threading.Thread(target=ctx.run, args=(fn, *args), daemon=True)
    t.start()
    return t


class run_as:
    """`with members.run_as(user):` - used by tests and admin tools."""

    def __init__(self, user: dict | None):
        self.user = user

    def __enter__(self):
        self.tok = set_current(self.user)
        return self

    def __exit__(self, *exc):
        reset(self.tok)
