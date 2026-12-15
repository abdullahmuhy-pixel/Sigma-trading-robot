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


def _no_tp(rs):
    return [r for r in rs if not r.startswith("tp_reached")]


def test_open_trade_rules():
    # up 1.3R (to 1.1039), now back to +0.1R -> giveback
    assert _no_tp(planwatch.check(BUY_OPEN, bars([(1.1039, 1.0995, 1.1030), (1.1031, 1.1001, 1.1003)]))) == ["giveback"]
    # still holding +0.8R after a 1.3R peak: fine
    assert _no_tp(planwatch.check(BUY_OPEN, bars([(1.1039, 1.0995, 1.1030), (1.1031, 1.1020, 1.1024)]))) == []
    # 0.6R up, then two H1 closes under a rising 20 EMA
    closes = [1.0950 + 0.0003 * i for i in range(30)] + [1.0990, 1.0985]
    assert _no_tp(planwatch.check(BUY_OPEN, bars([(1.1018, 1.0998, 1.1010)]), closes)) == ["ema_break"]
    # never in profit: an EMA break alone doesn't count (the stop handles losers)
    assert _no_tp(planwatch.check(BUY_OPEN, bars([(1.1005, 1.0990, 1.0995)]), closes)) == []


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
                               "order_type": "BUY LIMIT", "demo": 1, "watch": 1})
    monkeypatch.setattr(planwatch, "_bars", lambda t, now: bars([(1.1042, 1.0995, 1.1040), (1.1041, 1.1015, 1.1017)]))
    monkeypatch.setattr(planwatch, "_read", lambda s, tf, b: None)
    sent = []
    monkeypatch.setattr(push, "notify", lambda title, body, url, tag=None, kind=None: sent.append((members.uid(), title, url)))
    assert planwatch.run_once(now) == 1
    assert sent == [("member-a", "Plan watch: EURUSD BUY LIMIT - consider cancelling the order", "/app/#paper")]
    a = db.q1("SELECT * FROM alerts")
    assert a["user_id"] == "member-a" and a["kind"] == "watch"
    assert planwatch.run_once(now) == 0                     # the same warning isn't repeated
    assert planwatch.notes([tid]) == {tid: ["ran_away"]}
    with members.run_as({"id": "member-b", "owner": False}):
        from sigma import alerts
        assert alerts.since() == []                         # another member never sees it


def test_plan_rules():
    # free: nothing; gold: only trades copied from Sigma's analyses; platinum: everything
    assert planwatch.need("free", True) == "gold" and planwatch.need("free", False) == "platinum"
    assert planwatch.need("gold", True) is None and planwatch.need("gold", False) == "platinum"
    assert planwatch.need("platinum", True) is None and planwatch.need("platinum", False) is None
    assert "Gold" in planwatch.why_not("free", True) and "Platinum" in planwatch.why_not("gold", False)


def _db():
    db.connect(os.path.join(tempfile.mkdtemp(), "pw2.db"))


def test_only_switched_on_trades_are_watched_and_downgrades_stop_it(monkeypatch):
    _db()
    from sigma import ideas
    now = time.time()
    ids = {}
    for name, watch, ref in (("off", 0, None), ("own", 1, None), ("sigma", 1, 7)):
        aid = db.insert("analyses", {"created_at": now, "symbol": "EURUSD", "timeframe": "H1", "source": "manual",
                                     "price": 1.1, "entry": 1.1, "sl": 1.09, "tp": 1.12})
        ids[name] = db.insert("trades", {"user_id": "u-" + name, "analysis_id": aid, "symbol": "EURUSD", "timeframe": "H1",
                                         "source": "practice", "origin": "user", "direction": 1, "entry": 1.1, "sl": 1.09,
                                         "tp": 1.12, "opened_at": now, "expires_at": now + 9e5, "status": "open", "demo": 1, "watch": watch,
                                         "sigma_ref": ref})
    assert {t["id"] for t in planwatch.watched()} == {ids["own"], ids["sigma"]}
    # both owners are on Gold now: the Sigma copy stays watched, the member's own plan is switched off
    monkeypatch.setattr(ideas, "profiles", lambda u: {x: {"plan": "gold", "role": "member"} for x in u})
    assert [t["id"] for t in planwatch._allowed(planwatch.watched())] == [ids["sigma"]]
    assert db.q1("SELECT watch FROM trades WHERE id=?", (ids["own"],))["watch"] == 0


