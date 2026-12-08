import os
import tempfile
import time

import pandas as pd
import pytest

from sigma import db, engine, practice
from sigma.data import market
from sigma.symbols import resolve

U1, U2 = "11111111-aaaa", "22222222-bbbb"


@pytest.fixture()
def env(monkeypatch):
    db.connect(os.path.join(tempfile.mkdtemp(), "practice.db"))
    px = {"v": 1.10000}
    monkeypatch.setattr(market, "last_price", lambda name, max_age=2.0: px["v"])
    monkeypatch.setattr(engine, "is_closed_now", lambda name: False)
    return px


def bars(start: float, rows, freq="1min"):
    idx = pd.date_range(pd.Timestamp(start, unit="s", tz="UTC").ceil(freq), periods=len(rows), freq=freq)
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx)


def order(uid=U1, **k):
    return practice.place(uid, {"symbol": "EURUSD", "side": "BUY", "sl": 1.0970, "tp": 1.1060, **k})


def cost_r(entry, sl):
    return engine.cost_in_price(resolve("EURUSD"), entry) / abs(entry - sl)


def test_market_fills_at_live_price_and_levels_are_checked(env):
    t = order(entry=1.0500)                             # a typed entry is ignored for market orders
    assert t["status"] == "open" and t["entry"] == 1.10000 and t["source"] == "practice" and t["demo"] == 1
    assert t["rr"] == pytest.approx(2.0)
    for bad in (dict(sl=1.1010), dict(side="SELL"), dict(sl=1.09999, tp=1.1001), dict(kind="limit", entry=1.1050),
                dict(kind="stop", entry=1.0950), dict(symbol=""), dict(sl=None)):
        with pytest.raises(practice.PracticeError):
            order(**bad)
    lim = order(kind="limit", entry=1.0990, sl=1.0960, tp=1.1050)
    assert lim["status"] == "pending" and lim["order_type"] == "BUY LIMIT"


def test_stop_target_fill_and_only_the_owner_can_touch_it(env, monkeypatch):
    t0 = time.time()
    win = order()                                                   # buy 1.1000  SL 1.0970  TP 1.1060
    lose = order(side="SELL", sl=1.1030, tp=1.0940)
    pend = order(kind="limit", entry=1.0990, sl=1.0960, tp=1.1050)
    path = [(1.1000, 1.1005, 1.0988, 1.1000), (1.1000, 1.1035, 1.0999, 1.1030), (1.1030, 1.1065, 1.1020, 1.1060)]
    monkeypatch.setattr(market, "candles", lambda sym, tf, count=500: bars(t0, path))
    with pytest.raises(practice.PracticeError):
        practice.close(U2, win["id"])                               # someone else's trade
    assert practice.monitor_once() == 3
    got = {r["id"]: r for r in db.q("SELECT * FROM trades")}
    assert got[win["id"]]["status"] == "won"
    assert got[win["id"]]["r_multiple"] == pytest.approx(2.0 - cost_r(1.1, 1.097), abs=1e-3)
    assert got[lose["id"]]["status"] == "lost"
    assert got[lose["id"]]["r_multiple"] == pytest.approx(-1.0 - cost_r(1.1, 1.103), abs=1e-3)
    # the limit filled in the first candle at 1.0990, then hit its 1.1050 target in a later one
    assert got[pend["id"]]["status"] == "won" and got[pend["id"]]["entry"] == pytest.approx(1.0990)
    assert got[pend["id"]]["r_multiple"] == pytest.approx(0.006 / 0.003 - cost_r(1.099, 1.096), abs=1e-3)


def test_moving_the_stop_never_changes_what_1r_means(env, monkeypatch):
    t = order()                                                     # risk 0.0030
    env["v"] = 1.1040
    practice.modify(U1, t["id"], sl=1.1020)                         # lock in profit
    with pytest.raises(practice.PracticeError):
        practice.modify(U1, t["id"], sl=1.1050)                     # stop above the price
    t0 = time.time()
    monkeypatch.setattr(market, "candles", lambda sym, tf, count=500: bars(t0, [(1.104, 1.1045, 1.1015, 1.102)]))
    practice.monitor_once()
    r = db.q1("SELECT * FROM trades WHERE id=?", (t["id"],))
    # stopped at 1.1020 = +20 pips on an original 30-pip risk = +0.667R (not -1R)
    assert r["status"] == "won" and r["r_multiple"] == pytest.approx(0.02 / 0.03 - cost_r(1.1, 1.097), abs=1e-3)


def test_close_by_hand_cancel_and_record(env):
    a = order()
    env["v"] = 1.1015
    c = practice.close(U1, a["id"])                                 # +15 pips on 30 = +0.5R less the spread
    assert c["status"] == "won" and c["r_multiple"] == pytest.approx(0.5 - cost_r(1.1, 1.097), abs=1e-3)
    p = order(kind="limit", entry=1.0990, sl=1.0960, tp=1.1050)
    assert practice.close(U1, p["id"])["status"] == "cancelled"      # pending orders are simply cancelled
    with pytest.raises(practice.PracticeError):
        practice.close(U1, a["id"])
    rec = practice.record(U1)
    assert rec["trades"] == 1 and rec["wins"] == 1 and rec["public"]
    practice.set_public(U1, False)
    assert practice.public(U1) is None


