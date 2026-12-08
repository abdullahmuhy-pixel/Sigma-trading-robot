import os
import tempfile

import pytest

from sigma import config, db, live_accounts, metaapi, plans

T0 = 1_760_000_000.0
def deal(i, t, typ, entry=None, pid=None, profit=0.0, price=1.1, comm=0.0, sym="EURUSD", vol=0.1):
    return {"id": str(i), "time": T0 + t * 3600, "type": typ, "entryType": entry, "positionId": pid, "profit": profit,
            "price": price, "commission": comm, "swap": 0, "symbol": sym, "volume": vol}

DEALS = [
    deal(1, 0, "DEAL_TYPE_BALANCE", profit=1000),                                    # deposit $1,000
    deal(2, 1, "DEAL_TYPE_BUY", "DEAL_ENTRY_IN", "p1", price=1.1000),
    deal(3, 2, "DEAL_TYPE_SELL", "DEAL_ENTRY_OUT", "p1", profit=100, price=1.1100),   # +100 on 1,000 = +10%
    deal(4, 3, "DEAL_TYPE_BALANCE", profit=900),                                     # deposit $900 (not profit!)
    deal(5, 4, "DEAL_TYPE_SELL", "DEAL_ENTRY_IN", "p2", price=2650, sym="XAUUSD", comm=-2),
    deal(6, 5, "DEAL_TYPE_BUY", "DEAL_ENTRY_OUT", "p2", profit=-98, price=2660, sym="XAUUSD"),  # -100 on 2,000 = -5%
    deal(7, 6, "DEAL_TYPE_BUY", "DEAL_ENTRY_IN", "p3", price=1.2),                  # still open: not counted
]
BALANCE_NOW = 1000 + 100 + 900 - 100          # 1,900


def test_trades_and_time_weighted_return():
    trades = live_accounts.trades_from_deals(DEALS)
    assert [(t["position_id"], t["direction"], t["profit"]) for t in trades] == [("p1", 1, 100.0), ("p2", -1, -100.0)]
    s = live_accounts.statistics(trades, DEALS, BALANCE_NOW)
    assert [t["pct"] for t in trades] == [10.0, -5.005]   # -100 on 1,998 (the $2 entry commission was already paid)
    assert s["return_pct"] == 4.49                    # 1.10 x 0.94995 = 1.0449 - the $900 deposit isn't profit
    assert s["win_rate"] == 0.5 and s["trades"] == 2 and s["profit_factor"] == 1.0
    assert s["max_drawdown_pct"] == 5.01 and s["top_symbols"] == ["EURUSD", "XAUUSD"]


@pytest.fixture()
def fresh(monkeypatch):
    db.connect(os.path.join(tempfile.mkdtemp(), "live.db"))
    monkeypatch.setattr(config, "METAAPI_TOKEN", "t")
    calls = []
    monkeypatch.setattr(metaapi, "create_account", lambda *a, **k: calls.append(("create", a, k)) or {"id": "ma1"})
    monkeypatch.setattr(metaapi, "wait_connected", lambda acc: {"region": "london"})
    monkeypatch.setattr(metaapi, "undeploy", lambda acc: calls.append(("undeploy", acc)))
    monkeypatch.setattr(metaapi, "delete_account", lambda acc: calls.append(("delete", acc)))
    monkeypatch.setattr(metaapi, "deals_between", lambda acc, a, b, r=None: DEALS)
    from sigma import members
    monkeypatch.setattr(members, "spawn", lambda fn, *a: None)
    return calls


PLAT = {"id": "u1", "username": "ann", "plan": "platinum"}


def test_platinum_only_and_read_only(fresh, monkeypatch):
    with pytest.raises(plans.PlanLimit, match="Platinum"):
        live_accounts.connect({"id": "u2", "plan": "gold", "plan_until": None}, "123", "x", "Exness-MT5Real")
    st = live_accounts.connect(PLAT, "12345678", "investor-pw", "Exness-MT5Real8")
    assert st["status"] == "connecting" and st["login_end"] == "5678"            # only the last 4 digits kept
    created = fresh[0]
    assert created[0] == "create" and created[2]["read_only"] is True
    assert "investor-pw" not in str(db.q("SELECT * FROM live_accounts"))           # the password is never stored
    # the broker says trading is allowed -> that was the master password -> refused and removed
    monkeypatch.setattr(metaapi, "account_information", lambda acc, r=None: {"tradeAllowed": True, "balance": 1900})
    with pytest.raises(live_accounts.LiveError, match="INVESTOR"):
        live_accounts.sync("u1")
    assert live_accounts.row("u1") is None and ("delete", "ma1") in fresh


def test_sync_builds_public_record(fresh, monkeypatch):
    live_accounts.connect(PLAT, "12345678", "pw", "Exness-MT5Real8")
    monkeypatch.setattr(metaapi, "account_information", lambda acc, r=None: {
        "tradeAllowed": False, "balance": BALANCE_NOW, "currency": "USD", "broker": "Exness", "type": "ACCOUNT_TRADE_MODE_REAL"})
    live_accounts.sync("u1")
    pub = live_accounts.public("u1")
    assert pub["account_type"] == "real" and pub["return_pct"] == 4.49 and pub["broker"] == "Exness"
    assert "balance" not in pub and "login" not in pub                            # no money amounts, no login
    assert ("undeploy", "ma1") in fresh                                           # switched off after syncing
    assert live_accounts.leaderboard() == []                                      # needs 10 trades to rank
    live_accounts.disconnect("u1")
    assert live_accounts.row("u1") is None and not db.q("SELECT * FROM live_trades")
