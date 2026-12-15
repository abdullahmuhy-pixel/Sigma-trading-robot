from sigma import db
from sigma.data import http, news


def test_calendar_keeps_last_good_copy_and_waits_after_failure(tmp_path, monkeypatch):
    db.connect(str(tmp_path / "c.db")); http._cache.clear(); news._cal_fail["t"] = 0
    calls = []
    good = [{"title": "CPI m/m", "country": "USD", "date": "2026-12-16T08:30:00-05:00", "impact": "High", "forecast": "0.3%", "previous": "0.2%"}]
    feed = {"rows": good}

    def fake(url, **k):
        calls.append(url)
        if isinstance(feed["rows"], Exception):
            raise feed["rows"]
        return feed["rows"]
    monkeypatch.setattr(news, "get_json", fake)
    ev = news.calendar()
    assert [e["title"] for e in ev] == ["CPI m/m"] and ev[0]["currency"] == "USD"
    http._cache.clear()                                    # cache expired; the feed now refuses us
    last = db.kv_get("calendar_last"); last["at"] -= news.CAL_FRESH + 1; db.kv_set("calendar_last", last)
    feed["rows"] = RuntimeError("429 Too Many Requests")
    assert [e["title"] for e in news.calendar()] == ["CPI m/m"]          # last good copy, not an empty list
    n = len(calls)
    for _ in range(20):
        news.calendar()                                    # e.g. every analysis in a scan
    assert len(calls) == n                                 # no retries during the 10-minute wait
    news._cal_fail["t"] -= news.CAL_RETRY + 1              # the wait is over: tries again and recovers
    feed["rows"] = good + [{"title": "NFP", "country": "USD", "date": "2026-12-18T08:30:00-05:00", "impact": "High"}]
    assert [e["title"] for e in news.calendar()] == ["CPI m/m", "NFP"] and len(calls) == n + 1
    http._cache.clear()


def test_restart_uses_the_fresh_saved_copy_without_downloading(monkeypatch, tmp_path):
    """Every deploy downloaded the calendar again and the feed answered 429 Too Many Requests."""
    import time
    from sigma import db
    from sigma.data import news, http
    db.connect(str(tmp_path / "c.db"))
    ev = [{"time": time.time() + 3600, "currency": "USD", "impact": "High", "title": "CPI"}]
    db.kv_set("calendar_last", {"at": time.time() - 300, "events": ev})
    http._cache.clear()
    calls = []
    monkeypatch.setattr(news, "get_json", lambda *a, **k: calls.append(1) or [])
    monkeypatch.setattr(news, "cached", lambda key, ttl, fn: fn())
    assert news.forexfactory_calendar() == ev and calls == []
    db.kv_set("calendar_last", {"at": time.time() - 4000, "events": ev})     # old copy: download
    news._cal_fail["t"] = 0
    news.forexfactory_calendar()
    assert calls == [1]
