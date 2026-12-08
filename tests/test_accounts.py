import os
import tempfile
import time

from sigma import accounts, db, ideas


def test_delete_removes_personal_data_and_anonymises_group_trades():
    db.connect(os.path.join(tempfile.mkdtemp(), "acc.db"))
    now = time.time()
    base = {"created_at": now, "symbol": "EURUSD", "timeframe": "H1", "direction": 1, "order_type": "MARKET",
            "entry": 1.1, "sl": 1.09, "tp": 1.12, "expires_at": now + 9e3, "status": "won", "r_multiple": 2,
            "closed_at": now}
    mine = db.insert("ideas", {**base, "user_id": "u1", "body": "my idea"})
    grp = db.insert("ideas", {**base, "user_id": "u1", "room_id": "g-other", "body": "group trade"})
    other = db.insert("ideas", {**base, "user_id": "u2"})
    db.execute("INSERT INTO idea_likes (idea_id, user_id, created_at) VALUES (?,?,?)", (other, "u1", now))
    db.execute("INSERT INTO usage (user_id, day, feature, n) VALUES ('u1','2026-12-08','chat',2)")
    db.insert("payments", {"reference": "r1", "user_id": "u1", "plan": "gold", "period": "monthly", "amount": 149,
                           "currency": "ZAR", "status": "success", "created_at": now})
    db.kv_set("u:u1:goals", {"x": 1})
    db.insert("chat", {"session": "u:u1", "created_at": now, "role": "user", "content": "hi"})
    assert accounts.delete("u1")["deleted"]
    left = {r["id"]: r for r in db.q("SELECT * FROM ideas")}
    assert mine not in left and left[grp]["user_id"] == "deleted" and left[grp]["body"] is None
    assert left[other]["user_id"] == "u2"
    assert not db.q("SELECT * FROM idea_likes") and not db.q("SELECT * FROM usage WHERE user_id='u1'")
    assert db.q1("SELECT user_id FROM payments WHERE reference='r1'")["user_id"] == "deleted"   # kept for tax
    assert not db.q("SELECT * FROM chat WHERE session LIKE 'u:u1%'") and db.kv_get("u:u1:goals") is None
    assert all(b["user_id"] != "deleted" for b in ideas.leaderboard(30, min_closed=1))
