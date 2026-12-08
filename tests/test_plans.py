import hashlib
import hmac
import json
import os
import tempfile
import time

import pytest

from sigma import billing, config, db, members, plans

FREE = {"id": "u-free", "plan": "free", "email": "f@x.com"}
GOLD = {"id": "u-gold", "plan": "gold", "plan_until": time.time() + 86400, "email": "g@x.com"}


@pytest.fixture()
def fresh(monkeypatch):
    db.connect(os.path.join(tempfile.mkdtemp(), "plans.db"))
    monkeypatch.setattr(config, "BILLING_CURRENCY", "USD")
    monkeypatch.setattr(config, "BILLING_CURRENCIES", "USD")
    monkeypatch.setattr(config, "PAYSTACK_SECRET_KEY", "sk_test_abc")
    monkeypatch.setattr(billing, "set_profile_plan", lambda uid, plan, until: granted.update({uid: (plan, until)}))
    granted.clear()
    return granted


granted: dict = {}


def test_effective_plan_and_expiry():
    assert plans.effective(None) == "platinum"                         # owner / background
    assert plans.effective({"role": "moderator", "plan": "free"}) == "platinum"
    assert plans.effective(GOLD) == "gold"
    assert plans.effective({**GOLD, "plan_until": time.time() - 1}) == "free"
    assert plans.effective({"plan": "gold", "plan_until": None}) == "gold"   # manual grant, no expiry
    assert plans.effective({"plan": "weird"}) == "free"


def test_daily_limits_count_and_stop(fresh):
    with members.run_as(FREE):
        for i in range(3):
            assert plans.use("chat") == i + 1
        with pytest.raises(plans.PlanLimit, match="all 3 Ask Sigma messages") as e:
            plans.use("chat")
        assert e.value.need == "gold" and plans.used("chat") == 3      # a refused use isn't counted
        with pytest.raises(plans.PlanLimit, match="part of Gold"):
            plans.use("deep")
        with pytest.raises(plans.PlanLimit):
            plans.need("images", "x")
    with members.run_as(GOLD):
        assert plans.use("deep") == 1 and plans.used("chat") == 0     # counted per person
        plans.need("images", "x")
    assert plans.use("chat") == 0                                       # owner: unlimited, not counted


def test_signal_filter_by_plan(fresh):
    now = time.time()
    for tf, age in (("M15", 60), ("H1", 60), ("H1", 3 * 3600), ("H4", 30)):
        db.insert("analyses", {"created_at": now - age, "bar_time": now - age, "symbol": "EURUSD", "timeframe": tf,
                               "is_signal": 1, "source": "live"})

    def seen():
        c, p = plans.signal_filter("a")
        return sorted((r["timeframe"], r["created_at"] < now - 3600) for r in db.q(f"SELECT * FROM analyses a WHERE {c}", p))
    for who in (FREE, GOLD):                                            # Sigma's scan is the same for every plan
        with members.run_as(who):
            assert len(seen()) == 4
    assert len(seen()) == 4                                             # platinum / owner: everything


def tx(ref, uid="u-gold", plan="gold", period="monthly", amount=1200, **k):
    return {"status": "success", "reference": ref, "amount": amount, "currency": "USD",
            "metadata": {"user_id": uid, "plan": plan, "period": period},
            "customer": {"customer_code": "CUS_1", "email": "g@x.com"}, **k}


def test_payment_applied_once_and_extends(fresh):
    assert billing.amount("gold", "monthly") == 1200 and billing.amount("platinum", "yearly") == 27000
    a = billing.apply_payment(tx("r1"))
    assert a["plan"] == "gold" and fresh["u-gold"][0] == "gold"
    assert billing.apply_payment(tx("r1")) == {"duplicate": True}      # replayed webhook adds nothing
    first = a["paid_until"]
    renewal = {**tx("r2"), "metadata": {}}                              # automatic renewals carry no metadata
    b = billing.apply_payment(renewal)
    assert b["user_id"] == "u-gold" and b["paid_until"] > first + 25 * 86400
    assert billing.apply_payment(tx("r3", amount=100)) is None          # underpaid
    assert billing.apply_payment({**tx("r4"), "status": "failed"}) is None
    assert db.q1("SELECT COUNT(*) n FROM payments")["n"] == 2


