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

  const IND = { sma, ema, rma, rsi, macd, bollinger, stochastic, atr, donchian, supertrend, maLine, trueRange };
  if (typeof module !== 'undefined' && module.exports) module.exports = IND; else root.PDIND = IND;
})(typeof window !== 'undefined' ? window : globalThis);