def test_set_watch_by_plan(monkeypatch):
    _db()
    from sigma import members, plans, practice
    now = time.time()
    sig = db.insert("analyses", {"created_at": now, "symbol": "EURUSD", "timeframe": "H1", "source": "chat",
                                 "price": 1.1, "direction": 1, "entry": 1.0990, "sl": 1.096, "tp": 1.106})
    assert practice._sigma_ref("m", sig, "EURUSD", 1, 1.0990) == sig
    assert practice._sigma_ref("m", sig, "EURUSD", 1, 1.0950) is None      # changed the entry: their own plan
    assert practice._sigma_ref("m", sig, "EURUSD", -1, None) is None       # other side
    assert practice._sigma_ref("m", "x", "EURUSD", 1, None) is None

    def trade(ref):
        aid = db.insert("analyses", {"created_at": now, "symbol": "EURUSD", "timeframe": "H1", "source": "manual",
                                     "price": 1.1, "entry": 1.099, "sl": 1.096, "tp": 1.106})
        return db.insert("trades", {"user_id": "m", "analysis_id": aid, "symbol": "EURUSD", "timeframe": "H1",
                                    "source": "practice", "origin": "user", "direction": 1, "entry": 1.099, "sl": 1.096,
                                    "tp": 1.106, "opened_at": now, "expires_at": now + 9e5, "status": "pending", "demo": 1, "sigma_ref": ref})
    copied, own = trade(sig), trade(None)
    for plan, ok_copied, ok_own in (("free", False, False), ("gold", True, False), ("platinum", True, True)):
        with members.run_as({"id": "m", "owner": False, "plan": plan}):
            for tid, ok in ((copied, ok_copied), (own, ok_own)):
                if ok:
                    assert practice.set_watch("m", tid, True)["watch"] is True
                else:
                    with pytest.raises(plans.PlanLimit):
                        practice.set_watch("m", tid, True)
                assert practice.set_watch("m", tid, False)["watch"] is False   # switching off is always allowed
    with pytest.raises(practice.PracticeError):
        practice.set_watch("someone-else", copied, True)


def test_news_ahead_and_warning(monkeypatch):
    from sigma.analysis import sentiment
    from sigma.data import news
    now = 1_800_000_000.0
    cal = [{"time": now + 30 * 60, "currency": "USD", "impact": "High", "title": "Non-Farm Payrolls"},
           {"time": now + 20 * 60, "currency": "JPY", "impact": "High", "title": "BoJ rate"},
           {"time": now + 3 * 3600, "currency": "EUR", "impact": "Medium", "title": "ZEW"},
           {"time": now + 2 * 3600, "currency": "USD", "impact": "Low", "title": "Redbook"}]
    monkeypatch.setattr(news, "calendar", lambda: cal)
    ev = sentiment.ahead("EURUSD", 24, now)
    assert [e["title"] for e in ev] == ["Non-Farm Payrolls", "ZEW"] and ev[0]["minutes"] == 30
    assert [e["title"] for e in sentiment.ahead("XAUUSD", 24, now)] == ["Non-Farm Payrolls"]   # gold moves on USD
    assert sentiment.ahead("EURUSD", 24, now, "high")[0]["title"] == "Non-Farm Payrolls"
    t = {**BUY_OPEN, "symbol": "EURUSD"}
    assert planwatch.news_soon(t, now)["title"] == "Non-Farm Payrolls"
    assert planwatch.news_soon(t, now - 3600) is None                  # 90 min away: not yet
    title, body = planwatch.message(t, "news_soon:123", {"event": planwatch.news_soon(t, now)})
    assert "closing the trade" in title and "in 30 min: USD Non-Farm Payrolls" in body


