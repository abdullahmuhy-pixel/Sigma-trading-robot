/* Weekend Review (#weekend): open Saturday and Sunday. Last week's markets, Sigma's week, your own week
   (Gold/Platinum, made once per weekend) and the plan for next week with one-tap price alerts. */
(function () {
  const $ = s => document.querySelector(s);
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const tz = () => { try { return TZ; } catch (e) { return undefined; } };
  const fmt = (sym, v) => v == null ? '-' : (/JPY/.test(sym) || v >= 20 ? (+v).toFixed(2) : (+v).toFixed(5));
  const pct = x => x == null ? '-' : Math.round(x * 100) + '%';
  const R = x => x == null ? '-' : (x > 0 ? '+' : '') + (+x).toFixed(2) + 'R';
  const FL = { XAUUSD: '🥇', BTCUSD: '₿' };
  const S = { d: null, mine: null, busy: false, timer: null };

  function until(t) {
    if (!t) return 'Saturday';
    const s = Math.max(0, t - Date.now() / 1000), d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
    return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`;
  }
  const day = t => new Date(t * 1000).toLocaleDateString([], { day: 'numeric', month: 'short', timeZone: 'UTC' });

  function locked(d) {
    return `<div class="box wklock"><svg class="i"><use href="#i-lock"/></svg><h3>Opens on Saturday</h3>
      <p class="wkcount" data-t="${d.opens_at}">in ${until(d.opens_at)}</p>
      <p class="muted">The Weekend Review opens when the markets close: <b>Saturday and Sunday</b> only. During the week, trade your plan.</p>
      <div class="wkwhat"><div><b>📊 Last week in the markets</b><span>How gold, the majors and Bitcoin moved, and which levels broke</span></div>
        <div><b>Σ Sigma's week</b><span>Its signals, and last weekend's plan graded - right or wrong</span></div>
        <div><b>🪞 Your week</b><span>Your trades and ideas reviewed, with two rules for next week <span class="tier">GOLD · PLATINUM</span></span></div>
        <div><b>🗺️ Next week's plan</b><span>Levels, scenarios and the big news - set alerts in one tap</span></div></div>
      <button class="ghost" id="wk_notif">🔔 Remind me on Saturday</button></div>`;
  }

  function recap(d) {
    return `<div class="box"><div class="hbh"><h4>📊 Last week in the markets</h4><span class="muted small">${day(d.week_start)} - ${day(d.week_start + 4 * 86400)}</span></div>
      ${d.recap.map(m => `<div class="wkrow"><b>${FL[m.symbol] || ''} ${esc(m.symbol)}</b><span class="wkchg ${m.up ? 'up' : 'down'}">${m.change_pct >= 0 ? '+' : ''}${m.change_pct.toFixed(2)}%</span>
        <p class="small">${esc(m.recap)}</p></div>`).join('') || '<p class="muted">Market data is unavailable right now.</p>'}</div>`;
  }

  function sigma(d) {
    const s = d.signals || {}, g = d.graded || [], called = g.filter(x => x.verdict !== 'no call'), right = called.filter(x => x.verdict === 'right').length;
    return `<div class="box"><h4>Σ Sigma's week</h4>
      <div class="lv"><div><span>Signals closed</span><b>${s.trades || 0}</b></div><div><span>Win rate</span><b>${s.trades ? pct(s.win_rate) : '-'}</b></div>
      <div><span>Total</span><b class="${(s.total_r || 0) >= 0 ? 'up' : 'down'}">${s.trades ? R(s.total_r) : '-'}</b></div></div>
      ${g.length ? `<h5>Last weekend's plan, graded <span class="muted small">${called.length ? right + ' of ' + called.length + ' calls right' : 'no directional calls'}</span></h5>
        <div class="wkgrade">${g.map(x => `<span class="${x.verdict === 'right' ? 'ok' : x.verdict === 'wrong' ? 'no' : ''}">${esc(x.symbol)} ${x.bias === 'neutral' ? '· no call' : x.bias}
          ${x.verdict === 'right' ? '✓' : x.verdict === 'wrong' ? '✗' : ''}</span>`).join('')}</div>`
        : '<p class="muted small">Next weekend, this week\'s plan gets graded here - right or wrong.</p>'}</div>`;
  }

  function mine(d) {
    if (d.mine_locked) return `<div class="box wkmine lockd"><h4>🪞 Your week</h4>
      <p class="muted">A review of your own trades and ideas - what worked, what didn't, by market and session - with two rules for next week.</p>
      <a class="btn" href="#plans">Unlock with Gold</a></div>`;
    const m = S.mine;
    if (!m) return `<div class="box wkmine"><h4>🪞 Your week</h4><p class="muted">Your practice trades and ideas from last week, reviewed by Sigma. Made once per weekend and kept.</p>
      <button id="wk_mine" ${S.busy ? 'disabled' : ''}>${S.busy ? 'Reviewing your week…' : 'Review my week'}</button></div>`;
    if (m.empty) return `<div class="box wkmine"><h4>🪞 Your week</h4><p class="muted">No trades or ideas closed last week, so there's nothing to review yet.
      Place a few <a href="#paper">practice trades</a> or <a href="#ideas">post ideas</a> this week and come back next weekend.</p></div>`;
    const st = m.stats, c = m.coach || {}, prev = st.previous_weeks || [];
    const max = Math.max(1, ...prev.map(p => Math.abs(p.total_r)), Math.abs(st.total_r));
    const bar = (label, r, n, me) => `<div class="wkbar ${me ? 'me' : ''}"><span>${label}</span><i style="width:${Math.max(2, Math.abs(r) / max * 100)}%" class="${r >= 0 ? 'up' : 'down'}"></i><b>${R(r)}</b><em>${n} trades</em></div>`;
    const grp = (t, rows) => rows.length ? `<h5>${t}</h5><div class="wktable">${rows.map(x => `<div><span>${esc(x.name)}</span><span>${x.trades} · ${x.wins} won</span><b class="${x.total_r >= 0 ? 'up' : 'down'}">${R(x.total_r)}</b></div>`).join('')}</div>` : '';
    return `<div class="box wkmine"><div class="hbh"><h4>🪞 Your week</h4><span class="muted small">saved · ${m.saved ? 'made earlier this weekend' : 'just now'}</span></div>
      <div class="lv"><div><span>Trades</span><b>${st.trades}</b></div><div><span>Win rate</span><b>${pct(st.win_rate)}</b></div>
        <div><span>Total</span><b class="${st.total_r >= 0 ? 'up' : 'down'}">${R(st.total_r)}</b></div><div><span>Average</span><b>${R(st.avg_r)}</b></div></div>
      ${c.summary ? `<div class="wkcoach"><p>${esc(c.summary)}</p>${c.went_well ? `<p><b>Went well:</b> ${esc(c.went_well)}</p>` : ''}${c.work_on ? `<p><b>Work on:</b> ${esc(c.work_on)}</p>` : ''}</div>` : ''}
      ${(c.rules || []).length ? `<h5>Your rules for next week</h5><ol class="wkrules">${c.rules.map(r => `<li>${esc(r)}</li>`).join('')}</ol>` : ''}
      <div class="wkbest">${st.best ? `<span>Best: <b>${esc(st.best.symbol)} ${st.best.side}</b> ${R(st.best.r)}</span>` : ''}${st.worst ? `<span>Worst: <b>${esc(st.worst.symbol)} ${st.worst.side}</b> ${R(st.worst.r)}</span>` : ''}
        ${st.busiest_day ? `<span>Busiest day: <b>${esc(st.busiest_day[0])}</b> (${st.busiest_day[1]})</span>` : ''}</div>
      ${grp('By market', st.by_market)}${grp('By session', st.by_session)}${grp('Buys vs sells', st.by_side)}
      <h5>Against your last 4 weeks</h5>${bar('This week', st.total_r, st.trades, true)}${prev.map((p, i) => bar(i === 0 ? '1 week ago' : `${i + 1} weeks ago`, p.total_r, p.trades)).join('')}
      ${(st.notes || []).length ? `<h5>Your notes from last week</h5>${st.notes.map(n => `<p class="wknote">"${esc(n)}"</p>`).join('')}` : ''}</div>`;
  }

  function plan(d) {
    const cards = d.markets.map(m => {
      const lv = m.levels, sy = m.symbol, bias = { bullish: 'Bullish', bearish: 'Bearish', neutral: 'No clear edge' }[m.bias];
      const row = (k, label, v) => `<div class="wklv ${k}"><span>${label}</span><b>${fmt(sy, v)}</b><button class="ghost" data-wkalert="${esc(sy)}" data-p="${v}" data-n="${esc(label)}" aria-label="Alert at ${fmt(sy, v)}">🔔</button></div>`;
      return `<div class="box wkplan"><div class="hbh"><h4>${FL[sy] || ''} ${esc(sy)}</h4><span class="wkbias ${m.bias}">${bias}</span></div>
        <p class="small muted">Trend: <b>${esc(m.trend)}</b> (vs the 10-week average) · Sigma's daily read: <b>${m.sigma && m.sigma.p != null ? esc(m.sigma.view) + ' · ' + pct(m.sigma.p) : 'unavailable'}</b></p>
        <div class="wklvs">${[['r', 'R2', lv.R2], ['r', 'R1', lv.R1], ['p', 'Pivot', lv.P], ['s', 'S1', lv.S1], ['s', 'S2', lv.S2],
          ['h', 'Last week high', lv.last_high], ['h', 'Last week low', lv.last_low]].sort((a, b) => b[2] - a[2]).map(x => row(...x)).join('')}</div>
        <ul class="wkscen">${m.scenarios.map(x => `<li>${esc(x)}</li>`).join('')}</ul>
        <button class="ghost sm" data-deep="${esc(sy)}" data-tf="H4">Open ${esc(sy)} on the chart</button></div>`;
    }).join('');
    return `<h3 class="wkh">🗺️ Plan for next week</h3>
      <p class="muted small">Levels from last week's high, low and close (classic weekly pivots). Tap 🔔 to get an alert when price gets there.</p>
      ${cards}${d.more_markets ? `<div class="box wkmore"><b>+${d.more_markets} more markets</b> - GBPUSD, USDJPY, the JPY crosses and Bitcoin - with Gold or Platinum. <a href="#plans">See plans</a></div>` : ''}`;
  }

  function events(d) {
    const ev = d.events || [];
    return `<div class="box"><h4>📅 Big news next week</h4>${ev.length ? ev.map(e => `<div class="wkev"><span>${new Date(e.time * 1000).toLocaleString([], { weekday: 'short', hour: '2-digit', minute: '2-digit', timeZone: tz() })}</span>
      <b>${esc(e.currency)}</b><span>${esc(e.title)}</span></div>`).join('') : '<p class="muted small">Next week\'s calendar is published on Sunday - check back then.</p>'}
      <a class="lnk" href="#calendar">Full calendar →</a></div>`;
  }

  function draw() {
    const d = S.d, box = $('#wk_body'); if (!box || !d) return;
    $('#wk_sub').textContent = d.open ? `Week of ${day(d.week_start)} · open until Sunday night` : 'Open on Saturdays and Sundays';
    if (!d.open) { box.innerHTML = locked(d); return; }
    box.innerHTML = recap(d) + sigma(d) + mine(d) + plan(d) + events(d) +
      '<p class="muted small">Market education, not financial advice. Past results do not guarantee future results.</p>';
  }

  async function load() {
    const box = $('#wk_body'); if (!box) return;
    if (!S.d) box.innerHTML = '<p class="muted">Loading…</p>';
    try { S.d = await api('/api/weekend'); } catch (e) { box.innerHTML = `<p class="warn">${esc(e.message)}</p>`; return; }
    if (S.d.mine) S.mine = S.d.mine;                       // a review made earlier this weekend (no new AI call)
    draw();
  }

  async function review() {
    S.busy = true; draw();
    try { S.mine = await post('/api/weekend/mine', {}); } catch (e) { toast(esc(e.message)); }
    S.busy = false; draw();
  }

  function wire() {
    const box = $('#wk_body'); if (!box || box.dataset.w) return; box.dataset.w = 1;
    box.addEventListener('click', async e => {
      if (e.target.closest('#wk_mine')) return review();
      if (e.target.closest('#wk_notif')) {
        try {
          if (window.Notification && Notification.permission === 'granted') { await ensurePush(); toast("You're set - we'll let you know on Saturday morning"); }
          else { sessionStorage.removeItem('sigma_notif_later'); askNotifications(); }
        } catch (err) { location.hash = '#me'; }
        return;
      }
      const a = e.target.closest('[data-wkalert]');
      if (a) {
        a.disabled = true;
        try { await post('/api/price-alerts', { symbol: a.dataset.wkalert, price: +a.dataset.p, note: 'Weekend plan: ' + a.dataset.n });
          a.textContent = '✓'; toast(`Alert set: ${esc(a.dataset.wkalert)} at ${esc(fmt(a.dataset.wkalert, +a.dataset.p))}`); }
        catch (err) { a.disabled = false; toast(esc(err.message)); }
      }
    });
  }

  // home page card: bright at weekends, a countdown during the week
  async function homeCard(sel) {
    const el = $(sel); if (!el) return;
    try { if (!S.d) S.d = await api('/api/weekend'); } catch (e) { return; }
    const d = S.d;
    el.classList.toggle('on', !!d.open);
    el.innerHTML = d.open
      ? `<div class="hbh"><h4>🗓️ Weekend Review is open</h4><span class="lnk">Open →</span></div><p class="small" style="margin:0">How last week went - and your plan for next week. Until Sunday night.</p>`
      : `<div class="hbh"><h4>🗓️ Weekend Review</h4><span class="muted small">🔒 opens in ${until(d.opens_at)}</span></div><p class="small muted" style="margin:0">Review your week and plan the next one - every Saturday and Sunday.</p>`;
  }

  function page() {
    wire(); load();
    clearInterval(S.timer);
    S.timer = setInterval(() => {
      if (location.hash !== '#weekend') { clearInterval(S.timer); return; }
      const c = document.querySelector('.wkcount[data-t]'); if (c) { c.textContent = 'in ' + until(+c.dataset.t); if (+c.dataset.t <= Date.now() / 1000) { S.d = null; load(); } }
    }, 30e3);
  }
  window.SigmaWeekend = { page, homeCard };
  if (location.hash === '#weekend') page();
  else if (document.querySelector('#page-home.on')) homeCard('#h_wk');
})();
