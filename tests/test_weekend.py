import json
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from sigma import config, db, weekend

SAT = datetime(2026, 12, 12, 9, 0, tzinfo=ZoneInfo("Africa/Johannesburg")).timestamp()    # Saturday morning
SUN = SAT + 86400
WED = SAT - 3 * 86400
GOLD = {"id": "u-gold", "plan": "gold", "role": "member"}
FREE = {"id": "u-free", "plan": "free", "role": "member"}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    db.connect(str(tmp_path / "w.db"))
    monkeypatch.setattr(config, "DISPLAY_TZ", "Africa/Johannesburg")
    from sigma.data import market, news
    from sigma import engine
    idx = pd.date_range("2026-09-21", periods=12, freq="7D", tz="UTC")        # Mondays; last = 7 Dec (the week under review)
    o = [1.10 + i * 0.002 for i in range(12)]
    w = pd.DataFrame({"open": o, "high": [x + 0.012 for x in o], "low": [x - 0.008 for x in o],
                      "close": [x + 0.004 for x in o], "volume": 0.0}, index=idx)
    monkeypatch.setattr(market, "candles", lambda s, tf, n=500: w)
    monkeypatch.setattr(engine, "analyze", lambda *a, **k: {"direction": "LONG", "probability": 0.55, "expected_r": 0.2})
    monkeypatch.setattr(news, "calendar", lambda: [{"time": SUN + 86400 * 2, "impact": "High", "currency": "USD", "title": "CPI"},
                                                   {"time": SUN + 86400 * 2, "impact": "Low", "currency": "USD", "title": "x"}])
    calls = []

    class Resp:
        content = [type("B", (), {"type": "text", "text": json.dumps({"summary": "Good week.", "went_well": "London.",
                                                                       "work_on": "Fewer trades.", "rules": ["One", "Two", "Three"]})})]

    class Client:
        class messages:
            @staticmethod
            def create(**k):
                calls.append(k); return Resp()
    import sigma.agent
    monkeypatch.setattr(sigma.agent, "_client", lambda: Client())
    return calls


def add_practice(uid, sym, d, r, closed, note=None):
    aid = db.insert("analyses", {"created_at": closed - 7200, "symbol": sym, "timeframe": "H1", "source": "manual",
                                 "direction": d, "entry": 1.1, "sl": 1.09, "tp": 1.12, "bar_time": closed - 7200})
    db.insert("trades", {"analysis_id": aid, "symbol": sym, "timeframe": "H1", "source": "live", "direction": d, "entry": 1.1,
                         "sl": 1.09, "tp": 1.12, "opened_at": closed - 3600, "expires_at": closed + 9e5,
                         "status": "won" if r > 0 else "lost", "r_multiple": r, "closed_at": closed, "user_id": uid,
                         "origin": "user", "reflection": note})


def test_locked_on_weekdays_open_at_weekends(env):
    w = weekend.page(GOLD, now=WED)
    assert w["open"] is False and set(w) == {"open", "week", "opens_at", "closes_at", "week_start"}
    assert datetime.fromtimestamp(w["opens_at"], ZoneInfo("Africa/Johannesburg")).strftime("%a %H:%M") == "Sat 00:00"
    with pytest.raises(weekend.Locked):
        weekend.mine(GOLD, now=WED)
    assert weekend.is_open(SAT) and weekend.is_open(SUN) and not weekend.is_open(SUN + 86400)
    assert weekend.window(SAT)["week"] == weekend.window(SUN)["week"] == "2026-W50"           # Mon 7 Dec - Fri 11 Dec
    assert time.strftime("%a %d %b", time.gmtime(weekend.window(SAT)["start"])) == "Mon 07 Dec"


