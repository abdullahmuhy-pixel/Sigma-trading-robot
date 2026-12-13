"""Free, Gold and Platinum: what each plan includes, daily usage limits, and who gets which signals.

The owner, admins, moderators and background jobs always count as Platinum.
Everything a plan unlocks is checked here, on the server - hiding a button is never the only lock."""
from __future__ import annotations

import logging
import time

from . import db, members

log = logging.getLogger("sigma.plans")

ORDER = ["free", "gold", "platinum"]

# Sigma's own market analysis (scans, setups, alerts) is the same for everyone - it is never what a plan sells.
# Plans sell community access, how much you can post, and how much you can use the analysis tools.
ALL_TFS = ["M15", "H1", "H4", "D1"]

PLANS: dict[str, dict] = {
    "free": {
        "name": "Free", "tagline": "Join the community and learn with Sigma, the AI analyst",
        "chat": 3,             # Ask Sigma messages a day (each one is a real AI conversation)
        "images": False,       # chart screenshots in Ask Sigma
        "analysis": 5,         # chart analyses a day
        "deep": 0,             # deep analyses (top-down + look-alike history) a day
        "signal_delay_min": 0, "signal_tfs": ALL_TFS, "alerts": True,
        "pdf": False,
        "price_alerts": 3,     # active price alerts at once
        "ideas": 2,
        "history_days": 1,
    },
    "gold": {
        "name": "Gold", "tagline": "More voice in the community, more AI analysis",
        "chat": 25, "images": True, "analysis": 60, "deep": 5,
        "signal_delay_min": 0, "signal_tfs": ALL_TFS, "alerts": True,
        "pdf": True, "ideas": 10, "history_days": 30, "price_alerts": 25,
    },
    "platinum": {
        "name": "Platinum", "tagline": "The inner circle: Platinum desk, weekly outlook, the most analysis",
        "chat": 80, "images": True, "analysis": 300, "deep": 40,
        "signal_delay_min": 0, "signal_tfs": ALL_TFS, "alerts": True,
        "pdf": True, "ideas": 25, "history_days": 365, "price_alerts": 100,
    },
}

# Prices live in pricing.py (US dollar base, fixed local prices, everyone's own currency).
from .pricing import USD_PRICES as PRICES  # noqa: E402  (kept for older callers)
YEAR_MONTHS = 10

# What the pricing page lists (✓ / ✗ / text per plan), in order.
FEATURES = [
    # analysis
    ("Live charts with indicators and drawing tools", True, True, True),
    ("Sigma chart analyses a day (levels and indicators drawn on your chart)", "5", "60", "300"),
    ("Deep analysis (top-down + look-alike history) a day", False, "5", "40"),
    ("Ask Sigma (AI analyst) messages a day", "3", "25", "80"),
    ("Chart screenshot analysis", False, True, True),
    ("Sigma checks your own trade plan and compares it with its own", True, True, True),
    ("Plan watch: Sigma alerts you to close or cancel when price action turns", False, "Trades from Sigma's analyses", "Sigma's + your own trade plans"),
    ("Price alerts (active at once)", "3", "25", "100"),
    ("High-impact news warnings on the chart, analyses and trade ticket", True, True, True),
    ("Share analyses as PipsTribe image cards", False, True, True),
    ("Weekly market outlook", False, False, True),
    ("Sigma's market scan feed & alerts (same for everyone)", True, True, True),
    # practice
    ("Practice trading with a public track record + leaderboard", True, True, True),
    ("Notes on what each closed trade taught you", True, True, True),
    ("Where your results come from (session, order type, side, Sigma vs own plans, strengths)", "By market only", True, True),
    ("PDF reports of your demo trades", False, True, True),
    ("Verified live MT5 account on your profile (read-only)", False, False, True),
    # community
    ("Community rooms", "Public rooms", "+ Members lounge", "+ Platinum desk"),
    ("Trade ideas you can post a day", "2", "10", "25"),
    ("Sigma grades your ideas + verified track record", True, True, True),
    ("Create your own groups", False, "1 public", "Up to 3, public or private"),
    ("Follow traders, build followers, Following feed, comments and reposts", True, True, True),
    ("Weekend Review: last week's markets, Sigma's week and next week's plan (Sat & Sun)", "2 markets", "All 7 markets", "All 7 markets"),
    ("Weekend Review: your own week reviewed, with 2 rules for next week", False, True, True),
    ("Verified seal next to your name everywhere", False, "Gold seal", "Platinum seal"),
]

