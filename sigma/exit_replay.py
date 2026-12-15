"""Exit-rule replay (Dec 2026 review): re-runs Sigma's closed paper trades on real 5-minute candles under
different exit rules, to test - on the actual price path, not an estimate - whether an earlier breakeven stop,
a nearer target or a partial close would have done better than today's rule (target 2R, stop to entry at +1R).

Runs once in the background (it downloads up to ~17 days of M5 candles per market) and stores the result in
kv 'exit_replay'. Conservative like the paper engine: if a candle touches both the stop and the target, the stop
counts; the stop only moves to entry from the candle AFTER the trigger closes."""
from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict

import numpy as np

from . import db

log = logging.getLogger("sigma.exit_replay")
KEY = "exit_replay"
VERSION = 1

# name -> (target in R, breakeven trigger in R or None)
RULES = {
    "now: target 2R, stop to entry at +1R": (2.0, 1.0),
    "target 2R, stop to entry at +0.75R": (2.0, 0.75),
    "target 2R, stop to entry at +0.5R": (2.0, 0.5),
    "target 2R, no breakeven move": (2.0, None),
    "target 1.5R, stop to entry at +1R": (1.5, 1.0),
    "target 1.5R, stop to entry at +0.75R": (1.5, 0.75),
    "target 1R, no breakeven move": (1.0, None),
}
PARTIAL = "half closed at +1R, stop to entry, rest to 2R"


def walk(d: int, entry: float, risk: float, tp_r: float, be_r: float | None, hi: np.ndarray, lo: np.ndarray,
         cl: np.ndarray, cost_r: float) -> float:
    """R of one trade on these bars (already cut from the fill to the expiry)."""
    stop = -1.0
    best = 0.0
    for i in range(len(hi)):
        fav = ((hi[i] - entry) if d > 0 else (entry - lo[i])) / risk
        adv = ((entry - lo[i]) if d > 0 else (hi[i] - entry)) / risk
        if -adv <= stop:                       # stop first (conservative)
            return stop - cost_r
        if fav >= tp_r:
            return tp_r - cost_r
        best = max(best, fav)
        if be_r is not None and stop < 0 and best >= be_r:
            stop = 0.0                         # active from the next candle
    if not len(cl):
        return 0.0
    return d * (cl[-1] - entry) / risk - cost_r      # expired


def run(days: int = 18, progress=None) -> dict:
    from .data import market
    from .engine import cost_in_price
    from .symbols import resolve
    since = time.time() - days * 86400
    trades = db.q("SELECT symbol, timeframe, direction, entry, sl, tp, opened_at, expires_at, closed_at, r_multiple, status "
                  "FROM trades WHERE origin='robot' AND user_id IS NULL AND status IN ('won','lost','breakeven','expired') "
                  "AND r_multiple IS NOT NULL AND opened_at >= ?", (since,))
    by_sym: dict = defaultdict(list)
    for t in trades:
        by_sym[t["symbol"]].append(t)
    res: dict = defaultdict(list)
    actual: list = []
    by_tf: dict = defaultdict(lambda: defaultdict(list))
    skipped, done_syms = 0, 0
    for sym, ts in sorted(by_sym.items(), key=lambda kv: -len(kv[1])):
        try:
            df = market.history(sym, "M5", 5000)
            inst = resolve(sym)
        except Exception as e:
            log.info("exit replay: no M5 history for %s: %s", sym, e)
            skipped += len(ts)
            continue
        t_idx = np.array([x.timestamp() for x in df.index])
        hi, lo, cl = (df[c].to_numpy(dtype=float) for c in ("high", "low", "close"))
        for t in ts:
            risk = abs(t["entry"] - t["sl"])
            if risk <= 0 or t["opened_at"] < t_idx[0]:
                skipped += 1
                continue
            a = int(np.searchsorted(t_idx, t["opened_at"] - 300, side="right"))   # the candle in which it filled
            b = int(np.searchsorted(t_idx, t["expires_at"], side="left"))
            if b <= a:
                skipped += 1
                continue
            cost_r = cost_in_price(inst, t["entry"]) / risk
            d = t["direction"]
            for name, (tp_r, be_r) in RULES.items():
                r = walk(d, t["entry"], risk, tp_r, be_r, hi[a:b], lo[a:b], cl[a:b], cost_r)
                res[name].append(r)
                by_tf[t["timeframe"]][name].append(r)
            half1 = walk(d, t["entry"], risk, 1.0, None, hi[a:b], lo[a:b], cl[a:b], cost_r)
            half2 = walk(d, t["entry"], risk, 2.0, 1.0, hi[a:b], lo[a:b], cl[a:b], cost_r)
            res[PARTIAL].append(0.5 * half1 + 0.5 * half2)
            by_tf[t["timeframe"]][PARTIAL].append(0.5 * half1 + 0.5 * half2)
            actual.append(t["r_multiple"])
        done_syms += 1
        if progress:
            progress(done_syms, len(by_sym))
        del df, hi, lo, cl, t_idx
        time.sleep(1.0)                        # be gentle with the data providers

    def summary(rs):
        a = np.array(rs, dtype=float)
        if not len(a):
            return None
        pos, neg = a[a > 0].sum(), -a[a < 0].sum()
        return {"n": int(len(a)), "avg_r": round(float(a.mean()), 4), "win_rate": round(float((a > 0.05).mean()), 4),
                "total_r": round(float(a.sum()), 1), "profit_factor": round(float(pos / neg), 3) if neg else None}
    out = {"version": VERSION, "finished_at": time.time(), "days": days, "replayed": len(actual), "skipped": skipped,
           "recorded_result": summary(actual), "rules": {k: summary(v) for k, v in res.items()},
           "by_timeframe": {tf: {k: summary(v) for k, v in rr.items()} for tf, rr in by_tf.items()}}
    return out


_running = threading.Lock()


def start_once(force: bool = False) -> bool:
    """Runs the replay in a background thread, once per VERSION (or again when forced)."""
    st = db.kv_get(KEY) or {}
    if not force and st.get("version") == VERSION and st.get("status") in ("done", "running"):
        if st.get("status") == "running" and time.time() - st.get("started_at", 0) > 6 * 3600:
            pass                                # a run that died with a restart: go again
        else:
            return False
    if not _running.acquire(blocking=False):
        return False

    def job():
        try:
            db.kv_set(KEY, {"version": VERSION, "status": "running", "started_at": time.time()})
            out = run(progress=lambda i, n: db.kv_set(KEY, {"version": VERSION, "status": "running",
                                                             "started_at": st.get("started_at") or time.time(),
                                                             "progress": f"{i}/{n} markets"}))
            db.kv_set(KEY, {**out, "status": "done"})
            log.info("exit replay finished: %d trades replayed", out["replayed"])
        except Exception as e:
            log.warning("exit replay failed: %s", e)
            db.kv_set(KEY, {"version": VERSION, "status": "failed", "error": str(e)[:300], "at": time.time()})
        finally:
            _running.release()
    threading.Thread(target=job, name="exit-replay", daemon=True).start()
    return True
