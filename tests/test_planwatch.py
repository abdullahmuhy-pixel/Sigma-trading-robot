import os
import tempfile
import time

import pandas as pd
import pytest

from sigma import db, planwatch


def bars(rows):
    idx = pd.date_range("2026-12-08", periods=len(rows), freq="5min", tz="UTC")
    return pd.DataFrame(rows, columns=["high", "low", "close"], index=idx)


BUY_LIMIT = {"id": 1, "symbol": "EURUSD", "timeframe": "H1", "direction": 1, "status": "pending", "order_type": "BUY LIMIT",
             "entry": 1.0990, "sl": 1.0960, "tp": 1.1060, "placed_price": 1.1000}
BUY_OPEN = {**BUY_LIMIT, "status": "open", "order_type": "BUY", "entry": 1.1000, "sl": 1.0970, "tp": 1.1060, "plan_sl": 1.0970}


def test_waiting_order_rules():
    # price ran 0.0042 of the 0.0060 to target (70%) without filling, then gave back 0.0025 (60% of the run)
    assert planwatch.check(BUY_LIMIT, bars([(1.1042, 1.0995, 1.1040), (1.1041, 1.1015, 1.1017)])) == ["ran_away"]
    # same run but only a small pullback: nothing yet
    assert planwatch.check(BUY_LIMIT, bars([(1.1042, 1.0995, 1.1040), (1.1041, 1.1030, 1.1035)])) == []
    # dipped through the stop level without the limit filling (a gap through it)
    assert planwatch.check(BUY_LIMIT, bars([(1.1001, 1.0955, 1.0958)])) == ["stop_broken"]
    # reached the target without filling
    assert planwatch.check(BUY_LIMIT, bars([(1.1062, 1.0995, 1.1050)])) == ["target_hit"]
    sell = {**BUY_LIMIT, "direction": -1, "order_type": "SELL LIMIT", "entry": 1.1010, "sl": 1.1040, "tp": 1.0940}
    assert planwatch.check(sell, bars([(1.1005, 1.0955, 1.0958), (1.0990, 1.0957, 1.0985)])) == ["ran_away"]


def test_open_trade_rules():
    # up 1.3R (to 1.1039), now back to +0.1R -> giveback
    assert planwatch.check(BUY_OPEN, bars([(1.1039, 1.0995, 1.1030), (1.1031, 1.1001, 1.1003)])) == ["giveback"]
    # still holding +0.8R after a 1.3R peak: fine
    assert planwatch.check(BUY_OPEN, bars([(1.1039, 1.0995, 1.1030), (1.1031, 1.1020, 1.1024)])) == []
    # 0.6R up, then two H1 closes under a rising 20 EMA
    closes = [1.0950 + 0.0003 * i for i in range(30)] + [1.0990, 1.0985]
    assert planwatch.check(BUY_OPEN, bars([(1.1018, 1.0998, 1.1010)]), closes) == ["ema_break"]
    # never in profit: an EMA break alone doesn't count (the stop handles losers)
    assert planwatch.check(BUY_OPEN, bars([(1.1005, 1.0990, 1.0995)]), closes) == []


def test_fresh_read_flips():
    assert planwatch.check(BUY_OPEN, None, None, {"direction": -1, "p": 0.61}) == ["read_flipped"]
    assert planwatch.check(BUY_OPEN, None, None, {"direction": -1, "p": 0.52}) == []      # not sure enough
    assert planwatch.check(BUY_OPEN, None, None, {"direction": 1, "p": 0.70}) == []       # agrees


def test_messages_are_suggestions_not_instructions():
    for reason in planwatch.TEXT:
        t = BUY_LIMIT if reason in ("stop_broken", "ran_away", "target_hit") else BUY_OPEN
        title, body = planwatch.message(t, reason, {"direction": -1, "p": 0.6}, 1.3, 0.1)
        assert "consider" in title and "not advice" in body
        assert ("cancelling the order" in title) == (t["status"] == "pending")


def test_run_once_tells_the_member_once(monkeypatch):
    db.connect(os.path.join(tempfile.mkdtemp(), "pw.db"))
    from sigma import members, push
    now = time.time()
    aid = db.insert("analyses", {"created_at": now - 600, "symbol": "EURUSD", "timeframe": "H1", "source": "manual",
                                 "price": 1.1000, "entry": 1.0990, "sl": 1.0960, "tp": 1.1060})
    tid = db.insert("trades", {"user_id": "member-a", "analysis_id": aid, "symbol": "EURUSD", "timeframe": "H1",
                               "source": "practice", "origin": "user", "direction": 1, "entry": 1.0990, "sl": 1.0960,
                               "tp": 1.1060, "opened_at": now - 600, "expires_at": now + 9e5, "status": "pending",
                               "order_type": "BUY LIMIT", "demo": 1})
    monkeypatch.setattr(planwatch, "_bars", lambda t, now: bars([(1.1042, 1.0995, 1.1040), (1.1041, 1.1015, 1.1017)]))
    monkeypatch.setattr(planwatch, "_read", lambda s, tf, b: None)
    sent = []
    monkeypatch.setattr(push, "notify", lambda title, body, url, tag=None: sent.append((members.uid(), title, url)))
    assert planwatch.run_once(now) == 1
    assert sent == [("member-a", "Plan watch: EURUSD BUY LIMIT - consider cancelling the order", "/app/#paper")]
    a = db.q1("SELECT * FROM alerts")
    assert a["user_id"] == "member-a" and a["kind"] == "watch"
    assert planwatch.run_once(now) == 0                     # the same warning isn't repeated
    assert planwatch.notes([tid]) == {tid: ["ran_away"]}
    with members.run_as({"id": "member-b", "owner": False}):
        from sigma import alerts
        assert alerts.since() == []                         # another member never sees it
