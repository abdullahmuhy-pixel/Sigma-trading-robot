// Practice trading: a trade ticket, running/closed practice trades and the member's track record.
// Uses helpers from index.html: $, esc, toast, api, post, openPicker.
(function () {
  const S = { side: 'BUY', kind: 'market', symbol: null, name: '', price: null, spread: 0, d: null, timer: null, edit: null };
  const dp = x => x >= 1000 ? 2 : x >= 20 ? 3 : 5;
  const f = (x, ref) => x == null ? '-' : (+x).toFixed(dp(ref || x));
  const R = x => x == null ? '-' : `${x > 0 ? '+' : ''}${(+x).toFixed(2)}R`;
  const ic = n => `<svg class="i"><use href="#i-${n}"/></svg>`;
  const WATCH = { tp_reached: 'a take-profit level was reached - protect the trade', level_broken: 'the level the trade was built on broke', trend_flipped: 'the trend the trade relied on flipped', weekend: 'the weekend close is near (gap risk)', stop_broken: 'price broke the stop level before filling', ran_away: 'price ran toward the target without filling and is turning back',
    target_hit: 'price reached the target without filling', giveback: 'the profit is being given back - momentum reversing',
    ema_break: 'candles closing against the 20 EMA - trend turning', read_flipped: "Sigma's fresh read now points the other way",
    news_soon: 'high-impact news was due for this market' };

  // ---------------------------------------------------------------- page section
  function mount() {
    const pane = $('#pr_openpane');
    if (!pane || $('#pr_box')) return;
    pane.insertAdjacentHTML('afterbegin', `
      <div class="box" id="pr_box">
        <div class="prhead"><div><h4 style="margin:0">Your trades</h4></div>
          <div class="prbtns"><button id="pr_new">${ic('practice')} New trade</button><button id="pr_check" class="ghost">${ic('sigma')} Check a plan</button></div></div>
        <div id="pr_run"></div>
      </div>`);
    $('#pr_histpane').insertAdjacentHTML('afterbegin', `<div class="box" id="pr_hbox"><h4 style="margin:0 0 6px">Your closed trades</h4><div id="pr_rec"></div><div id="pr_hist"></div></div>`);
    $('#prseg').onclick = e => {
      const b = e.target.closest('button[data-pt]'); if (!b) return;
      $('#prseg').querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b));
      $('#pr_openpane').hidden = b.dataset.pt !== 'open'; $('#pr_histpane').hidden = b.dataset.pt !== 'hist';
    };
    $('#pr_new').onclick = () => openTicket();
    $('#pr_check').onclick = async () => { await openTicket(); toast('Fill in your plan, then tap “Ask Sigma about this plan”'); };
    document.body.insertAdjacentHTML('beforeend', `
      <div id="ptk" class="modal"><div class="card tk">
        <div class="tkh"><b style="font-size:17px">New practice trade</b><button class="ghost" id="tk_x" aria-label="Close">${ic('close')}</button></div>
        <button type="button" class="ssel" id="tk_sym"><span>Choose a market</span>${ic('chev')}</button>
        <div class="tkpx" id="tk_px"></div>
        <div class="seg2" id="tk_side"><button type="button" data-s="BUY" class="buy on">BUY</button><button type="button" data-s="SELL" class="sell">SELL</button></div>
        <div class="tkrow"><div class="themeseg tkkind" id="tk_kind"><button data-k="market" class="on">Market</button><button data-k="limit">Limit</button><button data-k="stop">Stop</button></div>
          <select id="tk_tf" title="Timeframe Sigma should read"><option>M15</option><option selected>H1</option><option>H4</option><option>D1</option></select></div>
        <div class="tkgrid">
          <label id="tk_entryw" hidden>Entry price<input id="tk_entry" type="number" step="any" inputmode="decimal"></label>
          <label>Stop loss<input id="tk_sl" type="number" step="any" inputmode="decimal"></label>
          <label>Take profit<input id="tk_tp" type="number" step="any" inputmode="decimal"></label>
        </div>
        <div class="chips tkq" id="tk_quick"><span class="muted small">Target:</span><button class="tfb" data-rr="1">1R</button><button class="tfb" data-rr="1.5">1.5R</button><button class="tfb" data-rr="2">2R</button><button class="tfb" data-rr="3">3R</button></div>
        <div class="tksum" id="tk_sum"></div>
        <div id="tk_news"></div>
        <label>Note (optional)<input id="tk_note" maxlength="280" placeholder="Why you're taking it"></label>
        <p class="warn small" id="tk_msg"></p>
        <div id="tk_rev"></div>
        <div class="tkbtns"><button id="tk_ask" class="ghost">${ic('sigma')} Ask Sigma about this plan</button><button id="tk_go">Place trade</button></div>
        <p class="muted small" style="margin:8px 0 0">Paper money for practice - not financial advice.</p>
      </div></div>`);
    $('#tk_x').onclick = closeTicket;
    $('#ptk').onclick = e => { if (e.target.id === 'ptk') closeTicket(); };
    $('#tk_sym').onclick = () => openPicker((code, name) => setSymbol(code, name));
    $('#tk_side').onclick = e => { const b = e.target.closest('button'); if (!b) return; S.side = b.dataset.s;
      $('#tk_side').querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b)); suggest(true); summary(); };
    $('#tk_kind').onclick = e => { const b = e.target.closest('button'); if (!b) return; e.preventDefault(); S.kind = b.dataset.k;
      $('#tk_kind').querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b));
      $('#tk_entryw').hidden = S.kind === 'market'; if (S.kind !== 'market' && !$('#tk_entry').value && S.price) $('#tk_entry').value = f(S.price); summary(); };
    $('#tk_quick').onclick = e => { const b = e.target.closest('button'); if (!b) return; const en = entry(), sl = +$('#tk_sl').value;
      if (!en || !sl) return; const d = S.side === 'BUY' ? 1 : -1; $('#tk_tp').value = f(en + d * +b.dataset.rr * Math.abs(en - sl), en); summary(); };
    ['tk_entry', 'tk_sl', 'tk_tp'].forEach(id => $('#' + id).oninput = summary);
    $('#tk_go').onclick = place;
    $('#tk_ask').onclick = ask;
    $('#tk_rev').onclick = e => { const b = e.target.closest('[data-use]'); if (!b || !S.rev) return; const r = S.rev.robot_view;
      const d = r.direction === 'BUY' ? 'BUY' : 'SELL';
      if (d !== S.side) $('#tk_side').querySelector(`[data-s=${d}]`).click();
      const kind = /LIMIT/.test(r.order_type || '') ? 'limit' : /STOP/.test(r.order_type || '') ? 'stop' : 'market';
      $('#tk_kind').querySelector(`[data-k=${kind}]`).click();
      if (kind !== 'market') $('#tk_entry').value = f(r.entry);
      $('#tk_sl').value = f(r.sl, r.entry); $('#tk_tp').value = f(r.tp, r.entry); summary();
      toast("Sigma's levels are in the ticket - it's still your decision"); };
    $('#pr_run').onclick = onRow; $('#pr_hist').onclick = onRow;
  }

  // ---------------------------------------------------------------- ticket
  async function openTicket(symbol, name) {
    mount();                                       // the ticket is built with the Practice section - make sure it exists
    if (!$('#ptk')) { toast('The trade ticket is still loading - try again in a moment'); return; }
    $('#ptk').classList.add('on'); $('#tk_msg').textContent = ''; $('#tk_rev').innerHTML = ''; S.rev = null;
    if (symbol) setSymbol(symbol, name);
    else if (!S.symbol) { const cur = ($('#sym') || {}).value; if (cur) setSymbol(cur, ($('#symname') || {}).textContent || cur); }
  }
  window.openPracticeTicket = openTicket;
  // open the ticket filled in from a plan drawn on the chart (the long/short position tool)
  window.openPracticePlan = async (symbol, name, plan) => {
    mount(); if (!$('#ptk')) { toast('The trade ticket is still loading - try again in a moment'); return; }
    $('#ptk').classList.add('on'); $('#tk_msg').textContent = ''; $('#tk_rev').innerHTML = ''; S.rev = null;
    await setSymbol(symbol, name);
    const sideBtn = $('#tk_side').querySelector(`button[data-s="${plan.side}"]`); if (sideBtn) sideBtn.click();
    const px = S.price, near = px && Math.abs(plan.entry - px) / px < 0.0003;
    const kind = near ? 'market' : (plan.side === 'BUY') === (plan.entry < px) ? 'limit' : 'stop';
    const kb = $('#tk_kind').querySelector(`button[data-k="${kind}"]`); if (kb) kb.click();
    if (kind !== 'market') $('#tk_entry').value = f(plan.entry);
    $('#tk_sl').value = f(plan.sl); $('#tk_tp').value = f(plan.tp); summary();
  };
  function closeTicket() { $('#ptk').classList.remove('on'); clearInterval(S.timer); }
  async function setSymbol(code, name) {
    S.symbol = code; S.name = name || code; S.price = null;
    const short = String(code).replace(/^(frx|cry|OTC_)/, '');
    $('#tk_sym').innerHTML = `<span><b>${esc(S.name)}</b> <span class="muted small">${esc(short !== S.name ? short : '')}</span></span>${ic('chev')}`;
    $('#tk_sl').value = $('#tk_tp').value = $('#tk_entry').value = '';
    newsFor(code);
    await quote(); suggest(true);
    clearInterval(S.timer); S.timer = setInterval(() => { if ($('#ptk').classList.contains('on')) quote(); else clearInterval(S.timer); }, 4000);
  }
  async function newsFor(code) {
    const box = $('#tk_news'); box.innerHTML = '';
    try {
      const d = await api('/api/events?hours=4&symbol=' + encodeURIComponent(code));
      const hi = (d.events || []).filter(e => /high/i.test(e.impact) && e.minutes >= -30 && e.minutes <= 120);
      if (S.symbol !== code || !hi.length) return;
      box.innerHTML = `<div class="prwarn">${ic('alert')}<span><b>High-impact news ${hi[0].minutes > 0 ? 'in ' + window.minsTxt(hi[0].minutes) : 'just out'}:</b>
        ${hi.map(e => esc(e.currency + ' ' + e.title)).join(' · ')}. Spreads widen and price can jump through stops and entries around news.</span></div>`;
    } catch (e) { }
  }
  async function quote() {
    if (!S.symbol) return;
    try {
      const q = await api('/api/practice/price?symbol=' + encodeURIComponent(S.symbol));
      S.price = q.price; S.spread = q.spread || 0;
      $('#tk_px').innerHTML = `<span class="muted small">Live price</span> <b>${f(q.price)}</b>${q.closed ? ' <span class="pill">market closed</span>' : ''}`;
    } catch (e) { $('#tk_px').innerHTML = `<span class="warn small">${esc(e.message)}</span>`; }
    summary();
  }
  function entry() { return S.kind === 'market' ? S.price : +$('#tk_entry').value || null; }
  function suggest(force) {   // a starting stop and 2R target, ~0.4% away, for the member to adjust
    const en = entry(); if (!en || (!force && $('#tk_sl').value)) return;
    const d = S.side === 'BUY' ? 1 : -1, dist = Math.max(en * 0.004, S.spread * 6);
    $('#tk_sl').value = f(en - d * dist, en); $('#tk_tp').value = f(en + d * 2 * dist, en);
    summary();
  }
  function summary() {
    const en = entry(), sl = +$('#tk_sl').value, tp = +$('#tk_tp').value, box = $('#tk_sum');
    if (!en || !sl || !tp) { box.innerHTML = ''; return; }
    const risk = Math.abs(en - sl), rr = Math.abs(tp - en) / risk, d = S.side === 'BUY' ? 1 : -1;
    const okSide = (en - sl) * d > 0 && (tp - en) * d > 0;
    const bal = S.acct && S.acct.balance, rp = S.acct && S.acct.settings && S.acct.settings.risk_pct;
    box.innerHTML = okSide ? `<div><span>Reward : risk</span><b>1 : ${rr.toFixed(2)}</b></div><div><span>Stop distance</span><b>${f(risk, en)}</b></div>
      ${bal ? `<div><span>Risk (${rp}% of demo)</span><b>${(bal * rp / 100).toFixed(2)} ${esc(S.acct.currency || '')}</b></div>` : ''}
      <div><span>Win at target</span><b class="long">+${rr.toFixed(2)}R</b></div>`
      : `<p class="warn small" style="margin:0">For a ${S.side} the stop goes ${d > 0 ? 'below' : 'above'} the entry and the target ${d > 0 ? 'above' : 'below'} it.</p>`;
  }
  // ---------------------------------------------------------------- Sigma checks the plan
  async function ask() {
    if (!S.symbol) { $('#tk_msg').textContent = 'Choose a market first.'; return; }
    const en = entry(), sl = +$('#tk_sl').value, tp = +$('#tk_tp').value;
    if (!en || !sl || !tp) { $('#tk_msg').textContent = 'Fill in the stop loss and take profit first.'; return; }
    $('#tk_msg').textContent = ''; $('#tk_ask').disabled = true;
    $('#tk_rev').innerHTML = '<div class="rev"><p class="muted small">Sigma is reading the market - a few seconds…</p></div>';
    try {
      const r = await post('/api/review', { symbol: S.symbol, timeframe: $('#tk_tf').value, direction: S.side, entry: en, stop_loss: sl, take_profit: tp });
      S.rev = r; $('#tk_rev').innerHTML = reviewHTML(r);
    } catch (e) { $('#tk_rev').innerHTML = ''; $('#tk_msg').textContent = e.message; }
    $('#tk_ask').disabled = false;
  }
  function reviewHTML(r) {
    const m = r.comparison || {}, rv = r.robot_view || {}, y = r.your_trade || {};
    const cls = { same: 'good', same_direction: 'mid', opposite: 'bad' }[m.match] || 'mid';
    const head = { same: 'Same plan as Sigma', same_direction: 'Same direction, different levels', opposite: 'Sigma sees it the other way' }[m.match] || 'Sigma\'s view';
    const pr = x => x == null ? '-' : f(x, y.entry);
    const rr = rv.entry && rv.sl && rv.tp ? (Math.abs(rv.tp - rv.entry) / Math.abs(rv.entry - rv.sl)).toFixed(2) : '-';
    const verdict = String(r.verdict || '').split(' - ');
    return `<div class="rev ${cls}">
      <div class="revh"><b>${head}</b><span class="small">${esc(m.text || '')}</span></div>
      <h5>Sigma on your plan</h5>
      <p class="small" style="margin:2px 0 6px"><b>${esc(verdict[0])}</b>${verdict[1] ? ' - ' + esc(verdict[1]) : ''}</p>
      <div class="revg"><div><span>Chance of reaching target</span><b>${Math.round((r.p_win_estimate || 0) * 100)}%</b></div>
        <div><span>Break-even win rate</span><b>${Math.round((r.breakeven_win_rate || 0) * 100)}%</b></div>
        <div><span>Expected result</span><b class="${(r.expected_R_after_costs || 0) >= 0 ? 'long' : 'short'}">${(r.expected_R_after_costs || 0) > 0 ? '+' : ''}${(r.expected_R_after_costs || 0).toFixed(2)}R</b></div></div>
      ${(r.issues || []).length ? `<ul class="revi">${r.issues.slice(0, 5).map(i => `<li>${esc(i)}</li>`).join('')}</ul>` : ''}
      <h5>Sigma's own plan ${rv.is_signal ? '<span class="pill">signal</span>' : '<span class="pill">lean - not a signal</span>'}</h5>
      <div class="revg"><div><span>Direction</span><b class="${rv.direction === 'BUY' ? 'long' : 'short'}">${esc(rv.order_type || rv.direction || '-')}</b></div>
        <div><span>Entry</span><b>${pr(rv.entry)}</b></div><div><span>Stop</span><b class="short">${pr(rv.sl)}</b></div>
        <div><span>Target</span><b class="long">${pr(rv.tp)}</b></div><div><span>R:R</span><b>1:${rr}</b></div>
        <div><span>Sigma's chance</span><b>${Math.round((rv.p_win || 0) * 100)}%</b></div></div>
      ${m.match !== 'same' ? '<button class="ghost sm" data-use="1">Use Sigma\'s levels in the ticket</button>' : ''}
      <p class="muted small" style="margin:8px 0 0">${esc(r.disclaimer || 'Analysis and education, not financial advice.')}</p></div>`;
  }
  async function place() {
    if (!S.symbol) { $('#tk_msg').textContent = 'Choose a market first.'; return; }
    $('#tk_go').disabled = true; $('#tk_msg').textContent = '';
    try {
      const t = await post('/api/practice/order', { symbol: S.symbol, side: S.side, kind: S.kind, entry: $('#tk_entry').value,
        sl: $('#tk_sl').value, tp: $('#tk_tp').value, note: $('#tk_note').value });
      closeTicket(); $('#tk_note').value = '';
      if (window.ChartTools) ChartTools.refreshTrades();
      toast(t.status === 'open' ? `${S.side} ${esc(t.symbol)} filled at ${f(t.entry)}` : `${esc(t.order_type)} placed at ${f(t.entry)} - waiting for price`);
      load();
    } catch (e) { $('#tk_msg').textContent = e.message; }
    $('#tk_go').disabled = false;
  }

  // ---------------------------------------------------------------- lists & record
  function row(t) {
    const live = t.status === 'open', pend = t.status === 'pending', d = t.direction > 0 ? 'BUY' : 'SELL';
    const res = ['won', 'lost', 'expired'].includes(t.status);
    const st = live ? '<span class="st live">Live</span>' : pend ? '<span class="st pend">Waiting for entry</span>'
      : res ? `<span class="st ${t.r_multiple > 0 ? 'won' : 'lost'}">${R(t.r_multiple)}</span>` : `<span class="st exp">${esc(t.status)}</span>`;
    return `<div class="prow" data-id="${t.id}">
      <div class="pr1"><b>${esc(t.symbol)}</b> <span class="${t.direction > 0 ? 'long' : 'short'}">${esc(t.order_type || d)}</span> ${st}</div>
      <div class="pr2 muted small">Entry ${f(t.entry)} · SL ${f(t.sl, t.entry)} · TP ${f(t.tp, t.entry)}${t.exit_price ? ' · exit ' + f(t.exit_price, t.entry) : ''}
        · ${new Date((t.closed_at || t.opened_at) * 1000).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}</div>
      ${t.note ? `<div class="pr2 small">${esc(t.note)}</div>` : ''}
      ${res ? (t.reflection ? `<div class="prlearn small"><b>What I learned:</b> ${esc(t.reflection)} <button class="ghost linkb" data-a="learn">Edit</button></div>`
        : `<div class="pr3"><button class="ghost" data-a="learn">${ic('bulb')}What did you learn?</button></div>`)
        + `<div class="prlrn" hidden><textarea maxlength="500" rows="2" placeholder="e.g. entered before the candle closed; the stop was inside the range">${esc(t.reflection || '')}</textarea><button data-a="savelearn">Save</button></div>` : ''}
      ${(t.warnings || []).length ? `<div class="prwarn"><svg class="i"><use href="#i-alert"/></svg><span><b>Sigma's plan watch:</b> ${t.warnings.map(w => esc(WATCH[w.reason] || w.reason)).join(' · ')}.
        Consider ${t.warnings.some(w => w.kind === 'cancel') ? 'cancelling the order' : 'closing the trade or moving the stop'} - analysis, not advice.</span></div>` : ''}
      ${live || pend ? `<div class="pr3"><button class="ghost${t.watching ? ' on' : ''}" data-a="watch" aria-pressed="${t.watching}" title="${t.from_sigma ? 'From a Sigma analysis' : 'Your own trade plan'}"><svg class="i"><use href="#i-activity"/></svg>${t.watching ? 'Watching' : 'Watch trade'}</button><button class="ghost" data-a="edit">Edit stop / target</button><button class="ghost" data-a="close">${live ? 'Close at market' : 'Cancel order'}</button></div>
        <div class="pred" hidden><label>Stop loss<input data-f="sl" type="number" step="any" value="${t.sl}"></label><label>Take profit<input data-f="tp" type="number" step="any" value="${t.tp}"></label>
        <button data-a="save">Save</button></div>` : ''}</div>`;
  }
  function recHTML(r) {
    const st = (k, v, c = '') => `<div><span>${k}</span><b class="${c}">${v}</b></div>`;
    if (!r.trades) return `<p class="muted small" style="margin:10px 0 0">No closed practice trades yet. Your record starts with your first closed trade.</p>`;
    return `<div class="lv" style="margin-top:10px">${st('Closed trades', r.trades)}${st('Win rate', Math.round(r.win_rate * 100) + '%')}
        ${st('Total', R(r.total_r), r.total_r >= 0 ? 'long' : 'short')}${st('Profit factor', r.profit_factor == null ? '-' : r.profit_factor)}
        ${st('Max drawdown', r.max_drawdown_r + 'R')}${st('Best streak', r.best_streak)}</div>`;
  }
  function bdHTML(b) {
    if (!b || !b.groups || (!Object.values(b.groups).some(l => l.length) && !b.locked)) return '';
    const P = x => x == null ? '-' : Math.round(x * 100) + '%';
    const names = { market: 'By market', session: 'By session (opened)', order: 'By order type', side: 'Buys vs sells', plan: "Sigma's analyses vs your own plans" };
    const tbl = (k, l) => l.length ? `<div class="bdt"><h5>${names[k]}</h5><table class="grid"><tr><th></th><th>Trades</th><th>Win rate</th><th>Average</th></tr>
      ${l.map(x => `<tr><td>${esc(x.name)}</td><td>${x.trades}</td><td>${P(x.win_rate)}</td><td class="${x.avg_r > 0 ? 'long' : x.avg_r < 0 ? 'short' : ''}">${R(x.avg_r)}</td></tr>`).join('')}</table></div>` : '';
    return `<details class="prbd"><summary>Where your results come from</summary>
      ${b.notes.length ? `<p class="small" style="margin:8px 0 0">${b.notes.map(esc).join('<br>')}</p>` : '<p class="muted small" style="margin:8px 0 0">Groups appear once they have 2 closed trades; strengths and weaknesses once they have 5.</p>'}
      <div class="bdg">${Object.entries(b.groups).map(([k, l]) => tbl(k, l)).join('')}</div>
      ${b.locked ? `<div class="bdlock">${ic('lock')}<span><b>See the full picture with Gold:</b> your results by session, order type, buys vs sells and Sigma's plans vs your own - with your strongest and weakest areas called out.</span><button id="bd_up">Upgrade</button></div>` : ''}</details>`;
  }
  async function load() {
    mount();
    let d;
    try { d = await api('/api/practice'); } catch (e) { $('#pr_rec').innerHTML = `<p class="muted small">${esc(e.message)}</p>`; return; }
    S.d = d;
    try { S.acct = await api('/api/account'); } catch (e) { S.acct = null; }
    const r = d.record;
    $('#pr_rec').innerHTML = recHTML(r) + bdHTML(d.breakdown) + `<label class="prpub"><input type="checkbox" id="pr_pub" ${r.public ? 'checked' : ''}> Show my practice record on my profile and the leaderboard</label>`;
    const up = $('#bd_up'); if (up) up.onclick = () => { if (window.upgradePrompt) upgradePrompt('The full results breakdown is part of Gold and Platinum.', 'gold'); else location.hash = '#plans'; };
    $('#pr_pub').onchange = async e => { try { await post('/api/practice/visibility', { public: e.target.checked }); toast(e.target.checked ? 'Your practice record is public' : 'Your practice record is hidden'); } catch (err) { toast(esc(err.message)); } };
    $('#pr_run').innerHTML = d.running.length ? `<h4>Running (${d.running.length}/${d.max_live})</h4>` + d.running.map(row).join('') : '';
    $('#pr_hist').innerHTML = d.closed.length ? d.closed.map(row).join('') : '<p class="muted small">Nothing closed yet.</p>';
  }
  async function onRow(e) {
    const b = e.target.closest('button[data-a]'); if (!b) return;
    const el = b.closest('.prow'), id = el.dataset.id;
    if (b.dataset.a === 'edit') { el.querySelector('.pred').hidden = !el.querySelector('.pred').hidden; return; }
    if (b.dataset.a === 'learn') { const x = el.querySelector('.prlrn'); x.hidden = !x.hidden; if (!x.hidden) x.querySelector('textarea').focus(); return; }
    try {
      if (b.dataset.a === 'watch') {
        const on = b.getAttribute('aria-pressed') !== 'true';
        await post(`/api/practice/${id}/watch`, { on });
        toast(on ? "Sigma is watching this trade - you'll be told if the price action turns" : 'Plan watch switched off for this trade');
      } else if (b.dataset.a === 'close') {
        const pend = b.textContent.startsWith('Cancel');
        if (!confirm(pend ? 'Cancel this order?' : 'Close this trade at the current market price?')) return;
        const t = await post(`/api/practice/${id}/close`, {});
        toast(t.status === 'cancelled' ? 'Order cancelled' : `Closed at ${f(t.exit_price)}: ${R(t.r_multiple)}`);
        if (window.ChartTools) ChartTools.refreshTrades();
      } else if (b.dataset.a === 'savelearn') {
        await post(`/api/practice/${id}/reflect`, { text: el.querySelector('.prlrn textarea').value });
        toast('Saved to your trade history');
      } else if (b.dataset.a === 'save') {
        await post(`/api/practice/${id}/modify`, { sl: el.querySelector('[data-f=sl]').value, tp: el.querySelector('[data-f=tp]').value });
        toast('Updated');
      }
      load();
    } catch (err) { if (!err.plan) toast(esc(err.message)); }
  }

  // load whenever the Practice page opens
  const hook = () => { if (location.hash.replace('#', '') === 'paper') load(); };
  addEventListener('hashchange', hook);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', hook); else setTimeout(hook, 0);
  setInterval(() => { if (location.hash === '#paper' && S.d && S.d.running.length) load(); }, 30000);
})();
