import os
import tempfile
import time

from sigma import db, onboarding


def test_steps_tick_off_from_real_activity():
    db.connect(os.path.join(tempfile.mkdtemp(), "ob.db"))
    s = onboarding.status("m1")
    assert s["show"] and s["done"] == 0 and [x["id"] for x in s["steps"]] == ["chart", "analysis", "practice", "alerts"]
    onboarding.mark("m1", "chart")
    db.insert("analyses", {"created_at": time.time(), "symbol": "EURUSD", "timeframe": "H1", "source": "chat", "price": 1, "user_id": "m1"})
    db.insert("analyses", {"created_at": time.time(), "symbol": "EURUSD", "timeframe": "H1", "source": "chat", "price": 1, "user_id": "m2"})
    assert onboarding.status("m1")["done"] == 2 and onboarding.status("m2")["done"] == 1
    db.insert("trades", {"user_id": "m1", "analysis_id": 1, "symbol": "EURUSD", "timeframe": "H1", "source": "practice", "origin": "user",
                         "direction": 1, "entry": 1, "sl": 0.9, "tp": 1.2, "opened_at": time.time(), "expires_at": time.time() + 9e5, "status": "open"})
    db.insert("price_alerts", {"user_id": "m1", "symbol": "EURUSD", "above": 1, "price": 1.2, "created_at": time.time()})
    assert onboarding.status("m1")["show"] is False                     # all done: hidden
    assert onboarding.mark("m2", "dismissed")["show"] is False          # or dismissed
    assert onboarding.mark("m2", "bogus")["show"] is False
