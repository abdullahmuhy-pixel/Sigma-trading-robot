import pytest

from sigma import config, metaapi
from sigma.autobot import brokers
from sigma.autobot.sizing import Size


class FakeApi:
    MetaApiError = metaapi.MetaApiError

    def __init__(self):
        self.trades, self.open_pos = [], {}

    def enabled(self): return True
    def symbols(self, acc): return ["EURUSDm", "XAUUSDm", "GBPUSDm", "US30m"]
    def specification(self, acc, s):
        return {"EURUSDm": {"tickSize": 0.00001, "digits": 5, "minVolume": 0.01, "volumeStep": 0.01, "maxVolume": 200},
                "XAUUSDm": {"tickSize": 0.001, "digits": 3, "minVolume": 0.01, "volumeStep": 0.01, "maxVolume": 200}}[s]
    def current_price(self, acc, s):
        # EURUSD: 1 lot = 100,000 -> $1 per 0.00001 tick; gold: 1 lot = 100 oz -> $0.10 per 0.001
        return {"EURUSDm": {"bid": 1.10000, "ask": 1.10010, "lossTickValue": 1.0},
                "XAUUSDm": {"bid": 2650.000, "ask": 2650.200, "lossTickValue": 0.1}}[s]
    def wait_connected(self, acc, timeout=0): self.deployed = True; return {"state": "DEPLOYED"}
    def account_information(self, acc): return {"balance": 1000.0, "currency": "USD", "broker": "Exness", "tradeAllowed": True}
    def trade(self, acc, body):
        self.trades.append(body)
        if body["actionType"].startswith("ORDER_TYPE"):
            self.open_pos["777"] = {"openPrice": 1.10012, "currentPrice": 1.1005, "profit": 3.8, "swap": 0, "commission": -0.7}
            return {"numericCode": 10009, "orderId": "777", "positionId": "777"}
        if body["actionType"] == "POSITION_CLOSE_ID":
            self.open_pos.pop(body["positionId"], None)
        return {"numericCode": 10009}
    def position(self, acc, pid): return self.open_pos.get(pid)
    def deals_for_position(self, acc, pid):
        return [{"entryType": "DEAL_ENTRY_IN", "price": 1.10012, "profit": 0, "commission": -0.35},
                {"entryType": "DEAL_ENTRY_OUT", "price": 1.1005, "profit": 3.8, "commission": -0.35, "swap": 0}]


@pytest.fixture()
def b(monkeypatch):
    monkeypatch.setattr(config, "METAAPI_TOKEN", "t")
    monkeypatch.setattr(config, "METAAPI_ACCOUNT_ID", "acc")
    monkeypatch.setattr(config, "MT5_SYMBOL_SUFFIX", "")
    monkeypatch.setattr(brokers.time, "sleep", lambda s: None)
    br = brokers.MT5Broker()
    br.api = FakeApi()
    return br


def test_symbol_names_with_broker_suffix(b):
    assert b.symbol("XAUUSD") == "XAUUSDm" and b.symbol("frxEURUSD") == "EURUSDm"
    with pytest.raises(brokers.BrokerError, match="isn't available"):
        b.symbol("USDJPY")


def test_lots_from_money_at_risk(b):
    # EURUSD: stop 20 pips (0.0020) = 200 ticks x $1 = $200 per lot; risking $10 -> 0.05 lots
    assert b.lots_for("EURUSD", 1.1001, 1.0981, 10.0) == (0.05, 10.0)
    # gold: stop $10 = 10,000 ticks x $0.10 = $1,000 per lot; $25 -> 0.025 -> rounds DOWN to 0.02
    assert b.lots_for("XAUUSD", 2650.2, 2640.2, 25.0) == (0.02, 20.0)
    # minimum lot risks $10 against a planned $8 (<= 1.5x) -> allowed; against $5 -> refused
    assert b.lots_for("XAUUSD", 2650.2, 2640.2, 8.0) == (0.01, 10.0)
    with pytest.raises(brokers.BrokerError, match="minimum 0.01 lot"):
        b.lots_for("XAUUSD", 2650.2, 2640.2, 5.0)


def test_open_mark_close(b):
    size = Size(exposure=0, stake=0, multiplier=1, tp_usd=20, sl_usd=10.0, cost_usd=0)
    o = b.open("EURUSD", 1, size, 1.1041, 1.0991)
    sent = b.api.trades[0]
    assert sent == {"actionType": "ORDER_TYPE_BUY", "symbol": "EURUSDm", "volume": 0.1, "stopLoss": 1.0991,
                    "takeProfit": 1.1041, "comment": "PipsTribe"}            # ask 1.1001 -> 10 pips = $100/lot -> $10 at 0.10
    assert o == {"ref": "777", "entry": 1.10012, "volume": 0.1, "risk": 10.0}
    m = b.mark({"broker_ref": "777"})
    assert m["closed"] is False and round(m["pnl"], 2) == 3.1
    b.modify_sl("777", 1.10012, 1.1041, "EURUSD")
    assert b.api.trades[-1] == {"actionType": "POSITION_MODIFY", "positionId": "777", "stopLoss": 1.10012, "takeProfit": 1.1041}
    c = b.close("777", {})
    assert c == {"exit": 1.1005, "pnl": pytest.approx(3.1)}
    assert b.mark({"broker_ref": "777"})["closed"] is True               # gone from MT5 = closed


def test_connection_test_reports_symbols(b):
    r = b.test()
    assert r["balance"] == 1000.0 and r["symbols"]["XAUUSD"] == "XAUUSDm" and r["symbols"]["USDJPY"] is None


def test_region_is_read_from_the_account(monkeypatch):
    from sigma import metaapi
    metaapi._REGIONS.clear()
    calls = []
    monkeypatch.setattr(metaapi, "account", lambda acc: calls.append(acc) or {"region": "london"})
    assert metaapi._acc("abc", "/positions").startswith("https://mt-client-api-v1.london.agiliumtrade.ai/")
    metaapi._acc("abc", "/symbols")
    assert calls == ["abc"]          # looked up once, then remembered
    assert ".vint-hill." in metaapi._acc("abc", "/x", "vint-hill")


def test_live_sync_now_is_limited_to_once_a_day():
    from sigma import live_accounts
    assert live_accounts.SYNC_EVERY == 24 * 3600
