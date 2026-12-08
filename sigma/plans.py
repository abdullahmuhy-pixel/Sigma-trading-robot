"""Free, Gold and Platinum: what each plan includes, daily usage limits, and who gets which signals.

The owner, admins, moderators and background jobs always count as Platinum.
Everything a plan unlocks is checked here, on the server - hiding a button is never the only lock."""
from __future__ import annotations

import logging
import time

from . import db, members

log = logging.getLogger("sigma.plans")

ORDER = ["free", "gold", "platinum"]

PLANS: dict[str, dict] = {
    "free": {
        "name": "Free", "tagline": "Join the community and learn with Sigma",
        "chat": 3,             # Ask Sigma messages a day (each one is a real AI conversation)
        "images": False,       # chart screenshots in Ask Sigma
        "analysis": 5,         # chart analyses a day
        "deep": 0,             # deep analyses (top-down + look-alike history) a day
        "signal_delay_min": 120,
        "signal_tfs": ["H1", "H4", "D1"],
        "alerts": False,       # instant signal alerts (bell + phone)
        "pdf": False,
        "ideas": 2,
        "history_days": 1,
    },
    "gold": {
        "name": "Gold", "tagline": "Real-time signals and an AI analyst on call",
        "chat": 25, "images": True, "analysis": 60, "deep": 5,
        "signal_delay_min": 0, "signal_tfs": ["H1", "H4", "D1"],
        "alerts": True, "pdf": True, "ideas": 10, "history_days": 30,
    },
    "platinum": {
        "name": "Platinum", "tagline": "Everything Sigma can do, with intraday signals and the Platinum desk",
        "chat": 80, "images": True, "analysis": 300, "deep": 40,
        "signal_delay_min": 0, "signal_tfs": ["M15", "H1", "H4", "D1"],
        "alerts": True, "pdf": True, "ideas": 25, "history_days": 365,
    },
}

# Prices in each currency's main unit. Yearly = 10 months (2 months free).
PRICES = {
    "ZAR": {"gold": 149, "platinum": 399},
    "NGN": {"gold": 9900, "platinum": 24900},
    "USD": {"gold": 9, "platinum": 24},
    "GHS": {"gold": 120, "platinum": 320},
    "KES": {"gold": 1200, "platinum": 3200},
}
YEAR_MONTHS = 10

# What the pricing page lists (✓ / ✗ / text per plan), in order.
FEATURES = [
    ("Community rooms, trade ideas & leaderboard", "Public rooms", "+ Members lounge", "+ Platinum desk"),
    ("Ask Sigma (AI analyst) messages a day", "3", "25", "80"),
    ("Chart screenshot analysis", False, True, True),
    ("Chart analyses a day", "5", "60", "300"),
    ("Deep analysis (top-down + look-alike history) a day", False, "5", "40"),
    ("Robot signals", "2 hours late", "Real time", "Real time"),
    ("Signal timeframes", "H1, H4", "H1, H4", "M15 intraday + H1, H4"),
    ("Instant signal alerts on your phone", False, True, True),
    ("Trade ideas you can post a day", "2", "10", "25"),
    ("Sigma's read on every idea", True, True, True),
    ("Demo account that follows Sigma", True, True, True),
    ("PDF trade reports", False, True, True),
    ("Weekly outlook every Sunday", False, False, True),
    ("Plan badge on your profile", False, "Gold", "Platinum"),
]


# The selling points on each plan card (the full comparison table is FEATURES).
CARDS = {
    "free": ["Community rooms, trade ideas & the leaderboard",
             "Ask Sigma, the AI analyst, 3 times a day",
             "5 chart analyses a day",
             "Robot signals, 2 hours after they fire",
             "A demo account that follows Sigma",
             "Post 2 trade ideas a day - Sigma grades them"],
    "gold": ["Real-time robot signals: entry, stop and targets",
             "Instant phone alerts the moment Sigma confirms a trade",
             "Ask Sigma 25 times a day - send it your chart screenshots",
             "60 chart analyses + 5 deep analyses a day",
             "The Members lounge",
             "10 trade ideas a day and a Gold badge",
             "PDF reports of your trades"],
    "platinum": ["M15 intraday signals on top of H1 and H4 - the most setups Sigma finds",
                 "Ask Sigma 80 times a day",
                 "300 chart analyses + 40 deep analyses a day",
                 "The Platinum desk: a small-group room with the Sigma team",
                 "Sigma's weekly outlook every Sunday",
                 "25 trade ideas a day and a Platinum badge",
                 "First access to every new tool"],
}


class PlanLimit(Exception):
    """Raised when a plan doesn't include something; the message tells the member what to do."""
    def __init__(self, message: str, need: str = "gold"):
        super().__init__(message)
        self.need = need


def rank(plan: str | None) -> int:
    return ORDER.index(plan) if plan in ORDER else 0


def effective(user: dict | None) -> str:
    """The plan someone has right now. None = owner / background job = Platinum."""
    if user is None or user.get("owner") or user.get("role") in ("admin", "moderator"):
        return "platinum"
    plan = user.get("plan") or "free"
    until = user.get("plan_until")
    if plan != "free" and until is not None and float(until) < time.time():
        return "free"
    return plan if plan in PLANS else "free"