def test_paper_trade_from_your_own_analysis_can_be_watched(monkeypatch):
    """Gold and Platinum members can switch plan watch on for the paper trade Sigma opened from their analysis."""
    _db()
    from sigma import ideas, members, plans, practice
    now = time.time()

    def trade(user):
        aid = db.insert("analyses", {"created_at": now, "symbol": "XAUUSD", "timeframe": "H1", "source": "chat", "user_id": user,
                                     "price": 2650, "direction": 1, "entry": 2650, "sl": 2640, "tp": 2670})
        return db.insert("trades", {"user_id": user, "analysis_id": aid, "symbol": "XAUUSD", "timeframe": "H1",
                                    "source": "robot", "origin": "robot", "direction": 1, "entry": 2650, "sl": 2640,
                                    "tp": 2670, "opened_at": now, "expires_at": now + 9e5, "status": "open", "demo": 1})
    mine, owners = trade("m"), trade(None)
    with members.run_as({"id": "m", "owner": False, "plan": "free"}):
        with pytest.raises(plans.PlanLimit):
            practice.set_watch("m", mine, True)
    with members.run_as({"id": "m", "owner": False, "plan": "gold"}):
        assert practice.set_watch("m", mine, True)["watch"] is True
        with pytest.raises(practice.PracticeError):
            practice.set_watch("m", owners, True)                 # not theirs
    with members.run_as({"id": "o", "owner": True, "plan": "platinum"}):
        assert practice.set_watch("o", owners, True)["watch"] is True
    monkeypatch.setattr(ideas, "profiles", lambda u: {x: {"plan": "gold", "role": "member"} for x in u})
    assert {t["id"] for t in planwatch._allowed(planwatch.watched())} == {mine, owners}

    monkeypatch.setattr(planwatch, "_bars", lambda t, now: bars([(2663, 2649, 2660), (2661, 2650.5, 2651)]))
    monkeypatch.setattr(planwatch, "_read", lambda s, tf, b: None)
    from sigma import push
    sent = []
    monkeypatch.setattr(push, "notify", lambda title, body, url, tag=None, kind=None: sent.append((members.uid(), url)))
    planwatch.run_once(now)
    assert sent and all(u == "/app/#paper" for _, u in sent)


def test_owner_profile_notifications_reach_the_owner_phones(monkeypatch):
    """The owner's phones are registered without a user id; a warning sent to the owner's profile must reach them."""
    _db()
    from sigma import members, push
    db.insert("push_subs", {"endpoint": "https://x/owner-phone", "sub": '{"endpoint": "https://x/owner-phone"}', "created_at": 1})
    db.insert("push_subs", {"endpoint": "https://x/member", "sub": '{"endpoint": "https://x/member"}', "user_id": "m", "created_at": 1})
    db.kv_set("owner_uid", "boss")
    push._owner_cache["t"] = 0
    with members.run_as({"id": "boss", "owner": False}):
        assert [s["endpoint"] for s in push.subscriptions()] == ["https://x/owner-phone"]
    with members.run_as({"id": "m", "owner": False}):
        assert [s["endpoint"] for s in push.subscriptions()] == ["https://x/member"]


