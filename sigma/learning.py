"""Self-learning layer.

1. Outcome model - a regularised logistic regression that predicts P(win)
   for a trade from the component scores (aligned with the trade direction),
   with separate effects in trending and ranging regimes. It starts from
   prior weights (classic technical-analysis beliefs) and is refitted on
   every resolved paper trade, so components that keep failing lose weight
   and ones that keep working gain it.
2. Setup statistics - win rate and expectancy per (symbol, timeframe,
   regime, direction) with Bayesian shrinkage; setups that keep losing
   are switched off automatically.
3. Calibration - predicted vs realised win rate, so the shown confidence
   is honest.
"""
from __future__ import annotations

import math
import time
from collections import defaultdict

import numpy as np

from . import config, db

BASE = ["trend", "htf_trend", "momentum", "structure", "mean_reversion",
        "levels", "pattern", "divergence", "fundamental", "news", "crowd"]
# Two combined readings, from 14,000 paper trades (Nov-Dec 2026): trading WITH the higher timeframe on a
# pullback of the entry timeframe was the one setup that held up; chasing the entry timeframe AGAINST the
# higher one lost in every week.
COMBOS = ["pullback", "chase"]
FEATURES = BASE + COMBOS

# Starting beliefs = what held in every period of that study (the rest start neutral and must earn a weight).
# The old prior (trend 0.6, structure 0.5, momentum 0.4...) was wrong: entry-timeframe trend and structure
# predicted LOSSES out of sample.
PRIOR_BASE = {"trend": -0.15, "htf_trend": 0.35, "momentum": 0.0, "structure": -0.1,
              "mean_reversion": 0.0, "levels": 0.0, "pattern": 0.0, "divergence": 0.0,
              "fundamental": 0.0, "news": 0.0, "crowd": 0.0}
PRIOR_COMBO = {"pullback": 0.4, "chase": -0.5}
PRIOR_REGIME: dict = {}    # regime-specific weights were noise out of sample - removed
# Learning speed. 10 let a single week rewrite the model, and week-to-week patterns reversed. In a walk-forward
# test on 14,000 paper trades, 1000 kept the model predictive on every unseen week while still letting a factor
# that keeps working earn about half its true weight within ~30,000 trades.
PRIOR_STRENGTH = 1000.0
LIVE_WEIGHT = 1.0          # live paper trades count fully
BACKTEST_WEIGHT = 0.1      # backtest trades overlap heavily, so each counts for less
CHASE_VETO = 0.6           # block a trade when the entry-timeframe trend is this strong WITH it while the higher one is against


def combos(s: dict) -> dict:
    """s: direction-aligned scores (+ = with the trade)."""
    htf, tr = s.get("htf_trend", 0.0), s.get("trend", 0.0)
    return {"pullback": max(htf, 0.0) * (1.0 if tr <= 0 else 0.0),
            "chase": max(tr, 0.0) * (1.0 if htf < 0 else 0.0)}


def is_pullback(components: dict, direction: int) -> bool:
    """With the higher timeframe (>= 0.3) while the entry timeframe has pulled back (trend <= 0)."""
    return float(components.get("htf_trend", 0) or 0) * direction >= 0.3 and float(components.get("trend", 0) or 0) * direction <= 0


def is_chase(components: dict, direction: int) -> bool:
    return float(components.get("trend", 0) or 0) * direction >= CHASE_VETO and float(components.get("htf_trend", 0) or 0) * direction <= -0.3


def breakeven_prob(reward_r: float = None) -> float:
    r = reward_r or config.REWARD_R
    return 1.0 / (1.0 + r)


def prior_theta() -> np.ndarray:
    th = np.zeros(len(FEATURES))
    for i, f in enumerate(FEATURES):
        th[i] = PRIOR_BASE.get(f, PRIOR_COMBO.get(f, PRIOR_REGIME.get(f, 0.0)))
    return th


def prior_bias() -> float:
    p = breakeven_prob()
    return math.log(p / (1 - p))


def featurize(components: dict, regime: str, direction: int) -> np.ndarray:
    s = {b: float(components.get(b, 0.0) or 0.0) * direction for b in BASE}
    c = combos(s)
    return np.array([s[b] for b in BASE] + [c[k] for k in COMBOS])