def current() -> str:
    return effective(members.current())


def limits(plan: str | None = None) -> dict:
    return PLANS[plan or current()]


def _who() -> str | None:
    u = members.current()
    return u.get("id") if u else None


def _day() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


def used(feature: str, user_id: str | None = None) -> int:
    uid = user_id or _who()
    if not uid:
        return 0
    r = db.q1("SELECT n FROM usage WHERE user_id=? AND day=? AND feature=?", (uid, _day(), feature))
    return r["n"] if r else 0


NAMES = {"chat": "Ask Sigma messages", "analysis": "chart analyses", "deep": "deep analyses"}


def use(feature: str) -> int:
    """Count one use of a daily-limited feature, or raise PlanLimit. Owner/background: unlimited."""
    u = members.current()
    if u is None:
        return 0
    plan = effective(u)
    cap = PLANS[plan][feature]
    if cap <= 0:
        nxt = next(p for p in ORDER if PLANS[p][feature] > 0)
        raise PlanLimit(f"{NAMES[feature].capitalize()} are part of {PLANS[nxt]['name']}.", nxt)
    rows = db.q("INSERT INTO usage (user_id, day, feature, n) VALUES (?,?,?,1) "
                "ON CONFLICT (user_id, day, feature) DO UPDATE SET n = usage.n + 1 RETURNING n",
                (u["id"], _day(), feature))
    n = rows[0]["n"] if rows else 1
    if n > cap:
        db.execute("UPDATE usage SET n = n - 1 WHERE user_id=? AND day=? AND feature=?", (u["id"], _day(), feature))
        up = ORDER[min(rank(plan) + 1, 2)]
        more = (f" {PLANS[up]['name']} gives you {PLANS[up][feature]} a day." if up != plan else "")
        raise PlanLimit(f"You've used all {cap} {NAMES[feature]} for today on {PLANS[plan]['name']}."
                        f" They reset at midnight UTC.{more}", up)
    return n


def need(feature: str, message: str) -> None:
    """For on/off features (images, alerts, pdf)."""
    plan = current()
    if not PLANS[plan][feature]:
        nxt = next(p for p in ORDER if PLANS[p][feature])
        raise PlanLimit(message, nxt)


def signal_filter(alias: str = "a") -> tuple[str, list]:
    """SQL condition limiting robot signals to what the plan sees (delay + timeframes)."""
    L = limits()
    tfs = L["signal_tfs"]
    cond = f"{alias}.timeframe IN ({','.join('?' * len(tfs))})"
    params: list = list(tfs)
    if L["signal_delay_min"]:
        cond += f" AND {alias}.created_at <= ?"
        params.append(time.time() - L["signal_delay_min"] * 60)
    return cond, params


def status() -> dict:
    """What the signed-in person sees on the Plans page: their plan, today's usage, the catalogue."""
    from . import config
    u = members.current()
    plan = effective(u)
    cur = (config.BILLING_CURRENCY or "ZAR").upper()
    prices = PRICES.get(cur, PRICES["USD"])
    return {
        "plan": plan, "plan_until": (u or {}).get("plan_until"),
        "usage": {f: {"used": used(f), "limit": PLANS[plan][f]} for f in ("chat", "analysis", "deep")},
        "currency": cur,
        "plans": [{"id": p, "name": PLANS[p]["name"], "tagline": PLANS[p]["tagline"], "card": CARDS[p],
                   "monthly": 0 if p == "free" else prices[p],
                   "yearly": 0 if p == "free" else prices[p] * YEAR_MONTHS} for p in ORDER],
        "features": [{"label": f[0], "values": list(f[1:])} for f in FEATURES],
        "billing": bool(config.PAYSTACK_SECRET_KEY),
    }


# ---------------------------------------------------------------- signal alerts for paying members

def subscribers() -> list[dict]:
    """Members with an active paid plan (from the community profiles)."""
    if db.backend() != "postgres":
        return []
    try:
        rows = db.q("SELECT id::text id, plan, extract(epoch from plan_until) plan_until, role FROM public.profiles "
                    "WHERE plan IN ('gold','platinum') AND (plan_until IS NULL OR plan_until > now())")
    except Exception as e:
        log.debug("subscribers: %s", e)
        return []
    return [{**r, "owner": False} for r in rows]


def broadcast_signal(r: dict, title: str, body: str, analysis_id: int | None = None) -> int:
    """A deep-confirmed robot signal goes straight to every paying member whose plan covers its timeframe:
    into their alert bell, and onto their phones."""
    from . import push
    sent = 0
    for u in subscribers():
        if r["timeframe"] not in PLANS[effective(u)]["signal_tfs"]:
            continue
        try:
            db.insert("alerts", {"created_at": time.time(), "analysis_id": analysis_id, "symbol": r["symbol"],
                                 "timeframe": r["timeframe"], "order_type": (r.get("plan") or {}).get("order_type"),
                                 "title": title, "body": body, "user_id": u["id"]})
            with members.run_as(u):
                push.notify("📡 " + title, push.plain(body)[:200], url="/#markets", tag=f"{r['symbol']}-{r['timeframe']}")
            sent += 1
        except Exception as e:
            log.debug("broadcast to %s: %s", u["id"], e)
    return sent
