// Direct messages with requests: a member asks first, the recipient accepts or declines, then they can chat.
// Uses helpers from index.html: $, esc, toast, Sigma.
(function () {
  const D = { sb: null, me: null, profiles: {}, reqs: [], tab: 'chats', other: null, msgs: [], ch: null, unread: 0 };
  const ic = n => `<svg class="i"><use href="#i-${n}"/></svg>`;
  const SAFE = `<div class="notice warnbox"><svg class="i"><use href="#i-shield"/></svg><div><b>Stay safe</b>
    <p>Never send money, pay for "account management" or share your MT5 / broker password with anyone you meet here - not even
    traders with great win rates or badges. PipsTribe staff will never ask. If you choose to, it's entirely at your own risk and
    PipsTribe isn't liable for any loss. Report anyone who asks.</p></div></div>`;
  const when = ts => { const d = new Date(ts), n = new Date(); return d.toDateString() === n.toDateString() ? d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : d.toLocaleDateString([], { day: 'numeric', month: 'short' }); };
  const av = p => `<div class="av xs" ${p && p.avatar_url ? `style="background-image:url('${esc(p.avatar_url)}')"` : ''}>${p && p.avatar_url ? '' : esc(((p && (p.display_name || p.username)) || '?').slice(0, 1).toUpperCase())}</div>`;
  const B = () => document.getElementById('dmp_body');            // the Chats screen (Community > Chats)
  const nm = p => esc((p && (p.display_name || p.username)) || 'member') + (window.pdSeal ? pdSeal(p) : '');

  async function ready() {
    if (D.sb) return true;
    const { sb, session } = await Sigma.ready;
    if (!sb || !session) { toast('Sign in with your PipsTribe account to send messages.'); return false; }
    D.sb = sb; D.me = session.user.id;
    D.sb.channel('dm:' + D.me)
      .on('postgres_changes', { event: 'INSERT', schema: 'public', table: 'dm_messages', filter: `recipient=eq.${D.me}` }, ev => onIncoming(ev.new))
      .on('postgres_changes', { event: '*', schema: 'public', table: 'dm_requests', filter: `recipient=eq.${D.me}` }, () => refresh())
      .on('postgres_changes', { event: 'UPDATE', schema: 'public', table: 'dm_requests', filter: `sender=eq.${D.me}` }, ev => {
        if (ev.new.status === 'accepted') toast('Your message request was accepted'); refresh(); })
      .subscribe();
    return true;
  }
  async function profiles(ids) {
    const need = [...new Set(ids)].filter(x => x && !D.profiles[x]);
    if (need.length) { const { data } = await D.sb.from('profiles').select('id,username,display_name,avatar_url,role,is_verified,plan,plan_until').in('id', need); (data || []).forEach(p => { D.profiles[p.id] = p; }); }
  }
  async function refresh() {
    if (!D.sb) return;
    const { data } = await D.sb.from('dm_requests').select('*').or(`sender.eq.${D.me},recipient.eq.${D.me}`).order('created_at', { ascending: false });
    D.reqs = data || [];
    const { count } = await D.sb.from('dm_messages').select('id', { count: 'exact', head: true }).eq('recipient', D.me).is('read_at', null).is('deleted_at', null);
    D.unread = (count || 0) + D.reqs.filter(r => r.recipient === D.me && r.status === 'pending').length;
    badge();
    if (location.hash === '#chats' && !D.other && !D.composing && B()) list();
  }
  function badge() {
    const b = $('#me_dmline'); if (b) b.textContent = D.unread ? `${D.unread} new` : 'Message requests and chats';
    document.querySelectorAll('nav [data-p="community"], .tabbar [data-p="community"]').forEach(a => a.classList.toggle('hasdot', D.unread > 0));
    document.querySelectorAll('.cmseg a[data-p="chats"]').forEach(a => {
      let c = a.querySelector('.cmun'); if (!c) { c = document.createElement('b'); c.className = 'cmun'; a.appendChild(c); }
      c.textContent = D.unread > 9 ? '9+' : D.unread || ''; c.hidden = !D.unread; });
  }
  function onIncoming(m) {
    if (D.other === m.sender) { D.msgs.push(m); thread(true); markRead(); return; }
    const p = D.profiles[m.sender]; toast(`New message from ${p ? nm(p) : 'a member'}`);
    refresh();
  }

  // ---------------------------------------------------------------- the Chats screen
  function wire() {
    const el = B(); if (!el || el.dataset.w) return; el.dataset.w = 1;
    el.onclick = onClick;
    el.onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey && e.target.id === 'dm_in') { e.preventDefault(); send(); } };
    el.oninput = e => { if (e.target.id === 'dm_find') findPeople(e.target.value); };
  }
  function modal() { wire(); if (location.hash !== '#chats') { D.keep = true; location.hash = '#chats'; } }
  function close() { D.other = null; D.composing = false; list(); }
  async function openInbox() { location.hash = '#chats'; }
  async function page() {
    wire();
    if (D.keep) { D.keep = false; return; }                 // a conversation is being opened (from a profile)
    if (!(await ready())) { B().innerHTML = '<p class="muted">Sign in to see your chats.</p>'; return; }
    D.other = null; D.composing = false;
    if (!D.reqs.length) B().innerHTML = '<p class="muted">Loading…</p>';
    await refresh(); list();
  }
  // new message: find someone by name
  let findSeq = 0;
  async function findPeople(q) {
    const my = ++findSeq, box = $('#dm_found'); if (!box) return;
    q = q.trim().replace(/^@/, '');
    if (q.length < 2) { box.innerHTML = '<p class="muted small">Type at least 2 letters of a username or name.</p>'; return; }
    let d; try { d = await api(`/api/search?q=${encodeURIComponent(q)}&kind=people`); } catch (e) { return; }
    if (my !== findSeq) return;
    const ppl = (d.people || []).filter(p => !p.me && !(window.PIPDESK_BLOCKED && PIPDESK_BLOCKED.has(p.id)));
    ppl.forEach(p => { if (!D.profiles[p.id]) D.profiles[p.id] = p; });
    box.innerHTML = ppl.length ? ppl.map(p => `<div class="dmrow">${av(p)}<span class="nm"><b>${nm(p)}</b><span class="muted small">@${esc(p.username)} · ${p.followers} follower${p.followers === 1 ? '' : 's'}</span></span>
        <button data-start="${esc(p.id)}">Message</button></div>`).join('') : `<p class="muted small">No traders match "${esc(q)}".</p>`;
  }
  function compose() {
    D.composing = true;
    B().innerHTML = `<div class="tkh"><button class="ghost" data-a="back" aria-label="Back">←</button><b style="font-size:17px">New message</b><span class="spacer"></span></div>
      <input id="dm_find" type="search" placeholder="Search by username or name" autocomplete="off" enterkeyhint="search">
      <div id="dm_found" class="dmlist"><p class="muted small">Type at least 2 letters of a username or name.</p></div>`;
    setTimeout(() => { const f = $('#dm_find'); if (f) f.focus(); }, 50);
  }

  async function list() {
    const accepted = D.reqs.filter(r => r.status === 'accepted');
    const incoming = D.reqs.filter(r => r.status === 'pending' && r.recipient === D.me);
    const sent = D.reqs.filter(r => r.status === 'pending' && r.sender === D.me);
    const other = r => r.sender === D.me ? r.recipient : r.sender;
    await profiles(D.reqs.map(other));
    let last = {};
    if (accepted.length) {
      const { data } = await D.sb.from('dm_messages').select('sender,recipient,body,created_at,read_at').is('deleted_at', null).order('created_at', { ascending: false }).limit(200);
      (data || []).forEach(m => { const o = m.sender === D.me ? m.recipient : m.sender; if (!last[o]) last[o] = m; if (m.recipient === D.me && !m.read_at) last[o].unread = (last[o].unread || 0) + 1; });
    }
    const tabs = `<div class="tkh"><b style="font-size:17px">Chats</b><span class="spacer"></span><button data-a="new">+ New message</button></div>
      <div class="themeseg dmtabs"><button data-tab="chats" class="${D.tab === 'chats' ? 'on' : ''}">Chats</button><button data-tab="req" class="${D.tab === 'req' ? 'on' : ''}">Requests${incoming.length ? ` (${incoming.length})` : ''}</button></div>`;
    let body;
    if (D.tab === 'chats') {
      const rows = accepted.map(r => ({ o: other(r), m: last[other(r)] })).sort((a, b) => new Date((b.m || {}).created_at || 0) - new Date((a.m || {}).created_at || 0));
      body = rows.length ? rows.map(({ o, m }) => `<a href="#" class="dmrow" data-open="${o}">${av(D.profiles[o])}<span class="nm"><b>${nm(D.profiles[o])}</b>
          <span class="muted small">${m ? esc((m.sender === D.me ? 'You: ' : '') + m.body.slice(0, 70)) : 'Say hello'}</span></span>
          <span class="dmmeta">${m ? when(m.created_at) : ''}${m && m.unread ? `<b class="dmun">${m.unread}</b>` : ''}</span></a>`).join('')
        : '<div class="box empty"><h4>No chats yet</h4><p class="muted">Tap <b>New message</b> to find a trader, or open anyone\'s profile and tap Message. They accept your request, then you can chat.</p></div>';
    } else {
      body = (incoming.length ? incoming.map(r => `<div class="dmreq">${av(D.profiles[r.sender])}<div class="nm"><b>${nm(D.profiles[r.sender])}</b> <span class="muted small">@${esc((D.profiles[r.sender] || {}).username || '')} · ${when(r.created_at)}</span>
          <p>${esc(r.message)}</p><div class="row" style="justify-content:flex-start;margin:0"><button data-acc="${r.id}">Accept</button><button class="ghost" data-dec="${r.id}">Decline</button>
          <button class="ghost danger" data-blk="${r.sender}">Block</button></div></div></div>`).join('') + SAFE
        : '<p class="muted small">No message requests.</p>')
        + (sent.length ? `<div class="grp">Sent - waiting for an answer</div>` + sent.map(r => `<div class="dmrow">${av(D.profiles[r.recipient])}<span class="nm"><b>${nm(D.profiles[r.recipient])}</b><span class="muted small">${esc(r.message.slice(0, 70))}</span></span>
          <button class="ghost" data-wd="${r.id}">Withdraw</button></div>`).join('') : '');
    }
    B().innerHTML = tabs + `<div class="dmlist">${body}</div>`;
  }

  // ---------------------------------------------------------------- start a conversation with someone
  async function start(uid) {
    if (!(await ready())) return;
    if (uid === D.me) return toast("That's you.");
    await refresh(); await profiles([uid]);
    const r = D.reqs.find(x => (x.sender === uid && x.recipient === D.me) || (x.recipient === uid && x.sender === D.me));
    modal();
    if (r && r.status === 'accepted') return openThread(uid);
    const p = D.profiles[uid];
    D.composing = true;
    const head = `<div class="tkh"><button class="ghost" data-a="back" aria-label="Back">←</button><b style="font-size:17px">Message ${nm(p)}</b></div>`;
    if (r && r.status === 'pending' && r.sender === D.me) { B().innerHTML = head + `<p class="muted">Your request is waiting for ${nm(p)} to accept it.</p><p class="small">"${esc(r.message)}"</p>`; return; }
    if (r && r.status === 'pending') { D.tab = 'req'; return list(); }
    if (r && r.status === 'declined') { B().innerHTML = head + `<p class="muted">${r.sender === D.me ? `${nm(p)} declined your message request.` : 'You declined their message request.'}</p>`; return; }
    B().innerHTML = head + `<p class="muted small" style="margin:0">${nm(p)} has to accept your request before you can chat. Introduce yourself and say why you're getting in touch.</p>
      <textarea id="dm_req" maxlength="500" rows="4" placeholder="Hi, I liked your gold analysis - how do you time London entries?"></textarea>
      ${SAFE}<p class="warn small" id="dm_msg"></p><button class="wide" data-req="${uid}">Send request</button>`;
  }

  // ---------------------------------------------------------------- a conversation
  async function openThread(uid) {
    D.other = uid; D.composing = false; await profiles([uid]);
    const p = D.profiles[uid];
    B().innerHTML = `<div class="tkh"><button class="ghost" data-a="back" aria-label="Back">←</button><a href="#@${esc((p || {}).username || '')}" class="dmwho">${av(p)}<b>${nm(p)}</b></a>
        <span class="spacer"></span><button class="ghost danger" data-blk="${uid}">Block</button></div>
      <div id="dm_th" class="dmth"><p class="muted small">Loading…</p></div>
      <div class="dmbar"><textarea id="dm_in" rows="1" maxlength="2000" placeholder="Message"></textarea><button data-a="send">Send</button></div>
      <p class="muted small" style="margin:4px 0 0">Never send money or your MT5 password to anyone here - you'd be doing it at your own risk.</p>`;
    const { data } = await D.sb.from('dm_messages').select('*').or(`and(sender.eq.${D.me},recipient.eq.${uid}),and(sender.eq.${uid},recipient.eq.${D.me})`)
      .is('deleted_at', null).order('created_at', { ascending: false }).limit(100);
    D.msgs = (data || []).reverse(); thread(); markRead();
  }
  function thread(stick) {
    const el = $('#dm_th'); if (!el) return;
    el.innerHTML = D.msgs.length ? D.msgs.map(m => `<div class="dmm ${m.sender === D.me ? 'mine' : ''}" data-id="${m.id}"><div>${esc(m.body).replace(/\n/g, '<br>')}</div>
        <span>${when(m.created_at)}${m.sender === D.me ? ` <button data-del="${m.id}" aria-label="Delete">${ic('trash')}</button>` : ''}</span></div>`).join('')
      : '<p class="muted small">Request accepted - say hello.</p>';
    el.scrollTop = el.scrollHeight;
  }
  async function markRead() {
    if (!D.other) return;
    await D.sb.from('dm_messages').update({ read_at: new Date().toISOString() }).eq('recipient', D.me).eq('sender', D.other).is('read_at', null);
    refresh();
  }
  async function send() {
    const box = $('#dm_in'), body = box.value.trim(); if (!body || !D.other) return;
    box.value = '';
    const { data, error } = await D.sb.from('dm_messages').insert({ recipient: D.other, body }).select().single();
    if (error) { box.value = body; return toast(esc(error.message.includes('row-level') ? "Can't send - the request isn't accepted or one of you blocked the other." : error.message)); }
    D.msgs.push(data); thread();
  }

  async function onClick(e) {
    const b = e.target.closest('button, a.dmrow'); if (!b) return;
    const d = b.dataset;
    if (b.tagName === 'A') e.preventDefault();
    try {
      if (d.a === 'x') return close();
      if (d.a === 'back') { D.other = null; D.composing = false; return list(); }
      if (d.a === 'new') return compose();
      if (d.start) return start(d.start);
      if (d.a === 'send') return send();
      if (d.tab) { D.tab = d.tab; return list(); }
      if (d.open) return openThread(d.open);
      if (d.req) {
        const msg = $('#dm_req').value.trim(); if (!msg) { $('#dm_msg').textContent = 'Write a short introduction first.'; return; }
        const { error } = await D.sb.from('dm_requests').insert({ recipient: d.req, message: msg });
        if (error) { $('#dm_msg').textContent = error.message.includes('row-level') ? "You can't send a request to this member (you already asked, they blocked you, or you've hit today's limit)." : error.message; return; }
        toast('Request sent - you can chat once they accept'); D.composing = false; D.tab = 'req'; await refresh(); return list();
      }
      if (d.acc || d.dec) {
        const { error } = await D.sb.from('dm_requests').update({ status: d.acc ? 'accepted' : 'declined', responded_at: new Date().toISOString() }).eq('id', +(d.acc || d.dec));
        if (error) return toast(esc(error.message));
        await refresh();
        if (d.acc) { const r = D.reqs.find(x => x.id === +d.acc); if (r) return openThread(r.sender); }
        return list();
      }
      if (d.wd) { await D.sb.from('dm_requests').delete().eq('id', +d.wd); await refresh(); return list(); }
      if (d.del) { if (!confirm('Delete this message for both of you?')) return; await D.sb.from('dm_messages').update({ deleted_at: new Date().toISOString() }).eq('id', +d.del);
        D.msgs = D.msgs.filter(m => m.id !== +d.del); return thread(); }
      if (d.blk) {
        if (!confirm('Block this member? They can\'t message you or send requests, and you won\'t see their messages.')) return;
        const { error } = await D.sb.from('user_blocks').insert({ blocked: d.blk });
        if (error && !String(error.message).includes('duplicate')) return toast(esc(error.message));
        if (window.PIPDESK_BLOCKED) PIPDESK_BLOCKED.add(d.blk);
        const r = D.reqs.find(x => x.sender === d.blk && x.recipient === D.me && x.status === 'pending');
        if (r) await D.sb.from('dm_requests').update({ status: 'declined', responded_at: new Date().toISOString() }).eq('id', r.id);
        toast('Blocked'); D.other = null; await refresh(); return list();
      }
    } catch (err) { toast(esc(err.message)); }
  }

  window.PDDM = { inbox: openInbox, start, page };
  if (location.hash === '#chats') page();
  // unread count for the Me tab, once signed in
  setTimeout(async () => { try { const { sb, session } = await Sigma.ready; if (sb && session && await ready()) refresh(); } catch (e) { } }, 3000);
  setInterval(() => { if (D.sb && !document.hidden) refresh(); }, 120000);
})();
