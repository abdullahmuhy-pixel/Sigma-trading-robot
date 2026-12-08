"""Prices are in US dollars for everyone (website, app, every country).

What is actually charged depends on what the Paystack account supports (BILLING_CURRENCIES): dollars when
it can take USD, otherwise the dollar price converted at today's exchange rate into the account's currency
(naira) and rounded up to a clean number. The member's bank converts from their own currency."""
from __future__ import annotations

import logging
import math
import time

from . import config, db

log = logging.getLogger("sigma.pricing")

USD_PRICES = {"gold": 12, "platinum": 27}
YEAR_MONTHS = 10                       # yearly = 10 months (2 months free)

SYMBOLS = {"USD": "$", "ZAR": "R", "NGN": "₦", "KES": "KSh ", "GHS": "GH₵", "EUR": "€", "GBP": "£", "XOF": "CFA ",
           "XAF": "FCFA ", "EGP": "E£", "MAD": "MAD ", "INR": "₹", "AED": "AED ", "CAD": "CA$", "AUD": "A$",
           "BWP": "P", "ZMW": "K", "UGX": "USh ", "TZS": "TSh ", "RWF": "RF ", "NAD": "N$", "ZWG": "ZiG ",
           "SAR": "SAR ", "PKR": "Rs ", "PHP": "₱", "BRL": "R$", "MUR": "Rs ", "ETB": "Br ", "MWK": "MK ",
           "MZN": "MT ", "AOA": "Kz ", "SLE": "Le ", "LRD": "L$", "GMD": "D ", "CNY": "¥", "JPY": "¥"}

COUNTRY_CURRENCY = {
    "NG": "NGN", "ZA": "ZAR", "GH": "GHS", "KE": "KES", "EG": "EGP", "MA": "MAD", "CM": "XAF", "UG": "UGX",
    "TZ": "TZS", "ZW": "USD", "ZM": "ZMW", "BW": "BWP", "NA": "NAD", "RW": "RWF", "ET": "ETB", "MW": "MWK",
    "MZ": "MZN", "AO": "AOA", "SN": "XOF", "CI": "XOF", "BJ": "XOF", "TG": "XOF", "ML": "XOF", "BF": "XOF",
    "NE": "XOF", "GA": "XAF", "CG": "XAF", "SL": "SLE", "LR": "LRD", "GM": "GMD", "MU": "MUR", "LS": "ZAR",
    "SZ": "ZAR", "GB": "GBP", "US": "USD", "CA": "CAD", "AU": "AUD", "AE": "AED", "SA": "SAR", "IN": "INR",
    "PK": "PKR", "PH": "PHP", "BR": "BRL", "CN": "CNY", "JP": "JPY",
    **{c: "EUR" for c in ("DE", "FR", "IT", "ES", "NL", "BE", "IE", "PT", "AT", "FI", "GR", "LU", "MT", "CY",
                          "SK", "SI", "EE", "LV", "LT", "HR")},
}

# used only when the live rates can't be fetched (USD -> currency, approximate)
FALLBACK_RATES = {"USD": 1, "ZAR": 18.0, "NGN": 1550, "KES": 129, "GHS": 15.5, "EUR": 0.92, "GBP": 0.79,
                  "XOF": 605, "XAF": 605, "EGP": 49, "MAD": 9.9, "UGX": 3700, "TZS": 2600, "ZMW": 27, "BWP": 13.6,
                  "NAD": 18.0, "RWF": 1400, "ETB": 125, "MWK": 1735, "MZN": 64, "AOA": 920, "SLE": 22.5,
                  "LRD": 190, "GMD": 72, "MUR": 46, "CAD": 1.38, "AUD": 1.52, "AED": 3.67, "SAR": 3.75,
                  "INR": 85, "PKR": 280, "PHP": 58, "BRL": 5.8, "CNY": 7.2, "JPY": 150}
_rates: dict = {"t": 0, "r": None}