def test_market_recap_plan_and_grade(env):
    p = weekend.page(GOLD, now=SAT)
    assert p["open"] and len(p["recap"]) == len(weekend.MARKETS) and len(p["markets"]) == len(weekend.MARKETS)
    eu = next(m for m in p["recap"] if m["symbol"] == "EURUSD")
    assert eu["up"] and eu["change"] == "40 pips" and eu["range"] == "200 pips" and eu["broke_high"] and not eu["broke_low"]
    assert "broke above the previous week's high" in eu["recap"]
    plan = next(m for m in p["markets"] if m["symbol"] == "EURUSD")
    h, l, c = 1.122 + 0.012, 1.122 - 0.008, 1.122 + 0.004
    pv = (h + l + c) / 3
    assert plan["bias"] == "bullish" and plan["levels"]["P"] == pytest.approx(pv) and plan["levels"]["R1"] == pytest.approx(2 * pv - l)
    assert len(plan["scenarios"]) == 3 and [e["title"] for e in p["events"]] == ["CPI"]
    # last week's high (1.134) is below R1 here, so it isn't offered as a target above R1
    assert plan["scenarios"][0] == f"Above {2 * pv - l:.5f} (R1): buyers in control - next: R2 {pv + (h - l):.5f}."
    assert plan["scenarios"][1] == f"Below {2 * pv - h:.5f} (S1): sellers in control - next: last week's low {l:.5f}, then S2 {pv - (h - l):.5f}."
    # next weekend grades this plan: bias bullish, the week closed up -> right
    nxt = SAT + 7 * 86400
    import sigma.data.market as market
    idx = pd.date_range("2026-09-28", periods=12, freq="7D", tz="UTC")
    o = [1.10 + i * 0.002 for i in range(12)]
    market.candles = lambda s, tf, n=500: pd.DataFrame({"open": o, "high": [x + 0.03 for x in o], "low": [x - 0.001 for x in o],
                                                        "close": [x + 0.001 for x in o], "volume": 0.0}, index=idx)
    g = {x["symbol"]: x for x in weekend.page(GOLD, now=nxt)["graded"]}
    assert g["EURUSD"]["verdict"] == "right" and g["EURUSD"]["hit_r1"] is True


def test_free_members_see_two_markets_and_no_personal_review(env):
    p = weekend.page(FREE, now=SAT)
    assert [m["symbol"] for m in p["markets"]] == ["XAUUSD", "EURUSD"] and p["more_markets"] == len(weekend.MARKETS) - 2
    assert p["mine_locked"] is True
    with pytest.raises(PermissionError):
        weekend.mine(FREE, now=SAT)


def test_personal_review_once_per_weekend(env):
    calls = env
    mon = weekend.window(SAT)["start"]
    add_practice("u-gold", "frxEURUSD", 1, 2.0, mon + 86400 * 1 + 9 * 3600, note="Waited for the retest")
    add_practice("u-gold", "frxGBPUSD", -1, -1.0, mon + 86400 * 2 + 14 * 3600)
    add_practice("u-gold", "frxEURUSD", 1, -1.0, mon + 86400 * 2 + 17 * 3600)
    add_practice("u-gold", "frxEURUSD", 1, 1.5, mon - 3 * 86400)                       # previous week
    add_practice("u-free", "frxEURUSD", 1, 3.0, mon + 86400)                           # someone else
    r = weekend.mine(GOLD, now=SAT)
    st = r["stats"]
    assert (st["trades"], st["wins"], st["losses"], st["total_r"]) == (3, 1, 2, 0.0)
    assert st["best"] == {"symbol": "EURUSD", "side": "buy", "r": 2.0, "kind": "practice"} and st["notes"] == ["Waited for the retest"]
    assert st["by_market"][0] == {"name": "EURUSD", "trades": 2, "wins": 1, "total_r": 1.0}
    assert {x["name"] for x in st["by_session"]} == {"London", "London + New York", "New York"}
    assert st["previous_weeks"][0] == {"trades": 1, "total_r": 1.5}
    assert r["coach"]["rules"] == ["One", "Two"] and r["saved"] is False and len(calls) == 1
    again = weekend.mine(GOLD, now=SUN)                                                 # Sunday: same saved review, no new AI call
    assert again["saved"] is True and again["coach"] == r["coach"] and len(calls) == 1


def test_nothing_to_review_is_not_saved(env):
    r = weekend.mine(GOLD, now=SAT)
    assert r["empty"] and r["coach"] is None and len(env) == 0
    assert db.q1("SELECT COUNT(*) n FROM weekend_reviews")["n"] == 0


def test_saturday_notification_once(env, monkeypatch):
    from sigma import push
    sent = []
    monkeypatch.setattr(push, "notify", lambda *a, **k: sent.append((a[0], k.get("kind"))))
    db.execute("INSERT INTO push_subs (endpoint, sub, user_id, created_at) VALUES ('e', '{}', 'u-gold', 0)")
    weekend.check(now=SAT - 8 * 3600)                                                 # Saturday 01:00 - too early
    weekend.check(now=SAT); weekend.check(now=SAT + 3600)
    assert sent == [("Your Weekend Review is open", "weekend")]


def test_page_shows_saved_review_but_never_makes_one(env):
    mon = weekend.window(SAT)["start"]
    add_practice("u-gold", "frxEURUSD", 1, 2.0, mon + 86400)
    assert weekend.page(GOLD, now=SAT)["mine"] is None and len(env) == 0          # opening the page: no AI call
    weekend.mine(GOLD, now=SAT)
    assert weekend.page(GOLD, now=SUN)["mine"]["saved"] is True and len(env) == 1
