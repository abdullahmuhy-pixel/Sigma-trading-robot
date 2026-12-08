// Sigma community: live rooms (Supabase Realtime). Uses helpers from index.html: $, esc, toast, api, post,
// myProfile, avatarHTML, Sigma.
(function () {
  const C = { sb: null, me: null, staff: false, owner: false, rooms: [], room: null, msgs: [], profiles: {},
              channel: null, replyTo: null, loaded: false, oldest: null };
  const LIMIT = 60;
  const RANK = { free: 0, gold: 1, platinum: 2 };
  const locked = r => RANK[r.min_plan || 'free'] > (C.rank || 0);

  function when(ts) {
    const d = new Date(ts), now = new Date();
    const t = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    return d.toDateString() === now.toDateString() ? t : d.toLocaleDateString([], { day: '2-digit', month: 'short' }) + ' ' + t;
  }
  function textHTML(s) { return esc(s).replace(/\n/g, '<br>'); }
  function badge(p) {
    if (!p) return '';
    if (p.role === 'admin') return '<span class="bdg adm">admin</span>';
    if (p.role === 'moderator') return '<span class="bdg mod">mod</span>';
    return (p.is_verified ? '<span class="bdg ver">✓</span>' : '') + planBadge(p);
  }
  function planBadge(p) {
    if (!p || !['gold', 'platinum'].includes(p.plan) || (p.plan_until && new Date(p.plan_until) < new Date())) return '';
    return p.plan === 'gold' ? '<span class="bdg pg" title="Gold member">🥇</span>' : '<span class="bdg pp" title="Platinum member">💎</span>';
  }

  async function profilesFor(ids) {
    const need = [...new Set(ids)].filter(id => id && !C.profiles[id]);
    if (!need.length) return;
    const { data } = await C.sb.from('profiles').select('id,username,display_name,avatar_url,role,is_verified,plan,plan_until').in('id', need);
    (data || []).forEach(p => { C.profiles[p.id] = p; });
  }

  async function init() {
    if (C.loaded) return openRoom(C.want || (C.room && C.room.id));
    if (C.starting) return; C.starting = true;
    const { sb, session } = await Sigma.ready;
    if (!sb || !session) { $('#cm_msgs').innerHTML = '<p class="muted pad">Sign in with your Sigma account to join the community.</p>'; return; }
    C.sb = sb; C.me = session.user.id;
    const me = await Sigma.me(); C.owner = !!(me && me.owner); C.staff = C.owner || ['admin', 'moderator'].includes(me && me.role);
    let plan = C.staff ? 'platinum' : ((me && me.plan) || 'free');
    if (plan !== 'free' && me.plan_until && me.plan_until * 1000 < Date.now()) plan = 'free';
    C.rank = RANK[plan];
    if (!(await loadRooms())) { C.starting = false; return; }
    if (!C.rooms.length) {
      $('#cm_msgs').innerHTML = '<p class="muted pad">The community opens soon. You\'ll be able to chat here with traders from around the world.</p>';
      C.starting = false;
      return;
    }
    C.loaded = true;
    drawRooms();
    if (C.staff) staffBar();
    let last = null; try { last = localStorage.getItem('sigma_room'); } catch (e) {}
    openRoom(C.want && C.rooms.some(r => r.id === C.want) ? C.want : C.rooms.some(r => r.id === last) ? last : C.rooms[0].id);
  }

  const COLS = 'id,name,description,kind,icon,sort,locked,min_plan,owner_id,visibility,member_count';
  async function loadRooms() {
    const [{ data: rooms, error }, { data: mem }] = await Promise.all([
      C.sb.from('rooms').select(COLS).order('sort'),
      C.sb.from('group_members').select('room_id,role').eq('user_id', C.me)]);
    if (error) { $('#cm_msgs').innerHTML = `<p class="warn pad">${esc(error.message)}</p>`; return false; }
    C.roles = {}; (mem || []).forEach(m => { C.roles[m.room_id] = m.role; });
    // public groups you haven't joined live in the Groups directory, not in your room list
    C.rooms = (rooms || []).filter(r => r.kind !== 'group' || C.roles[r.id] || r.id === C.want || (C.room && C.room.id === r.id));
    return true;
  }
  const isGroupAdmin = r => r && r.kind === 'group' && ['owner', 'admin'].includes(C.roles[r.id]);

  function drawRooms() {
    const groups = [['lounge', 'Lounges'], ['group', 'My groups'], ['market', 'Markets'], ['session', 'Sessions']];
    $('#cm_rooms').innerHTML = groups.map(([k, label]) => {
      const rs = C.rooms.filter(r => r.kind === k);
      return rs.length ? `<div class="rg">${label}</div>` + rs.map(r =>
        `<button class="room ${C.room && C.room.id === r.id ? 'on' : ''} ${locked(r) ? 'lock' : ''}" data-room="${esc(r.id)}"><span>${esc(r.icon || '#')}</span>${esc(r.name)}${locked(r) ? '<span class="lk">🔒</span>' : (r.min_plan && r.min_plan !== 'free' ? `<span class="lk">${r.min_plan === 'gold' ? '🥇' : '💎'}</span>` : '')}</button>`).join('') : '';
    }).join('') + (C.rooms.some(r => r.kind === 'group') ? '' :
      '<div class="rg">My groups</div><a class="room" href="#groups"><span>➕</span>Find or create a group</a>');
  }

  async function openRoom(id) {
    let r = C.rooms.find(x => x.id === id);
    if (!r && id) {          // a public group opened from the directory (preview before joining)
      const { data } = await C.sb.from('rooms').select(COLS).eq('id', id).maybeSingle();
      if (data) { C.rooms.push(data); r = data; }
    }
    r = r || C.rooms[0];
    C.want = null;
    if (!r) return;
    C.room = r; C.msgs = []; C.oldest = null; C.replyTo = null; drawReply();
    try { localStorage.setItem('sigma_room', r.id); } catch (e) {}
    document.body.classList.remove('rooms-open');
    drawRooms();
    $('#cm_title').innerHTML = `${esc(r.icon || '#')} ${esc(r.name)}` + (r.kind === 'group'
      ? ` <a class="ginfo" href="#groups" data-group="${esc(r.id)}">Group page · ${r.member_count || 0} members →</a>` : '');
    $('#cm_desc').textContent = r.description || '';
    if (r.kind === 'group') {
      const mine = C.roles[r.id], canPost = C.staff || (mine && (!r.locked || isGroupAdmin(r)));
      $('#cm_text').disabled = $('#cm_send').disabled = !canPost;
      $('#cm_text').placeholder = !mine ? 'Join the group to chat' : canPost ? 'Message the group…' : 'Only the group\'s admins post here';
      if (C.channel) { C.sb.removeChannel(C.channel); C.channel = null; }
      $('#cm_msgs').innerHTML = '<p class="muted pad">Loading…</p>';
      await loadMore(true);
      subscribe();
      return;
    }
    $('#cm_text').placeholder = 'Message the room…';
    if (locked(r)) {
      if (C.channel) { C.sb.removeChannel(C.channel); C.channel = null; }
      const need = r.min_plan === 'platinum' ? 'Platinum' : 'Gold';
      $('#cm_msgs').innerHTML = `<div class="box pad lockbox"><h4>🔒 ${esc(r.name)} is for ${need} members</h4>
        <p class="muted">${esc(r.description || '')}</p><a class="btn" href="#plans">See ${need} →</a></div>`;
      $('#cm_text').disabled = $('#cm_send').disabled = true;
      return;
    }
    $('#cm_text').disabled = $('#cm_send').disabled = false;
    $('#cm_msgs').innerHTML = '<p class="muted pad">Loading…</p>';
    await loadMore(true);
    subscribe();
  }

  async function loadMore(first) {
    let q = C.sb.from('messages').select('id,room_id,user_id,body,reply_to,created_at,edited_at,deleted_at')
      .eq('room_id', C.room.id).order('created_at', { ascending: false }).limit(LIMIT);
    if (!first && C.oldest) q = q.lt('created_at', C.oldest);
    const roomAtStart = C.room.id;
    const { data, error } = await q;
    if (roomAtStart !== C.room.id) return;
    if (error) { $('#cm_msgs').innerHTML = `<p class="warn pad">${esc(error.message)}</p>`; return; }
    const rows = (data || []).reverse();
    await profilesFor(rows.map(m => m.user_id));
    C.msgs = first ? rows : rows.concat(C.msgs);
    if (rows.length) C.oldest = rows[0].created_at;
    draw(first ? 'bottom' : 'keep', rows.length === LIMIT);
  }

  function msgHTML(m) {
    const p = C.profiles[m.user_id] || { username: '…' };
    const mine = m.user_id === C.me;
    if (m.deleted_at) return `<div class="cm-m del" data-id="${m.id}"><div class="av xs"></div><div class="b"><i class="muted">message removed</i></div></div>`;
    const rep = m.reply_to ? C.msgs.find(x => x.id === m.reply_to) : null;
    const rp = rep ? (C.profiles[rep.user_id] || {}) : null;
    return `<div class="cm-m ${mine ? 'mine' : ''}" data-id="${m.id}">
      <div class="av xs" style="${p.avatar_url ? `background-image:url('${esc(p.avatar_url)}')` : ''}">${p.avatar_url ? '' : esc((p.display_name || p.username || '?').slice(0, 1).toUpperCase())}</div>
      <div class="b"><div class="h"><b>${esc(p.display_name || p.username)}</b> <span class="muted">@${esc(p.username)}</span> ${badge(p)}
        <span class="muted t">${when(m.created_at)}${m.edited_at ? ' · edited' : ''}</span></div>
        ${rep ? `<div class="quote">↪ <b>${esc(rp.username || '')}</b>: ${esc((rep.deleted_at ? 'message removed' : rep.body).slice(0, 120))}</div>` : ''}
        <div class="txt">${textHTML(m.body)}</div>
        <div class="acts"><button data-act="reply">Reply</button>${mine || C.staff || isGroupAdmin(C.room) ? '<button data-act="del">Remove</button>' : ''}
          ${!mine ? '<button data-act="report">Report</button>' : ''}${C.staff && !mine ? '<button data-act="ban">Ban…</button>' : ''}</div></div></div>`;
  }

  function draw(scroll, more) {
    const box = $('#cm_msgs');
    const before = box.scrollHeight - box.scrollTop;
    box.innerHTML = (more ? '<button class="ghost more" id="cm_more">Load earlier messages</button>' : '') +
      (C.msgs.length ? C.msgs.map(msgHTML).join('') : '<p class="muted pad">No messages yet - say hello 👋</p>');
    if (scroll === 'bottom') box.scrollTop = box.scrollHeight;
    else if (scroll === 'keep') box.scrollTop = box.scrollHeight - before;
  }

  function subscribe() {
    if (C.channel) C.sb.removeChannel(C.channel);
    const id = C.room.id;
    C.channel = C.sb.channel('room:' + id)
      .on('postgres_changes', { event: '*', schema: 'public', table: 'messages', filter: `room_id=eq.${id}` }, async ev => {
        if (!C.room || C.room.id !== id) return;
        const m = ev.new;
        await profilesFor([m.user_id]);
        const i = C.msgs.findIndex(x => x.id === m.id);
        const box = $('#cm_msgs'), atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
        if (i >= 0) C.msgs[i] = m; else C.msgs.push(m);
        draw(atBottom || m.user_id === C.me ? 'bottom' : 'stay', C.msgs.length >= LIMIT);
      })
      .subscribe();
  }

  function drawReply() {
    const r = C.replyTo && C.msgs.find(x => x.id === C.replyTo);
    $('#cm_reply').innerHTML = r ? `Replying to <b>@${esc((C.profiles[r.user_id] || {}).username || '')}</b>: ${esc(r.body.slice(0, 80))} <button class="x" id="cm_noreply">✕</button>` : '';
    $('#cm_reply').style.display = r ? 'block' : 'none';
  }

  async function send() {
    const t = $('#cm_text'), body = t.value.trim();
    if (!body || !C.room) return;
    $('#cm_send').disabled = true;
    const { error } = await C.sb.from('messages').insert({ room_id: C.room.id, body, reply_to: C.replyTo });
    $('#cm_send').disabled = false;
    if (error) return toast(esc(/Slow down/.test(error.message) ? 'Slow down - max 5 messages in 10 seconds.' :
      /row-level security/.test(error.message) ? 'You can\'t post here right now.' : error.message));
    t.value = ''; C.replyTo = null; drawReply(); t.focus();
  }

  async function act(kind, id) {
    const m = C.msgs.find(x => x.id === id); if (!m) return;
    if (kind === 'reply') { C.replyTo = id; drawReply(); $('#cm_text').focus(); return; }
    if (kind === 'del') {
      if (!confirm('Remove this message?')) return;
      const { error } = await C.sb.from('messages').update({ deleted_at: new Date().toISOString() }).eq('id', id);
      return error ? toast(esc(error.message)) : toast('Removed');
    }
    if (kind === 'report') {
      const reason = prompt('What\'s wrong with this message? (spam, scam, abuse, …)');
      if (!reason || reason.trim().length < 3) return;
      const { error } = await C.sb.from('reports').insert({ message_id: id, reason: reason.trim() });
      return toast(error ? (/duplicate/.test(error.message) ? 'You already reported this.' : esc(error.message)) : 'Thanks - a moderator will look at it.');
    }
    if (kind === 'ban') {
      const d = prompt('Ban this member for how many days? (type 0 for permanently). Their message will be removed.', '1');
      if (d === null) return;
      const days = parseFloat(d);
      try { await post('/api/mod/ban', { user_id: m.user_id, days: days > 0 ? days : null, message_id: id }); toast('Banned'); }
      catch (e) { toast(esc(e.message)); }
    }
  }

  // ----- staff: open/close switch (owner) and the reports queue
  async function staffBar() {
    let html = '';
    if (C.owner) {
      const s = await api('/api/admin/community').catch(() => null);
      if (s) html += `<span class="muted small">Community is <b class="${s.open ? 'long' : 'short'}">${s.open ? 'OPEN' : 'CLOSED'}</b> to members</span>
        ${s.env_forced ? '<span class="muted small">(SIGNUPS_OPEN is set in Render)</span>' : `<button class="ghost" id="cm_switch">${s.open ? 'Close it' : 'Open it'}</button>`}`;
    }
    const { count } = await C.sb.from('reports').select('id', { count: 'exact', head: true }).is('resolved_at', null);
    html += ` <button class="ghost" id="cm_reports">Reports${count ? ` (${count})` : ''}</button>`;
    $('#cm_staff').innerHTML = html; $('#cm_staff').style.display = 'flex';
  }

  async function showReports() {
    const { data } = await C.sb.from('reports').select('id,reason,created_at,message_id,reporter,messages(id,body,user_id,room_id,deleted_at)')
      .is('resolved_at', null).order('created_at').limit(50);
    const rows = data || [];
    await profilesFor(rows.flatMap(r => [r.reporter, r.messages && r.messages.user_id]));
    $('#cm_msgs').innerHTML = `<div class="pad"><h4>Open reports</h4>${rows.length ? rows.map(r => {
      const m = r.messages || {}, a = C.profiles[m.user_id] || {}, by = C.profiles[r.reporter] || {};
      return `<div class="box rep" data-rid="${r.id}" data-mid="${m.id}" data-uid="${esc(m.user_id || '')}">
        <div class="muted small">#${esc(m.room_id || '')} · reported by @${esc(by.username || '?')} · ${when(r.created_at)}</div>
        <div><b>@${esc(a.username || '?')}</b>: ${m.deleted_at ? '<i>already removed</i>' : textHTML(m.body || '')}</div>
        <div class="muted">Reason: ${esc(r.reason)}</div>
        <div class="acts"><button data-ract="remove">Remove message</button><button data-ract="ban">Ban…</button><button data-ract="dismiss">Dismiss</button></div></div>`;
    }).join('') : '<p class="muted">Nothing to review 🎉</p>'}<button class="ghost" id="cm_back">Back to the room</button></div>`;
  }

  async function reportAction(kind, el) {
    const rid = +el.dataset.rid, mid = +el.dataset.mid, uid = el.dataset.uid;
    if (kind === 'remove') await C.sb.from('messages').update({ deleted_at: new Date().toISOString() }).eq('id', mid);
    if (kind === 'ban') {
      const d = prompt('Ban for how many days? (0 = permanently)', '1'); if (d === null) return;
      try { await post('/api/mod/ban', { user_id: uid, days: parseFloat(d) > 0 ? parseFloat(d) : null, message_id: mid }); }
      catch (e) { return toast(esc(e.message)); }
    }
    await C.sb.from('reports').update({ resolved_at: new Date().toISOString(), resolved_by: C.me }).eq('id', rid);
    toast('Done'); showReports(); staffBar();
  }

  // ----- events
  document.addEventListener('click', e => {
    const room = e.target.closest('#cm_rooms .room'); if (room) return openRoom(room.dataset.room);
    if (e.target.id === 'cm_more') return loadMore(false);
    if (e.target.id === 'cm_noreply') { C.replyTo = null; return drawReply(); }
    if (e.target.id === 'cm_pick') return document.body.classList.toggle('rooms-open');
    if (e.target.id === 'cm_switch') {
      const open = /Open/.test(e.target.textContent);
      if (!confirm(open ? 'Open the community? Everyone with an account gets in (no more waitlist).' : 'Close the community to members?')) return;
      return post('/api/admin/community', { open }).then(staffBar).then(() => toast(open ? 'Community is open' : 'Community closed'));
    }
    if (e.target.id === 'cm_reports') return showReports();
    if (e.target.id === 'cm_back') return openRoom(C.room && C.room.id);
    const a = e.target.closest('.cm-m .acts button'); if (a) return act(a.dataset.act, +a.closest('.cm-m').dataset.id);
    const ra = e.target.closest('.rep .acts button'); if (ra) return reportAction(ra.dataset.ract, ra.closest('.rep'));
  });
  document.addEventListener('keydown', e => {
    if (e.target.id === 'cm_text' && e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
  });
  window.addEventListener('DOMContentLoaded', () => { const b = $('#cm_send'); if (b) b.onclick = send; });
  if (document.readyState !== 'loading') { const b = document.querySelector('#cm_send'); if (b) b.onclick = send; }
  async function openGroup(id) {
    C.want = id;
    if (!C.loaded) { location.hash = '#community'; return; }      // init() picks up C.want
    await loadRooms(); drawRooms(); await openRoom(id);
    if (location.hash !== '#community') location.hash = '#community';
  }
  async function refresh() { if (C.loaded) { await loadRooms(); drawRooms(); } }
  window.SigmaCommunity = { init, open: openGroup, refresh };
  if (location.hash === '#community') init();
})();
