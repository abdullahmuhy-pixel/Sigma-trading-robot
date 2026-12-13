/* Help & support chat (#support) for members, and the team's Support inbox (#supportdesk, #supportdesk/ID).
   A bot answers first; it hands over to the PipsTribe team when it can't help. */
(function () {
  const $ = s => document.querySelector(s);
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const when = t => { const d = new Date(t * 1000), n = new Date(); return d.toDateString() === n.toDateString() ? d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : d.toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }); };
  const fmt = b => esc(b).replace(/\n/g, '<br>').replace(/(^|\s)(\/[a-z-]+)(?=[\s.,)]|$)/g, '$1<a href="$2" target="_blank">$2</a>');
  const WHO = { bot: '🤖 PipsTribe assistant', staff: '🛡️ PipsTribe team', system: '' };
  const S = { thread: null, msgs: [], timer: null, busy: false, desk: { status: 'open', tid: null, timer: null } };

  // ---------------------------------------------------------------- member chat
  function bubble(m, mine) {
    if (m.from === 'system') return `<div class="spsys">${esc(m.body)}</div>`;
    return `<div class="spm ${mine ? 'mine' : m.from}">${!mine && WHO[m.from] ? `<b>${WHO[m.from]}</b>` : ''}<div>${fmt(m.body)}</div><span>${when(m.at)}</span></div>`;
  }
  function drawChat() {
    const th = $('#sp_th'); if (!th) return;
    const st = S.thread ? S.thread.status : 'bot';
    $('#sp_state').innerHTML = st === 'human'
      ? '<span class="spdot on"></span> You\'re with the <b>PipsTribe team</b> - we\'ll reply here and you\'ll get a notification.'
      : '<span class="spdot"></span> The <b>assistant (bot)</b> answers instantly. It hands over to a person when it can\'t help.';
    $('#sp_human').hidden = st === 'human';
    th.innerHTML = (S.msgs.length ? S.msgs : [{ from: 'bot', at: Date.now() / 1000, body: "Hi! I'm the PipsTribe assistant - a bot. Ask me anything about the app, plans, Sigma, practice trading or the community. If I can't help, I'll connect you with a person from the team." }])
      .map(m => bubble(m, m.from === 'user')).join('') + (S.busy ? '<div class="spm bot typing"><b>🤖 PipsTribe assistant</b><div><i></i><i></i><i></i></div></div>' : '');
    th.scrollTop = th.scrollHeight;
  }
  async function load(after) {
    try {
      const d = await api('/api/public/support' + (after ? `?after=${after}` : ''));
      S.thread = d.thread || S.thread;
      if (after) S.msgs = S.msgs.concat(d.messages.filter(m => !S.msgs.some(x => x.id === m.id))); else S.msgs = d.messages;
      drawChat();
    } catch (e) { $('#sp_th').innerHTML = `<p class="warn">${esc(e.message)}</p>`; }
  }
  async function send(human) {
    const box = $('#sp_in'), body = box.value.trim();
    if (!body && !human) return;
    box.value = ''; S.busy = !human || !!body;
    if (body) S.msgs.push({ id: 'tmp', from: 'user', body, at: Date.now() / 1000 });
    drawChat();
    try {
      const d = await post('/api/public/support', { body, human: !!human });
      S.thread = d.thread; S.msgs = S.msgs.filter(m => m.id !== 'tmp').concat(d.messages.filter(m => !S.msgs.some(x => x.id === m.id)));
    } catch (e) { S.msgs = S.msgs.filter(m => m.id !== 'tmp'); box.value = body; toast(esc(e.message)); }
    S.busy = false; drawChat();
  }
  function page() {
    const el = $('#sp_body'); if (!el) return;
    if (!el.dataset.w) {
      el.dataset.w = 1;
      $('#sp_send').onclick = () => send(false);
      $('#sp_in').onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(false); } };
      $('#sp_human').onclick = () => { if (confirm('Connect with a person from the PipsTribe team? They\'ll reply here - usually within a day.')) send(true); };
      el.addEventListener('click', e => { const q = e.target.closest('[data-q]'); if (q) { $('#sp_in').value = q.dataset.q; send(false); } });
    }
    load();
    clearInterval(S.timer);
    S.timer = setInterval(() => {                    // new replies from the team while the chat is open
      if (location.hash !== '#support') return clearInterval(S.timer);
      if (!document.hidden && !S.busy) load(S.msgs.length ? Math.max(0, ...S.msgs.map(m => +m.id || 0)) : 0);
    }, 8000);
  }

  // ---------------------------------------------------------------- the team's inbox
  async function desk(tid) {
    const el = $('#sd_body'); if (!el) return;
    S.desk.tid = tid || null;
    if (!el.dataset.w) {
      el.dataset.w = 1;
      el.addEventListener('click', async e => {
        const f = e.target.closest('[data-sdf]'); if (f) { S.desk.status = f.dataset.sdf; return desk(); }
        const o = e.target.closest('[data-sdo]'); if (o) { e.preventDefault(); location.hash = '#supportdesk/' + o.dataset.sdo; return; }
        if (e.target.closest('#sd_back')) { location.hash = '#supportdesk'; return; }
        const st = e.target.closest('[data-sds]');
        if (st) { try { drawThread(await post(`/api/support/thread/${S.desk.tid}/status`, { status: st.dataset.sds })); toast('Updated'); } catch (err) { toast(esc(err.message)); } return; }
        if (e.target.closest('#sd_send')) return reply();
      });
      el.addEventListener('keydown', e => { if (e.target.id === 'sd_in' && e.key === 'Enter' && (e.ctrlKey || e.metaKey)) reply(); });
    }
    el.innerHTML = '<p class="muted">Loading…</p>';
    try {
      if (tid) drawThread(await api(`/api/support/thread/${tid}`));
      else drawList(await api(`/api/support/inbox?status=${S.desk.status}`));
    } catch (e) { el.innerHTML = `<p class="warn">${esc(e.message)}</p>`; }
    clearInterval(S.desk.timer);
    S.desk.timer = setInterval(async () => {
      if (!/^#supportdesk/.test(location.hash)) return clearInterval(S.desk.timer);
      if (document.hidden || ($('#sd_in') && $('#sd_in').value)) return;
      try { if (S.desk.tid) drawThread(await api(`/api/support/thread/${S.desk.tid}`)); else drawList(await api(`/api/support/inbox?status=${S.desk.status}`)); } catch (e) { }
    }, 15000);
  }
  function drawList(d) {
    const tabs = [['waiting', 'Waiting for us'], ['open', 'Open'], ['solved', 'Solved']].map(([k, l]) =>
      `<button class="tfb ${S.desk.status === k ? 'on' : ''}" data-sdf="${k}">${l}${k === 'waiting' && d.waiting ? ` (${d.waiting})` : ''}</button>`).join('');
    $('#sd_body').innerHTML = `<div class="chips">${tabs}</div><div class="box sdlist">${d.threads.length ? d.threads.map(t => `<a href="#" class="sdrow" data-sdo="${t.id}">
        <span class="sdst ${t.status}">${t.status === 'human' ? 'needs us' : t.status === 'bot' ? 'bot' : 'solved'}</span>
        <span class="nm"><b>${esc(t.who)}</b> <span class="muted small">${t.source === 'web' ? 'website' : 'app'}${t.plan ? ' · ' + esc(t.plan) : ''}</span>
        <span class="muted small">${t.last.from === 'user' ? '' : esc((t.last.from || '') + ': ')}${esc(t.last.body)}</span></span>
        <span class="dmmeta">${when(t.updated_at)}${t.unread ? `<b class="dmun">${t.unread}</b>` : ''}</span></a>`).join('') : '<p class="muted">Nothing here.</p>'}</div>`;
  }
  function drawThread(d) {
    const t = d.thread;
    const keep = $('#sd_in') ? $('#sd_in').value : '';
    $('#sd_body').innerHTML = `<div class="tkh"><button class="ghost" id="sd_back" aria-label="Back">←</button><div><b>${esc(t.who)}</b>
        <div class="muted small">${t.source === 'web' ? 'Website' : 'App'} · started ${when(t.created_at)}${t.email ? ` · <a href="mailto:${esc(t.email)}?subject=${encodeURIComponent('PipsTribe support')}">${esc(t.email)}</a>` : ''}</div></div>
        <span class="spacer"></span><span class="sdst ${t.status}">${t.status === 'human' ? 'needs us' : t.status}</span></div>
      <div class="sdacts">${t.status !== 'solved' ? '<button class="ghost sm" data-sds="solved">✓ Mark solved</button>' : '<button class="ghost sm" data-sds="human">Reopen</button>'}
        ${t.status === 'human' ? '<button class="ghost sm" data-sds="bot">Hand back to the bot</button>' : ''}</div>
      <div class="spth sdth">${d.messages.map(m => bubble(m, m.from === 'staff')).join('')}</div>
      ${t.source === 'web' ? '<p class="muted small">Website visitor: they see your reply if they come back to the chat. If it matters, email them too.</p>' : ''}
      <div class="spbar"><textarea id="sd_in" rows="2" maxlength="4000" placeholder="Reply as the PipsTribe team (Ctrl+Enter to send)">${esc(keep)}</textarea><button id="sd_send">Send</button></div>`;
    const th = $('#sd_body .sdth'); th.scrollTop = th.scrollHeight;
  }
  async function reply() {
    const box = $('#sd_in'), body = box.value.trim(); if (!body || !S.desk.tid) return;
    $('#sd_send').disabled = true;
    try { box.value = ''; drawThread(await post(`/api/support/thread/${S.desk.tid}/reply`, { body })); }
    catch (e) { box.value = body; toast(esc(e.message)); }
    const b = $('#sd_send'); if (b) b.disabled = false;
  }

  // the Support inbox row in Me, for admins (with the number waiting)
  async function staffRow() {
    try {
      const me = await Sigma.me(); if (!me || !(me.owner || me.role === 'admin')) return;
      const row = $('#me_sdesk'); if (row) row.hidden = false;
      const d = await api('/api/support/inbox?status=waiting');
      const line = $('#me_sdline'); if (line) line.textContent = d.waiting ? `${d.waiting} waiting for a reply` : 'No one waiting';
    } catch (e) { }
  }

  window.SigmaSupport = { page, desk, staffRow };
  if (location.hash === '#support') page();
  else if (/^#supportdesk/.test(location.hash)) desk(+(location.hash.split('/')[1] || 0));
  setTimeout(staffRow, 2500);
})();
