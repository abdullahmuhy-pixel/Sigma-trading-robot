import os
import tempfile
import time

import pytest

from sigma import backup, db, learning


def fill():
    db.kv_set("learned_model", {"theta": [0.1, -0.2], "bias": 0.05})
    db.kv_set("watchlist", {"symbols": ["EURUSD", "CHFJPY"]})
    for i in range(700):                                         # more than one insert batch
        aid = db.insert("analyses", {"created_at": time.time() - i, "bar_time": time.time() - i, "symbol": "EURUSD",
                                     "timeframe": "H1", "source": "live", "components": {"trend": 0.3, "note": "x→y ≥ “q”"}})
        db.insert("trades", {"analysis_id": aid, "symbol": "EURUSD", "timeframe": "H1", "source": "live",
                             "direction": 1, "entry": 1.1, "sl": 1.09, "tp": 1.12, "opened_at": time.time(),
                             "expires_at": time.time() + 9, "status": "won", "setup_key": "k", "r_multiple": 1.97,
                             "demo": i % 2, "lesson": "It's fine; \"quotes\" and newlines\nwork"})
    db.insert("chat", {"session": "default", "created_at": time.time(), "role": "user", "content": "hello"})


def test_round_trip_replaces_and_continues_ids():
    db.connect(os.path.join(tempfile.mkdtemp(), "src.db"))
    fill()
    blob = backup.export()
    assert blob[:2] == b"\x1f\x8b" and backup.summary(blob)["rows"]["trades"] == 700
    src = {t: db.q(f"SELECT * FROM {t}" + (" ORDER BY id" if t != "kv" else " ORDER BY key")) for t in ("kv", "analyses", "trades", "chat")}

    db.connect(os.path.join(tempfile.mkdtemp(), "dst.db"))           # a fresh database that already wrote rows
    db.kv_set("watchlist", {"symbols": ["R_75"]})
    db.insert("analyses", {"created_at": 1, "bar_time": 1, "symbol": "R_75", "timeframe": "M1"})
    res = backup.restore(blob)
    assert res["restored"]["trades"] == 700 and res["restored"]["analyses"] == 700
    for t, rows in src.items():
        assert db.q(f"SELECT * FROM {t}" + (" ORDER BY id" if t != "kv" else " ORDER BY key")) == rows
    assert db.kv_get("watchlist")["symbols"] == ["EURUSD", "CHFJPY"]   # the backup wins
    new_id = db.insert("trades", {"analysis_id": 1, "symbol": "EURUSD", "timeframe": "H1", "source": "live",
                                  "direction": 1, "entry": 1, "sl": 0.9, "tp": 1.2, "opened_at": 1, "expires_at": 2,
                                  "status": "open", "setup_key": "k"})
    assert new_id == 701                                              # numbering carries on after the backup


def test_rejects_other_files():
    db.connect(os.path.join(tempfile.mkdtemp(), "x.db"))
    with pytest.raises(ValueError):
        backup.restore(b"not a backup")
    with pytest.raises(ValueError):
        backup.restore(b'{"app": "other", "tables": {}}')
