"""Central configuration. Every value can be overridden with an environment
variable or a .env file in the project root."""
from __future__ import annotations

import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = re.split(r"\s+#", v, maxsplit=1)[0]  # allow "KEY=value   # comment"
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()


def _get(name: str, default: str = "") -> str:
    v = os.environ.get(name, default).strip()
    # hosting forms sometimes force a value: treat placeholders as "not set"
    return default if v.lower() in ("none", "-", "n/a", "na", "null", "empty", "skip") else v


def _float(name: str, default: float) -> float:
    try:
        return float(_get(name, str(default)))
    except ValueError:
        return default


def _int(name: str, default: int) -> int:
    try:
        return int(_get(name, str(default)))
    except ValueError:
        return default


# --- Keys (all optional except ANTHROPIC_API_KEY for chat) -------------------
ANTHROPIC_API_KEY = _get("ANTHROPIC_API_KEY")
CLAUDE_MODEL = _get("CLAUDE_MODEL", "claude-sonnet-5-5")
CLAUDE_WEB_SEARCH = _get("CLAUDE_WEB_SEARCH", "1") == "1"
CLAUDE_THINKING = _get("CLAUDE_THINKING", "1") == "1"   # let Claude reason step by step before answering
TWELVEDATA_API_KEY = _get("TWELVEDATA_API_KEY")
FRED_API_KEY = _get("FRED_API_KEY")
FINNHUB_API_KEY = _get("FINNHUB_API_KEY")
ALPHAVANTAGE_API_KEY = _get("ALPHAVANTAGE_API_KEY")
DERIV_APP_ID = _get("DERIV_APP_ID", "1089")  # 1089 = Deriv's public test id
MYFXBOOK_EMAIL = _get("MYFXBOOK_EMAIL")       # crowd positioning (free Myfxbook account)
MYFXBOOK_PASSWORD = _get("MYFXBOOK_PASSWORD")
IG_API_KEY = _get("IG_API_KEY")               # IG client sentiment (read only - Sigma never trades on IG)
IG_USERNAME = _get("IG_USERNAME")
IG_PASSWORD = _get("IG_PASSWORD")
IG_ACCOUNT_TYPE = (_get("IG_ACCOUNT_TYPE", "live") or "live").lower()
DERIV_API_TOKEN = _get("DERIV_API_TOKEN")     # auto bot live trading on Deriv (token with 'trade' scope)
DERIV_ACCOUNT_ID = _get("DERIV_ACCOUNT_ID")   # optional: Deriv new-API options account id
DERIV_MIN_STAKE = float(_get("DERIV_MIN_STAKE", "1") or 1)
# --- MT5 through MetaApi (metaapi.cloud): the owner's bot/copy trading AND members' read-only verified accounts
METAAPI_TOKEN = (_get("METAAPI_TOKEN") or "").strip()            # API token from app.metaapi.cloud - Render only
METAAPI_ACCOUNT_ID = (_get("METAAPI_ACCOUNT_ID") or "").strip()  # the owner's MT5 account id in MetaApi
METAAPI_REGION = (_get("METAAPI_REGION", "london") or "london").strip()
MT5_SYMBOL_SUFFIX = (_get("MT5_SYMBOL_SUFFIX") or "").strip()    # e.g. "m" for Exness Standard (XAUUSDm); auto-detected if empty

# --- Storage -----------------------------------------------------------------
DB_PATH = Path(_get("SIGMA_DB", str(ROOT / "sigma.db")))
DATABASE_URL = _get("DATABASE_URL") if _get("DATABASE_URL").startswith("postgres") else ""   # postgres://... (e.g. Supabase) -> shared across devices
APP_PASSWORD = _get("APP_PASSWORD")             # old single-password login (kept for the owner during the move)
# Member accounts (Supabase Auth). The publishable key is safe in the browser; it is not a secret.
SUPABASE_URL = _get("SUPABASE_URL", "https://lnyqjxlfnhvjgnoerosn.supabase.co").rstrip("/")
SUPABASE_KEY = _get("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_iY87KNmxN0TGdPS5cmKgZw_Zr6SI2tV")
OWNER_EMAIL = (_get("OWNER_EMAIL") or "").strip().lower()
SIGNUPS_OPEN = (_get("SIGNUPS_OPEN", "false") or "false").lower() in ("1", "true", "yes")