def test_webhook_signature_and_cancel_flow(fresh, monkeypatch):
    raw = json.dumps({"event": "charge.success", "data": tx("w1")}).encode()
    sig = hmac.new(b"sk_test_abc", raw, hashlib.sha512).hexdigest()
    with pytest.raises(billing.BillingError):
        billing.webhook(raw, "forged")
    assert billing.webhook(raw, sig)["applied"]["plan"] == "gold"
    ev = json.dumps({"event": "subscription.create", "data": {"subscription_code": "SUB_1", "email_token": "tok",
                                                             "customer": {"customer_code": "CUS_1"}}}).encode()
    billing.webhook(ev, hmac.new(b"sk_test_abc", ev, hashlib.sha512).hexdigest())
    calls = []
    monkeypatch.setattr(billing, "_call", lambda m, p, b=None: calls.append((p, b)) or {})
    out = billing.cancel("u-gold")
    assert calls == [("/subscription/disable", {"code": "SUB_1", "token": "tok"})]
    assert out["paid_until"] > time.time() and billing.mine("u-gold")["status"] == "non-renewing"
    with pytest.raises(billing.BillingError):
        billing.cancel("u-gold")


def test_switching_plan_stops_old_subscription(fresh, monkeypatch):
    billing.apply_payment(tx("s1"))
    db.execute("UPDATE subscriptions SET subscription_code='SUB_OLD', email_token='t'")
    calls = []
    monkeypatch.setattr(billing, "_call", lambda m, p, b=None: calls.append(p) or {})
    out = billing.apply_payment(tx("s2", plan="platinum", amount=2700))
    assert out["plan"] == "platinum" and calls == ["/subscription/disable"]
    assert billing.mine("u-gold")["plan"] == "platinum"


def test_status_page_and_catalogue(fresh):
    with members.run_as(FREE):
        plans.use("chat")
        st = plans.status("ZAR")
    assert st["plan"] == "free" and st["usage"]["chat"] == {"used": 1, "limit": 3}
    assert [p["monthly"] for p in st["plans"]] == [0, 12, 27] and st["plans"][2]["yearly"] == 270
    assert all(len(f["values"]) == 3 for f in st["features"]) and st["billing"]


def test_outlook_schedule_and_chunks(fresh):
    from sigma import outlook
    sunday_4pm = time.mktime(time.strptime("2026-12-13 16:00", "%Y-%m-%d %H:%M")) - time.timezone
    assert outlook.due(sunday_4pm) and not outlook.due(sunday_4pm - 2 * 3600) and not outlook.due(sunday_4pm - 86400)
    db.kv_set("outlook_week", time.strftime("%G-W%V", time.gmtime(sunday_4pm)))
    assert not outlook.due(sunday_4pm)                                # once a week
    parts = outlook.chunks(("x" * 700 + "\n") * 6)
    assert len(parts) == 3 and all(len(p) <= 1900 for p in parts)


def test_members_get_analysis_not_personal_advice():
    from sigma import agent
    names = {t["name"] for t in agent.TOOLS}
    assert {"set_account_goal", "goal_plan", "find_trades_for_goal"} <= names
    with members.run_as(FREE):
        mine = {t["name"] for t in agent.member_tools(agent.TOOLS)}
    assert not mine & {"set_account_goal", "goal_plan", "find_trades_for_goal"}
    assert "not financial advice" in agent.MEMBER_RULES and "/api/trade-alerts" in members.OWNER_PATHS
    assert "not financial advice" in plans.DISCLAIMER
    assert not any("signal" in x.lower() and "real-time" in x.lower() for c in plans.CARDS.values() for x in c)
