import os
import tempfile
import time

import pandas as pd
import pytest

from sigma import db, engine, ideas, members
from sigma.data import market

U1, U2 = "11111111-aaaa", "22222222-bbbb"


@pytest.fixture()
def env(monkeypatch):
    db.connect(os.path.join(tempfile.mkdtemp(), "ideas.db"))
    px = {"v": 1.10000}
    monkeypatch.setattr(market, "last_price", lambda name, max_age=2.0: px["v"])
    monkeypatch.setattr(engine, "is_closed_now", lambda name: False)
    monkeypatch.setattr(members, "spawn", lambda fn, *a: None)        # Sigma's read is tested separately
    return px


def bars(start: float, rows, freq="1min"):
    idx = pd.date_range(pd.Timestamp(start, unit="s", tz="UTC").floor(freq), periods=len(rows), freq=freq)
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx)


def post(**k):
    data = {"symbol": "EURUSD", "timeframe": "H1", "direction": "BUY", "sl": 1.0970, "tp": 1.1060, **k}
    return ideas.create(k.pop("user", U1), data)


def test_market_idea_opens_at_live_price_not_typed_price(env):
    row = post(entry=1.10001)                       # typed within 0.02% of the price = "at market"
    assert row["order_type"] == "MARKET" and row["status"] == "open" and row["entry"] == 1.10000
    assert row["rr"] == pytest.approx(2.0)


def test_pending_orders_and_level_checks(env):
    lim = post(entry=1.0990, sl=1.0960, tp=1.1050)
    assert lim["status"] == "pending" and lim["order_type"] == "LIMIT"
    stp = post(direction="SELL", entry=1.0990, sl=1.1020, tp=1.0930)
    assert stp["order_type"] == "STOP"
    bad = [dict(sl=1.1010), dict(direction="SELL"), dict(entry=1.2), dict(sl=1.09999, tp=1.1001),
           dict(tp=1.2500, sl=1.0990), dict(timeframe="M1"), dict(symbol="NOPE123")]
    for b in bad:
        with pytest.raises(ideas.IdeaError):
            post(**b)


def test_limits_and_closed_market(env, monkeypatch):
    for _ in range(3):
        post()
    with pytest.raises(ideas.IdeaError, match="3 live ideas"):
        post()                                      # max 3 live ideas on one market
    with members.run_as({"id": U1, "plan": "gold"}):
        for sym in ("GBPUSD", "AUDUSD", "NZDUSD", "USDCAD", "USDCHF", "EURGBP", "EURCHF"):
            post(symbol=sym)
        with pytest.raises(ideas.IdeaError, match="10 ideas a day"):
            post(symbol="EURAUD")                   # Gold: 10 a day
    with members.run_as({"id": U2, "plan": "free"}):
        post(user=U2, symbol="GBPUSD"); post(user=U2, symbol="AUDUSD")
        with pytest.raises(ideas.IdeaError, match="Free includes 2"):
            post(user=U2, symbol="NZDUSD")
    monkeypatch.setattr(engine, "is_closed_now", lambda name: True)
    with pytest.raises(ideas.IdeaError, match="closed"):
        post(user=U2)


def test_grading_win_loss_and_pending_fill(env, monkeypatch):
    win = post()                                     # buy 1.1000, SL 1.0970, TP 1.1060
    lose = post(direction="SELL", sl=1.1030, tp=1.0940)
    pend = post(entry=1.0990, sl=1.0960, tp=1.1050)  # buy limit below the price
    t0 = time.time()
    path = [(1.1000, 1.1005, 1.0988, 1.1000), (1.1000, 1.1035, 1.0999, 1.1030), (1.1030, 1.1065, 1.1020, 1.1060)]

    def candles(sym, tf, count=500):
        return bars(t0, path, "1min" if tf == "M1" else "1h") if tf in ("M1", "H1") else bars(t0, path, "1min")
    monkeypatch.setattr(market, "candles", candles)
    for t in (win, lose):     # pretend they opened just before the first bar
        db.update("ideas", t["id"], {"opened_at": t0 - 1})
    db.update("ideas", pend["id"], {"created_at": t0 - 1})
    ideas.grade_once()
    got = {r["id"]: r for r in db.q("SELECT * FROM ideas")}
    assert got[win["id"]]["status"] == "won" and got[win["id"]]["r_multiple"] > 1.8
    assert got[lose["id"]]["status"] == "lost" and got[lose["id"]]["r_multiple"] <= -1.0
    assert got[pend["id"]]["status"] in ("open", "won") and got[pend["id"]]["entry"] == pytest.approx(1.0990)