def test_stats_and_leaderboard(env):
    now = time.time()
    rs = {U1: [2.0, -1.0, -1.0, 2.0, 1.0, -1.0, 2.0, 2.0, -1.0, 1.5], U2: [0.5] * 10, "33333333-cccc": [3.0] * 5}
    for u, lst in rs.items():
        for i, r in enumerate(lst):
            aid = db.insert("analyses", {"created_at": now, "symbol": "EURUSD", "timeframe": "H1", "source": "manual",
                                         "entry": 1.1, "sl": 1.09, "tp": 1.12})
            db.insert("trades", {"user_id": u, "analysis_id": aid, "symbol": "EURUSD", "timeframe": "H1",
                                 "source": "practice", "origin": "user", "direction": 1, "entry": 1.1, "sl": 1.09,
                                 "tp": 1.12, "opened_at": now - 1000 + i, "expires_at": now + 9e3, "demo": 1,
                                 "status": "won" if r > 0 else "lost", "r_multiple": r, "closed_at": now - 500 + i})
    s = practice.record(U1)
    assert (s["trades"], s["wins"], s["win_rate"], s["total_r"], s["avg_r"]) == (10, 6, 0.6, 6.5, 0.65)
    assert s["profit_factor"] == pytest.approx(10.5 / 4, abs=0.01)
    assert s["max_drawdown_r"] == 2.0 and s["best_streak"] == 2 and s["current_streak"] == 1
    board = practice.leaderboard()
    assert [b["user_id"] for b in board] == [U1, U2]                 # the 5-trade member isn't ranked yet
    practice.set_public(U1, False)
    assert [b["user_id"] for b in practice.leaderboard()] == [U2]


def test_watch_on_order_follows_the_plan(env):
    from sigma import members
    name = resolve("EURUSD").name
    sig = db.insert("analyses", {"created_at": time.time(), "symbol": name, "timeframe": "H1", "source": "chat",
                                 "price": 1.1, "direction": 1, "entry": 1.0990, "sl": 1.0970, "tp": 1.1060})
    copy = dict(kind="limit", entry=1.0990, sigma_analysis=sig, watch=True)
    with members.run_as({"id": U1, "owner": False, "plan": "gold"}):
        t = order(**copy)
        assert t["sigma_ref"] == sig and t["watch"] == 1                     # Gold: Sigma's analysis is watched
        t = order(kind="limit", entry=1.0985, sigma_analysis=sig, watch=True)
        assert t["sigma_ref"] is None and t["watch"] == 0                    # moved the entry = own plan: not on Gold
    with members.run_as({"id": U1, "owner": False, "plan": "free"}):
        assert order(**copy)["watch"] == 0                                   # Free: never
    with members.run_as({"id": U1, "owner": False, "plan": "platinum"}):
        assert order(kind="limit", entry=1.0985, watch=True)["watch"] == 1   # Platinum: own plans too


def test_breakdown_and_reflection(env):
    from sigma import practice as P
    now = time.time()

    def closed(sym, d, r, hour, order="BUY", ref=None):
        aid = db.insert("analyses", {"created_at": now, "symbol": sym, "timeframe": "H1", "source": "manual", "price": 1.1,
                                     "entry": 1.1, "sl": 1.09, "tp": 1.12})
        opened = (now // 86400 - 1) * 86400 + hour * 3600
        return db.insert("trades", {"user_id": U1, "analysis_id": aid, "symbol": sym, "timeframe": "H1", "source": "practice",
                                    "origin": "user", "direction": d, "entry": 1.1, "sl": 1.09 if d > 0 else 1.11, "tp": 1.12,
                                    "opened_at": opened, "closed_at": opened + 3600, "expires_at": now + 1e6,
                                    "status": "won" if r > 0 else "lost", "r_multiple": r, "exit_price": 1.1 + 0.01 * r * d,
                                    "order_type": order, "demo": 1, "sigma_ref": ref})
    for r in (2.0, 2.0, -1.0, 2.0, 2.0):
        closed("EURUSD", 1, r, 9)                     # London buys: strong
    for r in (-1.0, -1.0, -1.0, 2.0, -1.0):
        closed("XAUUSD", -1, r, 20, "SELL LIMIT", 5)  # New York gold sells from Sigma: weak
    b = P.breakdown(U1)
    g = {k: {x["name"]: x for x in v} for k, v in b["groups"].items()}
    assert g["session"]["London"]["trades"] == 5 and g["session"]["New York"]["trades"] == 5
    assert set(g["order"]) == {"Market", "Limit"} and set(g["plan"]) == {"Sigma's analyses", "Your own plans"}
    assert any(n.startswith("Strongest:") for n in b["notes"]) and any(n.startswith("Weakest:") for n in b["notes"])
    free = P.breakdown(U1, full=False)
    assert free["locked"] and list(free["groups"]) == ["market"] and free["notes"] == []
    from sigma import members
    with members.run_as({"id": U1, "owner": False, "plan": "free"}):
        assert P.mine(U1)["breakdown"]["locked"] is True
    with members.run_as({"id": U1, "owner": False, "plan": "gold"}):
        assert P.mine(U1)["breakdown"]["locked"] is False
    tid = db.q1("SELECT id FROM trades WHERE symbol='XAUUSD'")["id"]
    assert P.reflect(U1, tid, "  sold into support  ")["reflection"] == "sold into support"
    with pytest.raises(P.PracticeError):
        P.reflect(U2, tid, "not mine")
    run = order(kind="market")
    with pytest.raises(P.PracticeError):
        P.reflect(U1, run["id"], "too early")
