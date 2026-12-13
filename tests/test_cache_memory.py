import time

from sigma.data import http, market


def test_cache_drops_expired_entries_and_has_a_cap(monkeypatch):
    http._cache.clear()
    clock = [1000.0]
    monkeypatch.setattr(http.time, "time", lambda: clock[0])
    http._last_sweep[0] = 0
    for i in range(50):
        http.cached(f"k{i}", 10, lambda: i)
    clock[0] += 61                      # everything expired, next write sweeps
    http.cached("fresh", 10, lambda: 1)
    assert http.cache_size() == 1
    monkeypatch.setattr(http, "MAX_ENTRIES", 20)
    for i in range(30):
        http.cached(f"long{i}", 10_000, lambda: i)
    assert http.cache_size() == 20
    http._cache.clear()


def test_growing_trade_checks_reuse_one_download(monkeypatch):
    """The leak: monitors asked for 'every M1 candle since the trade opened' - a new count (and a new
    cache entry of up to 5000 candles) every minute, kept forever."""
    import pandas as pd
    http._cache.clear()
    calls = []

    def fake(sym, tf, count):
        calls.append(count)
        idx = pd.date_range("2026-01-01", periods=count, freq="min", tz="UTC")
        return pd.DataFrame({"open": 1.0, "high": 1.1, "low": 0.9, "close": range(count), "volume": 0.0}, index=idx)
    monkeypatch.setitem(market._FETCH, "deriv", fake)
    monkeypatch.setattr(market, "_routes", lambda inst: [("deriv", "frxEURUSD")])
    for n in range(130, 290):           # one more candle each 'minute'
        df = market.candles("EURUSD", "M1", n)
        assert len(df) == n and df["close"].iloc[-1] == 299           # newest candle last, right length
    assert http.cache_size() == 1 and calls == [300]
    assert market._bucket(1) == 5 and market._bucket(301) == 500 and market._bucket(9000) == 9000
    http._cache.clear()


def test_weekly_candles_built_from_daily(monkeypatch):
    import pandas as pd
    http._cache.clear()
    idx = pd.date_range("2026-11-02", periods=21, freq="D", tz="UTC")      # Mon 2 Nov .. Sun 22 Nov: 3 full weeks
    daily = pd.DataFrame({"open": range(1, 22), "high": [x + 0.5 for x in range(1, 22)], "low": [x - 0.5 for x in range(1, 22)],
                          "close": [x + 0.2 for x in range(1, 22)], "volume": 1.0}, index=idx)
    monkeypatch.setattr(market, "_candles", lambda name, tf, count: daily if tf == "D1" else None)
    w = market.candles("EURUSD", "W1", 3)
    assert [str(t.date()) for t in w.index] == ["2026-11-02", "2026-11-09", "2026-11-16"]       # Mondays
    assert list(w["open"]) == [1, 8, 15] and list(w["close"]) == [7.2, 14.2, 21.2]
    assert list(w["high"]) == [7.5, 14.5, 21.5] and list(w["low"]) == [0.5, 7.5, 14.5]
    assert len(market.candles("EURUSD", "W1", 2)) == 2
    http._cache.clear()
