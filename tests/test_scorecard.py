import os
import tempfile
import time

from sigma import db, scorecard


def test_only_sigmas_signals_count():
    db.connect(os.path.join(tempfile.mkdtemp(), "sc.db"))
    now = time.time()

    def trade(r, sig=1, user=None, origin="robot", source="live", sym="EURUSD", age_days=1, status=None):
        aid = db.insert("analyses", {"created_at": now - age_days * 86400, "symbol": sym, "timeframe": "H1", "source": source,
                                     "price": 1.1, "is_signal": sig, "user_id": user, "call_result": "right" if r > 0 else "wrong"})
        db.insert("trades", {"analysis_id": aid, "symbol": sym, "timeframe": "H1", "source": source, "origin": origin, "direction": 1,
                             "entry": 1.1, "sl": 1.09, "tp": 1.12, "opened_at": now - age_days * 86400 - 3600,
                             "expires_at": now + 1e6, "closed_at": now - age_days * 86400, "r_multiple": r,
                             "status": status or ("won" if r > 0 else "lost"), "user_id": user})
    for r in (1.9, -1.0, 2.0, -1.0, 0.4):
        trade(r)                                     # counts
    trade(1.9, sym="XAUUSD")
    trade(5.0, sig=0)                                # shadow trade, not a signal
    trade(5.0, user="member-1")                      # a member's analysis
    trade(5.0, origin="user", source="manual")       # a hand-placed trade
    trade(5.0, source="backtest")                    # backtest
    trade(-1.0, age_days=200)                        # outside 90 days
    r = scorecard.build(90, now)
    s = r["summary"]
    assert s["trades"] == 6 and round(s["total_r"], 2) == 4.2 and round(s["win_rate"], 3) == round(4 / 6, 3)
    assert not r["enough"]                           # under 20: shown as early days
    assert r["by_market"] == [{"name": "EURUSD", "trades": 5, "win_rate": 0.6, "expectancy_r": 0.46, "total_r": 2.3}] or \
        (r["by_market"][0]["name"] == "EURUSD" and r["by_market"][0]["trades"] == 5)
    assert r["call_accuracy"] == 4 / 6
    assert r["curve"][-1]["r"] == 4.2
    assert scorecard.build(None, now)["summary"]["trades"] == 7