def sigmoid(z):
    return 1.0 / (1.0 + np.exp(-np.clip(z, -30, 30)))


class Model:
    def __init__(self, theta=None, bias=None, meta=None):
        self.theta = np.array(theta) if theta is not None else prior_theta()
        self.bias = prior_bias() if bias is None else float(bias)
        self.meta = meta or {"n_live": 0, "n_backtest": 0, "fitted_at": None,
                             "avg_win_r": config.REWARD_R * 0.95, "avg_loss_r": -1.0,
                             "calib": calib_prior()}
        self.meta.setdefault("calib", calib_prior())

    # ---------------------------------------------------------------- use --
    def prob(self, components: dict, regime: str, direction: int) -> float:
        return float(sigmoid(self.bias + self.theta @ featurize(components, regime, direction)))

    def calibrate(self, p: float) -> float:
        """Platt scaling learned from the model's own out-of-sample record:
        if past 70% calls only won 50% of the time, today's 70% becomes ~50%."""
        a, c = self.meta.get("calib") or calib_prior()
        c = min(c, CALIB_SLOPE_MAX)
        p = min(max(p, 1e-6), 1 - 1e-6)
        q = float(sigmoid(a + c * math.log(p / (1 - p))))
        # no single trade setup is anywhere near certain: keep estimates inside a believable range
        return min(max(q, P_FLOOR), P_CEIL)

    def expectancy(self, p: float) -> float:
        return p * self.meta["avg_win_r"] + (1 - p) * self.meta["avg_loss_r"]

    def weights(self) -> dict:
        return {f: round(float(w), 4) for f, w in zip(FEATURES, self.theta)}

    # ---------------------------------------------------------------- fit --
    def fit(self, X: np.ndarray, y: np.ndarray, w: np.ndarray, iters: int = 400, lr: float = 0.5) -> None:
        if len(y) == 0:
            return
        th0, b0 = prior_theta(), prior_bias()
        th, b = th0.copy(), b0                   # always from the prior: a refit never builds on an old fit's drift
        W = w.sum()
        lam = PRIOR_STRENGTH / max(W, 1.0)
        lr = min(lr, 0.9 / (2 * lam + 1.0))     # keep gradient steps stable when the prior is much heavier than the data
        iters = int(iters * max(1.0, 0.5 / lr))
        for _ in range(iters):
            p = sigmoid(b + X @ th)
            g = (p - y) * w
            grad_th = X.T @ g / W + 2 * lam * (th - th0)
            grad_b = g.sum() / W + 2 * lam * (b - b0) * 0.1
            th -= lr * grad_th
            b -= lr * grad_b
        self.theta, self.bias = th, b

    def to_json(self) -> dict:
        return {"theta": self.theta.tolist(), "bias": self.bias, "meta": self.meta, "features": FEATURES}

    @classmethod
    def from_json(cls, js: dict | None) -> "Model":
        if not js:
            return cls()
        if js.get("features") == FEATURES and (js.get("meta") or {}).get("version") == MODEL_VERSION:
            return cls(js["theta"], js["bias"], js["meta"])
        return cls()             # an older model design: start from the prior until the next refit


_model: Model | None = None


def model() -> Model:
    global _model
    if _model is None:
        _model = Model.from_json(db.kv_get("model"))
    return _model


def reset_model() -> None:
    global _model
    _model = Model()
    db.kv_set("model", _model.to_json())


# --------------------------------------------------------------- dataset ---
_TRAIN_COLS = ("SELECT t.id, t.direction, t.r_multiple, t.source, t.closed_at, t.opened_at, t.symbol, t.timeframe, "
               "a.components, a.regime FROM trades t JOIN analyses a ON a.id = t.analysis_id "
               "WHERE t.status NOT IN ('open','closed') AND t.r_multiple IS NOT NULL AND t.origin = 'robot'")
# Closed trades never change, so the full history is downloaded once per server start and after that only the
# trades closed since the last refit (Supabase egress: each full download was ~5 MB).
_train_cache: dict = {"rows": {}, "upto": 0.0}


