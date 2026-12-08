import os
import tempfile
import time

import pytest

from sigma import billing, db, referrals


@pytest.fixture()
def env(monkeypatch):
    db.connect(os.path.join(tempfile.mkdtemp(), "ref.db"))
    granted = []
    monkeypatch.setattr(billing, "set_profile_plan", lambda uid, plan, until: granted.append((uid, plan, until)))
    profiles = {}
    monkeypatch.setattr(referrals, "_profile", lambda uid: profiles.get(uid, {"plan": "free", "until": None}))
    import sigma.push as push
    monkeypatch.setattr(push, "notify", lambda *a, **k: None)
    return granted, profiles


def activity(uid):
    now = time.time()
    aid = db.insert("analyses", {"created_at": now, "symbol": "EURUSD", "timeframe": "H1", "source": "chat", "price": 1, "user_id": uid})
    db.insert("trades", {"user_id": uid, "analysis_id": aid, "symbol": "EURUSD", "timeframe": "H1", "source": "practice", "origin": "user",
                         "direction": 1, "entry": 1, "sl": 0.9, "tp": 1.2, "opened_at": now, "expires_at": now + 9e5, "status": "open"})


def test_claim_rules(env):
    code = referrals.code_for("alice")
    assert code == referrals.code_for("alice") and len(code) == 7
    with pytest.raises(referrals.ReferralError):
        referrals.claim("alice", code)                 # own code
    with pytest.raises(referrals.ReferralError):
        referrals.claim("bob", "NOPE123")
    assert referrals.claim("bob", code.lower())["ok"]
    assert referrals.claim("bob", referrals.code_for("carol"))["already"]   # only one referrer, the first
    assert db.q1("SELECT referrer_id FROM referrals WHERE referred_id='bob'")["referrer_id"] == "alice"


def test_reward_only_after_real_use(env):
    granted, profiles = env
    referrals.claim("bob", referrals.code_for("alice"))
    now = time.time()
    assert referrals.run_once(now + 2 * 86400) == 0           # bob hasn't done anything
    activity("bob")
    assert referrals.run_once(now + 3600) == 0                # too soon
    assert referrals.run_once(now + 2 * 86400) == 1
    uid, plan, until = granted[-1]
    assert (uid, plan) == ("alice", "gold") and abs(until - (now + 2 * 86400 + 7 * 86400)) < 5
    assert referrals.run_once(now + 3 * 86400) == 0           # once per friend
    assert referrals.mine("alice")["days_earned"] == 7


def test_paying_member_gets_days_added_to_their_period(env):
    granted, profiles = env
    now = time.time()
    profiles["alice"] = {"plan": "platinum", "until": now + 10 * 86400}
    db.insert("subscriptions", {"user_id": "alice", "plan": "platinum", "period": "monthly", "status": "active", "paid_until": now + 10 * 86400, "created_at": now, "updated_at": now})
    referrals.reward("alice", now)
    assert granted[-1][1] == "platinum" and abs(granted[-1][2] - (now + 17 * 86400)) < 1
    assert abs(db.q1("SELECT paid_until FROM subscriptions WHERE user_id='alice'")["paid_until"] - (now + 17 * 86400)) < 1


def test_yearly_cap(env):
    code = referrals.code_for("alice")
    now = time.time()
    for i in range(14):
        referrals.claim(f"f{i}", code)
        activity(f"f{i}")
    assert referrals.run_once(now + 2 * 86400) == 12
    assert db.q1("SELECT COUNT(*) n FROM referrals WHERE status='capped'")["n"] == 2
