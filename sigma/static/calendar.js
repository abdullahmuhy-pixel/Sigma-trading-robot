/* Economic calendar: a small "next events" widget for the home page and a full calendar page (#calendar).
   Data: /api/calendar - this week's events from ForexFactory, times in epoch seconds. */
(function () {
  const $ = s => document.querySelector(s);
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const FLAG = { USD: '🇺🇸', EUR: '🇪🇺', GBP: '🇬🇧', JPY: '🇯🇵', AUD: '🇦🇺', CAD: '🇨🇦', CHF: '🇨🇭', NZD: '🇳🇿', CNY: '🇨🇳', ALL: '🌐' };
  const RANK = { High: 3, Medium: 2, Low: 1 };
  const tz = () => { try { return TZ; } catch (e) { return undefined; } };
  const S = { rows: null, at: 0, impact: 'high', ccy: '', timer: null };

  async function load(force) {
    if (S.rows && !force && Date.now() - S.at < 5 * 60e3) return S.rows;
    const r = await fetch('/api/calendar', { credentials: 'same-origin' });
    if (!r.ok) throw new Error('Calendar unavailable right now');
    S.rows = (await r.json()).filter(e => e && e.time && e.title); S.at = Date.now();
    return S.rows;
  }
  const hm = t => new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', timeZone: tz() });
  const dayKey = t => new Date(t * 1000).toLocaleDateString('en-CA', { timeZone: tz() });
  function dayName(t) {
    const k = dayKey(t), now = Date.now() / 1000;
    if (k === dayKey(now)) return 'Today';
    if (k === dayKey(now + 86400)) return 'Tomorrow';
    if (k === dayKey(now - 86400)) return 'Yesterday';
    return new Date(t * 1000).toLocaleDateString([], { weekday: 'long', day: 'numeric', month: 'short', timeZone: tz() });
  }
  function until(t) {
    const s = Math.round(t - Date.now() / 1000);
    if (s <= 0) return s > -1800 ? 'just out' : '';
    if (s < 3600) return `in ${Math.max(1, Math.round(s / 60))}m`;
    if (s < 86400) return `in ${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;
    return `in ${Math.round(s / 86400)}d`;
  }
  const dot = imp => `<span class="cimp ${esc((imp || '').toLowerCase())}" title="${esc(imp)} impact"></span>`;
  const flag = c => `<span class="cflag">${FLAG[c] || ''}</span><b class="cccy">${esc(c)}</b>`;

  // ---------------- home page widget: the next 3 high-impact events, tap anywhere to open the full calendar
  async function widget(sel) {
    const el = $(sel); if (!el) return;
    try {
      const now = Date.now() / 1000, rows = await load();
      let next = rows.filter(e => e.impact === 'High' && e.time > now - 1800).slice(0, 3);
      const high = !!next.length;
      if (!next.length) next = rows.filter(e => e.time > now).slice(0, 3);
      el.innerHTML = next.length ? `<div class="calw">${next.map(e => `<div class="calrow">
          <span class="ct">${dayName(e.time) === 'Today' ? hm(e.time) : new Date(e.time * 1000).toLocaleDateString([], { weekday: 'short', timeZone: tz() }) + ' ' + hm(e.time)}</span>
          ${flag(e.currency)}<span class="cttl">${esc(e.title)}</span><span class="cin">${until(e.time)}</span></div>`).join('')}</div>
          ${high ? '' : '<p class="muted small" style="margin:6px 0 0">No more high-impact news this week.</p>'}`
        : '<p class="muted small" style="margin:0">No events left this week - the new week loads on Sunday.</p>';
    } catch (e) { el.innerHTML = `<p class="muted small" style="margin:0">${esc(e.message)}</p>`; }
  }

  // ---------------- full calendar
  function draw(target) {
    const box = $(target); if (!box || !S.rows) return;
    const now = Date.now() / 1000, min = S.impact === 'high' ? 3 : S.impact === 'med' ? 2 : 0;
    const rows = S.rows.filter(e => (RANK[e.impact] || 0) >= min && (!S.ccy || e.currency === S.ccy));
    const next = rows.find(e => e.time > now);
    const ccys = [...new Set(S.rows.map(e => e.currency))].filter(Boolean).sort((a, b) => (a === 'USD' ? -1 : b === 'USD' ? 1 : a.localeCompare(b)));
    let html = `<div class="calbar"><div class="chips" data-cimp>${[['high', 'High impact'], ['med', 'High + medium'], ['all', 'All']].map(([k, l]) =>
        `<button class="tfb ${S.impact === k ? 'on' : ''}" data-v="${k}">${l}</button>`).join('')}</div>
      <div class="chips cccys" data-cccy><button class="tfb ${!S.ccy ? 'on' : ''}" data-v="">All currencies</button>${ccys.map(c =>
        `<button class="tfb ${S.ccy === c ? 'on' : ''}" data-v="${esc(c)}">${FLAG[c] || ''} ${esc(c)}</button>`).join('')}</div></div>`;
    if (next) html += `<div class="box calnext"><span class="muted small">Next up · ${dayName(next.time)} ${hm(next.time)}</span>
        <div class="cnt">${dot(next.impact)}${flag(next.currency)}<b>${esc(next.title)}</b></div><div class="cdown" data-t="${next.time}">${until(next.time)}</div>
        ${next.forecast || next.previous ? `<div class="small muted">Forecast <b>${esc(next.forecast || '-')}</b> · Previous <b>${esc(next.previous || '-')}</b></div>` : ''}</div>`;
    if (!rows.length) html += '<p class="muted">Nothing matches these filters this week.</p>';
    let day = '';
    for (const e of rows) {
      const d = dayName(e.time);
      if (d !== day) { if (day) html += '</div>'; day = d; html += `<h4 class="cday ${d === 'Today' ? 'today' : ''}">${esc(d)}</h4><div class="box clist">`; }
      const past = e.time < now - 60;
      html += `<div class="cev ${past ? 'past' : ''} ${e === next ? 'nx' : ''}"><span class="ct">${hm(e.time)}</span>${dot(e.impact)}${flag(e.currency)}
        <span class="cttl">${esc(e.title)}${past || !until(e.time) ? '' : `<small>${until(e.time)}</small>`}</span>
        <span class="cnum"><span><small>Actual</small><b>${esc(e.actual || '-')}</b></span>
        <span><small>Fcst</small>${esc(e.forecast || '-')}</span><span><small>Prev</small>${esc(e.previous || '-')}</span></span></div>`;
    }
    if (day) html += '</div>';
    html += `<p class="muted small">Times in your time zone${typeof TZN !== 'undefined' && TZN ? ' (' + esc(TZN) + ')' : ''}. Source: ForexFactory, this week. High-impact news can move prices sharply - Sigma holds back signals around it.</p>`;
    box.innerHTML = html;
    const n = box.querySelector('.cev.nx'); if (n && target === '#cal_body' && !S.scrolled) { S.scrolled = true; setTimeout(() => n.scrollIntoView({ block: 'center' }), 50); }
  }
  async function render(target) {
    const box = $(target); if (!box) return;
    if (!S.rows) box.innerHTML = '<p class="muted">Loading the calendar…</p>';
    try { await load(); draw(target); } catch (e) { box.innerHTML = `<p class="warn">${esc(e.message)}</p>`; }
    if (!box.dataset.wired) {
      box.dataset.wired = 1;
      box.addEventListener('click', ev => {
        const b = ev.target.closest('button[data-v]'); if (!b) return;
        if (b.closest('[data-cimp]')) S.impact = b.dataset.v; else if (b.closest('[data-cccy]')) S.ccy = b.dataset.v;
        try { localStorage.setItem('pd_cal', JSON.stringify({ impact: S.impact, ccy: S.ccy })); } catch (e) { }
        draw(target);
      });
    }
  }
  function page() {
    S.scrolled = false;
    render('#cal_body');
    clearInterval(S.timer);
    S.timer = setInterval(() => {               // live countdowns; stop when the page is left
      if (location.hash !== '#calendar') { clearInterval(S.timer); return; }
      document.querySelectorAll('.cdown[data-t]').forEach(x => { x.textContent = until(+x.dataset.t); });
    }, 30e3);
  }
  try { Object.assign(S, JSON.parse(localStorage.getItem('pd_cal') || '{}')); } catch (e) { }
  window.SigmaCal = { widget, render, page, _until: until };
  // this script loads after the first screen is drawn - fill in whichever calendar is on screen now
  if (location.hash === '#calendar') page();
  else if (document.querySelector('#page-home.on')) widget('#h_cal');
})();
