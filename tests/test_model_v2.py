import os, tempfile, time
import numpy as np
from sigma import config, db, learning


def setup_function(_):
    db.connect(os.path.join(tempfile.mkdtemp(), "m2.db"))
    learning._model = None
    learning._trial_cache["t"] = 0


def test_rules_from_the_record():
    assert learning.is_pullback({"htf_trend": 0.6, "trend": -0.2}, 1)
    assert learning.is_pullback({"htf_trend": -0.6, "trend": 0.2}, -1)                   # mirrored for sells
    assert not learning.is_pullback({"htf_trend": 0.6, "trend": 0.4}, 1)                  # not a pullback
    assert learning.is_chase({"htf_trend": -0.5, "trend": 0.8}, 1)
    assert not learning.is_chase({"htf_trend": 0.5, "trend": 0.8}, 1)
    f = dict(zip(learning.FEATURES, learning.featurize({"htf_trend": 0.6, "trend": -0.2}, "trending", 1)))
    assert f["pullback"] == 0.6 and f["chase"] == 0.0


def test_model_prefers_pullbacks_and_punishes_chasing():
    m = learning.Model()
    pull = m.prob({"htf_trend": 0.7, "trend": -0.3}, "trending", 1)
    chase = m.prob({"htf_trend": -0.7, "trend": 0.9}, "trending", 1)
    flat = m.prob({}, "trending", 1)
    assert pull > flat > chase


def test_calibration_is_judged_on_trades_the_model_never_saw():
    """Before: calibration reused probabilities that OLDER models had stored; they ranked trades backwards,
    the slope hit 0 and every trade became ~27% (no signal since 22 Nov)."""
    rng = np.random.default_rng(3)
    rows = []
    for i in range(3000):
        comps = {b: float(rng.uniform(-1, 1)) for b in learning.BASE}
        d = int(rng.choice([-1, 1]))
        z = learning.prior_bias() + 1.5 * comps["htf_trend"] * d - 1.0 * comps["trend"] * d
        won = rng.random() < 1 / (1 + np.exp(-z))
        rows.append({"components": comps, "regime": "trending", "direction": d, "r_multiple": 1.95 if won else -1.0,
                     "source": "live", "closed_at": i * 600.0, "opened_at": i * 600.0, "symbol": f"S{i % 9}",
                     "timeframe": "H1", "raw_probability": float(rng.uniform(0.1, 0.9))})    # stale, meaningless
    m = learning.refit(extra_rows=rows, use_db=False)
    a, slope = m.meta["calib"]
    assert slope > 0.6                                    # the real ranking is trusted, not flattened
    hi = m.calibrate(m.prob({"htf_trend": 0.9, "trend": -0.5}, "trending", 1))
    lo = m.calibrate(m.prob({"htf_trend": -0.9, "trend": 0.5}, "trending", 1))
    assert hi > 0.4 and lo < 0.25


def test_near_duplicate_trades_count_once():
    base = {"components": {"trend": 0.5}, "direction": 1, "symbol": "EURUSD", "timeframe": "M15"}
    rows = [dict(base, opened_at=1000.0 + k * 900) for k in range(4)] + [dict(base, opened_at=50_000.0)]
    w = learning.dedupe_weights(rows)
    assert list(w) == [0.25, 0.25, 0.25, 0.25, 1.0]


def test_pullback_setups_wait_for_the_trial_then_publish(monkeypatch):
    from sigma import engine, push
    monkeypatch.setattr(push, "notify", lambda *a, **k: None)
    comps = {"htf_trend": 0.8, "trend": -0.4}
    db.kv_set(learning.TRIAL_KEY, {"started_at": time.time() - 30 * 86400, "promoted_at": None})
    st = learning.trial_state()
    assert not learning.trial_promoted()
    # a trial that has passed: 220 closed trades averaging +0.2R, positive in the last 3 weeks
    now = time.time()
    for i in range(220):
        aid = db.insert("analyses", {"created_at": now, "symbol": "EURUSD", "timeframe": "H1", "source": "live", "price": 1.1,
                                     "blocked_reason": learning.TRIAL_NOTE})
        db.insert("trades", {"analysis_id": aid, "symbol": "EURUSD", "timeframe": "H1", "source": "live", "origin": "robot",
                             "direction": 1, "entry": 1.1, "sl": 1.09, "tp": 1.12, "opened_at": now - 3600, "expires_at": now,
                             "status": "won" if i % 5 < 2 else "lost", "r_multiple": 1.95 if i % 5 < 2 else -1.0,
                             "closed_at": now - (i % 3) * 7 * 86400 - 3600})
    s = learning.trial_stats(now)
    assert s["trades"] == 220 and s["avg_r"] > 0.05 and s["positive_weeks"] == 3 and s["ready"]
    assert learning.trial_check() and learning.trial_promoted() and learning.trial_check() is None
    assert st["started_at"] <= learning.trial_state()["promoted_at"]


def test_engine_blocks_chasing_and_holds_trial_setups(monkeypatch):
    import pandas as pd
    from sigma import engine
    idx = pd.date_range("2026-11-01", periods=300, freq="1h", tz="UTC")
    c = 1.1 + np.cumsum(np.random.default_rng(2).normal(0, 0.0005, 300))
    df = pd.DataFrame({"open": c, "high": c + 0.0004, "low": c - 0.0004, "close": c, "volume": 0.0}, index=idx)
    monkeypatch.setattr(config, "MIN_PROBABILITY", 0.0)
    monkeypatch.setattr(config, "MIN_EXPECTANCY_R", -9.0)          # everything would qualify on the numbers
    monkeypatch.setattr(learning, "is_pullback", lambda comps, d: d == 1)
    monkeypatch.setattr(learning, "is_chase", lambda comps, d: d == -1)
    r = engine.evaluate("EURUSD", "H1", df)
    assert "chasing" in (r["both_sides"]["sell"]["blocked"] or "")
    assert r["both_sides"]["buy"]["blocked"] == learning.TRIAL_NOTE and not r["is_signal"]
    learning.trial_state(); db.kv_set(learning.TRIAL_KEY, {"started_at": 1, "promoted_at": 2}); learning._trial_cache["t"] = 0
    r2 = engine.evaluate("EURUSD", "H1", df)
    assert r2["both_sides"]["buy"]["blocked"] is None and r2["is_signal"]


def test_learning_downloads_only_new_trades(monkeypatch):
    """Closed trades never change: after the first download, only trades closed since then are fetched."""
    now = time.time()
    def add(k, closed):
        aid = db.insert("analyses", {"created_at": now, "symbol": "EURUSD", "timeframe": "H1", "source": "live", "price": 1.1,
                                     "components": {"trend": 0.1}, "regime": "trending"})
        db.insert("trades", {"analysis_id": aid, "symbol": "EURUSD", "timeframe": "H1", "source": "live", "origin": "robot",
                             "direction": 1, "entry": 1.1, "sl": 1.09, "tp": 1.12, "opened_at": closed - 600,
                             "expires_at": closed, "status": "won", "r_multiple": 1.9, "closed_at": closed})
    for k in range(50):
        add(k, now - 86400 + k * 1200)          # one every 20 minutes
    fetched = []
    real_q = db.q
    monkeypatch.setattr(db, "q", lambda sql, params=(): fetched.append(len(r := real_q(sql, params))) or r)
    assert len(learning.training_rows()) == 50 and fetched[-1] == 50
    add(99, now)
    rows = learning.training_rows()
    assert len(rows) == 51 and fetched[-1] <= 5                     # the new trade + the last hour's overlap, not all 51
    assert len({r["id"] for r in rows}) == 51
