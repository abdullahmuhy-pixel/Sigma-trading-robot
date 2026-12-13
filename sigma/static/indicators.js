// Indicator maths for the chart. Pure functions over candles [{time, open, high, low, close}] that return
// [{time, value}] points (no point while an indicator is still warming up). Runs in the browser and in Node tests.
(function (root) {
  const out = (bars, vals) => { const r = []; for (let i = 0; i < bars.length; i++) if (vals[i] != null && isFinite(vals[i])) r.push({ time: bars[i].time, value: vals[i] }); return r; };
  const closes = bars => bars.map(b => b.close);

  function sma(xs, n) {
    const r = new Array(xs.length).fill(null); let s = 0, c = 0;
    for (let i = 0; i < xs.length; i++) {
      if (xs[i] == null) { s = 0; c = 0; continue; }
      s += xs[i]; c++;
      if (c > n) { s -= xs[i - n]; c = n; }
      if (c === n) r[i] = s / n;
    }
    return r;
  }
  function ema(xs, n) {            // seeded with the simple average of the first n values
    const r = new Array(xs.length).fill(null), a = 2 / (n + 1);
    let start = xs.findIndex(x => x != null); if (start < 0) return r;
    if (start + n > xs.length) return r;
    let e = 0; for (let i = start; i < start + n; i++) e += xs[i]; e /= n; r[start + n - 1] = e;
    for (let i = start + n; i < xs.length; i++) { e = a * xs[i] + (1 - a) * e; r[i] = e; }
    return r;
  }
  function rma(xs, n) {            // Wilder's smoothing (RSI, ATR)
    const r = new Array(xs.length).fill(null);
    let start = xs.findIndex(x => x != null); if (start < 0 || start + n > xs.length) return r;
    let m = 0; for (let i = start; i < start + n; i++) m += xs[i]; m /= n; r[start + n - 1] = m;
    for (let i = start + n; i < xs.length; i++) { m = (m * (n - 1) + xs[i]) / n; r[i] = m; }
    return r;
  }
  function trueRange(bars) {
    return bars.map((b, i) => i === 0 ? b.high - b.low
      : Math.max(b.high - b.low, Math.abs(b.high - bars[i - 1].close), Math.abs(b.low - bars[i - 1].close)));
  }
  function rsi(bars, n = 14) {
    const c = closes(bars), up = [null], dn = [null];
    for (let i = 1; i < c.length; i++) { const d = c[i] - c[i - 1]; up.push(Math.max(d, 0)); dn.push(Math.max(-d, 0)); }
    const au = rma(up, n), ad = rma(dn, n);
    return out(bars, au.map((u, i) => u == null ? null : ad[i] === 0 ? 100 : 100 - 100 / (1 + u / ad[i])));
  }
  function macd(bars, f = 12, s = 26, sig = 9) {
    const c = closes(bars), ef = ema(c, f), es = ema(c, s);
    const m = c.map((_, i) => ef[i] == null || es[i] == null ? null : ef[i] - es[i]);
    const sg = ema(m, sig), h = m.map((x, i) => x == null || sg[i] == null ? null : x - sg[i]);
    return { macd: out(bars, m), signal: out(bars, sg), hist: out(bars, h) };
  }
  function bollinger(bars, n = 20, k = 2) {
    const c = closes(bars), mid = sma(c, n), up = [], lo = [];
    for (let i = 0; i < c.length; i++) {
      if (mid[i] == null) { up.push(null); lo.push(null); continue; }
      let v = 0; for (let j = i - n + 1; j <= i; j++) v += (c[j] - mid[i]) ** 2;
      const sd = Math.sqrt(v / n); up.push(mid[i] + k * sd); lo.push(mid[i] - k * sd);
    }
    return { mid: out(bars, mid), upper: out(bars, up), lower: out(bars, lo) };
  }
  function stochastic(bars, n = 14, sk = 3, sd = 3) {
    const raw = bars.map((b, i) => {
      if (i < n - 1) return null;
      let hh = -Infinity, ll = Infinity;
      for (let j = i - n + 1; j <= i; j++) { hh = Math.max(hh, bars[j].high); ll = Math.min(ll, bars[j].low); }
      return hh === ll ? 50 : 100 * (b.close - ll) / (hh - ll);
    });
    const k = sma(raw, sk), d = sma(k, sd);
    return { k: out(bars, k), d: out(bars, d) };
  }
  function atr(bars, n = 14) { return out(bars, rma(trueRange(bars), n)); }
  function donchian(bars, n = 20) {
    const up = [], lo = [];
    for (let i = 0; i < bars.length; i++) {
      if (i < n - 1) { up.push(null); lo.push(null); continue; }
      let hh = -Infinity, ll = Infinity;
      for (let j = i - n + 1; j <= i; j++) { hh = Math.max(hh, bars[j].high); ll = Math.min(ll, bars[j].low); }
      up.push(hh); lo.push(ll);
    }
    return { upper: out(bars, up), lower: out(bars, lo), mid: out(bars, up.map((u, i) => u == null ? null : (u + lo[i]) / 2)) };
  }
  function supertrend(bars, n = 10, mult = 3) {
    // TradingView's version: ATR (Wilder) bands around hl2 that only tighten while the trend lasts
    const a = rma(trueRange(bars), n), up = [], dn = [];
    const line = new Array(bars.length).fill(null), dir = new Array(bars.length).fill(null);
    for (let i = 0; i < bars.length; i++) {
      if (a[i] == null) { up.push(null); dn.push(null); continue; }
      const hl2 = (bars[i].high + bars[i].low) / 2;
      let u = hl2 + mult * a[i], l = hl2 - mult * a[i];
      const pu = up[i - 1], pl = dn[i - 1], pc = i > 0 ? bars[i - 1].close : null;
      if (pl != null && !(l > pl || pc < pl)) l = pl;
      if (pu != null && !(u < pu || pc > pu)) u = pu;
      up.push(u); dn.push(l);
      const pd = dir[i - 1];
      let d;
      if (pd == null) d = 1;
      else if (pd === -1) d = bars[i].close > pu ? 1 : -1;      // -1 = downtrend (line above price)
      else d = bars[i].close < pl ? -1 : 1;
      dir[i] = d; line[i] = d === 1 ? l : u;
    }
    const r = [];
    for (let i = 0; i < bars.length; i++) if (line[i] != null) r.push({ time: bars[i].time, value: line[i], dir: dir[i] });
    return r;
  }
  function maLine(bars, kind, n) { return out(bars, (kind === 'ema' ? ema : sma)(closes(bars), n)); }

  // VWAP, reset each UTC day. Uses real volume where the price source gives it (crypto); forex has no central
  // volume, so there each candle counts equally (the line is then a time-weighted average of the typical price).
  function vwap(bars) {
    const hasVol = bars.some(b => b.volume > 0), r = [];
    let day = null, pv = 0, v = 0;
    for (const b of bars) {
      const d = Math.floor(b.time / 86400);
      if (d !== day) { day = d; pv = 0; v = 0; }
      const w = hasVol ? (b.volume || 0) : 1, tp = (b.high + b.low + b.close) / 3;
      pv += tp * w; v += w;
      if (v > 0) r.push({ time: b.time, value: pv / v });
    }
    return { line: r, volume: hasVol };
  }

  // Ichimoku Kinko Hyo (TradingView defaults 9/26/52, displacement = base period). Spans A and B are
  // plotted `disp` candles ahead (future times use the timeframe step), the lagging span `disp` behind.
  function ichimoku(bars, conv = 9, base = 26, spanB = 52, step = 0) {
    const mid = (i, n) => { if (i < n - 1) return null; let hh = -Infinity, ll = Infinity;
      for (let j = i - n + 1; j <= i; j++) { hh = Math.max(hh, bars[j].high); ll = Math.min(ll, bars[j].low); } return (hh + ll) / 2; };
    const disp = base, N = bars.length;
    step = step || (N > 1 ? bars[N - 1].time - bars[N - 2].time : 60);
    const timeAt = k => k < N ? bars[k].time : bars[N - 1].time + (k - N + 1) * step;
    const tenkan = [], kijun = [], a = [], b = [], lag = [];
    for (let i = 0; i < N; i++) {
      const t = mid(i, conv), k = mid(i, base), sb = mid(i, spanB);
      if (t != null) tenkan.push({ time: bars[i].time, value: t });
      if (k != null) kijun.push({ time: bars[i].time, value: k });
      if (t != null && k != null) a.push({ time: timeAt(i + disp - 1), value: (t + k) / 2 });
      if (sb != null) b.push({ time: timeAt(i + disp - 1), value: sb });
      if (i - disp + 1 >= 0) lag.push({ time: bars[i - disp + 1].time, value: bars[i].close });
    }
    return { tenkan, kijun, spanA: a, spanB: b, lagging: lag };
  }

  // ADX with +DI / -DI (Wilder, as on TradingView)
  function adx(bars, n = 14) {
    const N = bars.length, pdm = [null], mdm = [null], tr = trueRange(bars).map((x, i) => i === 0 ? null : x);
    for (let i = 1; i < N; i++) {
      const up = bars[i].high - bars[i - 1].high, dn = bars[i - 1].low - bars[i].low;
      pdm.push(up > dn && up > 0 ? up : 0); mdm.push(dn > up && dn > 0 ? dn : 0);
    }
    const str = rma(tr, n), sp = rma(pdm, n), sm = rma(mdm, n);
    const pdi = str.map((t, i) => t == null || t === 0 ? null : 100 * sp[i] / t), mdi = str.map((t, i) => t == null || t === 0 ? null : 100 * sm[i] / t);
    const dx = pdi.map((p, i) => p == null || mdi[i] == null ? null : (p + mdi[i] === 0 ? 0 : 100 * Math.abs(p - mdi[i]) / (p + mdi[i])));
    return { adx: out(bars, rma(dx, n)), plus: out(bars, pdi), minus: out(bars, mdi) };
  }

  // Classic floor pivots. `periods` are higher-timeframe candles (e.g. daily for an intraday chart), each with
  // time = the period's start. Each period's levels come from the period before it and are drawn across that
  // period's candles on the chart; a gap separates periods.
  const PIVOT_LEVELS = ['R3', 'R2', 'R1', 'P', 'S1', 'S2', 'S3'];
  function pivotLevels(h, l, c) {
    const p = (h + l + c) / 3;
    return { P: p, R1: 2 * p - l, S1: 2 * p - h, R2: p + (h - l), S2: p - (h - l), R3: h + 2 * (p - l), S3: l - 2 * (h - p) };
  }
  function pivots(bars, periods) {
    const res = {}; PIVOT_LEVELS.forEach(k => { res[k] = []; });
    if (!bars.length || !periods || periods.length < 2) return res;
    let pi = 0;
    for (let i = 0; i < bars.length; i++) {
      const t = bars[i].time;
      while (pi + 1 < periods.length && periods[pi + 1].time <= t) pi++;
      if (periods[pi].time > t || pi === 0) continue;
      const prev = periods[pi - 1], lv = pivotLevels(prev.high, prev.low, prev.close);
      const newPeriod = i > 0 && (bars[i - 1].time < periods[pi].time);
      PIVOT_LEVELS.forEach(k => {
        if (newPeriod && res[k].length) res[k].push({ time: t - 1 });        // gap between periods (whitespace point)
        res[k].push({ time: t, value: lv[k] });
      });
    }
    return res;
  }
  function monthly(daily) {       // group daily candles into calendar months (UTC)
    const out = [];
    for (const b of daily) {
      const d = new Date(b.time * 1000), key = d.getUTCFullYear() * 12 + d.getUTCMonth(), last = out[out.length - 1];
      if (last && last.key === key) { last.high = Math.max(last.high, b.high); last.low = Math.min(last.low, b.low); last.close = b.close; }
      else out.push({ key, time: Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), 1) / 1000, open: b.open, high: b.high, low: b.low, close: b.close });
    }
    return out.map(({ key, ...b }) => b);
  }

  // Heikin Ashi candles (for the chart type, not for trading levels)
  function heikinAshi(bars) {
    const r = [];
    for (let i = 0; i < bars.length; i++) {
      const b = bars[i], c = (b.open + b.high + b.low + b.close) / 4;
      const o = i === 0 ? (b.open + b.close) / 2 : (r[i - 1].open + r[i - 1].close) / 2;
      r.push({ time: b.time, open: o, high: Math.max(b.high, o, c), low: Math.min(b.low, o, c), close: c });
    }
    return r;
  }

  const IND = { sma, ema, rma, rsi, macd, bollinger, stochastic, atr, donchian, supertrend, maLine, trueRange,
    vwap, ichimoku, adx, pivots, pivotLevels, monthly, heikinAshi, PIVOT_LEVELS };
  if (typeof module !== 'undefined' && module.exports) module.exports = IND; else root.PDIND = IND;
})(typeof window !== 'undefined' ? window : globalThis);
