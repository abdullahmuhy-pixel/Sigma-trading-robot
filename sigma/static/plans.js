// Sigma plans: pricing page, usage, subscription management, upgrade prompts, owner tools.
// Uses helpers from index.html: $, esc, toast, api, post, Sigma.
(function () {
  const P = { period: 'monthly', data: null, owner: false, cur: null };
  const CURS = [['USD', 'US dollar'], ['ZAR', 'SA rand'], ['NGN', 'Naira'], ['KES', 'Kenyan shilling'], ['GHS', 'Cedi'],
    ['EUR', 'Euro'], ['GBP', 'Pound'], ['XOF', 'CFA franc (West)'], ['XAF', 'CFA franc (Central)'], ['EGP', 'Egyptian pound'],
    ['UGX', 'Ugandan shilling'], ['TZS', 'Tanzanian shilling'], ['ZMW', 'Kwacha'], ['BWP', 'Pula'], ['RWF', 'Rwandan franc'],
    ['CAD', 'Canadian dollar'], ['AUD', 'Australian dollar'], ['AED', 'Dirham'], ['INR', 'Rupee']];
  const SYM = { ZAR: 'R', NGN: '₦', USD: '$', GHS: 'GH₵', KES: 'KSh ' };
  const money = (cur, n) => (SYM[cur] || cur + ' ') + Number(n).toLocaleString();
  const day = ts => new Date(ts * 1000).toLocaleDateString([], { day: 'numeric', month: 'short', year: 'numeric' });
  const ICON = { free: '🌱', gold: '🥇', platinum: '💎' };

  function cell(v) {
    if (v === true) return '<span class="yes">✓</span>';
    if (v === false) return '<span class="no">-</span>';
    return esc(v);
  }

  function meter(label, u) {
    if (!u || u.limit === 0) return `<div class="meter"><span>${label}</span><b class="muted">not included</b></div>`;
    const pct = Math.min(100, Math.round(u.used / u.limit * 100));
    return `<div class="meter"><span>${label}</span><b>${u.used} / ${u.limit}</b><i><em style="width:${pct}%" class="${pct >= 100 ? 'full' : ''}"></em></i></div>`;
  }

  async function load() {
    const me = window.Sigma ? await Sigma.me().catch(() => null) : null;
    P.owner = !!(me && me.owner);
    let d;
    try { d = await api('/api/plans' + (P.cur ? '?currency=' + P.cur : '')); } catch (e) { $('#pl_body').innerHTML = `<p class="warn">${esc(e.message)}</p>`; return; }
    P.data = d;
    draw();
    const q = new URLSearchParams(location.search);
    if (q.has('paid')) {
      history.replaceState(null, '', '/#plans');
      if (q.get('paid') === '1') {
        toast(`🎉 Welcome to ${d.plan === 'platinum' ? 'Platinum' : 'Gold'}! Everything is unlocked.`);
        if (window.drawPlanBadge) drawPlanBadge();
      } else toast('The payment wasn\'t completed. You haven\'t been charged.');
    }
  }

  function drawStore() {
    // inside the Play Store / App Store apps: no prices or purchase buttons (store billing rules)
    const d = P.data, mine = d.plan;
    $('#pl_body').innerHTML = `<div class="box plan-now"><div><div class="muted small">Your plan</div>
        <div class="pn">${ICON[mine]} ${esc(d.plans.find(p => p.id === mine).name)}</div></div>
      <div class="meters"><div class="muted small">Used today (resets at midnight UTC)</div>
        ${meter('Ask Sigma', d.usage.chat)}${meter('Chart analyses', d.usage.analysis)}${meter('Deep analyses', d.usage.deep)}</div></div>
      <h3>What each plan includes</h3><div class="cmpw"><table class="cmp"><thead><tr><th></th>${d.plans.map(p => `<th>${ICON[p.id]} ${esc(p.name)}</th>`).join('')}</tr></thead>
      <tbody>${d.features.map(f => `<tr><td>${esc(f.label)}</td>${f.values.map(v => `<td>${cell(v)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>
      <p class="disc">⚠️ ${esc(d.disclaimer || '')}</p>`;
  }

  function draw() {
    if (window.STORE) return drawStore();
    const d = P.data, cur = d.currency, sub = d.subscription, yearly = P.period === 'yearly';
    const mine = d.plan;
    let head = `<div class="box plan-now"><div><div class="muted small">Your plan</div>
        <div class="pn">${ICON[mine]} ${esc(d.plans.find(p => p.id === mine).name)}</div>
        ${sub && sub.paid_until ? `<div class="muted small">${sub.status === 'active' ? 'Renews' : 'Active until'} ${day(sub.paid_until)}${sub.status === 'non-renewing' ? ' (won\'t renew)' : ''}</div>`
          : d.plan_until ? `<div class="muted small">Active until ${day(d.plan_until)}</div>` : ''}</div>
      <div class="meters"><div class="muted small">Used today (resets at midnight UTC)</div>
        ${meter('Ask Sigma', d.usage.chat)}${meter('Chart analyses', d.usage.analysis)}${meter('Deep analyses', d.usage.deep)}</div></div>`;
    if (sub && sub.status === 'active') head += `<div class="row-r"><button class="ghost" id="pl_card">Change card</button><button class="ghost danger" id="pl_cancel">Cancel subscription</button></div>`;
    const cards = d.plans.map(p => {
      const isMine = p.id === mine;
      const btn = p.id === 'free' ? (isMine ? '<button class="ghost" disabled>Your plan</button>' : '<button class="ghost" disabled>Included</button>')
        : isMine && sub && sub.status === 'active' && sub.period === P.period ? '<button class="ghost" disabled>Your plan</button>'
        : !d.billing ? '<button disabled>Opens at launch</button>'
        : `<button class="${p.id}" data-buy="${p.id}">${isMine ? 'Renew' : (mine === 'platinum' && p.id === 'gold' ? 'Switch to Gold' : 'Get ' + esc(p.name))}</button>`;
      const per = p.id === 'free' ? '' : `<span class="muted">/${yearly ? 'year' : 'month'}</span>`;
      const save = p.id === 'free' ? '<div class="save muted">Free forever</div>' : yearly ? '<div class="save">2 months free</div>'
        : `<div class="save muted">or ${esc(p.yearly_text)}/year (2 months free)</div>`;
      return `<div class="pc ${p.id} ${p.id === 'gold' ? 'pop' : ''} ${isMine ? 'mine' : ''}">${p.id === 'gold' ? '<div class="tag">Most popular</div>' : ''}
        <h3>${ICON[p.id]} ${esc(p.name)}</h3><div class="muted small">${esc(p.tagline)}</div>
        <div class="price ${p.exact ? '' : 'approx'}">${p.id === 'free' ? 'Free' : esc(yearly ? p.yearly_text : p.monthly_text)} ${per}</div>${save}
        ${btn}
        ${p.id === 'gold' ? '<div class="plus">Everything in Free, plus:</div>' : p.id === 'platinum' ? '<div class="plus">Everything in Gold, plus:</div>' : ''}
        <ul>${(p.card || []).map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>`;
    }).join('');
    const table = `<table class="cmp"><thead><tr><th></th>${d.plans.map(p => `<th>${ICON[p.id]} ${esc(p.name)}</th>`).join('')}</tr></thead>
      <tbody>${d.features.map(f => `<tr><td>${esc(f.label)}</td>${f.values.map(v => `<td>${cell(v)}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
    $('#pl_body').innerHTML = head +
      `<div class="per"><button class="tfb ${yearly ? '' : 'on'}" data-per="monthly">Monthly</button><button class="tfb ${yearly ? 'on' : ''}" data-per="yearly">Yearly · 2 months free</button>
         <select id="pl_cur" title="Currency">${CURS.map(([c, n]) => `<option value="${c}" ${c === cur ? 'selected' : ''}>${c} · ${n}</option>`).join('')}
         ${CURS.some(x => x[0] === cur) ? '' : `<option value="${esc(cur)}" selected>${esc(cur)}</option>`}</select></div>
       <div class="pcs">${cards}</div>
       <h3>Compare everything</h3><div class="cmpw">${table}</div>
       <p class="muted small">${d.plans[1].exact ? `Prices in ${esc(cur)}.` : `You'll be charged in ${esc(d.plans[1].charged.currency)}; the ≈ amount in ${esc(cur)} uses today's exchange rate and your bank may differ slightly.`}
       Payments are processed securely by Paystack for Webpluse Insights - Pipdesk never sees your card.
       Cancel any time: you keep your plan until the end of the period you paid for.</p>
       <p class="disc">⚠️ ${esc(d.disclaimer || '')} Plans pay for community access and the analysis tools - not for trade calls.</p>`;
  }

  async function owner(target = '#ad_owner') {
    let rev = null;
    try { rev = await api('/api/admin/revenue'); } catch (e) {}
    const subs = rev ? rev.subscriptions.filter(s => s.status === 'active').reduce((a, s) => (a[s.plan] = (a[s.plan] || 0) + s.n, a), {}) : {};
    const month = rev ? rev.last_30_days.map(m => money(m.currency, Math.round(m.total)) + ` (${m.n} payments)`).join(', ') || 'none yet' : '-';
    $(target).innerHTML = `<div class="box"><h4>👑 Owner tools</h4>
      <div class="muted small">Active subscribers: Gold ${subs.gold || 0} · Platinum ${subs.platinum || 0} · Revenue last 30 days: ${month}</div>
      <div class="grant"><input id="gr_user" placeholder="@username"><select id="gr_plan"><option value="gold">Gold</option><option value="platinum">Platinum</option><option value="free">Free (remove)</option></select>
      <input id="gr_days" type="number" min="1" value="30" title="Days"><span class="muted small">days</span><button id="gr_go">Give plan</button></div>
      <div class="muted small">For testers, partners and competition prizes. Leave days empty for no expiry.</div>
      <div class="grant"><button class="ghost" id="ol_go">Post this week's outlook now</button><span class="muted small">It also posts itself every Sunday afternoon.</span></div></div>`;
  }

  // shown anywhere a plan limit is hit
  window.upgradePrompt = function (message, need) {
    const n = need === 'platinum' ? 'Platinum' : 'Gold';
    if (window.STORE) return toast(esc(message));
    toast(`${esc(message)} <b>See ${n} →</b>`, 'plans');
  };

  document.addEventListener('change', e => {
    if (e.target.id === 'pl_cur') { P.cur = e.target.value; try { localStorage.setItem('pipdesk_cur', P.cur); } catch (err) {} load(); }
  });
  try { P.cur = localStorage.getItem('pipdesk_cur'); } catch (e) {}
  document.addEventListener('click', async e => {
    const t = e.target;
    const per = t.closest('.per button'); if (per) { P.period = per.dataset.per; return draw(); }
    const buy = t.closest('[data-buy]');
    if (buy) {
      buy.disabled = true; buy.textContent = 'Opening Paystack…';
      try { const r = await post('/api/billing/checkout', { plan: buy.dataset.buy, period: P.period, currency: P.data.currency }); location.href = r.url; }
      catch (err) { toast(esc(err.message)); draw(); }
      return;
    }
    if (t.id === 'pl_cancel') {
      if (!confirm('Cancel your subscription? You keep everything until the end of the period you paid for, then move to Free.')) return;
      try { const r = await post('/api/billing/cancel', {}); toast(`Cancelled. Your plan stays active until ${day(r.paid_until)}.`); load(); }
      catch (err) { toast(esc(err.message)); }
    }
    if (t.id === 'pl_card') {
      try { const r = await api('/api/billing/card'); window.open(r.url, '_blank'); } catch (err) { toast(esc(err.message)); }
    }
    if (t.id === 'ol_go') {
      t.disabled = true; t.textContent = 'Sigma is writing it (1-2 minutes)…';
      try { const r = await post('/api/admin/outlook', {}); toast(`Posted to Weekly outlook (${r.posted} message${r.posted > 1 ? 's' : ''}).`); }
      catch (err) { toast(esc(err.message)); }
      t.disabled = false; t.textContent = 'Post this week\'s outlook now';
    }
    if (t.id === 'gr_go') {
      const days = $('#gr_days').value.trim();
      try {
        const r = await post('/api/admin/plan', { username: $('#gr_user').value.trim(), plan: $('#gr_plan').value, days: days ? +days : null });
        toast(`@${esc(r.username)} is now on ${esc(r.plan)}${r.plan_until ? ' until ' + day(r.plan_until) : ''}.`);
      } catch (err) { toast(esc(err.message)); }
    }
  });
  async function ownerTools(target) {
    const me = window.Sigma ? await Sigma.me().catch(() => null) : null;
    if (me && me.owner) owner(target);
  }
  window.SigmaPlans = { init: load, ownerTools };
  if (location.hash === '#plans') load();
})();
