"""Paystack subscriptions (merchant: Webpluse Insights).

Flow: the member picks a plan -> we create (once) a matching Paystack plan and start a transaction with it ->
Paystack's checkout page takes the card -> they come back to /billing/return and we verify the payment ->
Paystack then renews automatically and tells us through the webhook (charge.success, subscription.disable...).

Access is driven by `paid_until`: every successful payment extends it by one period (+2 days grace for
renewal timing). Cancelling stops renewals; the member keeps the plan until the period they paid for ends.
Each payment reference is applied once, so replays of the same webhook can't add extra time."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time

from . import config, db, plans
from .data.http import _session

log = logging.getLogger("sigma.billing")

API = "https://api.paystack.co"
PERIODS = {"monthly": ("monthly", 31 * 86400), "yearly": ("annually", 366 * 86400)}
GRACE = 2 * 86400


class BillingError(Exception):
    pass


def enabled() -> bool:
    return bool(config.PAYSTACK_SECRET_KEY)


def _call(method: str, path: str, body: dict | None = None) -> dict:
    if not enabled():
        raise BillingError("Payments aren't switched on yet.")
    r = _session.request(method, API + path, json=body, timeout=20,
                         headers={"Authorization": f"Bearer {config.PAYSTACK_SECRET_KEY}"})
    try:
        js = r.json()
    except Exception:
        js = {}
    if r.status_code >= 400 or not js.get("status"):
        raise BillingError(js.get("message") or f"Paystack error {r.status_code}")
    return js.get("data") or {}


def amount(plan: str, period: str, cur: str | None = None) -> int:
    """What a member whose own currency is `cur` is charged, in the charge currency's smallest unit."""
    from . import pricing
    return pricing.charge(plan, period, (cur or config.BILLING_CURRENCY).upper())[1]


def plan_code(plan: str, period: str, pay: str | None = None, amt: int | None = None) -> str:
    """The Paystack plan for this tier/period/currency/price, created on first use and remembered."""
    pay = pay or config.BILLING_CURRENCY
    amt = amt if amt is not None else amount(plan, period, pay)
    key = f"{plan}:{period}:{pay}:{amt}"
    codes = db.kv_get("paystack_plans") or {}
    if key in codes:
        return codes[key]
    d = _call("POST", "/plan", {"name": f"PipsTribe {plans.PLANS[plan]['name']} ({period}, {pay})",
                                "interval": PERIODS[period][0], "amount": amt,
                                "currency": pay,
                                "description": f"PipsTribe trading community - {plans.PLANS[plan]['name']} plan, billed {period}"})
    codes[key] = d["plan_code"]
    db.kv_set("paystack_plans", codes)
    return d["plan_code"]


def checkout(user: dict, plan: str, period: str, currency: str | None = None) -> dict:
    if plan not in ("gold", "platinum") or period not in PERIODS:
        raise BillingError("Choose Gold or Platinum, monthly or yearly.")
    if not user or not user.get("id") or not user.get("email"):
        raise BillingError("Sign in with your PipsTribe account first.")
    cur = plans.effective(user)
    sub = db.q1("SELECT * FROM subscriptions WHERE user_id=?", (user["id"],))
    if sub and sub["status"] == "active" and cur == plan and sub["period"] == period:
        raise BillingError(f"You're already on {plans.PLANS[plan]['name']}.")
    from . import pricing
    mine = (currency or pricing.currency_for(user.get("country"))).upper()
    pay, amt = pricing.charge(plan, period, mine)
    d = _call("POST", "/transaction/initialize", {
        "email": user["email"], "amount": amt, "currency": pay,
        "plan": plan_code(plan, period, pay, amt), "callback_url": f"{config.PUBLIC_URL}/billing/return",
        "metadata": {"user_id": user["id"], "plan": plan, "period": period, "currency": pay, "amount": amt,
                     "custom_fields": [{"display_name": "Plan", "variable_name": "plan",
                                        "value": f"PipsTribe {plans.PLANS[plan]['name']} ({period})"}]}})
    return {"url": d["authorization_url"], "reference": d["reference"]}


# ---------------------------------------------------------------- applying payments

def set_profile_plan(user_id: str, plan: str, until: float | None) -> None:
    """The plan members see everywhere (rooms use it too)."""
    if db.backend() == "postgres":
        db.execute("UPDATE public.profiles SET plan=?, plan_until=to_timestamp(?) WHERE id=?::uuid",
                   (plan, until, user_id))
    from . import auth
    with auth._lock:
        auth._cache.clear()                # everyone's session is re-read with the new plan


