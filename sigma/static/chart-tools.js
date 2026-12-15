// Chart tools: indicators, drawing tools, a legend, and the member's running practice trades on the chart.
// Works with the chart created in index.html (window.PD_CHART = {chart, series}) and PDIND (indicators.js).
(function () {
  const $ = s => document.querySelector(s);
  const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const ic = n => `<svg class="i"><use href="#i-${n}"/></svg>`;
  const store = { get(k, d) { try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : d; } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { } } };
  const COLORS = ['#3b82f6', '#a855f7', '#ec4899', '#14b8a6', '#f97316', '#84cc16', '#06b6d4', '#eab308'];

  // ------------------------------------------------------------------ indicator catalogue
  // kind 'main' draws on the price; 'osc' gets its own panel under the candles.
  const CATALOG = {
    ema: { name: 'EMA', kind: 'main', params: [['Period', 21]], label: p => `EMA ${p[0]}` },
    sma: { name: 'SMA', kind: 'main', params: [['Period', 50]], label: p => `SMA ${p[0]}` },
    bb: { name: 'Bollinger Bands', kind: 'main', params: [['Period', 20], ['Std dev', 2]], label: p => `BB ${p[0]} ${p[1]}` },
    dc: { name: 'Donchian Channel', kind: 'main', params: [['Period', 20]], label: p => `Donchian ${p[0]}` },
    st: { name: 'Supertrend', kind: 'main', params: [['ATR period', 10], ['Multiplier', 3]], label: p => `Supertrend ${p[0]} ${p[1]}` },
    rsi: { name: 'RSI', kind: 'osc', params: [['Period', 14]], label: p => `RSI ${p[0]}` },
    macd: { name: 'MACD', kind: 'osc', params: [['Fast', 12], ['Slow', 26], ['Signal', 9]], label: p => `MACD ${p.join(' ')}` },
    stoch: { name: 'Stochastic', kind: 'osc', params: [['%K', 14], ['Smooth', 3], ['%D', 3]], label: p => `Stoch ${p.join(' ')}` },
    atr: { name: 'ATR', kind: 'osc', params: [['Period', 14]], label: p => `ATR ${p[0]}` },
    vwap: { name: 'VWAP', kind: 'main', params: [], label: () => T.vwapVol === false ? 'VWAP (equal-weighted)' : 'VWAP' },
    ichi: { name: 'Ichimoku Cloud', kind: 'main', params: [['Conversion', 9], ['Base', 26], ['Span B', 52]], label: p => `Ichimoku ${p.join(' ')}` },
    piv: { name: 'Pivot points', kind: 'main', params: [], label: () => `Pivots (${{ D1: 'weekly', W1: 'monthly' }[T.tf] || 'daily'})` },
    adx: { name: 'ADX / DMI', kind: 'osc', params: [['Period', 14]], label: p => `ADX ${p[0]}` },
  };
  const PRESETS = [['ema', [9]], ['ema', [21]], ['ema', [50]], ['ema', [200]], ['sma', [20]], ['sma', [50]], ['sma', [200]],
    ['bb', [20, 2]], ['dc', [20]], ['st', [10, 3]], ['vwap', []], ['ichi', [9, 26, 52]], ['piv', []],
    ['rsi', [14]], ['macd', [12, 26, 9]], ['stoch', [14, 3, 3]], ['atr', [14]], ['adx', [14]]];
  const STEP = { M1: 60, M5: 300, M15: 900, M30: 1800, H1: 3600, H4: 14400, D1: 86400, W1: 604800 };
  const step = () => STEP[T.tf] || (T.bars.length > 1 ? T.bars[T.bars.length - 1].time - T.bars[T.bars.length - 2].time : 3600);

  const T = { bars: [], sym: '', tf: '', active: store.get('pd_ind', [{ type: 'ema', params: [21], color: COLORS[0] }, { type: 'ema', params: [50], color: COLORS[1] }]),
    made: [], tool: 'cursor', pending: null, preview: null, drawn: [], measure: null, magnet: store.get('pd_magnet', true),
    trades: [], tradeLines: [], alerts: [], alertLines: [], throttle: 0, sigma: null,
    ctype: ['candles', 'ha', 'line'].includes(store.get('pd_ctype', 'candles')) ? store.get('pd_ctype', 'candles') : 'candles', picked: null };
  // the indicators Sigma's technical analysis reads (EMA 20/50/200 trend, Bollinger, RSI, MACD)
  const SIGMA_SET = [{ type: 'ema', params: [20], color: '#3b82f6' }, { type: 'ema', params: [50], color: '#a855f7' },
    { type: 'ema', params: [200], color: '#f97316' }, { type: 'bb', params: [20, 2], color: '#94a3b8' },
    { type: 'rsi', params: [14], color: '#14b8a6' }, { type: 'macd', params: [12, 26, 9], color: '#3b82f6' }];
  const shown = () => T.sigma ? [...T.active, ...SIGMA_SET.filter(x => !T.active.some(a => a.type === x.type && a.params.join() === x.params.join())).map(x => ({ ...x, sigma: true }))] : T.active;

  const C = () => window.PD_CHART && window.PD_CHART.chart;
  const S = () => window.PD_CHART && window.PD_CHART.series;
  const cssv = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const fmtP = () => (S() && S().options().priceFormat) || { type: 'price', precision: 5, minMove: 0.00001 };

  // ------------------------------------------------------------------ indicators
  function compute(ind) {
    const b = T.bars, p = ind.params, I = window.PDIND;
    switch (ind.type) {
      case 'ema': case 'sma': return [{ data: I.maLine(b, ind.type, p[0]), color: ind.color, width: 2 }];
      case 'bb': { const r = I.bollinger(b, p[0], p[1]); return [{ data: r.upper, color: ind.color, width: 1 }, { data: r.mid, color: ind.color, width: 1, style: 2 }, { data: r.lower, color: ind.color, width: 1 }]; }
      case 'dc': { const r = I.donchian(b, p[0]); return [{ data: r.upper, color: ind.color, width: 1 }, { data: r.mid, color: ind.color, width: 1, style: 2 }, { data: r.lower, color: ind.color, width: 1 }]; }
      case 'st': { const r = I.supertrend(b, p[0], p[1]), up = cssv('--up'), dn = cssv('--down');
        return [{ data: r.map(x => ({ time: x.time, value: x.value, color: x.dir === 1 ? up : dn })), color: up, width: 2 }]; }
      case 'rsi': return [{ data: I.rsi(b, p[0]), color: ind.color, width: 2, levels: [70, 30], range: [0, 100] }];
      case 'macd': { const r = I.macd(b, p[0], p[1], p[2]), up = cssv('--up'), dn = cssv('--down');
        return [{ data: r.hist.map(x => ({ ...x, color: x.value >= 0 ? up + '99' : dn + '99' })), hist: true },
          { data: r.macd, color: ind.color, width: 2 }, { data: r.signal, color: '#f97316', width: 1 }]; }
      case 'stoch': { const r = I.stochastic(b, p[0], p[1], p[2]); return [{ data: r.k, color: ind.color, width: 2, levels: [80, 20], range: [0, 100] }, { data: r.d, color: '#f97316', width: 1 }]; }
      case 'atr': return [{ data: I.atr(b, p[0]), color: ind.color, width: 2 }];
      case 'vwap': { const r = I.vwap(b); T.vwapVol = r.volume; return [{ data: r.line, color: ind.color, width: 2 }]; }
      case 'ichi': { const r = I.ichimoku(b, p[0], p[1], p[2], step()); T.cloud = { a: r.spanA, b: r.spanB };
        return [{ data: r.tenkan, color: '#2962ff', width: 1 }, { data: r.kijun, color: '#b71c1c', width: 1 },
          { data: r.spanA, color: '#43a047', width: 1 }, { data: r.spanB, color: '#e53935', width: 1 }, { data: r.lagging, color: '#9ca3af', width: 1, style: 2 }]; }
      case 'piv': { const per = pivotData(); if (!per) return [];
        const r = I.pivots(b, per), up = cssv('--up'), dn = cssv('--down'), ac = cssv('--accent');
        return I.PIVOT_LEVELS.map(k => ({ data: r[k], color: k === 'P' ? ac : k[0] === 'R' ? dn : up, width: 1, style: k === 'P' ? 0 : 2, label: k })); }
      case 'adx': { const r = I.adx(b, p[0]), up = cssv('--up'), dn = cssv('--down');
        return [{ data: r.adx, color: ind.color, width: 2, levels: [25] }, { data: r.plus, color: up, width: 1 }, { data: r.minus, color: dn, width: 1 }]; }
    }
    return [];
  }
  function layout() {   // candles on top; each oscillator gets a band at the bottom
    const osc = T.list.filter(a => CATALOG[a.type].kind === 'osc'), k = osc.length;
    const band = k ? Math.min(0.22, 0.55 / k) : 0;
    C().priceScale('right').applyOptions({ scaleMargins: { top: 0.06, bottom: k ? band * k + 0.03 : 0.08 } });
    osc.forEach((a, i) => { a._scale = 'osc' + i; a._margins = { top: 1 - band * (k - i) + 0.025, bottom: band * (k - i - 1) + 0.005 }; });
  }

  // pivot points need whole previous periods: daily candles for intraday charts, weekly for 1D, monthly for 1W
  function pivotData() {
    const key = `${T.sym}:${T.tf}:${Math.floor(Date.now() / 3600e3)}`;
    if (T.piv && T.piv.key === key) return T.piv.periods;
    if (T.pivLoading === key) return null;
    T.pivLoading = key;
    const [tf, n] = T.tf === 'D1' ? ['W1', 60] : T.tf === 'W1' ? ['D1', 1500] : ['D1', 60];
    window.api(`/api/candles?symbol=${encodeURIComponent(T.sym)}&timeframe=${tf}&count=${n}`).then(c => {
      if (T.pivLoading !== key) return;
      T.piv = { key, periods: T.tf === 'W1' ? window.PDIND.monthly(c) : c }; T.pivLoading = null; drawIndicators();
    }).catch(() => { T.pivLoading = null; });
    return null;
  }
  function drawIndicators() {
    if (!C() || !window.PDIND) return;
    T.cloud = null;
    T.made.forEach(m => { try { C().removeSeries(m.s); } catch (e) { } });
    T.made = [];
    if (!T.bars.length) { legend(); return; }
    T.list = shown();
    T.list.forEach(a => { delete a._scale; });
    layout();
    T.list.forEach((a, ai) => {
      const osc = CATALOG[a.type].kind === 'osc';
      compute(a).forEach((spec, si) => {
        const opts = { priceScaleId: osc ? a._scale : 'right', lastValueVisible: spec.label ? true : !spec.hist && si === 0, priceLineVisible: false,
          crosshairMarkerVisible: false, title: spec.label || (si === 0 && osc ? CATALOG[a.type].label(a.params) : '') };
        let s;
        if (spec.hist) s = C().addHistogramSeries({ ...opts, priceFormat: { type: 'price', precision: 5, minMove: 0.00001 } });
        else s = C().addLineSeries({ ...opts, color: spec.color, lineWidth: spec.width || 2, lineStyle: spec.style || 0,
          priceFormat: osc ? { type: 'price', precision: a.type === 'atr' || a.type === 'macd' ? 5 : 2, minMove: 0.00001 } : fmtP(),
          autoscaleInfoProvider: spec.range ? () => ({ priceRange: { minValue: spec.range[0], maxValue: spec.range[1] } }) : undefined });
        s.setData(spec.data);
        if (osc && si === 0) try { s.priceScale().applyOptions({ scaleMargins: a._margins, borderVisible: false }); } catch (e) { }
        (spec.levels || []).forEach(v => s.createPriceLine({ price: v, color: cssv('--line-strong'), lineWidth: 1, lineStyle: 2, axisLabelVisible: false, title: '' }));
        T.made.push({ s, ai, si });
      });
    });
    legend(); ovDraw();
  }
  function updateLast() {   // live candle: refresh the last point of every indicator
    const now = Date.now(); if (now - T.throttle < 700) return; T.throttle = now;
    T.made.forEach(m => {
      const spec = compute(T.list[m.ai])[m.si]; const p = spec && spec.data[spec.data.length - 1];
      if (p) try { m.s.update(p); } catch (e) { }
    });
  }
  function save() { store.set('pd_ind', T.active.map(({ type, params, color }) => ({ type, params, color }))); }

  // ------------------------------------------------------------------ legend
  function legend() {
    let el = $('#chlegend');
    if (!el) { el = document.createElement('div'); el.id = 'chlegend'; $('#chartbox').appendChild(el); }
    el.innerHTML = (T.sigma ? `<span class="lg sig"><i style="background:var(--accent)"></i>Sigma's view<button data-sig="off" aria-label="Hide Sigma's view">${ic('close')}</button></span>` : '') + T.active.map((a, i) => `<span class="lg"><i style="background:${CATALOG[a.type].kind === 'main' && a.type === 'st' ? cssv('--up') : a.color}"></i>${esc(CATALOG[a.type].label(a.params))}<button data-rm="${i}" aria-label="Remove">${ic('close')}</button></span>`).join('');
  }

  // ------------------------------------------------------------------ indicator sheet
  function sheet() {
    let m = $('#indm');
    if (!m) {
      document.body.insertAdjacentHTML('beforeend', `<div id="indm" class="modal"><div class="card indc">
        <div class="tkh"><b style="font-size:17px">Indicators</b><button class="ghost" id="ind_x" aria-label="Close">${ic('close')}</button></div>
        <div id="ind_on"></div><div class="grp">Add</div><div id="ind_add" class="indadd"></div></div></div>`);
      m = $('#indm');
      m.onclick = e => { if (e.target === m) m.classList.remove('on'); };
      $('#ind_x').onclick = () => m.classList.remove('on');
      $('#ind_add').onclick = e => { const b = e.target.closest('button'); if (!b) return; const [type, params] = PRESETS[+b.dataset.p];
        if (T.active.length >= 8) return window.toast && toast('Up to 8 indicators at a time');
        T.active.push({ type, params: [...params], color: COLORS[T.active.length % COLORS.length] }); save(); drawIndicators(); sheetDraw(); };
      $('#ind_on').oninput = e => { const inp = e.target.closest('input[data-i]'); if (!inp) return;
        const a = T.active[+inp.dataset.i], v = +inp.value; if (!(v > 0)) return;
        const k = +inp.dataset.k, decimal = (a.type === 'bb' || a.type === 'st') && k === 1;
        a.params[k] = decimal ? Math.min(10, v) : Math.max(1, Math.min(500, Math.round(v)));
        save(); clearTimeout(T.redraw); T.redraw = setTimeout(() => { drawIndicators(); }, 250); };
      $('#ind_on').onchange = e => { const inp = e.target.closest('input[type=color]'); if (!inp) return; T.active[+inp.dataset.i].color = inp.value; save(); drawIndicators(); };
      $('#ind_on').onclick = e => { const b = e.target.closest('button[data-rm]'); if (!b) return; T.active.splice(+b.dataset.rm, 1); save(); drawIndicators(); sheetDraw(); };
    }
    sheetDraw(); m.classList.add('on');
  }
  function sheetDraw() {
    $('#ind_on').innerHTML = T.active.length ? T.active.map((a, i) => `<div class="indrow">
        <input type="color" value="${a.color}" data-i="${i}" data-k="color" aria-label="Colour">
        <b>${esc(CATALOG[a.type].name)}</b>
        <span class="indp">${CATALOG[a.type].params.map(([lab], k) => `<label>${esc(lab)}<input type="number" inputmode="decimal" step="${(a.type === 'bb' || a.type === 'st') && k === 1 ? '0.1' : '1'}" value="${a.params[k]}" data-i="${i}" data-k="${k}"></label>`).join('')}</span>
        <button class="ghost" data-rm="${i}" aria-label="Remove">${ic('trash')}</button></div>`).join('')
      : '<p class="muted small">No indicators on the chart.</p>';
    $('#ind_add').innerHTML = PRESETS.map(([type, p], i) => `<button class="tfb" data-p="${i}">${esc(CATALOG[type].label(p))}</button>`).join('');
  }

  // ------------------------------------------------------------------ drawings
  const dkey = () => 'pd_draw:' + T.sym;
  function drawings() { return store.get(dkey(), []); }
  function saveDrawings(list) { store.set(dkey(), list); }
  function nearestBar(t) {   // snap a time to this timeframe's candle at or before it
    const b = T.bars; if (!b.length) return null;
    if (t <= b[0].time) return t < b[0].time - (b[1] ? b[1].time - b[0].time : 0) ? null : b[0];
    let lo = 0, hi = b.length - 1;
    while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (b[mid].time <= t) lo = mid; else hi = mid - 1; }
    return b[lo];
  }
  function lineSeries(color, style = 0, width = 2) {
    return C().addLineSeries({ color, lineWidth: width, lineStyle: style, priceLineVisible: false, lastValueVisible: false,
      crosshairMarkerVisible: false, priceFormat: fmtP(), autoscaleInfoProvider: () => null });
  }
  function clearDrawn() {
    T.drawn.forEach(d => { try { if (d.series) C().removeSeries(d.series); if (d.pl) S().removePriceLine(d.pl); } catch (e) { } });
    T.drawn = [];
  }
  function segment(a, b, ray) {
    const A = nearestBar(a.t), B = nearestBar(b.t); if (!A || !B || A.time === B.time) return null;
    let p1 = { time: A.time, value: a.p }, p2 = { time: B.time, value: b.p };
    if (p1.time > p2.time) [p1, p2] = [p2, p1];
    if (ray) {   // extend to the last candle along the same slope (per candle)
      const i1 = T.bars.indexOf(A.time < B.time ? A : B), i2 = T.bars.indexOf(A.time < B.time ? B : A), last = T.bars.length - 1;
      if (i2 < last && i2 > i1) { const slope = (p2.value - p1.value) / (i2 - i1); p2 = { time: T.bars[last].time, value: p2.value + slope * (last - i2) }; }
    }
    return [p1, p2];
  }
  const FIB = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1];
  function render() {
    if (!C()) return;
    clearDrawn();
    const accent = cssv('--accent'), blue = cssv('--blue'), dim = cssv('--dim');
    drawings().forEach(d => {
      if (d.type === 'h') T.drawn.push({ pl: S().createPriceLine({ price: d.p, color: blue, lineWidth: 1, lineStyle: 0, axisLabelVisible: true, title: '' }) });
      if (d.type === 'trend' || d.type === 'ray') {
        const seg = segment(d.a, d.b, d.type === 'ray'); if (!seg) return;
        const s = lineSeries(accent); s.setData(seg); T.drawn.push({ series: s });
      }
      if (d.type === 'fib') {
        FIB.forEach(f => { const p = d.b.p + (d.a.p - d.b.p) * f;
          T.drawn.push({ pl: S().createPriceLine({ price: p, color: f === 0.5 || f === 0.618 ? accent : dim, lineWidth: 1, lineStyle: f === 0 || f === 1 ? 0 : 2, axisLabelVisible: false, title: (f * 100).toFixed(1) + '%' }) }); });
      }
    });
    tradeLines(); ovDraw();
  }
  function snap(param) {
    const price = S().coordinateToPrice(param.point.y); if (price == null) return null;
    let t = param.time, bar = t != null ? T.bars.find(b => b.time === t) : null;
    if (t == null && T.bars.length) { bar = T.bars[T.bars.length - 1]; t = bar.time; }
    let p = price;
    if (T.magnet && bar) {   // pull to the nearest open/high/low/close if it's close on screen
      const best = [bar.open, bar.high, bar.low, bar.close].map(v => [v, Math.abs(S().priceToCoordinate(v) - param.point.y)]).sort((x, y) => x[1] - y[1])[0];
      if (best[1] < 18) p = best[0];
    }
    return { t, p };
  }
  function setTool(tool) {
    T.tool = tool; T.pending = null; T.pending2 = null; T.ovPreview = null; dropPreview(); hideMeasure(); hidePick(); ovDraw();
    document.querySelectorAll('#ctools [data-tool]').forEach(b => b.classList.toggle('on', b.dataset.tool === tool));
    const hint = { h: 'Tap a price to place a horizontal line', trend: 'Tap two points for a trend line', ray: 'Tap two points - the line extends to the latest candle',
      fib: 'Tap the swing start, then the swing end', measure: 'Tap two points to measure', alert: 'Tap the price where you want an alert',
      rect: 'Tap two opposite corners of the zone', text: 'Tap where the note should go',
      pos: 'Position: tap the entry, then the stop loss, then the target' }[tool];
    const el = $('#cthint'); if (el) { el.textContent = hint || ''; el.hidden = !hint; }
  }
  function dropPreview() { if (T.preview) { try { C().removeSeries(T.preview); } catch (e) { } T.preview = null; } }
  function hideMeasure() { const m = $('#chmeasure'); if (m) m.hidden = true; if (T.measure) { try { C().removeSeries(T.measure); } catch (e) { } T.measure = null; } }
  function onClick(param) {
    if (!param || !param.point) return;
    if (T.tool === 'cursor') return pick(param.point);
    const pt = snap(param); if (!pt) return;
    if (T.tool === 'text') {
      const txt = (prompt('Note on the chart:') || '').trim().slice(0, 120); setTool('cursor');
      if (txt) { const l = drawings(); l.push({ type: 'text', a: pt, text: txt }); saveDrawings(l); render(); }
      return;
    }
    if (T.tool === 'pos') {
      if (!T.pending) { T.pending = pt; return; }
      if (!T.pending2) { if (Math.abs(pt.p - T.pending.p) < 1e-12) return; T.pending2 = pt; return; }
      const a = T.pending, sl = T.pending2.p, long = sl < a.p;
      if (long ? pt.p <= a.p : pt.p >= a.p) { window.toast && toast('The target goes on the other side of the entry from the stop'); return; }
      const end = Math.max(a.t + 20 * step(), T.pending2.t, pt.t);
      const l = drawings(); l.push({ type: 'pos', a, sl, tp: pt.p, end }); saveDrawings(l);
      T.pending = T.pending2 = null; T.ovPreview = null; render(); setTool('cursor'); showPick(l.length - 1);
      return;
    }
    if (T.tool === 'h') { const l = drawings(); l.push({ type: 'h', p: pt.p }); saveDrawings(l); render(); setTool('cursor'); return; }
    if (T.tool === 'alert') { setTool('cursor'); addAlert(pt.p); return; }
    if (!T.pending) { T.pending = pt; if (T.tool === 'measure') hideMeasure(); return; }
    const a = T.pending; T.pending = null; dropPreview();
    if (T.tool === 'measure') return showMeasure(a, pt);
    const l = drawings(); l.push({ type: T.tool, a, b: pt }); saveDrawings(l); render(); setTool('cursor');
  }
  function onMove(param) {
    if (!T.pending || !param || !param.point || T.tool === 'fib') return;
    const pt = snap(param); if (!pt) return;
    if (T.tool === 'rect') { T.ovPreview = { type: 'rect', a: T.pending, b: pt }; return ovDraw(); }
    if (T.tool === 'pos') {
      const a = T.pending, end = Math.max(a.t + 20 * step(), pt.t);
      if (!T.pending2) { const r = a.p - pt.p; T.ovPreview = { type: 'pos', a, sl: pt.p, tp: a.p + 2 * r, end }; }
      else T.ovPreview = { type: 'pos', a, sl: T.pending2.p, tp: pt.p, end: Math.max(end, T.pending2.t) };
      return ovDraw();
    }
    const seg = segment(T.pending, pt, false); if (!seg) return;
    if (!T.preview) T.preview = lineSeries(cssv('--accent'), 2, 1);
    T.preview.setData(seg);
  }
  function showMeasure(a, b) {
    const seg = segment(a, b, false);
    if (seg) { T.measure = lineSeries(cssv('--blue'), 2, 1); T.measure.setData(seg); }
    const dp = b.p - a.p, pct = dp / a.p * 100;
    const i1 = T.bars.indexOf(nearestBar(a.t)), i2 = T.bars.indexOf(nearestBar(b.t)), n = Math.abs(i2 - i1);
    const secs = Math.abs(b.t - a.t), dur = secs >= 86400 ? (secs / 86400).toFixed(1) + ' days' : secs >= 3600 ? (secs / 3600).toFixed(1) + ' h' : Math.round(secs / 60) + ' min';
    const pip = /JPY/.test(T.sym) ? 0.01 : (a.p < 20 ? 0.0001 : null);
    let m = $('#chmeasure'); if (!m) { m = document.createElement('div'); m.id = 'chmeasure'; $('#chartbox').appendChild(m); }
    const prec = fmtP().precision || 5;
    m.innerHTML = `<b class="${dp >= 0 ? 'long' : 'short'}">${dp >= 0 ? '+' : ''}${dp.toFixed(prec)} (${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%)</b>
      ${pip ? `<span>${(dp / pip).toFixed(1)} pips</span>` : ''}<span>${n} candles · ${dur}</span>`;
    m.hidden = false;
  }

  // ------------------------------------------------------------------ overlay: zones, notes, positions, Ichimoku cloud
  // An SVG + HTML layer over the price pane, redrawn whenever the chart scrolls, zooms or resizes.
  function ov() {
    let o = $('#chov');
    if (!o && $('#chartbox')) {
      o = document.createElement('div'); o.id = 'chov';
      o.innerHTML = '<svg id="chov_svg" xmlns="http://www.w3.org/2000/svg"></svg><div id="chov_lab"></div>';
      $('#chartbox').appendChild(o);
    }
    return o;
  }
  function xOf(t) {                       // time -> x: by candle position, so gaps (weekends) don't distort; future via the timeframe step
    const b = T.bars, n = b.length; if (!n) return null;
    let idx;
    if (t >= b[n - 1].time) idx = n - 1 + (t - b[n - 1].time) / step();
    else if (t < b[0].time) return null;
    else { let lo = 0, hi = n - 1; while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (b[mid].time <= t) lo = mid; else hi = mid - 1; } idx = lo; }
    const x = C().timeScale().logicalToCoordinate(idx);
    return x == null ? null : x;
  }
  const yOf = p => S().priceToCoordinate(p);
  const pipOf = p => /JPY/.test(T.sym) ? 0.01 : (p < 20 ? 0.0001 : null);
  function fmtPx(v) { return v == null ? '-' : (+v).toFixed(fmtP().precision || 5); }
  function posInfo(d) {
    const long = d.sl < d.a.p, risk = Math.abs(d.a.p - d.sl), reward = Math.abs(d.tp - d.a.p), pip = pipOf(d.a.p);
    const dist = x => pip ? (x / pip).toFixed(1) + ' pips' : (x / d.a.p * 100).toFixed(2) + '%';
    return { long, rr: risk ? reward / risk : 0, risk: dist(risk), reward: dist(reward) };
  }
  let ovQueued = false;
  function ovSchedule() { if (ovQueued) return; ovQueued = true; requestAnimationFrame(() => { ovQueued = false; ovDraw(); }); }
  function ovDraw() {
    const o = ov(); if (!o || !C() || !S()) return;
    const W = C().timeScale().width(), H = Math.max(0, $('#chartbox').clientHeight - C().timeScale().height());
    o.style.width = W + 'px'; o.style.height = H + 'px';
    const svg = [], lab = [], up = cssv('--up'), dn = cssv('--down'), ac = cssv('--accent');
    const clampX = x => Math.max(-50, Math.min(W + 50, x));
    // Ichimoku cloud: shade between span A and span B, green where A is above, red where below
    if (T.cloud && T.cloud.a.length && T.cloud.b.length) {
      const bm = new Map(T.cloud.b.map(p => [p.time, p.value])), pts = [];
      T.cloud.a.forEach(p => { if (bm.has(p.time)) { const x = xOf(p.time); if (x != null && x > -40 && x < W + 40) pts.push([x, yOf(p.value), yOf(bm.get(p.time)), p.value >= bm.get(p.time)]); } });
      let i = 0;
      while (i < pts.length - 1) {
        let j = i; while (j + 1 < pts.length && pts[j + 1][3] === pts[i][3]) j++;
        const seg = pts.slice(i, Math.min(j + 2, pts.length));
        if (seg.length > 1 && seg.every(q => q[1] != null && q[2] != null))
          svg.push(`<polygon points="${seg.map(q => q[0] + ',' + q[1]).concat(seg.slice().reverse().map(q => q[0] + ',' + q[2])).join(' ')}" fill="${pts[i][3] ? '#22c55e' : '#ef4444'}" fill-opacity=".14"/>`);
        i = j + 1;
      }
    }
    const items = drawings().map((d, i) => ({ d, i }));
    if (T.ovPreview) items.push({ d: T.ovPreview, i: -1 });
    items.forEach(({ d, i }) => {
      const sel = T.picked === i;
      if (d.type === 'rect') {
        const x1 = xOf(Math.min(d.a.t, d.b.t)), x2 = xOf(Math.max(d.a.t, d.b.t)), y1 = yOf(Math.max(d.a.p, d.b.p)), y2 = yOf(Math.min(d.a.p, d.b.p));
        if (x1 == null || x2 == null || y1 == null || y2 == null) return;
        svg.push(`<rect x="${clampX(x1)}" y="${y1}" width="${Math.max(1, clampX(x2) - clampX(x1))}" height="${Math.max(1, y2 - y1)}" fill="${ac}" fill-opacity=".14" stroke="${ac}" stroke-width="${sel ? 2 : 1}"${i < 0 ? ' stroke-dasharray="4 3"' : ''}/>`);
      }
      if (d.type === 'text') {
        const x = xOf(d.a.t), y = yOf(d.a.p); if (x == null || y == null || x < -100 || x > W) return;
        lab.push(`<div class="ovtext${sel ? ' sel' : ''}" style="left:${x}px;top:${y}px">${esc(d.text)}</div>`);
      }
      if (d.type === 'pos') posBox({ t1: d.a.t, t2: d.end, entry: d.a.p, sl: d.sl, tps: [{ price: d.tp, name: 'Target' }], sel, title: (posInfo(d).long ? 'Long' : 'Short') });
    });
    // Sigma's analysis as a position: starts at the analysed candle, runs ~30 candles ahead
    const sg = T.sigma;
    if (sg && sg.entry && sg.sl && sg.tps.length && T.bars.length) {
      const last = T.bars[T.bars.length - 1].time, t1 = Math.min(last, Math.max(T.bars[0].time, sg.start || last));
      posBox({ t1, t2: last + 30 * step(), entry: sg.entry, sl: sg.sl, tps: sg.tps, sel: T.picked === 'sigma',
        title: `Σ ${sg.order}`, p: sg.p });
    }
    // TradingView-style position: green target zone, red stop zone, centred labels with distance and R:R
    function posBox(o) {
      const x1 = xOf(o.t1), x2 = xOf(o.t2), ye = yOf(o.entry), ys = yOf(o.sl), far = o.tps[o.tps.length - 1], yt = yOf(far.price);
      if (x1 == null || x2 == null || ye == null || ys == null || yt == null) return;
      const L = clampX(x1), R = clampX(x2), w = Math.max(2, R - L), long = o.sl < o.entry;
      const risk = Math.abs(o.entry - o.sl), pip = pipOf(o.entry);
      const dist = x => (pip ? (x / pip).toFixed(1) + ' pips' : fmtPx(x)) + ' (' + (x / o.entry * 100).toFixed(2) + '%)';
      svg.push(`<rect x="${L}" y="${Math.min(ye, yt)}" width="${w}" height="${Math.abs(yt - ye)}" fill="#089981" fill-opacity=".2"/>`,
        `<rect x="${L}" y="${Math.min(ye, ys)}" width="${w}" height="${Math.abs(ys - ye)}" fill="#f23645" fill-opacity=".2"/>`,
        `<line x1="${L}" x2="${L + w}" y1="${ye}" y2="${ye}" stroke="#787b86" stroke-width="1"/>`);
      o.tps.slice(0, -1).forEach(t => { const y = yOf(t.price); if (y != null) svg.push(`<line x1="${L}" x2="${L + w}" y1="${y}" y2="${y}" stroke="#089981" stroke-width="1" stroke-dasharray="4 3"/>`); });
      if (o.sel) svg.push(`<rect x="${L}" y="${Math.min(yt, ys)}" width="${w}" height="${Math.abs(yt - ys)}" fill="none" stroke="${ac}" stroke-width="2"/>`);
      const rr = risk ? Math.abs(far.price - o.entry) / risk : 0, ax = Math.min(L + w, W) - 6;   // labels hug the box's right edge, on screen
      const short = x => pip ? (x / pip).toFixed(1) + ' pips' : (x / o.entry * 100).toFixed(2) + '%';
      const tag = (cls, y, txt, dy) => lab.push(`<div class="ovpl ${cls}" style="left:${ax}px;top:${y}px;transform:translate(-100%,${dy})">${txt}</div>`);
      let lastY = null;
      o.tps.slice().sort((a, b) => Math.abs(b.price - o.entry) - Math.abs(a.price - o.entry)).forEach(t => {   // farthest target first
        const y = yOf(t.price); if (y == null) return;
        const name = o.tps.length > 1 ? esc(t.name || 'TP') : 'Target', r = risk ? Math.abs(t.price - o.entry) / risk : 0;
        if (lastY != null && Math.abs(y - lastY) < 22) {        // too close to the label above: a small tag on the line instead
          lab.push(`<div class="ovpl tp mini" style="left:${Math.max(2, L + 4)}px;top:${y}px;transform:translateY(-50%)">${name}</div>`); return; }
        tag('tp', y, `${name} ${fmtPx(t.price)} · ${short(Math.abs(t.price - o.entry))} · ${r.toFixed(1)}R${t.p != null ? ' · ' + Math.round(t.p * 100) + '%' : ''}`, long ? '-115%' : '15%');
        lastY = y;
      });
      tag('sl', ys, `Stop ${fmtPx(o.sl)} · ${short(risk)}`, long ? '15%' : '-115%');
      tag('en', ye, `${esc(o.title)} ${fmtPx(o.entry)} · R:R ${rr.toFixed(1)}${o.p != null ? ' · ' + Math.round(o.p * 100) + '%' : ''}`, '-50%');
    }
    $('#chov_svg').setAttribute('viewBox', `0 0 ${W} ${H}`);
    $('#chov_svg').innerHTML = svg.join('');
    $('#chov_lab').innerHTML = lab.join('');
  }
  // tap a zone, note or position with the pointer to select it: delete it, or practise a position
  function pick(pt) {
    const l = drawings(); let hit = -1;
    for (let i = l.length - 1; i >= 0 && hit < 0; i--) {
      const d = l[i];
      if (d.type === 'rect') { const x1 = xOf(Math.min(d.a.t, d.b.t)), x2 = xOf(Math.max(d.a.t, d.b.t)), y1 = yOf(Math.max(d.a.p, d.b.p)), y2 = yOf(Math.min(d.a.p, d.b.p));
        if (x1 != null && pt.x >= x1 - 6 && pt.x <= x2 + 6 && pt.y >= y1 - 6 && pt.y <= y2 + 6) hit = i; }
      if (d.type === 'pos') { const x1 = xOf(d.a.t), x2 = xOf(d.end), ya = Math.min(yOf(d.sl), yOf(d.tp)), yb = Math.max(yOf(d.sl), yOf(d.tp));
        if (x1 != null && pt.x >= x1 && pt.x <= x2 && pt.y >= ya && pt.y <= yb) hit = i; }
      if (d.type === 'text') { const x = xOf(d.a.t), y = yOf(d.a.p);
        if (x != null && pt.x >= x - 6 && pt.x <= x + 8 + 7 * d.text.length && Math.abs(pt.y - y) < 18) hit = i; }
    }
    if (hit < 0 && T.sigma && T.sigma.entry && T.sigma.tps.length) {
      const sg = T.sigma, last = T.bars[T.bars.length - 1].time, x1 = xOf(Math.min(last, Math.max(T.bars[0].time, sg.start || last))), x2 = xOf(last + 30 * step());
      const ys = [yOf(sg.sl), yOf(sg.tps[sg.tps.length - 1].price)];
      if (x1 != null && pt.x >= x1 && pt.x <= x2 && pt.y >= Math.min(...ys) && pt.y <= Math.max(...ys)) return showPick('sigma');
    }
    if (hit < 0) return hidePick();
    showPick(hit);
  }
  function showPick(i) {
    if (i === 'sigma') {
      const sg = T.sigma; T.picked = 'sigma'; ovDraw();
      let m = $('#chpick'); if (!m) { m = document.createElement('div'); m.id = 'chpick'; $('#chartbox').appendChild(m); }
      const far = sg.tps[sg.tps.length - 1], rr = Math.abs(far.price - sg.entry) / Math.abs(sg.entry - sg.sl);
      m.innerHTML = `<b>Σ Sigma's plan</b><span class="muted small">${esc(sg.order)} · R:R ${rr.toFixed(2)}</span><button class="ctb gold" data-pk="trade">Practise this trade</button><button class="ctb ghost" data-pk="x" aria-label="Close">${ic('close')}</button>`;
      m.hidden = false;
      m.onclick = e => { const b = e.target.closest('button[data-pk]'); if (!b) return; e.stopPropagation(); hidePick();
        if (b.dataset.pk === 'trade' && window.openPracticePlan)
          openPracticePlan(T.sym, ($('#symname') || {}).textContent || T.sym, { side: sg.buy ? 'BUY' : 'SELL', entry: sg.entry, sl: sg.sl, tp: sg.tps[0].price }); };
      return;
    }
    const d = drawings()[i]; if (!d) return;
    T.picked = i; ovDraw();
    let m = $('#chpick'); if (!m) { m = document.createElement('div'); m.id = 'chpick'; $('#chartbox').appendChild(m); }
    const name = { rect: 'Zone', text: 'Note', pos: 'Position' }[d.type];
    const inf = d.type === 'pos' ? posInfo(d) : null;
    m.innerHTML = `<b>${name}</b>${inf ? `<span class="muted small">${inf.long ? 'Long' : 'Short'} · R:R ${inf.rr.toFixed(2)}</span><button class="ctb gold" data-pk="trade">Practise this trade</button>` : ''}
      ${d.type === 'text' ? '<button class="ctb ghost" data-pk="edit">Edit</button>' : ''}<button class="ctb ghost" data-pk="del" aria-label="Delete">${ic('trash')}</button><button class="ctb ghost" data-pk="x" aria-label="Close">${ic('close')}</button>`;
    m.hidden = false;
    m.onclick = e => {
      const b = e.target.closest('button[data-pk]'); if (!b) return; e.stopPropagation();
      const l = drawings(), cur = l[T.picked]; if (!cur) return hidePick();
      if (b.dataset.pk === 'del') { l.splice(T.picked, 1); saveDrawings(l); hidePick(); render(); }
      else if (b.dataset.pk === 'edit') { const t = (prompt('Note on the chart:', cur.text) || '').trim().slice(0, 120); if (t) { cur.text = t; saveDrawings(l); render(); } }
      else if (b.dataset.pk === 'trade') { const inf = posInfo(cur); hidePick();
        if (window.openPracticePlan) openPracticePlan(T.sym, ($('#symname') || {}).textContent || T.sym, { side: inf.long ? 'BUY' : 'SELL', entry: cur.a.p, sl: cur.sl, tp: cur.tp });
        else window.toast && toast('Open the Practice tab once, then try again'); }
      else hidePick();
    };
  }
  function hidePick() { T.picked = null; const m = $('#chpick'); if (m) m.hidden = true; }

  // ------------------------------------------------------------------ chart type: candles, Heikin Ashi, line
  const CTYPES = [['candles', 'Candles'], ['ha', 'Heikin Ashi'], ['line', 'Line']];
  function haStep(prev, b) {
    const c = (b.open + b.high + b.low + b.close) / 4, o = prev ? (prev.open + prev.close) / 2 : (b.open + b.close) / 2;
    return { time: b.time, open: o, high: Math.max(b.high, o, c), low: Math.min(b.low, o, c), close: c };
  }
  function applyType(fresh) {
    if (!S() || !C()) return;
    let theme = {}; try { theme = candleTheme(); } catch (e) { }          // defined in index.html
    if (T.ctype === 'line') {
      S().applyOptions({ upColor: 'transparent', downColor: 'transparent', wickUpColor: 'transparent', wickDownColor: 'transparent', borderVisible: false, lastValueVisible: false, priceLineVisible: false });
      if (!T.lineS) T.lineS = C().addLineSeries({ color: cssv('--blue'), lineWidth: 2, priceFormat: fmtP(), crosshairMarkerVisible: true });
      T.lineS.applyOptions({ color: cssv('--blue'), priceFormat: fmtP() });
      T.lineS.setData(T.bars.map(b => ({ time: b.time, value: b.close })));
    } else {
      S().applyOptions({ ...theme, borderVisible: false, lastValueVisible: true, priceLineVisible: true });
      if (T.lineS) { try { C().removeSeries(T.lineS); } catch (e) { } T.lineS = null; }
    }
    if (T.ctype === 'ha') { T.ha = window.PDIND.heikinAshi(T.bars); S().setData(T.ha); }
    else if (T.shownHA && !fresh) S().setData(T.bars);
    T.shownHA = T.ctype === 'ha';
    const b = $('#ct_type'); if (b) b.querySelector('span').textContent = (CTYPES.find(c => c[0] === T.ctype) || CTYPES[0])[1];
  }
  function typeMenu(btn) {
    let m = $('#ctmenu');
    if (m && !m.hidden) { m.hidden = true; return; }
    if (!m) { m = document.createElement('div'); m.id = 'ctmenu'; document.body.appendChild(m);
      m.onclick = e => { const b = e.target.closest('button[data-ct]'); if (!b) return; T.ctype = b.dataset.ct; store.set('pd_ctype', T.ctype); m.hidden = true; applyType(); };
      document.addEventListener('click', e => { if (!e.target.closest('#ctmenu,#ct_type')) m.hidden = true; }, true); }
    m.innerHTML = CTYPES.map(([k, l]) => `<button class="${T.ctype === k ? 'on' : ''}" data-ct="${k}">${l}</button>`).join('') +
      '<p class="muted small">Heikin Ashi smooths the candles - its prices are not real prices. Indicators, alerts and trades always use real prices.</p>';
    const r = btn.getBoundingClientRect(); m.style.left = Math.max(8, Math.min(r.left, innerWidth - 230)) + 'px'; m.style.bottom = (innerHeight - r.top + 6) + 'px';
    m.hidden = false;
  }

  // ------------------------------------------------------------------ Sigma's analysis on the chart
  function marker() {
    if (!S()) return;
    const a = T.sigma; if (!a || !T.bars.length) { try { S().setMarkers([]); } catch (e) { } return; }
    const bar = nearestBar(a.bar_time || T.bars[T.bars.length - 1].time) || T.bars[T.bars.length - 1];
    const buy = a.buy;
    try { S().setMarkers([{ time: bar.time, position: buy ? 'belowBar' : 'aboveBar', color: buy ? cssv('--up') : cssv('--down'),
      shape: buy ? 'arrowUp' : 'arrowDown', text: `Sigma ${buy ? 'BUY' : 'SELL'}` }]); } catch (e) { }
  }
  function showSigma(a) {
    const dir = a.direction;
    const buy = dir === 'LONG' || dir === 'BUY' || dir === 1 || dir === '1' || (typeof dir === 'string' && dir.startsWith('BUY'));
    const tps = (a.take_profits || []).filter(t => t && t.price).map(t => ({ price: +t.price, name: t.name || 'TP', p: t.p_reach }));
    const bt = a.bar_time || a.created_at || null;
    T.sigma = { buy, bar_time: bt, entry: +a.entry || null, sl: +a.stop_loss || null, tps, order: a.order_type || (buy ? 'BUY' : 'SELL'),
      p: a.p_win != null ? a.p_win : null, start: typeof bt === 'number' ? bt : (bt ? Date.parse(bt) / 1000 : null) };
    drawIndicators(); marker(); ovDraw();
  }
  function hideSigma() {
    T.sigma = null; drawIndicators(); marker();
    if (window.clearLevels) window.clearLevels();
  }
  async function pendingPlan() {   // a signal opened from the feed: fetch its levels once the chart has loaded
    const id = window.PD_PENDING_PLAN; if (!id) return; window.PD_PENDING_PLAN = null;
    try {
      const p = await window.api(`/api/analyses/${id}/plan`);
      const buy = p.direction > 0;
      window.drawLevels({ entry: p.entry, stop_loss: p.sl, take_profits: p.tp ? [{ price: p.tp, name: 'TP' }] : [], p_win: p.probability,
        order_type: p.order_type || (buy ? 'BUY' : 'SELL'), direction: buy ? 'LONG' : 'SHORT', bar_time: p.bar_time, created_at: p.created_at });
    } catch (e) { }
  }

  // ------------------------------------------------------------------ the member's practice trades on the chart
  const bare = s => String(s || '').replace(/^(frx|cry)/, '').toUpperCase();
  async function loadTrades() {
    try { const d = await window.api('/api/practice'); T.trades = d.running || []; } catch (e) { T.trades = []; }
    tradeLines();
    loadAlerts();
  }

  // ------------------------------------------------------------------ full screen (hides the app's header and tabs)
  function full(on) {
    document.body.classList.toggle('chfull', on);
    const b = $('#ct_full'); if (b) { b.innerHTML = ic(on ? 'shrink' : 'expand'); b.title = on ? 'Exit full screen' : 'Full screen'; }
    try {
      if (on && document.documentElement.requestFullscreen && !document.fullscreenElement) document.documentElement.requestFullscreen().catch(() => { });
      if (!on && document.fullscreenElement && document.exitFullscreen) document.exitFullscreen().catch(() => { });
    } catch (e) { }
  }
  document.addEventListener('fullscreenchange', () => { if (!document.fullscreenElement && document.body.classList.contains('chfull')) full(false); });
  addEventListener('hashchange', () => { if (location.hash !== '#chart' && document.body.classList.contains('chfull')) full(false); });
  addEventListener('keydown', e => { if (e.key === 'Escape' && document.body.classList.contains('chfull')) full(false); });

  // ------------------------------------------------------------------ news strip above the chart
  async function loadNews() {
    const sym = T.sym; clearTimeout(T.newsT); T.newsT = setTimeout(loadNews, 5 * 60000);
    let el = $('#chnews'); if (!el && $('#chartbox')) { el = document.createElement('div'); el.id = 'chnews'; el.hidden = true; $('#chartbox').before(el); }
    if (!el) return;
    try {
      const d = await window.api('/api/events?hours=24&symbol=' + encodeURIComponent(sym));
      if (sym !== T.sym) return;
      const hi = (d.events || []).filter(e => /high/i.test(e.impact) && e.minutes >= -30);
      if (!hi.length) { el.hidden = true; return; }
      const e = hi[0], soon = e.minutes <= 120;
      el.innerHTML = `<span class="imp hi">High</span><span class="t"><b>${esc(e.currency)} ${esc(e.title)}</b> ${e.minutes > 0 ? 'in ' + window.minsTxt(e.minutes) : 'just out'}${hi.length > 1 ? ` · +${hi.length - 1} more today` : ''}</span>${soon ? '<span class="warn">volatile</span>' : ''}`;
      el.title = hi.map(x => `${x.currency} ${x.title} - ${x.minutes > 0 ? 'in ' + window.minsTxt(x.minutes) : 'just out'}`).join('\n');
      el.hidden = false;
    } catch (err) { el.hidden = true; }
  }

  // ------------------------------------------------------------------ price alerts
  const pfmt = p => p == null ? '-' : (+p).toFixed(fmtP().precision || 5);
  async function loadAlerts() {
    try { const d = await window.api('/api/price-alerts'); T.alerts = d.alerts || []; T.alertLimit = d.limit; } catch (e) { T.alerts = []; }
    alertLines(); if ($('#palm') && $('#palm').classList.contains('on')) alertSheetDraw();
  }
  function alertLines() {
    T.alertLines.forEach(l => { try { S().removePriceLine(l); } catch (e) { } }); T.alertLines = [];
    if (!S()) return;
    T.alerts.filter(a => a.status === 'active' && bare(a.symbol) === bare(T.sym)).forEach(a =>
      T.alertLines.push(S().createPriceLine({ price: a.price, color: cssv('--gold') || '#f5b83d', lineWidth: 1, lineStyle: 1, title: 'Alert' })));
  }
  async function addAlert(price, note) {
    try {
      const a = await window.api('/api/price-alerts', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ symbol: T.sym, price, note: note || '' }) });
      window.toast(`Alert set: ${esc(bare(a.symbol))} ${a.above ? 'rises to' : 'falls to'} ${pfmt(a.price)}`);
      loadAlerts();
    } catch (e) { if (!e.plan) window.toast(esc(e.message)); }
  }
  function alertSheet() {
    let m = $('#palm');
    if (!m) {
      document.body.insertAdjacentHTML('beforeend', `<div id="palm" class="modal"><div class="card indc">
        <div class="tkh"><b style="font-size:17px">Price alerts</b><button class="ghost" id="pal_x" aria-label="Close">${ic('close')}</button></div>
        <p class="muted small" style="margin:0">Get a notification when price reaches a level. Tip: tap the bell, then tap the chart.</p>
        <div class="palnew"><label>Price<input id="pal_p" type="number" inputmode="decimal" step="any"></label>
          <label>Note (optional)<input id="pal_n" maxlength="140" placeholder="e.g. retest of the breakout"></label>
          <button id="pal_add">Set alert</button><button class="ghost" id="pal_tap">Pick on chart</button></div>
        <div id="pal_list"></div></div></div>`);
      m = $('#palm');
      m.onclick = async e => {
        if (e.target === m || e.target.closest('#pal_x')) { m.classList.remove('on'); return; }
        if (e.target.closest('#pal_add')) { await addAlert($('#pal_p').value, $('#pal_n').value); $('#pal_n').value = ''; return; }
        if (e.target.closest('#pal_tap')) { m.classList.remove('on'); setTool('alert'); return; }
        const d = e.target.closest('[data-del]');
        if (d) { try { await window.api('/api/price-alerts/' + d.dataset.del + '/delete', { method: 'POST' }); loadAlerts(); } catch (err) { window.toast(esc(err.message)); } }
      };
    }
    const last = T.bars[T.bars.length - 1]; $('#pal_p').value = last ? pfmt(last.close) : '';
    m.classList.add('on'); alertSheetDraw(); loadAlerts();
  }
  function alertSheetDraw() {
    const act = T.alerts.filter(a => a.status === 'active'), past = T.alerts.filter(a => a.status === 'triggered');
    const row = a => `<div class="palrow"><span><b>${esc(bare(a.symbol))}</b> ${a.status === 'active' ? (a.above ? 'rises to ' : 'falls to ') + pfmt(a.price)
        : 'reached ' + pfmt(a.price) + ' · ' + new Date(a.triggered_at * 1000).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}${a.note ? '<small>' + esc(a.note) + '</small>' : ''}</span>
        <button class="ghost" data-del="${a.id}" aria-label="Delete">${ic('trash')}</button></div>`;
    $('#pal_list').innerHTML = `<div class="grp">Active (${act.length}${T.alertLimit ? '/' + T.alertLimit : ''})</div>` + (act.length ? act.map(row).join('') : '<p class="muted small">No active alerts.</p>')
      + (past.length ? '<div class="grp">Triggered this week</div>' + past.map(row).join('') : '');
  }
  function tradeLines() {
    T.tradeLines.forEach(l => { try { S().removePriceLine(l); } catch (e) { } }); T.tradeLines = [];
    if (!S()) return;
    T.trades.filter(t => bare(t.symbol) === bare(T.sym)).forEach(t => {
      const side = t.direction > 0 ? 'BUY' : 'SELL';
      T.tradeLines.push(S().createPriceLine({ price: t.entry, color: cssv('--blue'), lineWidth: 2, lineStyle: t.status === 'pending' ? 2 : 0, title: `${t.status === 'pending' ? t.order_type : side} #${t.id}` }));
      T.tradeLines.push(S().createPriceLine({ price: t.sl, color: cssv('--down'), lineWidth: 1, lineStyle: 0, title: 'SL' }));
      T.tradeLines.push(S().createPriceLine({ price: t.tp, color: cssv('--up'), lineWidth: 1, lineStyle: 0, title: 'TP' }));
    });
  }

  // ------------------------------------------------------------------ check my chart
  async function checkChart(btn) {
    const list = drawings();
    if (!T.sym) { window.toast('Wait for the chart to load, then tap Check'); return; }
    if (!list.length) { window.toast('Draw something first - a line, a zone or a position - then tap Check'); return; }
    let m = $('#ccm');
    if (!m) {
      m = document.createElement('div'); m.id = 'ccm'; m.className = 'modal'; m.setAttribute('role', 'dialog'); m.setAttribute('aria-label', 'Check my chart');
      m.innerHTML = '<div class="sheet"><div class="bar" style="display:flex;align-items:center;gap:8px"><b style="flex:1">Sigma checks your chart</b><button class="ghost" data-x aria-label="Close">✕</button></div><div id="ccm_body" class="ccmb"></div></div>';
      document.body.appendChild(m);
      m.addEventListener('click', async e => {
        if (e.target === m || e.target.closest('[data-x]')) { m.classList.remove('on'); return; }
        const a = e.target.closest('[data-alert]');
        if (a) { a.disabled = true; await addAlert(+a.dataset.alert, a.dataset.why || 'From Check my chart'); a.textContent = 'Alert set ✓'; }
      });
    }
    const body = $('#ccm_body'); m.classList.add('on');
    body.innerHTML = `<p class="muted">Sigma is reading your ${list.length} drawing${list.length > 1 ? 's' : ''} on ${esc(bare(T.sym))} ${esc(T.tf)} against its own analysis…</p>`;
    if (btn) btn.disabled = true;
    try {
      const tf = T.tf === 'W1' ? 'D1' : T.tf;
      const d = await window.api('/api/chart/review', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ symbol: T.sym, timeframe: tf, drawings: list }) });
      const V = { agrees: ['✓', 'ok', 'Agrees'], caution: ['!', 'warnc', 'Caution'], conflict: ['✕', 'bad', 'Conflicts'] };
      const sg = d.sigma || {};
      body.innerHTML = `<p>${esc(d.summary || '')}</p>
        ${(d.points || []).map(p => { const v = V[p.verdict] || V.caution; return `<div class="ccp ${v[1]}"><b>${v[0]} ${v[2]}${p.drawing ? ` · drawing #${p.drawing}` : ''}</b><span>${esc(p.text)}</span></div>`; }).join('')}
        ${(d.alerts || []).length ? `<h5 style="margin:12px 0 6px">Levels worth an alert</h5>${d.alerts.map(a => `<div class="cca"><span><b>${pfmt(a.price)}</b> ${esc(a.why)}</span><button class="ghost sm" data-alert="${a.price}" data-why="${esc(a.why)}">Alert me</button></div>`).join('')}` : ''}
        <p class="muted small" style="margin-top:12px">Sigma's own read: ${esc(sg.side || '')} · entry ${pfmt(sg.entry)} · stop ${pfmt(sg.stop)} · target ${pfmt(sg.target)}${sg.support ? ` · support ${pfmt(sg.support)}` : ''}${sg.resistance ? ` · resistance ${pfmt(sg.resistance)}` : ''}.<br>Drawings are numbered in the order you drew them. Analysis, not advice - your decision.</p>`;
    } catch (e) { body.innerHTML = `<p class="warn">${esc(e.message)}</p>`; }
    if (btn) btn.disabled = false;
  }

  // ------------------------------------------------------------------ toolbar
  function mount() {
    if ($('#ctools') || !$('#chartbox')) return false;
    const bar = document.createElement('div'); bar.id = 'ctools';
    bar.innerHTML = `<button class="ghost ctb" id="ct_ind">${ic('activity')}<span>Indicators</span></button><button class="ghost ctb" id="ct_type" title="Chart type" aria-label="Chart type">${ic('candle')}<span>Candles</span></button><span class="ctsep"></span>
      <button class="ghost ctb on" data-tool="cursor" title="Pointer" aria-label="Pointer">${ic('cursor')}</button>
      <button class="ghost ctb" data-tool="h" title="Horizontal line" aria-label="Horizontal line">${ic('hline')}</button>
      <button class="ghost ctb" data-tool="trend" title="Trend line" aria-label="Trend line">${ic('trend')}</button>
      <button class="ghost ctb" data-tool="ray" title="Ray" aria-label="Ray">${ic('ray')}</button>
      <button class="ghost ctb" data-tool="fib" title="Fibonacci retracement" aria-label="Fibonacci retracement">${ic('fib')}</button>
      <button class="ghost ctb" data-tool="pos" title="Long / short position" aria-label="Long or short position">${ic('pos')}</button>
      <button class="ghost ctb" data-tool="rect" title="Rectangle zone" aria-label="Rectangle zone">${ic('rect')}</button>
      <button class="ghost ctb" data-tool="text" title="Text note" aria-label="Text note">${ic('text')}</button>
      <button class="ghost ctb" data-tool="measure" title="Measure" aria-label="Measure">${ic('ruler')}</button>
      <button class="ghost ctb" id="ct_alert" title="Price alerts" aria-label="Price alerts">${ic('bell')}</button>
      <button class="ghost ctb" id="ct_check" title="Check my chart: Sigma reads your drawings" aria-label="Check my chart">${ic('bulb')}<span>Check</span></button>
      <span class="ctsep"></span>
      <button class="ghost ctb ${T.magnet ? 'on' : ''}" id="ct_mag" title="Magnet: snap to candle prices" aria-label="Magnet">${ic('magnet')}</button>
      <button class="ghost ctb" id="ct_undo" title="Undo last drawing" aria-label="Undo">${ic('undo')}</button>
      <button class="ghost ctb" id="ct_clear" title="Remove all drawings" aria-label="Remove all drawings">${ic('trash')}</button>
      <span class="ctgrow"></span><button class="ghost ctb" id="ct_full" title="Full screen" aria-label="Full screen">${ic('expand')}</button>`;
    $('#chartbox').after(bar);                     // tools along the bottom, like a trading terminal
    const hint = document.createElement('div'); hint.id = 'cthint'; hint.hidden = true; $('#chartbox').appendChild(hint);
    bar.onclick = e => {
      const b = e.target.closest('button'); if (!b) return;
      if (b.dataset.tool) return setTool(T.tool === b.dataset.tool && b.dataset.tool !== 'cursor' ? 'cursor' : b.dataset.tool);
      if (b.id === 'ct_ind') return sheet();
      if (b.id === 'ct_type') return typeMenu(b);
      if (b.id === 'ct_alert') return alertSheet();
      if (b.id === 'ct_check') return checkChart(b);
      if (b.id === 'ct_full') return full(!document.body.classList.contains('chfull'));
      if (b.id === 'ct_mag') { T.magnet = !T.magnet; store.set('pd_magnet', T.magnet); b.classList.toggle('on', T.magnet); return; }
      if (b.id === 'ct_undo') { const l = drawings(); l.pop(); saveDrawings(l); hidePick(); render(); hideMeasure(); return; }
      if (b.id === 'ct_clear') { if (drawings().length && !confirm('Remove all drawings on ' + bare(T.sym) + '?')) return; saveDrawings([]); hidePick(); render(); hideMeasure(); }
    };
    $('#chartbox').addEventListener('click', e => {
      if (e.target.closest('#chlegend button[data-sig]')) { e.stopPropagation(); hideSigma(); return; }
      const b = e.target.closest('#chlegend button[data-rm]'); if (!b) return;
      e.stopPropagation(); T.active.splice(+b.dataset.rm, 1); save(); drawIndicators(); });
    C().subscribeClick(onClick);
    C().subscribeCrosshairMove(p => { onMove(p); ovSchedule(); });
    C().timeScale().subscribeVisibleLogicalRangeChange(ovSchedule);
    C().timeScale().subscribeSizeChange(ovSchedule);
    ['pointermove', 'wheel', 'touchmove'].forEach(ev => $('#chartbox').addEventListener(ev, ovSchedule, { passive: true }));
    addEventListener('resize', ovSchedule);
    addEventListener('themechange', () => { applyType(); drawIndicators(); render(); });
    addEventListener('keydown', e => { if (e.key === 'Escape' && T.tool !== 'cursor') setTool('cursor'); });
    return true;
  }

  // ------------------------------------------------------------------ hooks called from index.html
  window.ChartTools = {
    setData(bars, sym, tf) {
      if (!C()) return;
      mount();
      const changed = sym !== T.sym || tf !== T.tf;
      T.bars = bars.slice(); T.sym = sym; T.tf = tf;
      if (changed) { T.sigma = null; hidePick(); try { S().setMarkers([]); } catch (e) { } }
      applyType(true); drawIndicators(); render(); marker(); if (changed) { setTool('cursor'); hideMeasure(); loadTrades(); loadNews(); }
      pendingPlan();
    },
    onBar(bar) {
      if (!T.bars.length) return;
      const last = T.bars[T.bars.length - 1];
      if (bar.time === last.time) T.bars[T.bars.length - 1] = { ...bar };
      else if (bar.time > last.time) { T.bars.push({ ...bar }); if (T.bars.length > 1500) T.bars.shift(); }
      else return;
      const nb = T.bars[T.bars.length - 1];
      if (T.ctype === 'ha' && T.ha) {             // the live candle arrives as a real candle - show it as Heikin Ashi
        if (T.ha.length && T.ha[T.ha.length - 1].time === nb.time) T.ha[T.ha.length - 1] = haStep(T.ha[T.ha.length - 2], nb);
        else { T.ha.push(haStep(T.ha[T.ha.length - 1], nb)); if (T.ha.length > 1500) T.ha.shift(); }
        try { S().update(T.ha[T.ha.length - 1]); } catch (e) { }
      }
      if (T.ctype === 'line' && T.lineS) try { T.lineS.update({ time: nb.time, value: nb.close }); } catch (e) { }
      updateLast();
    },
    refreshTrades: loadTrades,
    alerts: alertSheet,
    showAnalysis: showSigma,
  };
  // the chart may have loaded before this file did
  if (window.PD_LAST) window.ChartTools.setData(window.PD_LAST.c, window.PD_LAST.s, window.PD_LAST.tf);
})();