def rates() -> dict:
    """USD -> every currency, refreshed once a day (open.er-api.com, no key needed)."""
    if _rates["r"] and time.time() - _rates["t"] < 86400:
        return _rates["r"]
    cached = None
    try:
        cached = db.kv_get("fx_rates")
    except Exception:
        pass
    if cached and time.time() - cached.get("t", 0) < 86400:
        _rates.update(t=cached["t"], r=cached["r"])
        return cached["r"]
    try:
        from .data.http import _session
        js = _session.get("https://open.er-api.com/v6/latest/USD", timeout=10).json()
        r = {k: float(v) for k, v in (js.get("rates") or {}).items()}
        if r.get("ZAR") and r.get("NGN"):
            _rates.update(t=time.time(), r=r)
            try:
                db.kv_set("fx_rates", {"t": _rates["t"], "r": r})
            except Exception:
                pass
            return r
    except Exception as e:
        log.debug("fx: %s", e)
    return (cached or {}).get("r") or FALLBACK_RATES


def rate(cur: str) -> float | None:
    return (rates().get(cur) or FALLBACK_RATES.get(cur)) if cur else None


def currency_for(country: str | None) -> str:
    return COUNTRY_CURRENCY.get((country or "").upper(), "USD")


def billing_currencies() -> list[str]:
    raw = getattr(config, "BILLING_CURRENCIES", "") or config.BILLING_CURRENCY or "ZAR"
    return [c.strip().upper() for c in raw.split(",") if c.strip()] or ["ZAR"]


def _nice(x: float, cur: str) -> int:
    """Round a converted price UP to a clean number (R151 -> R155, ₦13,950 -> ₦14,000)."""
    step = 1 if x < 20 else 5 if x < 200 else 10 if x < 1000 else 50 if x < 10000 else 500 if x < 100000 else 1000
    return int(math.ceil(x / step) * step)


def amount_in(plan: str, period: str, pay: str) -> int:
    """The plan's dollar price in currency `pay`, in subunits (rounded up like a quote)."""
    usd = USD_PRICES[plan] * (YEAR_MONTHS if period == "yearly" else 1)
    total = usd if pay == "USD" else _nice(usd * (rate(pay) or 1), pay)
    return int(round(total * 100))


def charge(plan: str, period: str, cur: str = "USD") -> tuple[str, int]:
    """(currency, amount in subunits) to charge for a plan: the dollar price, in dollars when the Paystack
    account takes USD, otherwise converted at today's rate into the account's currency. `cur` is ignored -
    everyone pays the same dollar price."""
    ok = billing_currencies()
    pay = "USD" if "USD" in ok else ok[0]
    return pay, amount_in(plan, period, pay)


def fmt(amount: float, cur: str) -> str:
    sym = SYMBOLS.get(cur, cur + " ")
    return f"{sym}{amount:,.0f}" if amount >= 100 or cur not in ("USD", "EUR", "GBP") else f"{sym}{amount:,.2f}".replace(".00", "")


def _convert(amount: float, frm: str, to: str) -> float | None:
    rf, rt = rate(frm), rate(to)
    return amount / rf * rt if rf and rt else None


def table(cur: str = "USD") -> dict:
    """What the plans page / website shows: dollar prices, plus what Paystack will actually charge."""
    out = {"currency": "USD", "symbol": "$", "plans": {}, "billing_currencies": billing_currencies()}
    for p in ("free", "gold", "platinum"):
        if p == "free":
            out["plans"][p] = {"monthly": 0, "yearly": 0, "exact": True, "monthly_text": "Free", "yearly_text": "",
                               "charged": None}
            continue
        pay, m_amt = charge(p, "monthly")
        _, y_amt = charge(p, "yearly")
        m_usd, y_usd = USD_PRICES[p], USD_PRICES[p] * YEAR_MONTHS
        out["plans"][p] = {"monthly": m_usd, "yearly": y_usd, "exact": pay == "USD",
                           "monthly_text": fmt(m_usd, "USD"), "yearly_text": fmt(y_usd, "USD"),
                           "charged": {"currency": pay, "monthly": m_amt / 100, "yearly": y_amt / 100,
                                       "monthly_text": fmt(m_amt / 100, pay), "yearly_text": fmt(y_amt / 100, pay)}}
    return out
