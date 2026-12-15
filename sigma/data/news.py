"""Headlines (RSS feeds, Finnhub, Alpha Vantage) and the economic calendar
(ForexFactory weekly JSON feed)."""
from __future__ import annotations

import email.utils
import logging
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

from .. import config
from .http import cached, get_json, get_text

log = logging.getLogger("sigma.news")


def _parse_date(s: str | None) -> float:
    if not s:
        return time.time()
    try:
        return email.utils.parsedate_to_datetime(s).timestamp()
    except Exception:
        try:
            return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
        except Exception:
            return time.time()


def _rss(url: str) -> list[dict]:
    txt = get_text(url)
    root = ET.fromstring(txt.encode("utf-8", "ignore"))
    out = []
    for item in root.iter():
        tag = item.tag.split("}")[-1]
        if tag not in ("item", "entry"):
            continue
        get = lambda n: next((c.text or "" for c in item if c.tag.split("}")[-1] == n), "")  # noqa: E731
        link = get("link") or next((c.attrib.get("href", "") for c in item if c.tag.split("}")[-1] == "link"), "")
        desc = re.sub(r"<[^>]+>", " ", get("description") or get("summary"))
        out.append({
            "title": get("title").strip(), "summary": re.sub(r"\s+", " ", desc).strip()[:400],
            "url": link.strip(), "published": _parse_date(get("pubDate") or get("published") or get("updated")),
            "source": url.split("/")[2],
        })
    return out


def _finnhub() -> list[dict]:
    if not config.FINNHUB_API_KEY:
        return []
    out = []
    for cat in ("forex", "crypto", "general"):
        try:
            for n in get_json("https://finnhub.io/api/v1/news",
                              {"category": cat, "token": config.FINNHUB_API_KEY}):
                out.append({"title": n.get("headline", ""), "summary": n.get("summary", "")[:400],
                            "url": n.get("url", ""), "published": float(n.get("datetime", time.time())),
                            "source": "finnhub:" + n.get("source", "")})
        except Exception as e:
            log.debug("finnhub %s: %s", cat, e)
    return out


def headlines(max_age_hours: float = 48) -> list[dict]:
    def load():
        items: list[dict] = []
        for url in config.NEWS_FEEDS:
            try:
                items += _rss(url)
            except Exception as e:
                log.debug("feed %s failed: %s", url, e)
        items += _finnhub()
        seen, uniq = set(), []
        for it in sorted(items, key=lambda x: -x["published"]):
            k = it["title"].lower()[:90]
            if k and k not in seen:
                seen.add(k)
                uniq.append(it)
        return uniq

    cutoff = time.time() - max_age_hours * 3600
    return [i for i in cached("headlines", 600, load) if i["published"] >= cutoff]


def alphavantage_sentiment(tickers: str) -> list[dict]:
    """Scored news for e.g. 'FOREX:EUR' or 'CRYPTO:BTC' (25 calls/day free)."""
    if not config.ALPHAVANTAGE_API_KEY:
        return []

    def load():
        js = get_json("https://www.alphavantage.co/query", {
            "function": "NEWS_SENTIMENT", "tickers": tickers, "limit": 50,
            "apikey": config.ALPHAVANTAGE_API_KEY})
        out = []
        for a in js.get("feed", []):
            ts = [t for t in a.get("ticker_sentiment", []) if t.get("ticker") == tickers]
            score = float(ts[0]["ticker_sentiment_score"]) if ts else float(a.get("overall_sentiment_score", 0))
            out.append({"title": a.get("title", ""), "url": a.get("url", ""),
                        "score": score, "published": _parse_date(
                            datetime.strptime(a["time_published"], "%Y%m%dT%H%M%S")
                            .replace(tzinfo=timezone.utc).isoformat()) if a.get("time_published") else time.time()})
        return out

    try:
        return cached(f"av:{tickers}", 3 * 3600, load)
    except Exception as e:
        log.debug("alphavantage: %s", e)
        return []


def calendar() -> list[dict]:
    """This week's economic events (ForexFactory): time (epoch), currency, impact, title, forecast,
    previous, actual, source. Deriv's calendar was tried as a second source, but Deriv's current API
    doesn't offer it and its old API refuses connections (checked 24 Nov 2026), so it isn't called."""
    return forexfactory_calendar()


_cal_fail = {"t": 0.0}
CAL_RETRY = 600          # after a failed download, wait 10 minutes before trying again
CAL_FRESH = 1800         # a saved copy younger than this is used without downloading (restarts were refused: 429)


def _parse_calendar(rows) -> list[dict]:
    out = []
    for r in rows or []:
        try:
            ts = datetime.fromisoformat(r["date"]).timestamp()
        except Exception:
            continue
        out.append({"time": ts, "currency": r.get("country", "").upper(), "impact": r.get("impact", ""),
                    "title": r.get("title", ""), "forecast": r.get("forecast", ""),
                    "previous": r.get("previous", ""), "actual": r.get("actual", ""), "source": "forexfactory"})
    return sorted(out, key=lambda e: e["time"])


def forexfactory_calendar() -> list[dict]:
    """This week's events. A good download is cached 30 minutes and also kept in the database; if a download
    fails (the feed limits how often it can be fetched), the last good copy is used and the next try waits
    10 minutes - before, every analysis retried at once and the calendar (and the news blackout) went empty."""
    from .. import db

    def load():
        try:   # just restarted (a deploy)? the copy saved minutes ago is as good as a new download
            last = db.kv_get("calendar_last") or {}
            if last.get("events") and time.time() - float(last.get("at") or 0) < CAL_FRESH:
                return last["events"]
        except Exception:
            pass
        if time.time() - _cal_fail["t"] < CAL_RETRY:
            raise RuntimeError("waiting after a failed calendar download")
        try:
            rows = get_json(config.CALENDAR_URL, headers={"Accept": "application/json",
                                                          "User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/131 Mobile Safari/537.36"})
            out = _parse_calendar(rows)
            if not out:
                raise ValueError("calendar feed was empty")
        except Exception as e:
            _cal_fail["t"] = time.time()
            log.warning("calendar download failed: %s", str(e)[:200])
            raise
        try:
            db.kv_set("calendar_last", {"at": time.time(), "events": out})
        except Exception as e:
            log.warning("calendar: could not keep a copy: %s", str(e)[:200])
        log.info("calendar loaded: %d events", len(out))
        return out

    try:
        return cached("calendar", 1800, load)
    except Exception:
        try:
            last = db.kv_get("calendar_last") or {}
        except Exception:
            last = {}
        return last.get("events") or []
