import os
import tempfile
import threading
import time

import pytest

from sigma import account, agent, alerts, db, members, push

A = {"id": "member-a", "email": "a@x.com", "owner": False, "access": "full", "plan": "gold"}
B = {"id": "member-b", "email": "b@x.com", "owner": False, "access": "full", "plan": "gold"}
OWNER = {"id": "owner", "email": "o@x.com", "owner": True, "access": "full"}


@pytest.fixture(autouse=True)
def fresh():
    db.connect(os.path.join(tempfile.mkdtemp(), "m.db"))


def trade(sym, source, user=None, status="won", r=1.9, demo=1, origin="robot", opened=None, closed=None):
    aid = db.insert("analyses", {"created_at": time.time(), "bar_time": time.time() + hash((sym, source, opened)) % 10**6,
                                 "symbol": sym, "timeframe": "H1", "source": source})
    return db.insert("trades", {"analysis_id": aid, "symbol": sym, "timeframe": "H1", "source": "live", "direction": 1,
                                "entry": 1.0, "sl": 0.99, "tp": 1.02, "opened_at": opened or time.time(),
                                "closed_at": closed, "expires_at": time.time() + 99, "status": status, "setup_key": "k",
                                "r_multiple": r if status not in ("open", "pending") else None, "demo": demo,
                                "origin": origin, "user_id": user, "risk_amount": 100.0})


def test_personal_settings_are_separate():
    db.kv_set("trade_alerts", {"real_balance": 5000})
    db.kv_set("model", {"theta": [1]})                       # platform-wide
    with members.run_as(A):
        assert db.kv_get("trade_alerts") is None
        db.kv_set("trade_alerts", {"real_balance": 100})
        assert db.kv_get("model") == {"theta": [1]}          # everyone shares the learned model
    with members.run_as(B):
        assert db.kv_get("trade_alerts") is None
    with members.run_as(OWNER):
        assert db.kv_get("trade_alerts") == {"real_balance": 5000}
    assert db.kv_get("trade_alerts") == {"real_balance": 5000}
    with members.run_as(A):
        assert db.kv_get("trade_alerts") == {"real_balance": 100}


def test_chat_sessions_and_tools():
    assert members.chat_session() == "default"
    with members.run_as(A):
        assert members.chat_session("default") == "u:member-a"
        assert "only available to Sigma's owner" in agent.run_tool("auto_bot", {"action": "status"})["error"]
        names = {t["name"] for t in agent.member_tools(agent.TOOLS)}
        assert "copy_trading" not in names and "deep_analysis" in names
    assert {t["name"] for t in agent.member_tools(agent.TOOLS)} == {t["name"] for t in agent.TOOLS}
    assert members.owner_path("/api/bot") and members.owner_path("/api/admin/backup")
    assert not members.owner_path("/api/botanic") and not members.owner_path("/api/chat")


def test_member_demo_account(monkeypatch):
    owner_old = trade("EURUSD", "live", opened=time.time() - 9000, closed=time.time() - 8000)   # before the member joined
    owner_chat = trade("GBPUSD", "chat", opened=time.time() - 50, closed=time.time() - 40)
    with members.run_as(A):
        s = account.settings()
        assert s["start_after_id"] == owner_chat and account.balance() == s["start_balance"]   # starts empty
        account.update_settings(start_balance=1000, risk_pct=2)
    t0 = time.time()
    sig_fx = trade("EURUSD", "live", opened=t0, closed=t0 + 10, r=1.9)          # Sigma signal, forex
    sig_syn = trade("R_75", "live", opened=t0 + 1, closed=t0 + 11, r=-1.0)      # synthetic: not in A's markets
    own_win = trade("XAUUSD", "manual", user="member-a", origin="user", opened=t0 + 15, closed=t0 + 18, r=1.9)
    own = trade("XAUUSD", "manual", user="member-a", origin="user", opened=t0 + 20, closed=t0 + 30, r=-1.0)
    a_analysis = trade("EURJPY", "chat", user="member-a", demo=0, opened=t0 + 25, closed=t0 + 35)   # analysis, not a trade
    b_own = trade("USDJPY", "manual", user="member-b", origin="user", opened=t0 + 21, closed=t0 + 31, r=1.9)
    owner_new_chat = trade("AUDUSD", "chat", opened=t0 + 22, closed=t0 + 32, r=1.9)
    with members.run_as(A):
        ids = [r["id"] for r in account._rows()]
        # only the trades A placed: no Sigma signals, no analyses, not B's, not the owner's
        assert set(ids) == {own_win, own} and sig_fx not in ids and a_analysis not in ids
        # 2% of 1000 = 20 risked on the win (+1.9R = +38), then 2% of 1038 = 20.76 on the loss
        assert account.balance() == pytest.approx(1000 + 38 - 20.76, abs=0.01)
        assert account.summary(with_prices=False)["balance"] == pytest.approx(1017.24, abs=0.01)
    with members.run_as(OWNER):
        owner_ids = {r["id"] for r in account._rows()}
        assert own not in owner_ids and b_own not in owner_ids and owner_new_chat in owner_ids and sig_fx in owner_ids