# --- Subscriptions (Paystack, through Webpluse Insights) ------------------------
PAYSTACK_SECRET_KEY = (_get("PAYSTACK_SECRET_KEY") or "").strip()      # sk_test_... / sk_live_... - Render only
BILLING_CURRENCY = (_get("BILLING_CURRENCY", "ZAR") or "ZAR").strip().upper()   # your Paystack account's main currency
# every currency your Paystack account can charge in: a South African account = "ZAR";
# a Nigerian account = "NGN,USD" (USD needs a Zenith USD domiciliary account linked in Paystack)
BILLING_CURRENCIES = (_get("BILLING_CURRENCIES") or BILLING_CURRENCY).strip().upper()
# --- Company details shown on the legal pages (set in Render; empty = "available on request") -------------
COMPANY_NAME = _get("COMPANY_NAME", "Webpluse Insights") or "Webpluse Insights"
COMPANY_REG_ZA = (_get("COMPANY_REG_ZA") or "").strip()        # CIPC registration number
COMPANY_REG_NG = (_get("COMPANY_REG_NG") or "").strip()        # CAC registration number
COMPANY_ADDRESS = (_get("COMPANY_ADDRESS") or "").strip()      # physical address for legal notices
INFO_OFFICER = (_get("INFO_OFFICER") or "").strip()            # POPIA Information Officer's name
CONTACT_EMAIL = (_get("CONTACT_EMAIL", "info.pipdesk@gmail.com") or "info.pipdesk@gmail.com").strip()
ANDROID_PACKAGE = (_get("ANDROID_PACKAGE", "com.pipstribe.app") or "com.pipstribe.app").strip()
ANDROID_SHA256 = (_get("ANDROID_SHA256") or "").strip()      # from Play Console > App integrity > App signing
PUBLIC_URL = (_get("PUBLIC_URL", "https://pipdesk.onrender.com") or "").rstrip("/")
# moving servers: the old service forwards everything here (and never scans); a new one can start with scanning off
MOVED_TO = (_get("MOVED_TO") or "").strip().rstrip("/")
RUN_SCHEDULER = (_get("RUN_SCHEDULER", "1") or "1").strip().lower() not in ("0", "false", "no", "off") and not MOVED_TO
PUSH_CONTACT = _get("PUSH_CONTACT", "mailto:sigma-robot@users.noreply.github.com")  # required by web push
DB_SCHEMA = _get("DB_SCHEMA", "sigma")    # Postgres schema, so Sigma can share a database safely
KEEP_SHADOW_DAYS = int(_get("KEEP_SHADOW_DAYS", "21") or 21)   # non-signal scan records older than this are pruned
MAX_DB_MB = float(_get("MAX_DB_MB", "250") or 250)              # hard ceiling for Sigma's share of the database   # protects the app when it is on the internet

# --- Display -----------------------------------------------------------------
DISPLAY_TZ = _get("DISPLAY_TZ", "Africa/Johannesburg")

# --- Robot behaviour ---------------------------------------------------------
WATCHLIST = [s.strip() for s in _get(
    "WATCHLIST",
    "EURUSD,GBPUSD,USDJPY,AUDUSD,USDCAD,USDCHF,NZDUSD,EURJPY,GBPJPY,XAUUSD,"
    "BTCUSD,ETHUSD,USDZAR,R_10,R_25,R_50,R_75,R_100,1HZ75V,1HZ100V,BOOM500,BOOM1000,CRASH500,CRASH1000,"
    "JD25,JD75,stpRNG",
).split(",") if s.strip()]
SCAN_TIMEFRAMES = [s.strip() for s in _get("SCAN_TIMEFRAMES", "M15,H1,H4").split(",") if s.strip()]
AUTO_SCAN = _get("AUTO_SCAN", "1") == "1"
AUTO_PAPER_TRADE = _get("AUTO_PAPER_TRADE", "1") == "1"
MIN_PROBABILITY = _float("MIN_PROBABILITY", 0.35)   # min calibrated P(win) to signal (honest odds rarely exceed 45%; expectancy is the main gate)
MIN_EXPECTANCY_R = _float("MIN_EXPECTANCY_R", 0.10)  # min expected R per trade
# Breakout (stop) entries lost about -0.2R a trade over ~1,300 paper trades (Nov-Dec 2026): off unless switched on.
BREAKOUT_ORDERS = _get("BREAKOUT_ORDERS", "0") in ("1", "true", "yes")
BREAKEVEN_R = _float("BREAKEVEN_R", 1.0)             # move paper stops to entry once this far in profit (0 = off)
MOMENTUM_VETO = _float("MOMENTUM_VETO", 0.25)        # no signal when momentum points against the trade this strongly
REWARD_R = _float("REWARD_R", 2.0)                   # main TP (used for paper trades and learning), in R
TP_LEVELS = [float(x) for x in _get("TP_LEVELS", "1,2,3,4").split(",") if x.strip()]  # TP1..TPn, in R
SL_ATR_MULT = _float("SL_ATR_MULT", 1.5)
MAX_HOLD_BARS = _int("MAX_HOLD_BARS", 30)            # expiry, in entry-timeframe bars
NEWS_BLACKOUT_MIN = _int("NEWS_BLACKOUT_MIN", 30)    # no new signals this close to high-impact events
MONITOR_SECONDS = _int("MONITOR_SECONDS", 30)
GATE_MIN_TRADES = _int("GATE_MIN_TRADES", 20)        # samples before a setup can be switched off
GATE_MAX_EXPECTANCY = _float("GATE_MAX_EXPECTANCY", -0.10)

# --- News feeds (RSS). Edit freely; dead feeds are skipped. -----------------
NEWS_FEEDS = [s.strip() for s in _get(
    "NEWS_FEEDS",
    "https://www.investing.com/rss/news_1.rss,"
    "https://www.investing.com/rss/news_95.rss,"
    "https://www.fxstreet.com/rss/news,"
    "https://www.federalreserve.gov/feeds/press_all.xml,"
    "https://www.ecb.europa.eu/rss/press.html,"
    "https://cointelegraph.com/rss",
).split(",") if s.strip()]
CALENDAR_URL = _get("CALENDAR_URL", "https://nfs.faireconomy.media/ff_calendar_thisweek.json")
