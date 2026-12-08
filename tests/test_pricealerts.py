import os
import tempfile
import time

import pandas as pd
import pytest

from sigma import db, members, plans, pricealerts, push
from sigma.data import market


@pytest.fixture()
def env(monkeypatch):
    db.connect(os.path.join(tempfile.mkdtemp(), "pa.db"))
    px = {"v": 1.1000}
    monkeypatch.setattr(market, "last_price", lambda name, max_age=30: px["v"])
    sent = []
    monkeypatch.setattr(push, "notify", lambda title, body, url, tag=None, kind=None: sent.append((members.uid(), title)))
    return px, sent


def bars_at(t0, rows):
    idx = pd.date_range(pd.Timestamp(t0, unit="s", tz="UTC").ceil("1min"), periods=len(rows), freq="1min")
    return pd.DataFrame(rows, columns=["high", "low", "close"], index=idx)


def test_side_comes_from_the_current_price(env):
    with members.run_as({"id": "m1", "owner": False, "plan": "free"}):
        up = pricealerts.create("m1", "EURUSD", 1.1050)
        down = pricealerts.create("m1", "EURUSD", "1.0950", "retest")
    assert up["above"] == 1 and down["above"] == 0 and down["note"] == "retest"
    for bad in (None, "x", 0, 1.1000, 2.0):
        with pytest.raises(pricealerts.AlertError):
            pricealerts.create("m1", "EURUSD", bad)


def test_plan_limits(env):
    with members.run_as({"id": "m1", "owner": False, "plan": "free"}):
        for i in range(3):
            pricealerts.create("m1", "EURUSD", 1.11 + i / 1000)
        with pytest.raises(plans.PlanLimit) as e:
            pricealerts.create("m1", "EURUSD", 1.12)
        assert e.value.need == "gold"
        a = pricealerts.mine("m1")[0]
        pricealerts.cancel("m1", a["id"])
        pricealerts.create("m1", "EURUSD", 1.12)         # room again
    with pytest.raises(pricealerts.AlertError):
        pricealerts.cancel("m2", a["id"])                # not yours


def test_spike_between_checks_triggers_once(env, monkeypatch):
    _, sent = env
    with members.run_as({"id": "m1", "owner": False, "plan": "gold"}):
        up = pricealerts.create("m1", "EURUSD", 1.1050)
        down = pricealerts.create("m1", "EURUSD", 1.0900)
    t0 = up["created_at"]
    # price spiked to 1.1052 in one candle and came back; never went near 1.0900
    import sigma.practice as practice
    monkeypatch.setattr(practice, "_bars", lambda s, since, now: bars_at(t0, [(1.1010, 1.0990, 1.1005), (1.1052, 1.1000, 1.1010), (1.1020, 1.1001, 1.1004)]))
    assert pricealerts.run_once(time.time()) == 1
    assert sent == [("m1", "Price alert: EURUSD rose to 1.105")]
    a = db.q1("SELECT * FROM price_alerts WHERE id=?", (up["id"],))
    assert a["status"] == "triggered" and a["triggered_price"] == pytest.approx(1.1052)
    assert db.q1("SELECT status FROM price_alerts WHERE id=?", (down["id"],))["status"] == "active"
    assert pricealerts.run_once(time.time()) == 0       # never twice
    al = db.q1("SELECT * FROM alerts WHERE kind='price'")
    assert al["user_id"] == "m1"


def test_old_candles_dont_count(env, monkeypatch):
    with members.run_as({"id": "m1", "owner": False, "plan": "gold"}):
        up = pricealerts.create("m1", "EURUSD", 1.1050)
    import sigma.practice as practice
    # the only candle above the level closed before the alert existed
    monkeypatch.setattr(practice, "_bars", lambda s, since, now: bars_at(up["created_at"] - 600, [(1.1060, 1.1000, 1.1010)]))
    assert pricealerts.run_once(time.time()) == 0


def test_expiry(env):
    with members.run_as({"id": "m1", "owner": False, "plan": "gold"}):
        a = pricealerts.create("m1", "EURUSD", 1.1050)
    pricealerts.run_once(time.time() + 31 * 86400)
    assert db.q1("SELECT status FROM price_alerts WHERE id=?", (a["id"],))["status"] == "expired"