def test_saved_alerts_and_devices_are_private():
    with members.run_as(A):
        a = agent.save_result({"symbol": "EUR/USD", "timeframe": "H1"}, "frxEURUSD", "chart")["saved_id"]
        db.insert("alerts", {"user_id": members.uid(), "created_at": time.time(), "symbol": "EURUSD",
                             "timeframe": "H1", "title": "A's", "body": "x"})
        push.subscribe({"endpoint": "https://push/a", "keys": {"p256dh": "k", "auth": "a"}})
    db.insert("alerts", {"created_at": time.time(), "symbol": "XAUUSD", "timeframe": "H1", "title": "platform", "body": "x"})
    push.subscribe({"endpoint": "https://push/owner", "keys": {"p256dh": "k", "auth": "a"}})
    assert [x["title"] for x in alerts.since()] == ["platform"]
    assert [x["endpoint"] for x in push.subscriptions()] == ["https://push/owner"]   # background sends reach the owner
    with members.run_as(A):
        assert [x["title"] for x in alerts.since()] == ["A's", "platform"]   # own + Sigma's market scan
        assert [x["endpoint"] for x in push.subscriptions()] == ["https://push/a"]
    with members.run_as(B):
        assert [x["title"] for x in alerts.since()] == ["platform"] and push.subscriptions() == []   # never A's
    rows = db.q("SELECT user_id FROM saved_analyses WHERE id=?", (a,))
    assert rows[0]["user_id"] == "member-a"


def test_spawned_threads_keep_the_person():
    seen = []
    with members.run_as(A):
        members.spawn(lambda: seen.append(members.uid())).join()
        t = threading.Thread(target=lambda: seen.append(members.uid()))
        t.start(); t.join()
    assert seen == ["member-a", None]                         # plain threads forget; spawn doesn't


def test_private_analyses_stay_private():
    import importlib, sys, types
    from sigma import journal
    def ana(source, user=None):
        return db.insert("analyses", {"user_id": user, "created_at": time.time(), "bar_time": time.time() + hash((source, user)) % 10**6,
                                      "symbol": "EURUSD", "timeframe": "H1", "source": source, "is_signal": 1})
    sig, mine_a, mine_b, owner_chat = ana("live"), ana("chat", "member-a"), ana("chat", "member-b"), ana("chat")
    def visible_ids():
        vis, params = members.visible("a")
        return {r["id"] for r in db.q(f"SELECT id FROM analyses a WHERE {vis}", params)}
    with members.run_as(A):
        assert visible_ids() == {sig, mine_a}
        assert {r["id"] for r in journal.recent()} == {sig, mine_a}
    assert visible_ids() == {sig, owner_chat}                       # the owner doesn't see members' private analyses


def test_member_analyses_never_trade_on_their_demo_account(monkeypatch):
    from sigma import paper
    res = {"analysis_id": db.insert("analyses", {"created_at": time.time(), "symbol": "EURUSD", "timeframe": "H1",
                                                  "source": "chat"}),
           "symbol": "EURUSD", "timeframe": "H1", "bar_time": time.time(), "direction": 1, "entry": 1.1,
           "sl": 1.097, "source": "chat", "is_signal": True, "setup_key": "k"}
    with members.run_as(A):
        tid = paper.open_trade(res, source="live", entry_price=1.1)
        assert db.q1("SELECT demo FROM trades WHERE id=?", (tid,))["demo"] in (0, None)
        assert tid not in [r["id"] for r in account._rows()]

