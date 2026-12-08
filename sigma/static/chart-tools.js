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
  };
  const PRESETS = [['ema', [9]], ['ema', [21]], ['ema', [50]], ['ema', [200]], ['sma', [20]], ['sma', [50]], ['sma', [200]],
    ['bb', [20, 2]], ['dc', [20]], ['st', [10, 3]], ['rsi', [14]], ['macd', [12, 26, 9]], ['stoch', [14, 3, 3]], ['atr', [14]]];

  const T = { bars: [], sym: '', tf: '', active: store.get('pd_ind', [{ type: 'ema', params: [21], color: COLORS[0] }, { type: 'ema', params: [50], color: COLORS[1] }]),
    made: [], tool: 'cursor', pending: null, preview: null, drawn: [], measure: null, magnet: store.get('pd_magnet', true),
    trades: [], tradeLines: [], alerts: [], alertLines: [], throttle: 0, sigma: null };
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
    }
    return [];
  }
  function layout() {   // candles on top; each oscillator gets a band at the bottom
    const osc = T.list.filter(a => CATALOG[a.type].kind === 'osc'), k = osc.length;
    const band = k ? Math.min(0.22, 0.55 / k) : 0;
    C().priceScale('right').applyOptions({ scaleMargins: { top: 0.06, bottom: k ? band * k + 0.03 : 0.08 } });
    osc.forEach((a, i) => { a._scale = 'osc' + i; a._margins = { top: 1 - band * (k - i) + 0.025, bottom: band * (k - i - 1) + 0.005 }; });
  }

  function drawIndicators() {
    if (!C() || !window.PDIND) return;
    T.made.forEach(m => { try { C().removeSeries(m.s); } catch (e) { } });
    T.made = [];
    if (!T.bars.length) { legend(); return; }
    T.list = shown();
    T.list.forEach(a => { delete a._scale; });
    layout();
    T.list.forEach((a, ai) => {
      const osc = CATALOG[a.type].kind === 'osc';
      compute(a).forEach((spec, si) => {
        const opts = { priceScaleId: osc ? a._scale : 'right', lastValueVisible: !spec.hist && si === 0, priceLineVisible: false,
          crosshairMarkerVisible: false, title: si === 0 && osc ? CATALOG[a.type].label(a.params) : '' };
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
    legend();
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
    tradeLines();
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
    T.tool = tool; T.pending = null; dropPreview(); hideMeasure();
    document.querySelectorAll('#ctools [data-tool]').forEach(b => b.classList.toggle('on', b.dataset.tool === tool));
    const hint = { h: 'Tap a price to place a horizontal line', trend: 'Tap two points for a trend line', ray: 'Tap two points - the line extends to the latest candle',
      fib: 'Tap the swing start, then the swing end', measure: 'Tap two points to measure', alert: 'Tap the price where you want an alert' }[tool];
    const el = $('#cthint'); if (el) { el.textContent = hint || ''; el.hidden = !hint; }
  }
  function dropPreview() { if (T.preview) { try { C().removeSeries(T.preview); } catch (e) { } T.preview = null; } }
  function hideMeasure() { const m = $('#chmeasure'); if (m) m.hidden = true; if (T.measure) { try { C().removeSeries(T.measure); } catch (e) { } T.measure = null; } }
  function onClick(param) {
    if (T.tool === 'cursor' || !param || !param.point) return;
    const pt = snap(param); if (!pt) return;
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
    T.sigma = { buy, bar_time: a.bar_time || a.created_at || null };
    drawIndicators(); marker();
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
      window.drawLevels({ entry: p.entry, stop_loss: p.sl, take_profits: p.tp ? [{ price: p.tp, name: 'TP' }] : [],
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

  // ------------------------------------------------------------------ toolbar
  function mount() {
    if ($('#ctools') || !$('#chartbox')) return false;
    const bar = document.createElement('div'); bar.id = 'ctools';
    bar.innerHTML = `<button class="ghost ctb" id="ct_ind">${ic('activity')}<span>Indicators</span></button><span class="ctsep"></span>
      <button class="ghost ctb on" data-tool="cursor" title="Pointer" aria-label="Pointer">${ic('cursor')}</button>
      <button class="ghost ctb" data-tool="h" title="Horizontal line" aria-label="Horizontal line">${ic('hline')}</button>
      <button class="ghost ctb" data-tool="trend" title="Trend line" aria-label="Trend line">${ic('trend')}</button>
      <button class="ghost ctb" data-tool="ray" title="Ray" aria-label="Ray">${ic('ray')}</button>
      <button class="ghost ctb" data-tool="fib" title="Fibonacci retracement" aria-label="Fibonacci retracement">${ic('fib')}</button>
      <button class="ghost ctb" data-tool="measure" title="Measure" aria-label="Measure">${ic('ruler')}</button>
      <button class="ghost ctb" id="ct_alert" title="Price alerts" aria-label="Price alerts">${ic('bell')}</button>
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
      if (b.id === 'ct_alert') return alertSheet();
      if (b.id === 'ct_full') return full(!document.body.classList.contains('chfull'));
      if (b.id === 'ct_mag') { T.magnet = !T.magnet; store.set('pd_magnet', T.magnet); b.classList.toggle('on', T.magnet); return; }
      if (b.id === 'ct_undo') { const l = drawings(); l.pop(); saveDrawings(l); render(); hideMeasure(); return; }
      if (b.id === 'ct_clear') { if (drawings().length && !confirm('Remove all drawings on ' + bare(T.sym) + '?')) return; saveDrawings([]); render(); hideMeasure(); }
    };
    $('#chartbox').addEventListener('click', e => {
      if (e.target.closest('#chlegend button[data-sig]')) { e.stopPropagation(); hideSigma(); return; }
      const b = e.target.closest('#chlegend button[data-rm]'); if (!b) return;
      e.stopPropagation(); T.active.splice(+b.dataset.rm, 1); save(); drawIndicators(); });
    C().subscribeClick(onClick);
    C().subscribeCrosshairMove(onMove);
    addEventListener('themechange', () => { drawIndicators(); render(); });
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
      if (changed) { T.sigma = null; try { S().setMarkers([]); } catch (e) { } }
      drawIndicators(); render(); marker(); if (changed) { setTool('cursor'); hideMeasure(); loadTrades(); loadNews(); }
      pendingPlan();
    },
    onBar(bar) {
      if (!T.bars.length) return;
      const last = T.bars[T.bars.length - 1];
      if (bar.time === last.time) T.bars[T.bars.length - 1] = { ...bar };
      else if (bar.time > last.time) { T.bars.push({ ...bar }); if (T.bars.length > 1500) T.bars.shift(); }
      else return;
      updateLast();
    },
    refreshTrades: loadTrades,
    alerts: alertSheet,
    showAnalysis: showSigma,
  };
  // the chart may have loaded before this file did
  if (window.PD_LAST) window.ChartTools.setData(window.PD_LAST.c, window.PD_LAST.s, window.PD_LAST.tf);
})();