def test_paper_trade_from_your_analysis_can_be_closed_by_hand(monkeypatch):
    """Closed by hand: counts in your demo balance, but never in the robot's learning or scorecard."""
    _db()
    from sigma import account, learning, members, practice
    now = time.time()
    with members.run_as({"id": "m", "owner": False, "plan": "free"}):
        account.settings()                                                # the member's demo account starts now
    aid = db.insert("analyses", {"created_at": now, "symbol": "XAUUSD", "timeframe": "H1", "source": "chat", "user_id": "m",
                                 "price": 2650, "direction": 1, "entry": 2650, "sl": 2640, "tp": 2670, "is_signal": 1})
    tid = db.insert("trades", {"user_id": "m", "analysis_id": aid, "symbol": "XAUUSD", "timeframe": "H1",
                               "source": "live", "origin": "robot", "direction": 1, "entry": 2650, "sl": 2640,
                               "tp": 2670, "opened_at": now, "expires_at": now + 9e5, "status": "open", "demo": 1})
    monkeypatch.setattr(practice, "_price", lambda s: 2660.0)
    with members.run_as({"id": "m", "owner": False, "plan": "free"}):
        assert [r["id"] for r in account._rows()] == [tid]               # shows in the member's demo account
        db.update("trades", tid, {"risk_amount": 100.0})
        with pytest.raises(practice.PracticeError):
            practice.close("other", tid)
        t = practice.close("m", tid)
    assert t["status"] == "closed" and 0.9 < t["r_multiple"] <= 1.0      # +1R less the spread
    assert learning.training_rows() == [] and learning.setup_stats() == {}
    with pytest.raises(practice.PracticeError):
        practice.close("m", tid)                                          # already closed


def test_warnings_say_which_candle_to_watch_and_the_levels():
    import pandas as pd
    idx = pd.date_range("2026-12-15 08:00", periods=30, freq="1h", tz="UTC")
    closes = [1.0950 + 0.0003 * i for i in range(28)] + [1.0990, 1.0985]
    df = pd.DataFrame({"high": [c + 0.0006 for c in closes], "low": [c - 0.0006 for c in closes], "close": closes}, index=idx)
    t = {**BUY_OPEN}
    txt = planwatch.detail(t, "ema_break", bars([(1.1018, 1.0998, 1.0990)]), df, peak=0.6, now=-0.3)
    e = planwatch._ema(closes)[-1]
    assert "1.09900 and 1.09850" in txt and f"({planwatch._p(e)})" in txt            # the two closes and the EMA
    assert "closes at" in txt and "breakeven (1.10000)" in txt                         # the candle to watch, the level
    assert f"({planwatch._p(min(df['low'].iloc[-5:]))})" in txt                        # tighter stop at the swing low
    title, body = planwatch.message(t, "ema_break", extra=txt)
    assert body.endswith("Analysis, not advice - your decision.") and "What to watch" in body
    gold = {**BUY_OPEN, "symbol": "XAUUSD", "entry": 2650.0, "sl": 2640.0, "tp": 2670.0, "plan_sl": 2640.0}
    g = planwatch.detail(gold, "giveback", bars([(2663, 2649, 2651)]), None, peak=1.3, now=0.1)
    assert "2,663.00 (+1.3R)" in g and "keep +0.1R" in g
    pend = planwatch.detail(BUY_LIMIT, "stop_broken", bars([(1.1001, 1.0955, 1.0958)]), df)
    assert "1.09550, through your stop" in pend


