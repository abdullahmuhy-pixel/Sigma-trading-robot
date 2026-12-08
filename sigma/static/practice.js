// Practice trading: a trade ticket, running/closed practice trades and the member's track record.
// Uses helpers from index.html: $, esc, toast, api, post, openPicker.
(function () {
  const S = { side: 'BUY', kind: 'market', symbol: null, name: '', price: null, spread: 0, d: null, timer: null, edit: null };
  const dp = x => x >= 1000 ? 2 : x >= 20 ? 3 : 5;
  const f = (x, ref) => x == null ? '-' : (+x).toFixed(dp(ref || x));
  const R = x => x == null ? '-' : `${x > 0 ? '+' : ''}${(+x).toFixed(2)}R`;
  const ic = n => `<svg class="i"><use href="#i-${n}"/></svg>`;

  // ---------------------------------------------------------------- page section
  function mount() {
    const page = $('#page-paper .wrap');
    if (!page || $('#pr_box')) return;
    const kpi = $('#acctkpi');
    const box = document.createElement('div');
    box.innerHTML = `
      <div class="box" id="pr_box">
        <div class="prhead"><div><h4 style="margin:0">Your practice trades</h4>
          <p class="muted small" style="margin:2px 0 0">Place your own trades with paper money. Pipdesk fills them at live prices and grades
          them against real stop and target hits - your record goes on your profile and the practice leaderboard.</p></div>
          <button id="pr_new">${ic('practice')} New trade</button></div>
        <div id="pr_rec"></div>
        <div id="pr_run"></div>
        <details id="pr_histw"><summary>History</summary><div id="pr_hist"></div></details>
      </div>`;
    page.insertBefore(box.firstElementChild, kpi);
    $('#pr_new').onclick = () => openTicket();
    document.body.insertAdjacentHTML('beforeend', `
      <div id="ptk" class="modal"><div class="card tk">
        <div class="tkh"><b style="font-size:17px">New practice trade</b><button class="ghost" id="tk_x" aria-label="Close">${ic('close')}</button></div>
        <button type="button" class="ssel" id="tk_sym"><span>Choose a market</span>${ic('chev')}</button>
        <div class="tkpx" id="tk_px"></div>
        <div class="seg2" id="tk_side"><button type="button" data-s="BUY" class="buy on">BUY</button><button type="button" data-s="SELL" class="sell">SELL</button></div>
        <div class="themeseg tkkind" id="tk_kind"><button data-k="market" class="on">Market</button><button data-k="limit">Limit</button><button data-k="stop">Stop</button></div>
        <div class="tkgrid">
          <label id="tk_entryw" hidden>Entry price<input id="tk_entry" type="number" step="any" inputmode="decimal"></label>
          <label>Stop loss<input id="tk_sl" type="number" step="any" inputmode="decimal"></label>
          <label>Take profit<input id="tk_tp" type="number" step="any" inputmode="decimal"></label>
        </div>
        <div class="chips tkq" id="tk_quick"><span class="muted small">Target:</span><button class="tfb" data-rr="1">1R</button><button class="tfb" data-rr="1.5">1.5R</button><button class="tfb" data-rr="2">2R</button><button class="tfb" data-rr="3">3R</button></div>
        <div class="tksum" id="tk_sum"></div>
        <label>Note (optional)<input id="tk_note" maxlength="280" placeholder="Why you're taking it"></label>
        <p class="warn small" id="tk_msg"></p>
        <button id="tk_go" class="wide">Place trade</button>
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
    $('#pr_run').onclick = onRow; $('#pr_hist').onclick = onRow;
  }

  // ---------------------------------------------------------------- ticket
  async function openTicket(symbol, name) {
    $('#ptk').classList.add('on'); $('#tk_msg').textContent = '';
    if (symbol) setSymbol(symbol, name);
    else if (!S.symbol) { const cur = ($('#sym') || {}).value; if (cur) setSymbol(cur, ($('#symname') || {}).textContent || cur); }
  }
  window.openPracticeTicket = openTicket;
  function closeTicket() { $('#ptk').classList.remove('on'); clearInterval(S.timer); }
  async function setSymbol(code, name) {
    S.symbol = code; S.name = name || code; S.price = null;
    const short = String(code).replace(/^(frx|cry|OTC_)/, '');
    $('#tk_sym').innerHTML = `<span><b>${esc(S.name)}</b> <span class="muted small">${esc(short !== S.name ? short : '')}</span></span>${ic('chev')}`;
    $('#tk_sl').value = $('#tk_tp').value = $('#tk_entry').value = '';
    await quote(); suggest(true);
    clearInterval(S.timer); S.timer = setInterval(() => { if ($('#ptk').classList.contains('on')) quote(); else clearInterval(S.timer); }, 4000);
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
      ${live || pend ? `<div class="pr3"><button class="ghost" data-a="edit">Edit stop / target</button><button class="ghost" data-a="close">${live ? 'Close at market' : 'Cancel order'}</button></div>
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
  async function load() {
    mount();
    let d;
    try { d = await api('/api/practice'); } catch (e) { $('#pr_rec').innerHTML = `<p class="muted small">${esc(e.message)}</p>`; return; }
    S.d = d;
    try { S.acct = await api('/api/account'); } catch (e) { S.acct = null; }
    const r = d.record;
    $('#pr_rec').innerHTML = recHTML(r) + `<label class="prpub"><input type="checkbox" id="pr_pub" ${r.public ? 'checked' : ''}> Show my practice record on my profile and the leaderboard</label>`;
    $('#pr_pub').onchange = async e => { try { await post('/api/practice/visibility', { public: e.target.checked }); toast(e.target.checked ? 'Your practice record is public' : 'Your practice record is hidden'); } catch (err) { toast(esc(err.message)); } };
    $('#pr_run').innerHTML = d.running.length ? `<h4>Running (${d.running.length}/${d.max_live})</h4>` + d.running.map(row).join('') : '';
    $('#pr_hist').innerHTML = d.closed.length ? d.closed.map(row).join('') : '<p class="muted small">Nothing closed yet.</p>';
  }
  async function onRow(e) {
    const b = e.target.closest('button[data-a]'); if (!b) return;
    const el = b.closest('.prow'), id = el.dataset.id;
    if (b.dataset.a === 'edit') { el.querySelector('.pred').hidden = !el.querySelector('.pred').hidden; return; }
    try {
      if (b.dataset.a === 'close') {
        const pend = b.textContent.startsWith('Cancel');
        if (!confirm(pend ? 'Cancel this order?' : 'Close this trade at the current market price?')) return;
        const t = await post(`/api/practice/${id}/close`, {});
        toast(t.status === 'cancelled' ? 'Order cancelled' : `Closed at ${f(t.exit_price)}: ${R(t.r_multiple)}`);
        if (window.ChartTools) ChartTools.refreshTrades();
      } else if (b.dataset.a === 'save') {
        await post(`/api/practice/${id}/modify`, { sl: el.querySelector('[data-f=sl]').value, tp: el.querySelector('[data-f=tp]').value });
        toast('Updated');
      }
      load();
    } catch (err) { toast(esc(err.message)); }
  }

  // load whenever the Practice page opens
  const hook = () => { if (location.hash.replace('#', '') === 'paper') load(); };
  addEventListener('hashchange', hook);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', hook); else setTimeout(hook, 0);
  setInterval(() => { if (location.hash === '#paper' && S.d && S.d.running.length) load(); }, 30000);
})();
