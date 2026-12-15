import os, tempfile, time
import numpy as np
import pandas as pd
from sigma import db, exit_replay


def test_walk_rules_on_a_known_path():
    # BUY at 100, risk 1: price goes to +0.8R, back to -1R
    hi = np.array([100.8, 100.2, 99.5]); lo = np.array([99.9, 99.6, 98.9]); cl = np.array([100.5, 99.8, 99.0])
    assert exit_replay.walk(1, 100, 1, 2.0, 1.0, hi, lo, cl, 0.0) == -1.0           # never reached +1R: full loss
    assert exit_replay.walk(1, 100, 1, 2.0, 0.75, hi, lo, cl, 0.0) == 0.0           # stop moved to entry after +0.8R
    assert exit_replay.walk(1, 100, 1, 0.75, None, hi, lo, cl, 0.0) == 0.75         # a near target is taken
    # the stop is never moved inside the same candle that triggers it
    assert exit_replay.walk(1, 100, 1, 2.0, 0.5, np.array([100.6]), np.array([99.0]), np.array([99.2]), 0.0) == -1.0
    # SELL mirrors; costs are charged
    assert exit_replay.walk(-1, 100, 1, 2.0, 1.0, np.array([100.1]), np.array([97.9]), np.array([98.0]), 0.05) == 1.95


def test_run_replays_trades_on_m5_history(monkeypatch):
    db.connect(os.path.join(tempfile.mkdtemp(), "x.db"))
    t0 = time.time() - 86400
    idx = pd.date_range(pd.Timestamp(t0, unit="s", tz="UTC").floor("5min"), periods=200, freq="5min")
    px = 100 + np.concatenate([np.linspace(0, 0.8, 40), np.linspace(0.8, -1.2, 60), np.full(100, -1.2)])
    df = pd.DataFrame({"open": px, "high": px + 0.01, "low": px - 0.01, "close": px}, index=idx)
    from sigma.data import market
    monkeypatch.setattr(market, "history", lambda s, tf, n: df)
    monkeypatch.setattr(exit_replay.time, "sleep", lambda s: None)
    db.insert("trades", {"symbol": "EURUSD", "timeframe": "H1", "direction": 1, "entry": 100.0, "sl": 99.0, "tp": 102.0,
                         "opened_at": idx[0].timestamp(), "expires_at": idx[-1].timestamp(), "closed_at": idx[100].timestamp(),
                         "r_multiple": -1.0, "status": "lost", "origin": "robot", "source": "live"})
    out = exit_replay.run(days=5)
    assert out["replayed"] == 1
    now_rule = out["rules"]["now: target 2R, stop to entry at +1R"]["avg_r"]
    early = out["rules"]["target 2R, stop to entry at +0.75R"]["avg_r"]
    assert now_rule < -0.9 and early > -0.1