# The selling points on each plan card (the full comparison table is FEATURES).
# Gold and Platinum cards list what they add on top of the plan below them.
CARDS = {
    "free": ["Live charts with indicators and drawing tools",
             "5 Sigma analyses a day: chart analyses with the levels drawn on your chart, or checks of your own trade plans",
             "Ask Sigma, the AI analyst, 3 times a day",
             "3 price alerts, plus high-impact news warnings on your chart",
             "Practice trading with a verified record and the leaderboard",
             "Public rooms, 2 trade ideas a day and Sigma's market scan"],
    "gold": ["Plan watch on trades from Sigma's analyses: Sigma tells you when to consider closing or cancelling",
             "60 chart analyses + 5 deep analyses a day",
             "25 price alerts at once",
             "Ask Sigma 25 times a day - send it your chart screenshots",
             "Share Sigma's analyses as PipsTribe image cards",
             "Create a public group, and join the Members lounge",
             "Post 10 trade ideas a day, with a gold seal next to your name",
             "Full breakdown of your results: by session, order type, side and Sigma vs your own plans",
             "PDF reports of your demo trades"],
    "platinum": ["Plan watch on every paper trade - Sigma's analyses and your own trade plans",
                 "300 chart analyses + 40 deep analyses a day",
                 "100 price alerts at once",
                 "Ask Sigma 80 times a day",
                 "Up to 3 groups, public or private",
                 "The Platinum desk and the weekly market outlook every Sunday",
                 "Verified live MT5 account: your real results on your profile",
                 "Post 25 trade ideas a day, with the blue Platinum seal next to your name"],
}


def catalogue(mt5: bool | None = None) -> tuple[dict, list]:
    """Plan cards and the comparison table, without the MT5 perk until MetaApi is switched on."""
    if mt5 is None:
        from . import metaapi
        mt5 = metaapi.enabled()
    cards = {p: [c for c in CARDS[p] if mt5 or "MT5" not in c] for p in ORDER}
    feats = [{"label": f[0], "values": list(f[1:])} for f in FEATURES if mt5 or "MT5" not in f[0]]
    return cards, feats


DISCLAIMER = ("PipsTribe provides market analysis and education, not financial advice. Nothing on PipsTribe is a recommendation "
              "to buy or sell. Trading forex, metals and crypto carries a high risk of loss - only trade money you can "
              "afford to lose, and make your own decisions.")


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


def status(currency: str | None = None) -> dict:
    """What the signed-in person sees on the Plans page: their plan, today's usage, the catalogue -
    priced in their own currency (from their profile country, or the one they picked)."""
    from . import config, pricing
    u = members.current()
    plan = effective(u)
    if currency:                                   # the member picked a currency
        cur = currency.upper()
    elif u:                                        # from the country on their profile
        cur = pricing.currency_for(u.get("country"))
    else:                                          # the owner: the Paystack account's own currency
        cur = (config.BILLING_CURRENCY or "ZAR").upper()
    t = pricing.table(cur)
    cur = t["currency"]
    cards, feats = catalogue()       # the verified-MT5 perk is only listed once MetaApi is switched on
    return {
        "plan": plan, "plan_until": (u or {}).get("plan_until"),
        "usage": {f: {"used": used(f), "limit": PLANS[plan][f]} for f in ("chat", "analysis", "deep")},
        "currency": cur, "symbol": t["symbol"], "billing_currencies": t["billing_currencies"],
        "plans": [{"id": p, "name": PLANS[p]["name"], "tagline": PLANS[p]["tagline"], "card": cards[p],
                   **t["plans"][p]} for p in ORDER],
        "features": feats,
        "billing": bool(config.PAYSTACK_SECRET_KEY),
    }


# ---------------------------------------------------------------- signal alerts for paying members

def subscribers() -> list[dict]:
    """Members who turned on phone alerts (every plan - the market scan isn't a paid feature)."""
    rows = db.q("SELECT DISTINCT user_id FROM push_subs WHERE user_id IS NOT NULL")
    return [{"id": r["user_id"], "plan": "free", "owner": False} for r in rows]


def broadcast_signal(r: dict, title: str, body: str, analysis_id: int | None = None) -> int:
    """A deep-confirmed setup from Sigma's scan goes to every member who turned on phone alerts.
    (Members' alert bells show the platform's scan alerts directly - see alerts.since.)"""
    from . import push
    sent = 0
    for u in subscribers():
        if r["timeframe"] not in PLANS[effective(u)]["signal_tfs"]:
            continue
        try:
            with members.run_as(u):
                push.notify("📡 Sigma's analysis: " + title, push.plain(body)[:170] + " · Analysis, not advice.",
                            url="/app/#markets", tag=f"{r['symbol']}-{r['timeframe']}", kind="signals")
            sent += 1
        except Exception as e:
            log.debug("broadcast to %s: %s", u["id"], e)
    return sent