def apply_payment(tx: dict) -> dict | None:
    """A successful Paystack charge (from verify or the webhook). Idempotent per reference."""
    if (tx.get("status") or "") != "success":
        return None
    ref = tx.get("reference")
    meta = tx.get("metadata") or {}
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except Exception:
            meta = {}
    cust = tx.get("customer") or {}
    sub = None
    uid, plan, period = meta.get("user_id"), meta.get("plan"), meta.get("period")
    if not uid and cust.get("customer_code"):           # automatic renewals carry no metadata
        sub = db.q1("SELECT * FROM subscriptions WHERE customer_code=?", (cust["customer_code"],))
    if not uid and not sub and cust.get("email"):
        sub = db.q1("SELECT * FROM subscriptions WHERE lower(email)=lower(?)", (cust["email"],))
    if sub:
        uid, plan, period = sub["user_id"], plan or sub["plan"], period or sub["period"]
    if not uid or plan not in ("gold", "platinum") or period not in PERIODS:
        log.warning("payment %s: can't match it to a member", ref)
        return None
    from . import pricing
    paid, cur = (tx.get("amount") or 0), (tx.get("currency") or config.BILLING_CURRENCY).upper()
    old_sub = sub or db.q1("SELECT * FROM subscriptions WHERE user_id=?", (uid,))
    if meta.get("amount") and (meta.get("currency") or "").upper() == cur:
        expected = int(meta["amount"])                       # the price quoted at checkout
    elif old_sub and (old_sub.get("currency") or "").upper() == cur and old_sub.get("amount") \
            and old_sub["plan"] == plan and old_sub["period"] == period:
        expected = int(round(old_sub["amount"] * 100))         # a renewal at the subscribed price
    else:
        expected = pricing.amount_in(plan, period, cur)          # the price in the currency actually paid
    if cur not in pricing.billing_currencies() or paid < expected * 0.98:
        log.warning("payment %s: amount %s %s doesn't match %s %s", ref, paid, tx.get("currency"), plan, period)
        return None
    now = time.time()
    if db.q1("SELECT id FROM payments WHERE reference=?", (ref,)):
        return {"duplicate": True}
    db.insert("payments", {"reference": ref, "user_id": uid, "plan": plan, "period": period,
                           "amount": paid / 100, "currency": tx.get("currency"), "status": "success", "created_at": now})
    old = db.q1("SELECT * FROM subscriptions WHERE user_id=?", (uid,))
    start = max(now, (old or {}).get("paid_until") or 0) if old and old["plan"] == plan else now
    until = start + PERIODS[period][1] + GRACE
    row = {"user_id": uid, "email": cust.get("email") or (old or {}).get("email"), "plan": plan, "period": period,
           "status": "active", "customer_code": cust.get("customer_code") or (old or {}).get("customer_code"),
           "paid_until": until, "last_reference": ref, "amount": paid / 100, "currency": tx.get("currency"),
           "updated_at": now}
    if old and (old["plan"], old["period"]) != (plan, period) and old.get("subscription_code") and old.get("email_token"):
        try:    # switching plans: stop the old subscription so nobody is billed twice
            _call("POST", "/subscription/disable", {"code": old["subscription_code"], "token": old["email_token"]})
        except Exception as e:
            log.warning("couldn't stop old subscription %s: %s", old["subscription_code"], e)
        row.update(subscription_code=None, email_token=None)
    if old:
        db.update("subscriptions", old["id"], row)
    else:
        db.insert("subscriptions", {**row, "created_at": now})
    set_profile_plan(uid, plan, until)
    return {"user_id": uid, "plan": plan, "paid_until": until}


def verify(reference: str) -> dict | None:
    return apply_payment(_call("GET", f"/transaction/verify/{reference}"))


def signature_ok(raw: bytes, sig: str | None) -> bool:
    if not enabled() or not sig:
        return False
    want = hmac.new(config.PAYSTACK_SECRET_KEY.encode(), raw, hashlib.sha512).hexdigest()
    return hmac.compare_digest(want, sig)


def webhook(raw: bytes, sig: str | None) -> dict:
    if not signature_ok(raw, sig):
        raise BillingError("bad signature")
    ev = json.loads(raw or b"{}")
    kind, d = ev.get("event"), ev.get("data") or {}
    if kind == "charge.success":
        return {"applied": apply_payment(d)}
    code = d.get("subscription_code")
    cust = (d.get("customer") or {}).get("customer_code")
    sub = None
    if cust:
        sub = db.q1("SELECT * FROM subscriptions WHERE customer_code=?", (cust,))
    if not sub and (d.get("customer") or {}).get("email"):
        sub = db.q1("SELECT * FROM subscriptions WHERE lower(email)=lower(?)", (d["customer"]["email"],))
    if not sub:
        return {"ignored": kind}
    if kind == "subscription.create":
        db.update("subscriptions", sub["id"], {"subscription_code": code, "email_token": d.get("email_token"),
                                               "customer_code": cust or sub["customer_code"], "updated_at": time.time()})
    elif kind in ("subscription.not_renew", "subscription.disable"):
        # they keep what they paid for; it simply won't renew
        db.update("subscriptions", sub["id"], {"status": "non-renewing" if kind.endswith("not_renew") else "cancelled",
                                               "updated_at": time.time()})
    elif kind == "invoice.payment_failed":
        db.update("subscriptions", sub["id"], {"status": "failed", "updated_at": time.time()})
    return {"handled": kind}


def cancel(user_id: str) -> dict:
    sub = db.q1("SELECT * FROM subscriptions WHERE user_id=?", (user_id,))
    if not sub or sub["status"] not in ("active", "failed"):
        raise BillingError("You don't have an active subscription.")
    if sub.get("subscription_code") and sub.get("email_token"):
        _call("POST", "/subscription/disable", {"code": sub["subscription_code"], "token": sub["email_token"]})
    db.update("subscriptions", sub["id"], {"status": "non-renewing", "updated_at": time.time()})
    return {"ok": True, "paid_until": sub["paid_until"]}


def manage_link(user_id: str) -> str:
    """Paystack's own page for changing the card on file."""
    sub = db.q1("SELECT subscription_code FROM subscriptions WHERE user_id=?", (user_id,))
    if not sub or not sub.get("subscription_code"):
        raise BillingError("No card on file yet.")
    return _call("GET", f"/subscription/{sub['subscription_code']}/manage/link").get("link")


def mine(user_id: str) -> dict | None:
    return db.q1("SELECT plan, period, status, paid_until, amount, currency FROM subscriptions WHERE user_id=?",
                 (user_id,))


def grant(user_id: str, plan: str, days: float | None) -> dict:
    """Owner's manual grant (testers, partners, competition prizes). days=None = no expiry; plan='free' removes."""
    until = None if (days is None or plan == "free") else time.time() + days * 86400
    set_profile_plan(user_id, plan, until)
    return {"user_id": user_id, "plan": plan, "plan_until": until}
