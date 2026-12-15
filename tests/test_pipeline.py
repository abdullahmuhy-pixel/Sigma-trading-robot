"""End-to-end live pipeline with the network replaced by synthetic data."""
import json
import os
import sys
import tempfile
import time
import types

import numpy as np
import pandas as pd
import pytest

from sigma import config, db, engine, learning, paper
from sigma.data import market, news, macro


def synth(tf_secs, n, end=None, seed=0, start=1.1000):
    end = end or time.time()
    idx = pd.to_datetime((np.arange(n) - n) * tf_secs + (end // tf_secs) * tf_secs, unit="s", utc=True)
    rng = np.random.default_rng(seed)
    c = start * np.exp(np.cumsum(rng.normal(0.0002, 0.001, n)))
    o = np.r_[c[0], c[:-1]]
    w = np.abs(rng.normal(0, 0.0006, n)) * c
    df = pd.DataFrame({"open": o, "high": np.maximum(o, c) + w, "low": np.minimum(o, c) - w,
                       "close": c, "volume": 0.0}, index=idx)
    df.attrs["provider"] = "synthetic"
    return df


@pytest.fixture()
def offline(monkeypatch):
    db.connect(os.path.join(tempfile.mkdtemp(), "p.db"))
    learning._model = None
    from sigma.symbols import tf_seconds
    monkeypatch.setattr(market, "candles", lambda s, tf, count=500: synth(tf_seconds(tf), count, seed=len(s)))
    from sigma.data import deriv_info
    monkeypatch.setattr(deriv_info, "trading_times", lambda day=None: {})     # hours unknown offline
    monkeypatch.setattr(deriv_info, "economic_calendar", lambda *a, **k: [])
    monkeypatch.setattr(market, "last_price", lambda s: {"USDZAR": 18.0, "EURUSD": 1.1}.get(s) or
                        (_ for _ in ()).throw(market.DataError("x")))
    monkeypatch.setattr(news, "headlines", lambda *a, **k: [
        {"title": "ECB hawkish as inflation accelerates", "summary": "", "published": time.time() - 3600,
         "url": "", "source": "t"}])
    monkeypatch.setattr(news, "calendar", lambda: [
        {"time": time.time() + 600, "currency": "USD", "impact": "High", "title": "Non-Farm Payrolls",
         "forecast": "", "previous": "", "actual": ""}])
    monkeypatch.setattr(macro, "fred_series", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("off")))
    monkeypatch.setattr(macro, "cot", lambda a: None)
    yield


def test_live_analysis_journal_trade_and_learning(offline):
    res = engine.analyze("EURUSD", "H1", source="live")
    assert res["analysis_id"] and res["trade_id"]
    assert res["news"]["score"] > 0                       # hawkish ECB -> EUR positive
    assert res["events"]["blocked"] and not res["is_signal"]  # NFP in 10 minutes blocks signals
    # same bar again -> not duplicated
    again = engine.analyze("EURUSD", "H1", source="live")
    assert not again["analysis_id"]
    assert db.q1("SELECT COUNT(*) n FROM trades")["n"] == 1

    t = db.q1("SELECT * FROM trades")
    assert abs(abs(t["tp"] - t["entry"]) - config.REWARD_R * abs(t["entry"] - t["sl"])) < 1e-9
    # force the trade to have expired and resolve it
    db.update("trades", t["id"], {"opened_at": time.time() - 40 * 3600, "expires_at": time.time() - 3600})
    learning._last_refit["t"] = 0
    closed = paper.monitor_once()
    assert len(closed) == 1 and closed[0]["status"] in ("won", "lost", "expired")
    assert learning.model().meta["n_live"] == 1          # model refitted on the result
    # ...but not again for the next 6 hours (each refit downloads every closed trade - Supabase egress)
    fitted = learning.model().meta["fitted_at"]
    assert learning.maybe_refit() is None and learning.model().meta["fitted_at"] == fitted


def test_chat_tools_offline(offline):
    from sigma import agent
    out = agent.run_tool("analyze_market", {"symbol": "XAUUSD", "timeframe": "H4"})
    assert out["symbol"] == "XAU/USD" and out["direction"] in ("LONG", "SHORT")
    assert set(out["component_scores"]) == set(learning.BASE)
    rep = agent.run_tool("learning_report", {})
    assert "weights" in rep and rep["trained_on"]["live_trades"] == 0
    scan = agent.run_tool("scan_watchlist", {"timeframe": "H1", "symbols": ["EURUSD", "R_75"]})
    assert len(scan) == 2
    syn = agent.run_tool("analyze_market", {"symbol": "R_75", "timeframe": "M15"})
    assert syn["fundamental"]["score"] == 0
    # 1% of 10,000 USD = 100 USD risk over 50 pips -> 20,000 units = 0.2 lots
    ps = agent.position_size("EURUSD", 10_000, 1, 1.1000, 1.0950, "USD")
    assert ps["units"] == pytest.approx(20_000) and ps["lots"] == pytest.approx(0.2)
    # ZAR account: 1 USD = 18 ZAR -> 1% of 180,000 ZAR = 1,800 ZAR = 100 USD -> same 0.2 lots
    ps = agent.position_size("EURUSD", 180_000, 1, 1.1000, 1.0950, "ZAR")
    assert ps["lots"] == pytest.approx(0.2)


def test_server_routes_with_stub_fastapi(offline, monkeypatch):
    """FastAPI is not installed in this sandbox: stub it and call the route functions."""
    fa = types.ModuleType("fastapi")

    class App:
        def __init__(self, **k): pass
        def _d(self, *a, **k): return lambda f: f
        get = post = on_event = middleware = _d

    class HTTPException(Exception):
        def __init__(self, code, detail=""): super().__init__(detail)

    class JSONResponse(dict):
        def __init__(self, content, status_code=200):
            super().__init__(content)
            self.cookies = {}
        def set_cookie(self, k, v, **kw): self.cookies[k] = v
    fa.FastAPI, fa.HTTPException, fa.Request = App, HTTPException, object
    resp = types.ModuleType("fastapi.responses")
    resp.FileResponse = lambda p, **k: p
    resp.JSONResponse = JSONResponse
    resp.RedirectResponse = lambda url: url
    resp.HTMLResponse = lambda content, **k: content
    resp.Response = lambda content, **k: content
    monkeypatch.setitem(sys.modules, "fastapi", fa)
    monkeypatch.setitem(sys.modules, "fastapi.responses", resp)
    sys.modules.pop("sigma.server", None)
    from sigma import server
    a = server.analyze("GBPUSD", "M15")
    assert a["symbol"] == "GBP/USD"
    assert len(server.candles("GBPUSD", "M15", 50)) == 50
    assert isinstance(server.signals(all=True), list) and server.signals(all=True)
    assert isinstance(server.trades(), list)
    p = server.performance()
    assert p["live_all"]["open"] >= 1
    assert "weights" in server.learning_state()
    st = server.status()
    assert st["tz"] == "Africa/Johannesburg"
    assert server.chat(server.ChatIn(message="hi"))["reply"]  # no key -> friendly message

    # chat history sync: messages written by one device are visible to another via after_id
    db.insert("chat", {"session": "default", "created_at": time.time(), "role": "user", "content": "from phone"})
    first = server.chat_history()
    newer = server.chat_history(after_id=first[-2]["id"]) if len(first) > 1 else first
    assert newer[-1]["content"] == "from phone"
    # login
    monkeypatch.setattr(config, "APP_PASSWORD", "s3cret")
    assert not server.is_authorised(None)
    r = server.login(server.LoginIn(password="s3cret"))
    assert server.is_authorised(r.cookies[server.COOKIE])
    with pytest.raises(Exception):
        server.login(server.LoginIn(password="wrong"))
    assert "/sw.js" in server.PUBLIC and "/api/chat" not in server.PUBLIC


def test_review_user_trade(offline):
    from sigma import review
    price = market.candles("EURUSD", "H1", 400)["close"].iloc[-1]
    out = review.review_trade("EURUSD", "H1", "buy", float(price), float(price) - 0.0030, float(price) + 0.0060)
    assert out["your_trade"]["reward_risk"] == pytest.approx(2.0)
    assert out["breakeven_win_rate"] == pytest.approx(1 / 3, abs=1e-3)
    p, rr = out["p_win_estimate"], 2.0
    assert out["expected_R_after_costs"] <= p * rr - (1 - p) + 1e-6
    assert out["verdict"].split()[0] in ("GOOD", "CAUTION", "AVOID")
    t = db.q1("SELECT * FROM trades WHERE origin='user'")
    assert t and t["entry"] == pytest.approx(price)
    # wrong-side stop is rejected
    assert "error" in review.review_trade("EURUSD", "H1", "sell", 1.1, 1.09, 1.08)
    # far-away limit order stays pending until price reaches it, then expires -> cancelled
    far = review.review_trade("EURUSD", "H1", "buy", float(price) * 0.5, float(price) * 0.49, float(price) * 0.52)
    assert far["your_trade"]["order_type"] == "BUY LIMIT"
    pid = db.q1("SELECT id FROM trades WHERE status='pending'")["id"]
    db.update("trades", pid, {"fill_by": time.time() - 1})
    paper.activate_pending()
    assert db.q1("SELECT status FROM trades WHERE id=?", (pid,))["status"] == "cancelled"
    # user trades never enter the robot's learning data
    assert all(r["source"] in ("live", "backtest") for r in learning.training_rows())
    n_user_closed = db.q1("SELECT COUNT(*) n FROM trades WHERE origin='user' AND r_multiple IS NOT NULL")["n"]
    assert len(learning.training_rows()) == db.q1(
        "SELECT COUNT(*) n FROM trades WHERE origin='robot' AND status!='open' AND r_multiple IS NOT NULL")["n"]
    _ = n_user_closed


def test_adjusted_probability():
    from sigma import review
    base = 1 / (1 + config.REWARD_R)
    # no edge stays no edge at any reward:risk
    for rr in (1, 2, 3):
        assert review.adjusted_probability(base, rr) == pytest.approx(1 / (1 + rr))
    # an edge is kept, and a bigger target lowers the win probability
    assert review.adjusted_probability(0.45, 1) > review.adjusted_probability(0.45, 3)


def test_postgres_translation():
    assert db.to_pg("SELECT * FROM t WHERE a=? AND b=?") == "SELECT * FROM t WHERE a=%s AND b=%s"
    assert db.to_pg("INSERT OR IGNORE INTO t (a) VALUES (?) RETURNING id") == \
        "INSERT INTO t (a) VALUES (%s) ON CONFLICT DO NOTHING RETURNING id"
    assert db.to_pg("INSERT OR IGNORE INTO t (a) VALUES (?)").endswith("ON CONFLICT DO NOTHING")
    sch = db.pg_schema()
    assert "AUTOINCREMENT" not in sch and " REAL" not in sch and "BIGSERIAL PRIMARY KEY" in sch
    assert "DOUBLE PRECISION" in sch


def test_closed_market_never_signals_or_trades(offline, monkeypatch):
    from sigma.symbols import tf_seconds
    friday = time.time() - 40 * 3600   # last candle 40 h ago, like a Saturday afternoon
    monkeypatch.setattr(market, "candles",
                        lambda s, tf, count=500: synth(tf_seconds(tf), count, end=friday, seed=3))
    assert engine.market_closed(friday - 900, "M15") > 0
    assert engine.market_closed(time.time() - 1800, "M15") == 0     # one fresh bar ago: open
    live = engine.analyze("EURUSD", "M15", source="live")
    assert live["market_closed"] and not live["is_signal"] and "analysis_id" not in live
    chat = engine.analyze("EURUSD", "M15", source="chat")
    assert chat["analysis_id"] and not chat.get("trade_id")
    assert db.q1("SELECT COUNT(*) n FROM trades")["n"] == 0


def test_every_deriv_instrument_resolves(monkeypatch):
    from sigma.data import deriv_catalog, market as mk
    from sigma.symbols import resolve
    new_api = [  # new Deriv API field names
        {"underlying_symbol": "R_75", "underlying_symbol_name": "Volatility 75 Index", "market": "synthetic_index",
         "submarket": "random_index", "exchange_is_open": 1, "is_trading_suspended": 0, "pip_size": 0.0001},
        {"underlying_symbol": "1HZ150V", "underlying_symbol_name": "Volatility 150 (1s) Index", "market": "synthetic_index",
         "submarket": "random_index", "exchange_is_open": 1, "is_trading_suspended": 0, "pip_size": 0.01},
        {"underlying_symbol": "JD50", "underlying_symbol_name": "Jump 50 Index", "market": "synthetic_index",
         "submarket": "jump_index", "exchange_is_open": 1, "is_trading_suspended": 0, "pip_size": 0.01}]
    legacy = [  # legacy field names
        {"symbol": "cryXRPUSD", "display_name": "XRP/USD", "market": "cryptocurrency", "submarket": "non_stable_coin",
         "exchange_is_open": 1, "pip": 0.0001},
        {"symbol": "frxXAUUSD", "display_name": "Gold/USD", "market": "commodities", "submarket": "metals",
         "exchange_is_open": 0, "pip": 0.01},
        {"symbol": "WLDUSD", "display_name": "USD Basket", "market": "basket_index", "submarket": "forex_basket",
         "exchange_is_open": 1, "pip": 0.001},
        {"symbol": "OTC_AEX", "display_name": "Netherlands 25", "market": "indices", "submarket": "europe_OTC",
         "exchange_is_open": 0, "pip": 0.01}]
    monkeypatch.setattr(mk, "deriv_active_symbols", lambda: new_api + legacy)
    deriv_catalog._cache.update(t=0, items=[])
    items = deriv_catalog.catalog(force=True)
    assert len(items) == 7 and all(i["symbol"] and i["name"] for i in items)
    assert resolve("V75").name == "R_75"
    assert resolve("Volatility 150 (1s) Index").deriv == "1HZ150V"
    assert resolve("v150 1s").asset_class == "synthetic"
    assert resolve("Jump 50").name == "JD50"
    x = resolve("cryXRPUSD")
    assert x.asset_class == "crypto" and x.deriv == "cryXRPUSD"
    assert resolve("frxXAUUSD").asset_class == "metal" and resolve("frxXAUUSD").name == "XAUUSD"
    b = resolve("WLDUSD")
    assert b.asset_class == "basket" and not b.has_fundamentals
    assert resolve("OTC_AEX").asset_class == "index"
    assert [i["symbol"] for i in deriv_catalog.search("jump")] == ["JD50"]
    assert {i["market_label"] for i in deriv_catalog.search(market="cryptocurrency")} == {"Crypto"}
    # crypto prices now come from Deriv first, so they match the Deriv platform
    from sigma.data.market import _routes
    assert _routes(resolve("BTCUSD"))[0] == ("deriv", "cryBTCUSD")


def test_deep_analysis(offline, monkeypatch):
    from sigma import deep
    from sigma.symbols import tf_seconds
    monkeypatch.setattr(market, "history", lambda s, tf, bars=3000: synth(tf_seconds(tf), min(bars, 900), seed=9))
    deep._replay_cache.clear()
    steps = []
    out = deep.analyze("GBPUSD", "H1", progress=steps.append)
    d = out["deep"]
    assert len(steps) == 5 and set(d["timeframes"]) == {"D1", "H4", "M15"}
    a = d["lookalike_history"]
    assert a["searched"] > 100 and 0 <= a["found"] <= 40
    # the blend is exactly what the method line says
    n, wins = a["found"], round((a.get("win_rate") or 0) * a["found"])
    assert d["blended_p_win"] == pytest.approx((d["model_p_win"] * 30 + wins) / (30 + n), abs=2e-3)
    assert out["analysis_id"] and out["trade_id"]     # the analysis you asked for is paper-traded


def test_demo_account_money(offline):
    from sigma import account
    account.update_settings(start_balance=10_000, currency="USD", risk_pct=1.0, reset=True)
    res = engine.analyze("EURUSD", "H1", source="chat")       # you asked -> traded on the demo account
    t = db.q1("SELECT * FROM trades WHERE id=?", (res["trade_id"],))
    assert t["demo"] == 1 and t["risk_amount"] == pytest.approx(100.0)
    # risk 100 USD over the stop distance -> units = 100 / distance (EUR/USD quoted in USD)
    assert t["units"] == pytest.approx(100.0 / abs(t["entry"] - t["sl"]), rel=1e-6)
    db.update("trades", t["id"], {"status": "won", "r_multiple": 2.0, "closed_at": time.time()})
    sm = account.summary(with_prices=False)
    assert sm["balance"] == pytest.approx(10_200.0) and sm["total_pnl"] == pytest.approx(200.0)
    assert sm["return_pct"] == pytest.approx(2.0) and sm["pnl"]["today"] == pytest.approx(200.0)
    # the next trade risks 1% of the NEW balance
    res2 = engine.analyze("GBPUSD", "H1", source="chat")
    assert db.q1("SELECT risk_amount FROM trades WHERE id=?", (res2["trade_id"],))["risk_amount"] == pytest.approx(102.0)
    # scanner analyses that are not signals stay off the demo account
    db.execute("DELETE FROM analyses WHERE source='live'")
    live = engine.analyze("AUDUSD", "H1", source="live")
    if live.get("trade_id") and not live["is_signal"]:
        assert db.q1("SELECT demo FROM trades WHERE id=?", (live["trade_id"],))["demo"] == 0
    with pytest.raises(ValueError):
        account.update_settings(risk_pct=20)
    account.update_settings(reset=True)
    assert account.summary(with_prices=False)["balance"] == pytest.approx(10_000.0)


def test_scanner_alert_only_when_deep_analysis_confirms(offline, monkeypatch):
    from sigma import alerts, deep
    fake = engine.analyze("EURUSD", "H1", source="chat")
    fake.update(is_signal=True, analysis_id=fake["analysis_id"])
    confirmed = {**fake, "is_signal": True, "deep": {"higher_tf_alignment": "2/2",
                 "lookalike_history": {"found": 25, "win_rate": 0.48}}}
    monkeypatch.setattr(deep, "analyze", lambda *a, **k: confirmed)
    al = alerts.consider(fake)
    assert al and fake["plan"]["order_type"] in al["title"] and "won 48%" in al["body"]
    assert alerts.since()[-1]["title"] == al["title"]
    assert db.q1("SELECT content FROM chat ORDER BY id DESC LIMIT 1")["content"] == al["body"]   # shows in chat on every device
    monkeypatch.setattr(deep, "analyze", lambda *a, **k: {**confirmed, "is_signal": False})
    assert alerts.consider(fake) is None                       # deep analysis disagreed: no alert
    assert alerts.consider({**fake, "is_signal": False}) is None


def test_find_trades_for_goal(offline):
    from sigma import goals
    goals.set_goal(100_000, "USD", 2_000, "week", risk_pct=1)
    out = goals.find_trades("H1", ["EURUSD", "GBPUSD"], max_trades=2)
    assert out["trades"] and out["plan"]["goal"]["target"] == 2_000
    t = out["trades"][0]
    assert t["order_type"].split()[0] in ("BUY", "SELL")
    assert t["if_stop_loss_hits"] == pytest.approx(-1_000) and t["if_take_profit_hits"] == pytest.approx(1_000 * config.REWARD_R)
    # 1% of 100,000 USD over the stop distance, in standard lots of 100,000 units
    assert t["lots"] == pytest.approx(1_000 / abs(t["entry"] - t["stop_loss"]) / 100_000, rel=1e-3)


def test_deep_tp_odds_blend_history(offline, monkeypatch):
    from sigma import deep
    from sigma.symbols import tf_seconds
    monkeypatch.setattr(market, "history", lambda s, tf, bars=3000: synth(tf_seconds(tf), min(bars, 900), seed=11))
    deep._replay_cache.clear()
    out = deep.analyze("EURUSD", "H1")
    n = out["deep"]["lookalike_history"]["found"]
    for t in out["take_profits"]:
        if n:
            hits = int(t["history_hits"].split("/")[0])
            assert t["p_reach"] == pytest.approx((t["p_reach_model"] * 30 + hits) / (30 + n))
    assert set(out["both_sides"]) == {"buy", "sell"}
    chosen = "buy" if out["direction"] > 0 else "sell"
    other = "sell" if chosen == "buy" else "buy"
    b = out["both_sides"]
    assert (b[chosen]["qualifies"], round(b[chosen]["expected_r"], 9)) >= (b[other]["qualifies"], round(b[other]["expected_r"], 9))


def test_journal_grades_and_reports(offline):
    from sigma import journal
    res = engine.analyze("EURUSD", "H1", source="chat")
    db.update("analyses", res["analysis_id"], {"created_at": time.time() - 3600, "bar_time": time.time() - 40 * 3600})
    assert journal.grade_pending() == 1
    a = db.q1("SELECT call_result, call_move_r FROM analyses WHERE id=?", (res["analysis_id"],))
    assert a["call_result"] in ("right", "wrong", "flat", "unclear") and a["call_move_r"] is not None
    acc = journal.call_accuracy()
    assert acc["overall"]["graded"] == 1 and set(acc["by_side"]) <= {"buy", "sell"}
    st = journal.order_stats(cache_seconds=0)
    assert set(st) == {"MARKET", "LIMIT", "STOP"}
    assert journal.recent()[0]["id"] == res["analysis_id"]


def test_prune_keeps_what_matters(offline):
    old = time.time() - 100 * 86400
    keep_sig = engine.analyze("EURUSD", "H1", source="chat")          # yours: kept
    for aid in (keep_sig["analysis_id"],):
        db.update("analyses", aid, {"created_at": old})
    shadow = db.insert("analyses", {"created_at": old, "bar_time": old, "symbol": "GBPUSD", "timeframe": "H1",
                                    "source": "live", "direction": 1, "is_signal": 0, "components": {}})
    db.insert("trades", {"analysis_id": shadow, "symbol": "GBPUSD", "timeframe": "H1", "source": "live",
                         "direction": 1, "entry": 1, "sl": 0.9, "tp": 1.2, "opened_at": old, "expires_at": old,
                         "status": "lost", "r_multiple": -1})
    sig = db.insert("analyses", {"created_at": old, "bar_time": old + 1, "symbol": "GBPUSD", "timeframe": "H1",
                                 "source": "live", "direction": 1, "is_signal": 1, "components": {}})
    db.prune()
    ids = {r["id"] for r in db.q("SELECT id FROM analyses")}
    assert shadow not in ids and sig in ids and keep_sig["analysis_id"] in ids
    assert not db.q("SELECT id FROM trades WHERE analysis_id=?", (shadow,))
    assert db.size_mb() is not None


def test_first_ever_demo_trade_is_counted(offline):
    """Regression: the very first trade created the demo account a fraction of a second AFTER the
    trade's open time, so the account page left it out."""
    from sigma import account
    db.execute("DELETE FROM kv WHERE key='demo_account'")
    res = engine.analyze("BTCUSD", "H1", source="chat")
    sm = account.summary(with_prices=False)
    assert any(r["id"] == res["trade_id"] for r in sm["open"] + sm["pending"])
    account.update_settings(reset=True)                   # after a reset, older trades are excluded
    sm = account.summary(with_prices=False)
    assert not any(r["id"] == res["trade_id"] for r in sm["open"] + sm["pending"])


def test_session_open_times_follow_summer_time():
    from datetime import date
    from zoneinfo import ZoneInfo
    from sigma import sessions
    sast = ZoneInfo("Africa/Johannesburg")
    h = lambda s, d: sessions.open_time(s, d).astimezone(sast).strftime("%a %H:%M")  # noqa: E731
    assert h("London", date(2026, 1, 12)) == "Mon 10:00"        # GMT
    assert h("London", date(2026, 7, 13)) == "Mon 09:00"         # British summer time
    assert h("New York", date(2026, 1, 12)) == "Mon 15:00"      # EST
    assert h("New York", date(2026, 7, 13)) == "Mon 14:00"      # EDT
    assert h("Tokyo", date(2026, 7, 13)) == "Mon 02:00"         # no summer time
    assert h("Sydney", date(2026, 11, 23)) == "Sun 22:00"       # Monday 07:00 in Sydney summer
    assert h("Sydney", date(2026, 7, 13)) == "Sun 23:00"


def test_session_scan_alerts_without_deep_or_trades(offline):
    from datetime import date
    from sigma import sessions
    london_open = sessions.open_time("London", date(2026, 11, 23)).timestamp()     # a Monday
    assert sessions.due(london_open + 60) == ["London"]
    assert sessions.due(london_open + 3600) == []                                 # window passed
    sat = sessions.open_time("London", date(2026, 11, 21)).timestamp()
    assert "London" not in sessions.due(sat + 60)                                  # no weekend scans

    def fake(sym, tf):
        r = engine.analyze(sym, tf, source="live", journal=False)
        r.update(is_signal=(sym == "GBPUSD" and tf == "H1"), market_closed=False)
        return r
    out = sessions.scan("London", now=london_open + 60, analyze=fake)
    from sigma.watchlist import LIQUID_M15
    pairs = sessions.settings()["London"]["pairs"]
    assert out["opportunities"] == 1 and out["analyses"] == len(pairs) + sum(1 for p in pairs if p in LIQUID_M15)
    al = db.q1("SELECT * FROM alerts WHERE kind='session'")
    assert al["session"] == "London" and al["symbol"] == "GBPUSD" and "fast scan" in al["body"]
    a = db.q1("SELECT * FROM analyses WHERE id=?", (al["analysis_id"],))
    assert a["source"] == "session"                                    # journalled, so the call gets graded
    assert db.q1("SELECT COUNT(*) n FROM trades")["n"] == 0            # nothing traded until you ask
    assert "London session open: 1 possible opportunity" in db.q1("SELECT content FROM chat ORDER BY id DESC LIMIT 1")["content"]
    assert sessions.due(london_open + 120) == []                       # never scans the same open twice
    sessions.update("London", pairs=["eurusd", "xauusd"])
    assert sessions.settings()["London"]["pairs"] == ["EURUSD", "XAUUSD"]


def test_web_push(offline, monkeypatch):
    import base64
    from cryptography.hazmat.primitives import serialization
    from sigma import alerts, push
    k = push.keys()
    pub = base64.urlsafe_b64decode(k["public"] + "=" * (-len(k["public"]) % 4))
    assert len(pub) == 65 and pub[0] == 4                       # uncompressed P-256 point, as browsers need
    der = base64.urlsafe_b64decode(k["private_der"] + "=" * (-len(k["private_der"]) % 4))
    priv = serialization.load_der_private_key(der, None)
    assert priv.public_key().public_bytes(serialization.Encoding.X962,
                                          serialization.PublicFormat.UncompressedPoint) == pub
    assert push.keys() == k                                      # created once, then reused
    sub = lambda n: {"endpoint": f"https://push.example/{n}", "keys": {"p256dh": "x", "auth": "y"}}  # noqa: E731
    push.subscribe(sub("phone"), "Android")
    push.subscribe(sub("tablet"), "Android")
    push.subscribe(sub("phone"), "Android")                      # same device twice: one row
    assert len(push.subscriptions()) == 2
    with pytest.raises(ValueError):
        push.subscribe({"endpoint": "x"})
    got = []
    r = push.send_all("T", "B", sender=lambda info, data: got.append(json.loads(data)) or
                      (410 if info["endpoint"].endswith("tablet") else 201))
    assert r == {"sent": 1, "removed": 1, "failed": 0} and got[0]["title"] == "T" and got[0]["url"] == "/app/#markets"
    assert [s["endpoint"] for s in push.subscriptions()] == ["https://push.example/phone"]   # dead device removed
    sent = []
    monkeypatch.setattr(push, "notify", lambda title, body, url="/app/#markets", tag=None, kind=None: sent.append((title, body)))
    res = engine.analyze("EURUSD", "H1", source="live", journal=False)
    alerts.session_opportunity("London", res)
    assert sent and sent[0][0].startswith("⏰ London open:") and "Entry" in sent[0][1]


def test_background_watchlist(offline, monkeypatch):
    from sigma import scheduler, watchlist
    w = watchlist.get()
    assert w["symbols"] == watchlist.DEFAULT["symbols"] and w["enabled"]
    w = watchlist.set_symbols(["frxEURUSD", "eur/usd", "cryBTCUSD", "R_75"])        # codes and spellings normalised, no duplicates
    assert w["symbols"] == ["EURUSD", "BTCUSD", "R_75"]
    w = watchlist.add(["XAUUSD", "EURUSD"])
    assert w["symbols"] == ["EURUSD", "BTCUSD", "R_75", "XAUUSD"]
    w = watchlist.remove(["frxEURUSD"])
    assert w["symbols"] == ["BTCUSD", "R_75", "XAUUSD"]
    w = watchlist.set_timeframes(["h1", "M15", "bogus"])
    assert w["timeframes"] == ["M15", "H1"]
    assert w["m15_symbols"] == ["XAUUSD"]                                            # M15 only on liquid markets
    assert w["scans_per_day"] == 1 * 96 + 3 * 24                                     # 168 quick analyses a day
    with pytest.raises(ValueError):
        watchlist.set_timeframes([])
    with pytest.raises(ValueError):          # more than MAX_SYMBOLS (40) distinct markets
        ccy = ["USD", "EUR", "GBP", "JPY", "CHF", "AUD", "NZD", "CAD"]
        watchlist.set_symbols([a + b for a in ccy for b in ccy if a != b][:watchlist.MAX_SYMBOLS + 1])
    # the background scan uses exactly the watchlist
    seen = []
    monkeypatch.setattr(engine, "analyze", lambda s, tf, source="live": seen.append(s) or {"is_signal": False})
    scheduler.scan("H1")
    assert seen == ["BTCUSD", "R_75", "XAUUSD"]
    assert watchlist.set_enabled(False)["enabled"] is False


def test_auto_bot_real_setups_and_routes(offline, monkeypatch):
    """The bot's scalp/short setups run on the real engine output, and its API routes work."""
    from sigma.autobot import bot, brokers
    monkeypatch.setattr(market, "last_price", lambda s, max_age=2.0: float(market.candles(s, "M1", 3)["close"].iloc[-1]))
    monkeypatch.setattr(bot, "SCALP_MIN_P", 0.0)            # force the entry path so every field is exercised
    monkeypatch.setattr(bot.sentiment, "event_risk", lambda inst: {"blocked": False})
    bot.update_settings(account="paper", symbols=["EURUSD", "GBPUSD"], running=True, paper_start_balance=1000)
    b = brokers.PaperBroker(1000.0)
    sc = bot._scalp_setup("EURUSD", {"min_p_boost": 0.0})
    assert sc is None or (sc["mode"] == "scalp" and sc["sl_dist"] > sc["tp_dist"] > 0 and 1 <= sc["count"] <= 3)
    sh = bot._short_setup("EURUSD", {"min_p_boost": 0.0})
    assert sh is None or (sh["mode"] == "short" and sh["count"] == 2)
    out = bot.step(b)
    assert out["opened"] >= 1
    for t in bot.open_positions("paper"):
        assert t["sl_usd"] <= 1000 * 0.01 + 1e-6 and t["stake"] >= t["sl_usd"]
    assert out["equity"] == pytest.approx(1000, abs=5)
    bot.update_settings(running=False)

    # API routes through the same FastAPI stub as the main server test
    fa = types.ModuleType("fastapi")

    class App:
        def __init__(self, **k): pass
        def _d(self, *a, **k): return lambda f: f
        get = post = on_event = middleware = _d

    class HTTPException(Exception):
        def __init__(self, code, detail=""):
            super().__init__(detail)
            self.status_code = code
    fa.FastAPI, fa.HTTPException, fa.Request = App, HTTPException, object
    resp = types.ModuleType("fastapi.responses")
    resp.FileResponse = lambda p, **k: p
    resp.JSONResponse = dict
    resp.RedirectResponse = lambda url: url
    resp.HTMLResponse = resp.Response = lambda content, **k: content
    monkeypatch.setitem(sys.modules, "fastapi", fa)
    monkeypatch.setitem(sys.modules, "fastapi.responses", resp)
    sys.modules.pop("sigma.server", None)
    import importlib
    server = importlib.import_module("sigma.server")
    st = server.bot_status()
    assert st["settings"]["account"] == "paper" and "balance" in st
    st = server.bot_control(server.BotIn(daily_target=4, risk_scalp_pct=0.5))
    assert st["settings"]["daily_target"] == 4 and st["settings"]["risk_scalp_pct"] == 0.5
    with pytest.raises(HTTPException) as e:                          # no confirmation phrase
        server.bot_control(server.BotIn(account="deriv"))
    assert e.value.status_code == 400
    with pytest.raises(HTTPException):                               # phrase given but no token configured
        server.bot_control(server.BotIn(account="deriv", confirm_live="I understand the risk"))
    assert server.bot_status()["settings"]["account"] == "paper"
    r = server.bot_trades()
    assert "stats" in r and "learning" in r
    # chat tool
    from sigma import agent
    a = agent.run_tool("auto_bot", {"action": "set", "daily_target": 6})
    assert a["settings"]["daily_target"] == 6
    assert "learning" in agent.run_tool("auto_bot", {"action": "stats"})


def test_plan_check_compares_with_sigmas_own_plan(offline):
    from sigma import members, review
    first = review.review_trade("EURUSD", "H1", "buy", 1.0, 0.99, 1.02, track=False)
    own = first["robot_view"]
    side = "buy" if own["direction"] == "BUY" else "sell"
    same = review.review_trade("EURUSD", "H1", side, own["entry"], own["sl"], own["tp"], track=False)
    assert same["comparison"]["match"] == "same" and "same" in same["comparison"]["text"]
    other = "sell" if side == "buy" else "buy"
    e = own["entry"]; risk = abs(own["entry"] - own["sl"])
    sl, tp = (e + risk, e - 2 * risk) if other == "sell" else (e - risk, e + 2 * risk)
    opp = review.review_trade("EURUSD", "H1", other, e, sl, tp, track=False)
    assert opp["comparison"]["match"] == "opposite"
    assert "not financial advice" in same["disclaimer"]
    # a member's plan check never places a trade for them
    with members.run_as({"id": "member-x", "owner": False, "plan": "free"}):
        before = db.q1("SELECT COUNT(*) n FROM trades")["n"]
        review.review_trade("EURUSD", "H1", side, own["entry"], own["sl"], own["tp"])
        assert db.q1("SELECT COUNT(*) n FROM trades")["n"] == before


def test_analyse_button_trades_even_after_the_scanner_traded_the_same_candle(offline):
    """14 Dec: the scanner's H1 gold BUY on the 04:00 candle blocked the member's own Analyse trade."""
    scan = engine.analyze("EURUSD", "H1", source="live", open_trade=True)
    assert scan["trade_id"]
    mine = engine.analyze("EURUSD", "H1", source="chat", open_trade=True)
    assert mine["bar_time"] == scan["bar_time"] and mine["direction"] == scan["direction"]
    assert mine["trade_id"] and mine["trade_id"] != scan["trade_id"]                 # its own paper trade
    again = engine.analyze("EURUSD", "H1", source="chat", open_trade=True)
    assert not again.get("trade_id")                                                    # tapping twice: still one
    scan2 = engine.analyze("EURUSD", "H1", source="live", open_trade=True)
    assert not scan2.get("trade_id")                                                    # the scanner still dedupes itself


def test_weekly_outlook_and_overviews_never_open_paper_trades(offline):
    """13 Dec: the Weekly Outlook analysed BTCUSD on D1 and H4 and opened a BUY and a SELL marked 'you analysed it'."""
    from sigma import agent
    tok = engine.NO_TRADES.set(True)
    try:
        r = engine.analyze("EURUSD", "D1", source="chat")
    finally:
        engine.NO_TRADES.reset(tok)
    assert r["analysis_id"] and not r.get("trade_id")
    out = agent._run_tool("multi_timeframe", {"symbol": "GBPUSD"})
    assert set(out) == {"M15", "H1", "H4", "D1"}
    assert db.q1("SELECT COUNT(*) n FROM trades WHERE symbol LIKE '%GBPUSD%'")["n"] == 0
    assert engine.analyze("EURUSD", "H4", source="chat")["trade_id"]          # a normal analysis still trades


def test_every_trade_from_an_analysis_you_asked_for_gets_a_lesson(offline, monkeypatch):
    """Only full signals used to get lessons: most trades from members' own analyses had none."""
    from sigma import agent, config as cfg
    monkeypatch.setattr(cfg, "ANTHROPIC_API_KEY", "x")
    seen = []
    monkeypatch.setattr(agent, "post_mortem", lambda a, t: seen.append(a["source"]) or "Lesson text.")
    now = time.time()
    ids = {}
    for name, src, sig in (("chat", "chat", 0), ("signal", "live", 1), ("shadow", "live", 0)):
        aid = db.insert("analyses", {"created_at": now, "symbol": "EURUSD", "timeframe": "H1", "source": src, "is_signal": sig,
                                     "price": 1.1, "direction": 1, "entry": 1.1, "sl": 1.09, "tp": 1.12})
        ids[name] = db.insert("trades", {"analysis_id": aid, "symbol": "EURUSD", "timeframe": "H1", "source": "live",
                                         "origin": "robot", "direction": 1, "entry": 1.1, "sl": 1.09, "tp": 1.12,
                                         "opened_at": now - 900, "closed_at": now - 60, "expires_at": now + 9e5,
                                         "status": "lost", "r_multiple": -1.0, "demo": 1})
    paper._lesson_tried.clear()
    assert paper.backfill_lessons() == 2
    got = {k: db.q1("SELECT lesson FROM trades WHERE id=?", (v,))["lesson"] for k, v in ids.items()}
    assert got == {"chat": "Lesson text.", "signal": "Lesson text.", "shadow": None}
    assert paper.backfill_lessons() == 0


def test_order_stats_are_counted_in_the_database(offline):
    from sigma import journal
    now = time.time()
    for st, ot, r in [("won", "BUY LIMIT", 1.9), ("lost", "SELL LIMIT", -1.0), ("missed", "BUY LIMIT", None),
                      ("cancelled", "SELL STOP", None), ("won", "BUY", 1.9), ("open", "SELL", None)]:
        db.insert("trades", {"symbol": "EURUSD", "timeframe": "H1", "source": "live", "origin": "robot", "direction": 1,
                             "entry": 1.1, "sl": 1.09, "tp": 1.12, "opened_at": now, "expires_at": now, "status": st,
                             "order_type": ot, "r_multiple": r})
    journal._stats_cache.update(t=0, v=None)
    s = journal.order_stats()
    assert s["LIMIT"] == {"placed": 3, "filled": 2, "missed": 1, "cancelled": 0, "fill_rate": 2 / 3, "miss_rate": 1 / 3,
                          "win_rate_when_filled": 0.5}
    assert s["STOP"]["cancelled"] == 1 and s["MARKET"]["placed"] == 1 and s["MARKET"]["win_rate_when_filled"] == 1.0