def test_withdraw_only_before_trigger_and_likes(env):
    live = post()
    pend = post(entry=1.0990, sl=1.0960, tp=1.1050)
    with pytest.raises(ideas.IdeaError, match="stay on the record"):
        ideas.withdraw(U1, live["id"])
    with pytest.raises(ideas.IdeaError):
        ideas.withdraw(U2, pend["id"])
    ideas.withdraw(U1, pend["id"])
    assert [i["id"] for i in ideas.feed(U2)] == [live["id"]]         # withdrawn ones leave the feed
    assert ideas.like(U2, live["id"]) == {"liked": True, "likes": 1}
    assert ideas.feed(U2)[0]["liked"] and not ideas.feed(U1)[0]["liked"]
    assert ideas.like(U2, live["id"]) == {"liked": False, "likes": 0}


def test_stats_and_leaderboard(env):
    now = time.time()
    rows = [(U1, "won", 2.0, 1), (U1, "lost", -1.0, 1), (U1, "won", 2.0, -1), (U2, "won", 1.5, 0),
            (U2, "won", 1.5, 0), (U2, "won", 1.5, 0), (U2, "lost", -1.0, 0), (U2, "open", None, 0)]
    for u, st, r, sd in rows:
        db.insert("ideas", {"user_id": u, "created_at": now - 100, "symbol": "EURUSD", "timeframe": "H1",
                            "direction": 1, "order_type": "MARKET", "entry": 1.1, "sl": 1.09, "tp": 1.12,
                            "status": st, "expires_at": now + 9e3, "r_multiple": r, "sigma_dir": sd})
    s = ideas.stats(db.q("SELECT * FROM ideas WHERE user_id=?", (U2,)))
    assert s == {"ideas": 5, "closed": 4, "live": 1, "wins": 3, "win_rate": 0.75, "total_r": 3.5,
                 "avg_r": 0.88, "best_r": 1.5, "sigma_agreed": 0}
    board = ideas.leaderboard()
    assert [b["user_id"] for b in board] == [U2, U1] and board[0]["rank"] == 1
    assert board[1]["total_r"] == 3.0 and board[1]["sigma_agreed"] == 2
    assert ideas.leaderboard(min_closed=5) == []


def test_sigma_read_agrees_or_disagrees(env, monkeypatch):
    row = post()
    res = {"direction": -1, "is_signal": True, "p_long": 0.41, "p_short": 0.59, "notes": ["RSI overbought"]}
    monkeypatch.setattr(engine, "analyze", lambda *a, **k: res)
    ideas.sigma_read(row["id"])
    t = db.q1("SELECT * FROM ideas WHERE id=?", (row["id"],))
    assert t["sigma_dir"] == -1 and t["sigma_prob"] == 0.41
    assert t["sigma_note"].startswith("Sigma disagrees - it has a SELL signal") and "41%" in t["sigma_note"]
    res.update(direction=1, is_signal=True)
    ideas.sigma_read(row["id"])
    assert db.q1("SELECT sigma_note FROM ideas WHERE id=?", (row["id"],))["sigma_note"].startswith("Sigma agrees")


def test_chart_image_only_from_the_authors_folder(env):
    row = post(image_path=f"{U1}/1796790601111-ab12cd.jpg")
    assert row["image_path"] == f"{U1}/1796790601111-ab12cd.jpg"
    assert post()["image_path"] is None
    for bad in (f"{U2}/x.jpg", f"{U1}/../{U2}/x.jpg", f"{U1}/x.gif", "x.jpg", f"{U1}/" + "a" * 120 + ".png"):
        with pytest.raises(ideas.IdeaError):
            post(image_path=bad)
