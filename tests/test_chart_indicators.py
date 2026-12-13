"""The chart's new indicators (static/indicators.js), checked against independent Python versions."""
import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parents[1] / "sigma" / "static" / "indicators.js"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def bars(n=300, step=3600, seed=3, vol=False):
    r, p, out, t0 = random.Random(seed), 1.1, [], 1_767_225_600      # 2026-01-01 00:00 UTC
    for i in range(n):
        o = p; c = o + r.uniform(-0.002, 0.002); h = max(o, c) + r.uniform(0, 0.001); lo = min(o, c) - r.uniform(0, 0.001)
        out.append({"time": t0 + i * step, "open": o, "high": h, "low": lo, "close": c, "volume": r.uniform(1, 9) if vol else 0})
        p = c
    return out


def js(expr, data):
    code = f"const I=require({json.dumps(str(JS))});const B={json.dumps(data)};process.stdout.write(JSON.stringify({expr}))"
    return json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)


def rma(xs, n):
    out, start = [None] * len(xs), next((i for i, x in enumerate(xs) if x is not None), None)
    if start is None or start + n > len(xs):
        return out
    m = sum(xs[start:start + n]) / n; out[start + n - 1] = m
    for i in range(start + n, len(xs)):
        m = (m * (n - 1) + xs[i]) / n; out[i] = m
    return out


def close(a, b):
    assert len(a) == len(b)
    for x, y in zip(a, b):
        assert x["time"] == y[0] and abs(x["value"] - y[1]) < 1e-9


def test_adx_matches_wilder():
    B = bars()
    tr = [None] + [max(B[i]["high"] - B[i]["low"], abs(B[i]["high"] - B[i - 1]["close"]), abs(B[i]["low"] - B[i - 1]["close"])) for i in range(1, len(B))]
    pdm, mdm = [None], [None]
    for i in range(1, len(B)):
        up, dn = B[i]["high"] - B[i - 1]["high"], B[i - 1]["low"] - B[i]["low"]
        pdm.append(up if up > dn and up > 0 else 0); mdm.append(dn if dn > up and dn > 0 else 0)
    s_tr, s_p, s_m = rma(tr, 14), rma(pdm, 14), rma(mdm, 14)
    pdi = [None if t is None else 100 * p / t for t, p in zip(s_tr, s_p)]
    mdi = [None if t is None else 100 * m / t for t, m in zip(s_tr, s_m)]
    dx = [None if p is None else 100 * abs(p - m) / (p + m) for p, m in zip(pdi, mdi)]
    a = rma(dx, 14)
    r = js("I.adx(B,14)", B)
    close(r["adx"], [(b["time"], v) for b, v in zip(B, a) if v is not None])
    close(r["plus"], [(b["time"], v) for b, v in zip(B, pdi) if v is not None])
    assert 0 <= min(x["value"] for x in r["adx"]) and max(x["value"] for x in r["adx"]) <= 100
    assert r["adx"][0]["time"] == B[27]["time"]                      # first ADX after 2n-1 candles, as on TradingView


def test_ichimoku_lines_and_displacement():
    B = bars(120)
    mid = lambda i, n: (max(b["high"] for b in B[i - n + 1:i + 1]) + min(b["low"] for b in B[i - n + 1:i + 1])) / 2
    r = js("I.ichimoku(B,9,26,52)", B)
    close(r["tenkan"], [(B[i]["time"], mid(i, 9)) for i in range(8, 120)])
    close(r["kijun"], [(B[i]["time"], mid(i, 26)) for i in range(25, 120)])
    step = 3600
    t = lambda k: B[k]["time"] if k < 120 else B[-1]["time"] + (k - 119) * step
    close(r["spanA"], [(t(i + 25), (mid(i, 9) + mid(i, 26)) / 2) for i in range(25, 120)])
    close(r["spanB"], [(t(i + 25), mid(i, 52)) for i in range(51, 120)])
    close(r["lagging"], [(B[i - 25]["time"], B[i]["close"]) for i in range(25, 120)])
    assert r["spanA"][-1]["time"] == B[-1]["time"] + 25 * step       # cloud runs 25 candles ahead of the last one


def test_vwap_resets_daily_and_uses_volume_when_there_is_any():
    for vol in (False, True):
        B = bars(60, step=3600, vol=vol)
        r = js("I.vwap(B)", B)
        assert r["volume"] is vol
        exp, day, pv, v = [], None, 0, 0
        for b in B:
            d = b["time"] // 86400
            if d != day:
                day, pv, v = d, 0, 0
            w = b["volume"] if vol else 1
            pv += (b["high"] + b["low"] + b["close"]) / 3 * w; v += w
            exp.append((b["time"], pv / v))
        close(r["line"], exp)
    assert r["line"][24]["value"] == pytest.approx((B[24]["high"] + B[24]["low"] + B[24]["close"]) / 3)   # new day starts fresh


def test_pivots_use_the_previous_period():
    B = bars(72, step=3600)                                           # 3 days of H1
    days = []
    for d in range(3):
        chunk = B[d * 24:(d + 1) * 24]
        days.append({"time": chunk[0]["time"], "open": chunk[0]["open"], "high": max(b["high"] for b in chunk),
                     "low": min(b["low"] for b in chunk), "close": chunk[-1]["close"]})
    r = js(f"I.pivots(B,{json.dumps(days)})", B)
    pts = [x for x in r["P"] if "value" in x]
    assert len(pts) == 48 and pts[0]["time"] == B[24]["time"]          # day 1 has no previous day
    h, l, c = days[0]["high"], days[0]["low"], days[0]["close"]
    p = (h + l + c) / 3
    assert pts[0]["value"] == pytest.approx(p)
    assert [x for x in r["R1"] if "value" in x][0]["value"] == pytest.approx(2 * p - l)
    assert [x for x in r["S3"] if "value" in x][0]["value"] == pytest.approx(l - 2 * (h - p))
    gaps = [x for x in r["P"] if "value" not in x]
    assert len(gaps) == 1 and gaps[0]["time"] == B[48]["time"] - 1    # gap where day 3 starts
    assert pts[24]["value"] == pytest.approx((days[1]["high"] + days[1]["low"] + days[1]["close"]) / 3)


def test_heikin_ashi_and_monthly():
    B = bars(10)
    r = js("I.heikinAshi(B)", B)
    o = (B[0]["open"] + B[0]["close"]) / 2
    for i, b in enumerate(B):
        c = (b["open"] + b["high"] + b["low"] + b["close"]) / 4
        if i:
            o = (r[i - 1]["open"] + r[i - 1]["close"]) / 2
        assert r[i]["open"] == pytest.approx(o) and r[i]["close"] == pytest.approx(c)
        assert r[i]["high"] == pytest.approx(max(b["high"], o, c)) and r[i]["low"] == pytest.approx(min(b["low"], o, c))
    D = bars(70, step=86400)                                          # 1 Jan - 11 Mar 2026
    m = js("I.monthly(B)", D)
    assert [x["time"] for x in m] == [1767225600, 1769904000, 1772323200]   # 1 Jan, 1 Feb, 1 Mar
    assert m[0]["high"] == pytest.approx(max(b["high"] for b in D[:31])) and m[1]["close"] == pytest.approx(D[58]["close"])