def training_rows(before: float | None = None) -> list[dict]:
    if before is not None:                         # backtests ask for a cut-off: plain query, no cache
        return [db.decode(r) for r in db.q(_TRAIN_COLS + " AND t.closed_at < ?", (before,))]
    c = _train_cache
    if c.get("db") != db._target:                  # another database: start over
        c.update(rows={}, upto=0.0, db=db._target)
    if c["rows"]:
        new = db.q(_TRAIN_COLS + " AND t.closed_at >= ?", (c["upto"] - 3600,))   # an hour of overlap: late writes
    else:
        new = db.q(_TRAIN_COLS)
    for r in new:
        c["rows"][r["id"]] = db.decode(r)
        c["upto"] = max(c["upto"], float(r.get("closed_at") or 0))
    return list(c["rows"].values())


DEDUPE_HOURS = 4


def dedupe_weights(rows: list[dict]) -> np.ndarray:
    """The scanner re-reads the same market every candle, so one move often produces many near-identical trades.
    Each cluster (same market, timeframe, side, 4-hour window and rounded readings) counts as ONE trade, so a
    single busy move can't outvote everything else."""
    def key(r):
        comps = r.get("components") or {}
        return (r.get("symbol"), r.get("timeframe"), r.get("direction"), int((r.get("opened_at") or r.get("closed_at") or 0) // (DEDUPE_HOURS * 3600)),
                tuple(round(float(comps.get(b, 0) or 0), 1) for b in BASE))
    keys = [key(r) for r in rows]
    count: dict = defaultdict(int)
    for k in keys:
        count[k] += 1
    return np.array([1.0 / count[k] for k in keys])


MODEL_VERSION = 2      # 2: stable factors + combos, slow learning, de-duplicated trades, out-of-sample calibration
CALIB_HOLDOUT = 0.3    # the newest 30% of trades judge the calibration; the model behind it never saw them


def refit(before: float | None = None, source_filter: str | None = None,
          extra_rows: list[dict] | None = None, use_db: bool = True) -> Model:
    rows = training_rows(before) if use_db else []
    rows += extra_rows or []
    if source_filter:
        rows = [r for r in rows if r["source"] == source_filter]
    m = Model()
    if rows:
        rows = sorted(rows, key=lambda r: r.get("closed_at") or 0)
        X = np.array([featurize(r["components"], r["regime"], r["direction"]) for r in rows])
        y = np.array([1.0 if r["r_multiple"] > 0 else 0.0 for r in rows])
        w = np.array([LIVE_WEIGHT if r["source"] == "live" else BACKTEST_WEIGHT for r in rows]) * dedupe_weights(rows)
        m.fit(X, y, w)
        wins = [r["r_multiple"] for r in rows if r["r_multiple"] > 0]
        losses = [r["r_multiple"] for r in rows if r["r_multiple"] <= 0]
        k = 20  # shrink average win/loss toward defaults until there is enough data
        m.meta["avg_win_r"] = (sum(wins) + k * config.REWARD_R * 0.95) / (len(wins) + k)
        m.meta["avg_loss_r"] = (sum(losses) + k * -1.0) / (len(losses) + k)
        # Honest calibration: fit a model on the OLDER trades only, score the newer ones it never saw, and
        # learn from those how far its probabilities can be trusted. (It used to reuse the probabilities that
        # older models had stored - they ranked trades backwards, the slope hit 0 and every trade became 27%.)
        cut = int(len(rows) * (1 - CALIB_HOLDOUT))
        if cut >= 30 and len(rows) - cut >= 30:
            early = Model()
            early.fit(X[:cut], y[:cut], w[:cut])
            scores = [early.prob(r["components"], r["regime"], r["direction"]) for r in rows[cut:]]
            m.meta["calib"] = fit_calibration(scores, y[cut:], w[cut:])
            m.meta["calib_n"] = len(rows) - cut
        else:
            m.meta["calib"] = calib_prior()
        m.meta["n_live"] = sum(1 for r in rows if r["source"] == "live")
        m.meta["n_backtest"] = sum(1 for r in rows if r["source"] == "backtest")
        m.meta["n_effective"] = round(float(w.sum()), 1)
    m.meta["fitted_at"] = time.time()
    m.meta["version"] = MODEL_VERSION
    return m


CALIB_PRIOR = 30.0   # calibration needs evidence to move away from its prior
CALIB_SLOPE0 = 0.6   # start sceptical: assume only 60% of the model's claimed edge is real
CALIB_SLOPE_MAX = 1.5  # a refit on a small or lopsided sample must not stretch odds to 0% / 100%
P_FLOOR, P_CEIL = 0.05, 0.85


def calib_prior() -> list[float]:
    """Shrinks the model's log-odds toward break-even (not toward 50%)."""
    return [prior_bias() * (1 - CALIB_SLOPE0), CALIB_SLOPE0]


def fit_calibration(raw_probs, y, w, iters: int = 500, lr: float = 0.5) -> list[float]:
    idx = [i for i, p in enumerate(raw_probs) if p is not None]
    a0, c0 = calib_prior()
    if len(idx) < 30:
        return [a0, c0]
    p = np.clip(np.array([raw_probs[i] for i in idx], dtype=float), 1e-6, 1 - 1e-6)
    z = np.log(p / (1 - p))
    yy, ww = np.asarray(y)[idx], np.asarray(w)[idx]
    W = ww.sum()
    lam = CALIB_PRIOR / max(W, 1.0)
    a, c = a0, c0
    for _ in range(iters):
        q = sigmoid(a + c * z)
        g = (q - yy) * ww
        ga = g.sum() / W + 2 * lam * (a - a0)
        gc = (g * z).sum() / W + 2 * lam * (c - c0)
        a -= lr * ga
        c -= lr * gc
    c = min(max(c, 0.0), CALIB_SLOPE_MAX)  # never invert the model's ranking, never stretch it wildly
    return [float(a), float(c)]


REFIT_EVERY = 6 * 3600    # retrain at most this often (it downloads every closed trade: ~5 MB each time)
_last_refit = {"t": 0.0}


def maybe_refit() -> Model | None:
    """Called when paper trades close. Learning is deliberately slow (a few hundred new trades barely move it),
    so retraining after EVERY close only cost Supabase egress - 1,700 full downloads put the account over quota."""
    if time.time() - _last_refit["t"] < REFIT_EVERY:
        return None
    try:
        saved = (db.kv_get("model") or {}).get("meta", {}).get("fitted_at") or 0
        if time.time() - float(saved) < REFIT_EVERY and _last_refit["t"] == 0:
            _last_refit["t"] = float(saved)          # just restarted: the saved model is recent enough
            return None
    except Exception:
        pass
    return refit_and_save()


def refit_and_save() -> Model:
    global _model
    _last_refit["t"] = time.time()
    _model = refit()
    db.kv_set("model", _model.to_json())
    history = db.kv_get("weight_history", [])
    history.append({"t": time.time(), "n": _model.meta["n_live"] + _model.meta["n_backtest"],
                    "weights": {b: _model.weights()[b] for b in BASE}})
    db.kv_set("weight_history", history[-200:])
    return _model


# ----------------------------------------------------------- setup stats ---
def shrunk_expectancy(sum_r: float, n: int, k: float = 10.0, prior: float = 0.0) -> float:
    return (sum_r + k * prior) / (n + k)


def setup_stats(signals_only: bool = True) -> dict[str, dict]:
    sql = ("SELECT t.setup_key, t.r_multiple, t.source FROM trades t "
           "JOIN analyses a ON a.id = t.analysis_id WHERE t.status NOT IN ('open','closed') AND t.r_multiple IS NOT NULL AND t.origin = 'robot'")
    if signals_only:
        sql += " AND a.is_signal = 1"
    agg: dict[str, dict] = defaultdict(lambda: {"n": 0, "wins": 0, "sum_r": 0.0})
    for r in db.q(sql):
        a = agg[r["setup_key"]]
        a["n"] += 1
        a["wins"] += r["r_multiple"] > 0
        a["sum_r"] += r["r_multiple"]
    out = {}
    for k, a in agg.items():
        n = a["n"]
        out[k] = {**a, "win_rate": a["wins"] / n, "expectancy": a["sum_r"] / n,
                  "shrunk_expectancy": shrunk_expectancy(a["sum_r"], n),
                  # Beta(1,1) posterior mean for win rate
                  "win_rate_post": (a["wins"] + 1) / (n + 2)}
    return out


def gated(setup_key: str, stats: dict | None = None) -> dict | None:
    s = (stats if stats is not None else setup_stats()).get(setup_key)
    if s and s["n"] >= config.GATE_MIN_TRADES and s["shrunk_expectancy"] < config.GATE_MAX_EXPECTANCY:
        return s
    return None


def calibration(source: str | None = None, bins: int = 10) -> list[dict]:
    sql = ("SELECT a.probability p, t.r_multiple r FROM trades t JOIN analyses a ON a.id=t.analysis_id "
           "WHERE t.status NOT IN ('open','closed') AND t.r_multiple IS NOT NULL AND t.origin='robot'")
    params = []
    if source:
        sql += " AND t.source=?"
        params.append(source)
    rows = db.q(sql, params)
    out = []
    for i in range(bins):
        lo, hi = i / bins, (i + 1) / bins
        sel = [r for r in rows if lo <= (r["p"] or 0) < hi or (i == bins - 1 and r["p"] == 1)]
        if sel:
            out.append({"bin": f"{lo:.1f}-{hi:.1f}", "n": len(sel),
                        "predicted": sum(r["p"] for r in sel) / len(sel),
                        "actual": sum(1 for r in sel if r["r"] > 0) / len(sel)})
    return out


def performance(source: str | None = "live", signals_only: bool = True, symbol: str | None = None,
                timeframe: str | None = None, origin: str = "robot") -> dict:
    sql = ("SELECT t.*, a.probability FROM trades t JOIN analyses a ON a.id=t.analysis_id "
           "WHERE t.status NOT IN ('open','closed') AND t.r_multiple IS NOT NULL AND t.origin=?")
    params: list = [origin]
    if origin == "user":
        signals_only = False
    for col, val in (("t.source", source), ("t.symbol", symbol), ("t.timeframe", timeframe)):
        if val:
            sql += f" AND {col}=?"
            params.append(val)
    if signals_only:
        sql += " AND a.is_signal=1"
    rows = db.q(sql + " ORDER BY t.closed_at", params)
    return summarize([r["r_multiple"] for r in rows]) | {
        "open": db.q1("SELECT COUNT(*) n FROM trades WHERE status IN ('open','pending') AND origin=?" +
                      (" AND source=?" if source else ""), [origin] + ([source] if source else []))["n"]}


def summarize(rs: list[float]) -> dict:
    n = len(rs)
    if n == 0:
        return {"trades": 0, "win_rate": None, "expectancy_r": None, "total_r": 0.0,
                "profit_factor": None, "max_drawdown_r": 0.0}
    wins = [r for r in rs if r > 0]
    losses = [r for r in rs if r <= 0]
    eq, peak, dd = 0.0, 0.0, 0.0
    for r in rs:
        eq += r
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    gl = -sum(losses)
    return {"trades": n, "win_rate": len(wins) / n, "expectancy_r": sum(rs) / n, "total_r": sum(rs),
            "profit_factor": (sum(wins) / gl) if gl > 0 else None, "max_drawdown_r": dd,
            "avg_win_r": (sum(wins) / len(wins)) if wins else None,
            "avg_loss_r": (sum(losses) / len(losses)) if losses else None}


def insights(limit: int = 8) -> list[str]:
    """Plain-language findings the chat can quote."""
    m = model()
    out = []
    w = m.weights()
    p = dict(zip(FEATURES, prior_theta()))
    moved = sorted(BASE, key=lambda b: -abs(w[b] - p[b]))
    for b in moved[:3]:
        if abs(w[b] - p[b]) > 0.05:
            out.append(f"'{b}' weight moved {p[b]:+.2f} -> {w[b]:+.2f} from results "
                       f"({'more' if w[b] > p[b] else 'less'} predictive than assumed).")
    stats = setup_stats()
    for k, s in sorted(stats.items(), key=lambda kv: kv[1]["shrunk_expectancy"]):
        if s["n"] >= 8:
            out.append(f"Setup {k}: {s['n']} signals, win {s['win_rate']:.0%}, "
                       f"expectancy {s['expectancy']:+.2f}R"
                       + (" - SWITCHED OFF" if gated(k, stats) else ""))
        if len(out) >= limit:
            break
    return out


def direction_balance(source: str = "live", last: int = 200) -> dict:
    """Long vs short signals and how each side performed. A big imbalance is only a problem
    if markets were not actually trending that way - so the trend of the analysed markets is shown too."""
    rows = db.q("SELECT a.direction, a.components, t.r_multiple FROM analyses a LEFT JOIN trades t "
                "ON t.analysis_id=a.id AND t.origin='robot' WHERE a.source=? AND a.is_signal=1 "
                "ORDER BY a.created_at DESC LIMIT ?", (source, last))
    out = {}
    for side, d in (("long", 1), ("short", -1)):
        rs = [r["r_multiple"] for r in rows if r["direction"] == d and r["r_multiple"] is not None]
        out[side] = {"signals": sum(1 for r in rows if r["direction"] == d), **summarize(rs)}
    n = len(rows)
    trend = [db.decode(r)["components"].get("htf_trend", 0) for r in rows]
    out["long_share"] = (out["long"]["signals"] / n) if n else None
    out["markets_trending_up_share"] = (sum(1 for t in trend if t > 0) / n) if n else None
    out["note"] = ("Balanced." if not n or 0.3 <= out["long_share"] <= 0.7 else
                   "One-sided signals. Compare with markets_trending_up_share: if markets were trending the same "
                   "way, this is the market, not a bias.")
    return out


# ----------------------------------------------------------- pullback trial ---
# The pullback rule (with the higher timeframe, on an entry-timeframe pullback) earned +0.10R a trade over 2,086
# paper trades, but lost slightly in 2 of 4 weeks. Until it proves itself on NEW trades it runs as a trial: setups
# that would qualify are paper-traded and tracked with this label, but are not published as signals.
TRIAL_NOTE = "trial: pullback rule - tracked on paper until it proves itself, not published as a signal yet"
TRIAL_KEY = "trial_pullback"
TRIAL_MIN_TRADES = 200       # closed trial trades needed before it can be promoted
TRIAL_MIN_AVG_R = 0.05       # and at least this average result
TRIAL_WEEKS_POSITIVE = 2     # and positive in at least this many of the last 3 weeks
_trial_cache = {"t": 0.0, "v": None}


def trial_state() -> dict:
    st = db.kv_get(TRIAL_KEY)
    if not st:
        st = {"started_at": time.time(), "promoted_at": None}
        db.kv_set(TRIAL_KEY, st)
    return st


def trial_promoted() -> bool:
    if time.time() - _trial_cache["t"] > 60:
        try:
            _trial_cache["v"] = bool(trial_state().get("promoted_at"))
        except Exception:
            _trial_cache["v"] = False
        _trial_cache["t"] = time.time()
    return bool(_trial_cache["v"])


def trial_stats(now: float | None = None) -> dict:
    """Results of the setups held back by the trial (their paper trades), overall and per week."""
    now = now or time.time()
    st = trial_state()
    rows = db.q("SELECT t.r_multiple r, t.closed_at FROM trades t JOIN analyses a ON a.id = t.analysis_id "
                "WHERE a.blocked_reason = ? AND t.origin = 'robot' AND t.status NOT IN ('open','pending','closed','missed','cancelled') "
                "AND t.r_multiple IS NOT NULL AND t.closed_at >= ?", (TRIAL_NOTE, st["started_at"]))
    rs = [float(r["r"]) for r in rows]
    weeks = []
    for k in (3, 2, 1):
        lo, hi = now - k * 7 * 86400, now - (k - 1) * 7 * 86400
        wr = [float(r["r"]) for r in rows if lo <= (r["closed_at"] or 0) < hi]
        weeks.append({"n": len(wr), "avg_r": round(sum(wr) / len(wr), 3) if wr else None})
    n = len(rs)
    avg = sum(rs) / n if n else None
    pos_weeks = sum(1 for w in weeks if w["n"] >= 20 and (w["avg_r"] or 0) > 0)
    ready = n >= TRIAL_MIN_TRADES and avg is not None and avg >= TRIAL_MIN_AVG_R and pos_weeks >= TRIAL_WEEKS_POSITIVE
    return {"started_at": st["started_at"], "promoted_at": st.get("promoted_at"), "trades": n,
            "win_rate": round(sum(1 for r in rs if r > 0) / n, 3) if n else None,
            "avg_r": round(avg, 3) if avg is not None else None, "weeks": weeks, "positive_weeks": pos_weeks,
            "ready": ready, "needs": {"trades": TRIAL_MIN_TRADES, "avg_r": TRIAL_MIN_AVG_R, "positive_weeks": TRIAL_WEEKS_POSITIVE}}


def trial_check() -> dict | None:
    """Promotes the pullback rule once it has passed (called by the scheduler). Returns the stats on promotion."""
    st = trial_state()
    if st.get("promoted_at"):
        return None
    s = trial_stats()
    if not s["ready"]:
        return None
    st["promoted_at"] = time.time()
    db.kv_set(TRIAL_KEY, st)
    _trial_cache["t"] = 0
    try:
        from . import push
        push.notify("Sigma: the pullback rule passed its trial",
                    f"{s['trades']} trial trades averaged {s['avg_r']:+.2f}R. Pullback setups are now published as signals.",
                    "/app/#admin", kind="signals")
    except Exception:
        pass
    return s


# ----------------------------------------------------------- test factors ---
# New readings (Ichimoku, VWAP, volume) are measured on every analysis but have NO weight. This tracks how trades
# did when each one clearly agreed vs disagreed with the trade, week by week. A factor earns a place in the model
# only if it helps in most weeks (the Dec 2026 review: most factors that looked good overall flipped week to week).
FACTOR_TRIAL_MIN = 100      # trades needed on each side, per week, to read that week


def factor_trial(weeks: int = 4, now: float | None = None) -> dict:
    now = now or time.time()
    since = now - weeks * 7 * 86400
    rows = db.q("SELECT t.direction, t.r_multiple, t.closed_at, a.test_factors FROM trades t JOIN analyses a ON a.id = t.analysis_id "
                "WHERE t.origin = 'robot' AND t.user_id IS NULL AND t.status IN ('won','lost','breakeven','expired') "
                "AND t.r_multiple IS NOT NULL AND a.test_factors IS NOT NULL AND t.closed_at >= ?", (since,))
    from .analysis.technical import TEST_FACTORS
    out = {}
    for f in TEST_FACTORS:
        wk = []
        for k in range(weeks, 0, -1):
            lo, hi = now - k * 7 * 86400, now - (k - 1) * 7 * 86400
            agree, against, measured = [], [], 0
            for r in rows:
                if not (lo <= (r["closed_at"] or 0) < hi):
                    continue
                tf = r["test_factors"]
                if isinstance(tf, str):
                    try:
                        import json as _j
                        tf = _j.loads(tf)
                    except Exception:
                        tf = {}
                v = (tf or {}).get(f)
                if v is None:
                    continue
                measured += 1
                v = float(v) * r["direction"]
                if v >= 0.3:
                    agree.append(float(r["r_multiple"]))
                elif v <= -0.3:
                    against.append(float(r["r_multiple"]))
            ok = len(agree) >= FACTOR_TRIAL_MIN and len(against) >= FACTOR_TRIAL_MIN
            wk.append({"measured": measured, "agree_n": len(agree), "against_n": len(against),
                       "edge_r": round(sum(agree) / len(agree) - sum(against) / len(against), 3) if ok else None})
        readable = [w for w in wk if w["edge_r"] is not None]
        helps = sum(1 for w in readable if w["edge_r"] > 0.05)
        verdict = ("not enough trades yet" if len(readable) < 3 else
                   "helps in most weeks - worth adding" if helps >= 3 and helps >= len(readable) - 1 else
                   "mixed - keep watching" if helps >= 2 else "does not help")
        out[f] = {"weeks": wk, "verdict": verdict}
    return out
