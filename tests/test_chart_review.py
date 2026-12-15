import os, tempfile, time, json
import numpy as np
import pandas as pd
import pytest
from sigma import chart_review as cr, db, config


def test_drawings_are_described_and_junk_ignored():
    t = 1_797_000_000
    d = [{"type": "h", "p": 3650.5}, {"type": "trend", "a": {"t": t, "p": 3600}, "b": {"t": t + 3600, "p": 3620}},
         {"type": "rect", "a": {"t": t, "p": 3640}, "b": {"t": t + 7200, "p": 3630}},
         {"type": "pos", "a": {"t": t, "p": 3650}, "sl": 3640, "tp": 3680},
         {"type": "text", "a": {"t": t, "p": 3655}, "text": "London   high"},
         {"type": "weird"}, {"type": "h", "p": "abc"}, "junk"]
    lines = cr.describe(d)
    assert lines[0] == "#1 horizontal line at 3650.5"
    assert "trend line from 3600" in lines[1] and "zone from 3630 to 3640" in lines[2]
    assert "BUY position: entry 3650, stop 3640, target 3680 (reward/risk 3.0)" in lines[3]
    assert lines[4].endswith('"London high"') and len(lines) == 5


def test_reply_is_parsed_defensively():
    txt = 'Here you go {"summary": "Mostly aligned.", "points": [{"drawing": 1, "verdict": "agrees", "text": "Your line matches support 3650."},' \
          '{"drawing": "x", "verdict": "bad", "text": "Stop is inside the zone."}], "alerts": [{"price": "3640.5", "why": "zone break"}, {"price": "n/a"}]}'
    d = cr.parse(txt)
    assert d["summary"] == "Mostly aligned."
    assert d["points"][0] == {"drawing": 1, "verdict": "agrees", "text": "Your line matches support 3650."}
    assert d["points"][1]["verdict"] == "caution" and d["points"][1]["drawing"] is None
    assert d["alerts"] == [{"price": 3640.5, "why": "zone break"}]
    assert cr.parse("not json at all")["summary"] == "not json at all"


def test_review_uses_sigmas_levels_and_never_trades(monkeypatch):
    db.connect(os.path.join(tempfile.mkdtemp(), "cr.db"))
    from sigma import agent, engine
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "x")
    called = {}

    def fake_analyze(sym, tf, **k):
        called.update(k)
        return {"display": "XAU/USD", "symbol": "XAUUSD", "timeframe": tf, "price": 3652.0, "atr": 6.0, "regime": "trending",
                "direction": 1, "entry": 3652.0, "sl": 3641.0, "tp": 3674.0, "probability": 0.37, "is_signal": False,
                "context": {"nearest_support": 3648.0, "nearest_resistance": 3671.0}, "components": {"trend": 0.5}, "plan": {"order_type": "BUY"}}
    monkeypatch.setattr(engine, "analyze", fake_analyze)
    prompts = []

    class Msg:
        def create(self, **k):
            prompts.append(k["messages"][0]["content"])
            return type("R", (), {"content": [type("B", (), {"type": "text", "text": json.dumps({"summary": "ok", "points": [], "alerts": [{"price": 3647, "why": "support"}]})})()]})()
    monkeypatch.setattr(agent, "_client", lambda: type("C", (), {"messages": Msg()})())
    out = cr.review("XAUUSD", "H1", [{"type": "h", "p": 3648.2}])
    assert called == {"source": "chat", "journal": False, "open_trade": False}       # nothing journalled or traded
    assert "#1 horizontal line at 3648.2" in prompts[0] and "3648.0" in prompts[0]   # their line and Sigma's support
    assert out["alerts"][0]["price"] == 3647 and out["sigma"]["support"] == 3648.0
    with pytest.raises(cr.ReviewError):
        cr.review("XAUUSD", "H1", [])


def test_test_factors_are_measured_but_carry_no_weight():
    from sigma import learning
    from sigma.analysis import technical
    idx = pd.date_range("2026-12-01", periods=300, freq="15min", tz="UTC")
    c = 100 + np.cumsum(np.random.default_rng(4).normal(0.02, 0.1, 300))
    df = pd.DataFrame({"open": c - 0.05, "high": c + 0.2, "low": c - 0.2, "close": c, "volume": 1000.0}, index=idx)
    tf = technical.test_factors(df, 0.3)
    assert set(tf) == {"ichimoku", "vwap", "volume"} and all(v is not None and -1 <= v <= 1 for v in tf.values())
    assert tf["ichimoku"] > 0                                       # steady uptrend: above the cloud
    no_vol = technical.test_factors(df.assign(volume=0.0), 0.3)
    assert no_vol["vwap"] is None and no_vol["volume"] is None and no_vol["ichimoku"] is not None   # forex feeds: no volume
    assert not set(technical.TEST_FACTORS) & set(learning.FEATURES)  # the model can't use them yet


def test_factor_trial_reads_weeks(monkeypatch):
    from sigma import learning
    db.connect(os.path.join(tempfile.mkdtemp(), "ft.db"))
    now = time.time()
    rng = np.random.default_rng(5)
    for i in range(1200):
        v = float(rng.choice([-0.8, 0.8]))
        won = (v > 0 and rng.random() < 0.45) or (v < 0 and rng.random() < 0.25)
        aid = db.insert("analyses", {"created_at": now, "symbol": "EURUSD", "timeframe": "H1", "source": "live", "price": 1.1,
                                     "test_factors": {"ichimoku": v, "vwap": None, "volume": None}})
        db.insert("trades", {"analysis_id": aid, "symbol": "EURUSD", "timeframe": "H1", "source": "live", "origin": "robot",
                             "direction": 1, "entry": 1.1, "sl": 1.09, "tp": 1.12, "opened_at": now, "expires_at": now,
                             "status": "won" if won else "lost", "r_multiple": 1.95 if won else -1.0,
                             "closed_at": now - (i % 4) * 7 * 86400 - 3600})
    out = learning.factor_trial(4, now)
    assert out["ichimoku"]["verdict"] == "helps in most weeks - worth adding"
    assert all(w["edge_r"] > 0.3 for w in out["ichimoku"]["weeks"])
    assert out["vwap"]["verdict"] == "not enough trades yet"