def test_tp_milestones_reasons_news_and_weekend(monkeypatch):
    from datetime import datetime, timezone
    from sigma import config
    monkeypatch.setattr(config, "TP_LEVELS", [1.0, 2.0, 3.0, 4.0])
    # BUY at 1.1000, stop 1.0970 (30 pips = 1R), target 1.1090 (3R): TP1 1.1030 and TP2 1.1060 sit before it
    t = {**BUY_OPEN, "tp": 1.1090}
    assert [(x["name"], round(x["price"], 4)) for x in planwatch.tp_ladder(t)] == [("TP1", 1.103), ("TP2", 1.106)]
    assert "tp_reached:TP1" in planwatch.check(t, bars([(1.1035, 1.1000, 1.1032)]))
    assert "tp_reached:TP2" in planwatch.check(t, bars([(1.1061, 1.1000, 1.1050)]))
    # the reasons behind the signal: a divergence buy leans on the swing low that formed it
    a = {"components": {"divergence": 1.0, "trend": -0.5}, "features": {"context": {"last_swing_low": 1.0980, "nearest_support": 1.0950}}}
    why = planwatch.thesis(a, 1)
    assert why["level"] == 1.0980 and "divergence" in why["level_name"] and not why["trend"]
    t2 = {**t, "_closes_since_open": [1.1010, 1.0975]}
    assert "level_broken" in planwatch.check(t2, None, [1.1] * 30, None, why)
    assert "level_broken" not in planwatch.check({**t2, "_closes_since_open": [1.1010, 1.0985]}, None, [1.1] * 30, None, why)
    # a trend trade: the 20 EMA crossing under the 50 EMA on the latest candle
    closes = [1.10 + 0.0004 * i for i in range(50)] + [1.12 - 0.0015 * i for i in range(1, 30)]
    ups = [planwatch.check({**t, "_closes_since_open": closes[-1:]}, None, closes[:n], None, {"trend": True}) for n in range(52, len(closes) + 1)]
    flips = [i for i, r in enumerate(ups) if "trend_flipped" in r]
    assert len(flips) == 1                                     # once, at the cross
    # weekend: Friday 20:00 UTC is an hour before the close; crypto never closes
    fri = datetime(2026, 12, 18, 20, 0, tzinfo=timezone.utc).timestamp()
    assert planwatch.weekend_close({"symbol": "XAUUSD"}, fri) == fri + 3600
    assert planwatch.weekend_close({"symbol": "BTCUSD"}, fri) is None
    assert planwatch.weekend_close({"symbol": "XAUUSD"}, fri - 86400) is None
    # medium-impact news only inside 20 minutes, high-impact inside 45
    from sigma.analysis import sentiment
    now = 1_000_000.0
    evs = [{"time": now + 30 * 60, "impact": "Medium", "currency": "USD", "title": "A"},
           {"time": now + 40 * 60, "impact": "High", "currency": "USD", "title": "B"}]
    monkeypatch.setattr(sentiment, "ahead", lambda *a, **k: evs)
    assert planwatch.news_soon(t, now)["title"] == "B"
    evs[0]["time"] = now + 15 * 60
    assert planwatch.news_soon(t, now)["title"] == "A"


def test_several_warnings_go_out_one_per_run_none_lost(monkeypatch):
    _db()
    from sigma import members, push
    now = time.time()
    aid = db.insert("analyses", {"created_at": now - 600, "symbol": "EURUSD", "timeframe": "H1", "source": "manual",
                                 "price": 1.1000, "entry": 1.1000, "sl": 1.0970, "tp": 1.1090})
    db.insert("trades", {"user_id": "m", "analysis_id": aid, "symbol": "EURUSD", "timeframe": "H1", "source": "practice",
                         "origin": "user", "direction": 1, "entry": 1.1000, "sl": 1.0970, "tp": 1.1090, "opened_at": now - 600,
                         "expires_at": now + 9e5, "status": "open", "order_type": "BUY", "demo": 1, "watch": 1})
    monkeypatch.setattr(planwatch, "_bars", lambda t, now: bars([(1.1065, 1.0995, 1.1060), (1.1061, 1.1001, 1.1003)]))
    monkeypatch.setattr(planwatch, "_read", lambda s, tf, b: None)
    monkeypatch.setattr(planwatch.market, "closed_candles", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline")))
    monkeypatch.setattr(planwatch, "news_soon", lambda t, now: None)
    monkeypatch.setattr(planwatch, "weekend_close", lambda t, now: None)
    sent = []
    monkeypatch.setattr(push, "notify", lambda title, body, url, tag=None, kind=None: sent.append(title))
    assert planwatch.run_once(now) == 1 and planwatch.run_once(now) == 1 and planwatch.run_once(now) == 0
    assert "consider closing" in sent[0] and "TP2 reached" in sent[1]          # giveback first, then the milestone
    assert planwatch._seen(1) == ["giveback", "tp_reached:TP2", "tp_reached:TP1"]
