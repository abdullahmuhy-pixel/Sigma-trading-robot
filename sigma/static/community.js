// Sigma community: live rooms (Supabase Realtime). Uses helpers from index.html: $, esc, toast, api, post,
// myProfile, avatarHTML, Sigma.
(function () {
  const C = { sb: null, me: null, staff: false, owner: false, rooms: [], all: [], room: null, msgs: [], profiles: {},
              channel: null, replyTo: null, loaded: false, oldest: null };
  const LIMIT = 60;
  const RANK = { free: 0, gold: 1, platinum: 2 };
  const locked = r => { const g = (r && r.parent_id && C.all && C.all.find(x => x.id === r.parent_id)) || r; return g.kind !== 'group' && RANK[g.min_plan || 'free'] > (C.rank || 0); };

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
    if (!sb || !session) { $('#cm_msgs').innerHTML = '<p class="muted pad">Sign in with your PipsTribe account to join the community.</p>'; return; }
    C.sb = sb; C.me = session.user.id;
    // everyone is in General from sign-up: show the safety warning the first time they open the community
    // shown once per account (saved on the account, so it isn't asked again on any device)
    const seen = 'pd_safety:' + C.me;
    let ok = false; try { ok = !!localStorage.getItem(seen); } catch (e) { }
    if (!ok) { try { ok = (await api('/api/safety')).ack; } catch (e) { } }
    if (!ok) {
      if (!(await window.safetyGate('the PipsTribe community', 'Enter the community'))) { C.starting = false; location.hash = '#home'; return; }
      post('/api/safety', {}).catch(() => {});
    }
    try { localStorage.setItem(seen, '1'); } catch (e) { }
    const me = await Sigma.me(); C.owner = !!(me && me.owner); C.staff = C.owner || ['admin', 'moderator'].includes(me && me.role);
    let plan = C.staff ? 'platinum' : ((me && me.plan) || 'free');
    if (plan !== 'free' && me.plan_until && me.plan_until * 1000 < Date.now()) plan = 'free';
    C.rank = RANK[plan];
    if (!(await loadRooms())) { C.starting = false; return; }
    await loadBlocks();
    if (!C.rooms.length) {
      $('#cm_msgs').innerHTML = '<p class="muted pad">The community opens soon. You\'ll be able to chat here with traders from around the world.</p>';
      C.starting = false;
      return;
    }
    C.loaded = true;
    drawRooms();
    if (C.staff) staffBar();
    let last = null; try { last = localStorage.getItem('sigma_room'); } catch (e) {}
    openRoom(C.want && C.all.some(r => r.id === C.want) ? C.want : C.all.some(r => r.id === last) ? last : C.rooms[0].id);
  }

  const COLS = 'id,name,description,kind,icon,sort,locked,min_plan,owner_id,visibility,member_count,parent_id,channel_type,official';
  const byId = id => C.all.find(x => x.id === id);
  const root = r => (r && r.parent_id && byId(r.parent_id)) || r;
  async function loadRooms() {
    const [{ data: rooms, error }, { data: mem }] = await Promise.all([
      C.sb.from('rooms').select(COLS).order('sort'),
      C.sb.from('group_members').select('room_id,role').eq('user_id', C.me)]);
    if (error) { $('#cm_msgs').innerHTML = `<p class="warn pad">${esc(error.message)}</p>`; return false; }
    C.roles = {}; (mem || []).forEach(m => { C.roles[m.room_id] = m.role; });
    const keep = C.all ? C.all.filter(r => r._preview) : [];
    C.all = (rooms || []).concat(keep.filter(k => !(rooms || []).some(r => r.id === k.id)));
    // public groups you haven't joined live in the Groups directory, not in your room list
    const cur = C.room && root(C.room);
    C.rooms = C.all.filter(r => r.kind !== 'channel' && (r.kind !== 'group' || r.official || C.roles[r.id] || r.id === C.want || (cur && cur.id === r.id)));
    return true;
  }
  const kids = id => C.all.filter(x => x.parent_id === id).sort((a, b) => (a.sort || 0) - (b.sort || 0));
  const isGroupAdmin = r => { const g = root(r); return !!g && g.kind === 'group' && ['owner', 'admin'].includes(C.roles[g.id]); };
  const isGroupMod = r => { const g = root(r); return !!g && g.kind === 'group' && ['owner', 'admin', 'moderator'].includes(C.roles[g.id]); };

  function drawRooms() {
    const groups = [['official', 'Official groups'], ['lounge', 'Lounges'], ['group', 'My groups'], ['market', 'Markets'], ['session', 'Sessions']];
    const active = C.room && root(C.room);
    const chan = (c, on) => `<button class="room chan ${on ? 'on' : ''}" data-room="${esc(c.id)}"><span>${esc(c.icon || '#')}</span>${esc(c.name)}${c.locked ? '<span class="lk" title="Admins post here">📣</span>' : ''}</button>`;
    $('#cm_rooms').innerHTML = groups.map(([k, label]) => {
      const rs = C.rooms.filter(r => k === 'official' ? r.kind === 'group' && r.official : k === 'group' ? r.kind === 'group' && !r.official : r.kind === k);
      return rs.length ? `<div class="rg">${label}</div>` + rs.map(r => {
        const open = active && active.id === r.id, ch = kids(r.id);
        return `<button class="room ${open ? 'open' : ''} ${locked(r) ? 'lock' : ''}" data-room="${esc(r.id)}"><span>${esc(r.icon || '#')}</span>${esc(r.name)}${locked(r) ? '<span class="lk">🔒</span>' : (r.min_plan && r.min_plan !== 'free' ? `<span class="lk">${r.min_plan === 'gold' ? '🥇' : '💎'}</span>` : r.kind === 'group' && !C.roles[r.id] ? '<span class="lk n" title="Not joined">＋</span>' : ch.length ? `<span class="lk n">${open ? '▾' : '▸'}</span>` : '')}</button>` +
          (open && ch.length && !locked(r) ? `<div class="chans">${chan({ id: r.id, icon: '💬', name: 'chat' }, C.room.id === r.id)}${ch.map(c => chan(c, C.room.id === c.id)).join('')}</div>` : '');
      }).join('') : '';
    }).join('') + (C.rooms.some(r => r.kind === 'group' && !r.official) ? '' :
      '<div class="rg">My groups</div><a class="room" href="#groups"><span>➕</span>Find or create a group</a>');
  }

  async function openRoom(id) {
    let r = id && byId(id);
    if (!r && id) {          // a public group opened from the directory (preview before joining)
      const { data } = await C.sb.from('rooms').select(COLS).or(`id.eq.${id},parent_id.eq.${id}`);
      (data || []).forEach(x => { if (!byId(x.id)) { x._preview = true; C.all.push(x); } });
      r = byId(id);
      if (r && r.kind === 'group' && !C.rooms.includes(r)) C.rooms.push(r);
    }
    r = r || C.rooms[0];
    C.want = null;
    if (!r) return;
    C.room = r; C.msgs = []; C.oldest = null; C.replyTo = null; drawReply(); clearPending();
    try { localStorage.setItem('sigma_room', r.id); } catch (e) {}
    document.body.classList.remove('rooms-open');
    drawRooms();
    const g = root(r), isChan = r.kind === 'channel';
    $('#cm_title').innerHTML = (isChan ? `<span class="muted">${esc(g.icon || '')} ${esc(g.name)} ›</span> ${esc(r.icon || '#')} ${esc(r.name)}`
      : `${esc(r.icon || '#')} ${esc(r.name)}`) + (g.kind === 'group'
      ? ` <a class="ginfo" href="#groups" data-group="${esc(g.id)}">Group page · ${g.member_count || 0} member${(g.member_count || 0) === 1 ? '' : 's'} →</a>` : '');
    $('#cm_desc').textContent = r.description || (isChan ? '' : g.description || '');
    if (C.channel) { C.sb.removeChannel(C.channel); C.channel = null; }
    if (g.kind === 'group') {
      const mine = C.roles[g.id], canPost = C.staff || (mine && (!r.locked || isGroupAdmin(g)));
      setCompose(canPost, !mine ? 'Join the group to chat' : canPost ? `Message #${isChan ? r.name : 'chat'}…` : 'Only the group\'s admins post here');
      if (!mine) $('#cm_title').insertAdjacentHTML('beforeend', ` <button class="joinbtn" id="cm_join" data-g="${esc(g.id)}">Join group</button>`);
    } else if (locked(g)) {
      const need = g.min_plan === 'platinum' ? 'Platinum' : 'Gold';
      $('#cm_msgs').innerHTML = `<div class="box pad lockbox"><h4>🔒 ${esc(g.name)} is for ${need} members</h4>
        <p class="muted">${esc(g.description || '')}</p><a class="btn" href="#plans">See ${need} →</a></div>`;
      setCompose(false, 'Upgrade to chat here');
      return;
    } else {
      const canPost = !r.locked || C.staff;
      setCompose(canPost, canPost ? `Message #${isChan ? r.name : 'chat'}…` : 'Only the PipsTribe team posts here');
    }
    $('#cm_msgs').innerHTML = '<p class="muted pad">Loading…</p>';
    await loadMore(true);
    subscribe();
  }
  function setCompose(on, placeholder) {
    ['#cm_text', '#cm_send', '#cm_mic'].forEach(s => { const e = $(s); if (e) e.disabled = !on; });
    const f = $('#cm_file'); if (f) f.disabled = !on;
    $('#cm_attach').classList.toggle('off', !on);
    $('#cm_text').placeholder = placeholder;
  }

  async function loadMore(first) {
    let q = C.sb.from('messages').select('id,room_id,user_id,body,reply_to,created_at,edited_at,deleted_at,attachment_path,attachment_type,mod_reason')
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
    urlsFor(rows);
    draw(first ? 'bottom' : 'keep', rows.length === LIMIT);
  }

  async function loadBlocks() {
    const { data } = await C.sb.from('user_blocks').select('blocked');
    C.blocked = new Set((data || []).map(b => b.blocked));
    window.PIPDESK_BLOCKED = C.blocked;
  }
  function msgHTML(m) {
    if (C.blocked && C.blocked.has(m.user_id)) return `<div class="cm-m del" data-id="${m.id}"><div class="av xs"></div><div class="b"><i class="muted">message from someone you blocked</i></div></div>`;
    const p = C.profiles[m.user_id] || { username: '…' };
    const mine = m.user_id === C.me;
    if (m.mod_reason) return m.user_id === C.me ? `<div class="cm-m del modded" data-id="${m.id}"><div class="av xs"></div><div class="b"><div class="txt">🛡️ Your message was removed by PipsTribe's moderation robot: ${esc(m.mod_reason)}. Repeated removals suspend posting for 24 hours.</div></div></div>` : '';
    if (m.deleted_at) return `<div class="cm-m del" data-id="${m.id}"><div class="av xs"></div><div class="b"><i class="muted">message removed</i></div></div>`;
    const rep = m.reply_to ? C.msgs.find(x => x.id === m.reply_to) : null;
    const rp = rep ? (C.profiles[rep.user_id] || {}) : null;
    return `<div class="cm-m ${mine ? 'mine' : ''}" data-id="${m.id}">
      <div class="av xs" style="${p.avatar_url ? `background-image:url('${esc(p.avatar_url)}')` : ''}">${p.avatar_url ? '' : esc((p.display_name || p.username || '?').slice(0, 1).toUpperCase())}</div>
      <div class="b"><div class="h"><b>${esc(p.display_name || p.username)}</b> <span class="muted">@${esc(p.username)}</span> ${badge(p)}
        <span class="muted t">${when(m.created_at)}${m.edited_at ? ' · edited' : ''}</span></div>
        ${rep ? `<div class="quote">↪ <b>${esc(rp.username || '')}</b>: ${esc((rep.deleted_at ? 'message removed' : rep.body).slice(0, 120))}</div>` : ''}
        ${m.attachment_path ? attHTML(m) : ''}${m.body && m.body.trim() ? `<div class="txt">${textHTML(m.body)}</div>` : ''}
        <div class="acts"><button data-act="reply">Reply</button>${mine || C.staff || isGroupMod(C.room) ? '<button data-act="del">Remove</button>' : ''}
          ${!mine ? '<button data-act="dm">Message</button><button data-act="report">Report</button><button data-act="block">Block</button>' : ''}${C.staff && !mine ? '<button data-act="ban">Ban…</button>' : ''}</div></div></div>`;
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
        urlsFor([m]);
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

  // ---------------- attachments: photos / charts and voice notes (private chat-media bucket)
  C.urls = {};
  async function urlsFor(rows) {
    const need = [...new Set(rows.map(m => m.attachment_path).filter(p => p && !C.urls[p]))];
    if (!need.length) return;
    const { data } = await C.sb.storage.from('chat-media').createSignedUrls(need, 6 * 3600);
    (data || []).forEach(x => { if (x.signedUrl) C.urls[x.path] = x.signedUrl; });
    draw('stay', C.msgs.length >= LIMIT);
  }
  function attHTML(m) {
    const u = C.urls[m.attachment_path];
    if (!u) return `<div class="att wait">${m.attachment_type === 'audio' ? '🎙️ voice note' : '🖼️ photo'}…</div>`;
    return m.attachment_type === 'audio' ? `<audio class="att" controls preload="none" src="${esc(u)}"></audio>`
      : `<a href="${esc(u)}" target="_blank" rel="noopener"><img class="att" loading="lazy" src="${esc(u)}" alt="photo"></a>`;
  }
  function clearPending() {
    if (C.rec) { try { C.rec.stop(); } catch (e) {} C.rec = null; }
    C.pending = null; const b = $('#cm_att'); if (b) { b.innerHTML = ''; b.style.display = 'none'; }
    const mic = $('#cm_mic'); if (mic) mic.innerHTML = '<svg class="i"><use href="#i-mic"/></svg>';
  }
  function showPending() {
    const p = C.pending, box = $('#cm_att');
    box.innerHTML = `${p.type === 'image' ? `<img src="${p.preview}">` : `<audio controls src="${p.preview}"></audio>`}
      <span class="muted small">${p.type === 'image' ? 'Photo ready - add a caption and send' : `Voice note ${p.secs ? p.secs + 's' : ''} ready`}</span>
      <button class="x" id="cm_unatt">✕</button>`;
    box.style.display = 'flex';
  }
  async function shrink(file) {          // photos: max 1600 px, JPEG - fast to load on phones
    if (file.type === 'image/gif' || file.size < 400000) return file;
    const img = await createImageBitmap(file).catch(() => null);
    if (!img) return file;
    const k = Math.min(1, 1600 / Math.max(img.width, img.height));
    const c = document.createElement('canvas'); c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
    c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
    return await new Promise(res => c.toBlob(b => res(b || file), 'image/jpeg', 0.85));
  }
  async function pickFile(f) {
    if (!f) return;
    if (!/^image\//.test(f.type) && !/^audio\//.test(f.type)) return toast('Photos and audio only.');
    const blob = /^image\//.test(f.type) ? await shrink(f) : f;
    if (blob.size > 5 * 1024 * 1024) return toast('That file is over 5 MB.');
    C.pending = { blob, type: /^image\//.test(f.type) ? 'image' : 'audio', preview: URL.createObjectURL(blob),
                  ext: (blob.type.split('/')[1] || 'bin').split(';')[0].replace('mpeg', 'mp3').replace('jpeg', 'jpg') };
    showPending();
  }
  async function toggleMic() {
    if (C.rec) { C.rec.stop(); return; }
    if (!navigator.mediaDevices || !window.MediaRecorder) return toast('Voice notes aren\'t supported in this browser - attach an audio file instead.');
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); } catch (e) { return toast('Allow the microphone to record a voice note.'); }
    const type = ['audio/webm', 'audio/mp4', 'audio/ogg'].find(t => MediaRecorder.isTypeSupported(t)) || '';
    const rec = new MediaRecorder(stream, type ? { mimeType: type } : undefined), parts = [], t0 = Date.now();
    C.rec = rec;
    rec.ondataavailable = e => e.data.size && parts.push(e.data);
    rec.onstop = () => {
      stream.getTracks().forEach(t => t.stop()); clearInterval(C.tick); C.rec = null;
      const base = (rec.mimeType || type || 'audio/webm').split(';')[0];
      const blob = new Blob(parts, { type: base });
      $('#cm_mic').innerHTML = '<svg class="i"><use href="#i-mic"/></svg>';
      if (blob.size < 1000) return;
      C.pending = { blob, type: 'audio', preview: URL.createObjectURL(blob), ext: base.split('/')[1], secs: Math.round((Date.now() - t0) / 1000) };
      showPending();
    };
    rec.start();
    C.tick = setInterval(() => {
      const s2 = Math.round((Date.now() - t0) / 1000);
      $('#cm_mic').textContent = `■ ${Math.floor(s2 / 60)}:${String(s2 % 60).padStart(2, '0')}`;
      if (s2 >= 120) rec.stop();                    // voice notes up to 2 minutes
    }, 250);
  }

  async function send() {
    const t = $('#cm_text'), body = t.value.trim();
    if ((!body && !C.pending) || !C.room || C.rec) return;
    $('#cm_send').disabled = true;
    const row = { room_id: C.room.id, body, reply_to: C.replyTo };
    if (C.pending) {
      const path = `${C.room.id}/${C.me}/${Date.now()}-${Math.random().toString(36).slice(2, 8)}.${C.pending.ext}`;
      const { error: up } = await C.sb.storage.from('chat-media').upload(path, C.pending.blob, { contentType: C.pending.blob.type, upsert: false });
      if (up) { $('#cm_send').disabled = false; return toast(esc(/row-level|policy/i.test(up.message) ? 'You can\'t post here right now.' : 'Upload failed: ' + up.message)); }
      Object.assign(row, { attachment_path: path, attachment_type: C.pending.type });
    }
    const { error } = await C.sb.from('messages').insert(row);
    $('#cm_send').disabled = false;
    if (error) return toast(esc(/Slow down/.test(error.message) ? 'Slow down - max 5 messages in 10 seconds.' :
      /row-level security/.test(error.message) ? 'You can\'t post here right now - the room may be admins-only, or you\'re suspended from posting after moderation removals.' : error.message));
    t.value = ''; C.replyTo = null; drawReply(); clearPending(); t.focus();
  }

  async function act(kind, id) {
    const m = C.msgs.find(x => x.id === id); if (!m) return;
    if (kind === 'dm') { if (window.PDDM) PDDM.start(m.user_id); return; }
    if (kind === 'reply') { C.replyTo = id; drawReply(); $('#cm_text').focus(); return; }
    if (kind === 'del') {
      if (!confirm('Remove this message?')) return;
      const { error } = await C.sb.from('messages').update({ deleted_at: new Date().toISOString() }).eq('id', id);
      return error ? toast(esc(error.message)) : toast('Removed');
    }
    if (kind === 'block') {
      const p = C.profiles[m.user_id] || {};
      if (!confirm(`Block @${p.username || 'this member'}? You won't see their messages or ideas. They aren't told. You can unblock them from their profile.`)) return;
      const { error } = await C.sb.from('user_blocks').insert({ blocked: m.user_id });
      if (error && !/duplicate/.test(error.message)) return toast(esc(error.message));
      C.blocked.add(m.user_id); draw('stay', C.msgs.length >= LIMIT); return toast('Blocked. Report them too if they broke the rules.');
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
  document.addEventListener('click', async e => {
    const room = e.target.closest('#cm_rooms .room'); if (room) return openRoom(room.dataset.room);
    if (e.target.id === 'cm_more') return loadMore(false);
    if (e.target.id === 'cm_noreply') { C.replyTo = null; return drawReply(); }
    if (e.target.id === 'cm_unatt') return clearPending();
    if (e.target.id === 'cm_join') {
      const gid = e.target.dataset.g, btn = e.target;
      const g = (C.all || []).find(x => x.id === gid);
      if (!(await window.safetyGate(g ? g.name : 'this group'))) return;
      btn.disabled = true;
      return post(`/api/groups/${gid}/join`, {}).then(async () => { toast('Joined!'); await loadRooms(); await openRoom(C.room.id); })
        .catch(err => { btn.disabled = false; if (!err.plan) toast(esc(err.message)); });
    }
    if (e.target.id === 'cm_mic') return toggleMic();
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
  document.addEventListener('change', e => { if (e.target.id === 'cm_file') { pickFile(e.target.files[0]); e.target.value = ''; } });
  window.addEventListener('DOMContentLoaded', () => { const b = $('#cm_send'); if (b) b.onclick = send; });
  if (document.readyState !== 'loading') { const b = document.querySelector('#cm_send'); if (b) b.onclick = send; }
  async function openGroup(id) {
    C.want = id;
    if (!C.loaded) { location.hash = '#community'; return; }      // init() picks up C.want
    await loadRooms(); drawRooms(); await openRoom(id);
    if (location.hash !== '#community') location.hash = '#community';
  }
  async function refresh() { if (C.loaded) { await loadRooms(); drawRooms(); } }
  // ---------------- share a Sigma analysis into a room or one of your groups (from the analysis card)
  const fmt = x => x == null ? '-' : (+x < 10 ? (+x).toFixed(5) : (+x).toFixed(2));
  function analysisText(a, note) {
    const rr = a.stop_loss && a.entry ? Math.abs(a.take_profit - a.entry) / Math.abs(a.entry - a.stop_loss) : null;
    return [note ? note.trim() + '\n' : '',
      `Sigma's analysis: ${a.order_type} ${a.symbol} ${a.timeframe}${a.setup_type ? ' - ' + a.setup_type : ''}`,
      `Entry ${fmt(a.entry)} · Stop ${fmt(a.stop_loss)} · Target ${fmt(a.take_profit)}${rr ? ` (${rr.toFixed(1)}R)` : ''}`,
      `P(win) ${a.p_win_calibrated != null ? Math.round(a.p_win_calibrated * 1000) / 10 + '%' : '-'} · ${a.is_signal ? 'confirmed signal' : 'lean only, not a signal'}`,
      'Analysis, not financial advice.'].join('\n').trim().slice(0, 1900);
  }
  async function ensure() {
    if (C.sb && C.all && C.all.length) return true;
    const { sb, session } = await Sigma.ready;
    if (!sb || !session) return false;
    C.sb = sb; C.me = session.user.id;
    const me = await Sigma.me(); C.owner = !!(me && me.owner); C.staff = C.owner || ['admin', 'moderator'].includes(me && me.role);
    let plan = C.staff ? 'platinum' : ((me && me.plan) || 'free');
    if (plan !== 'free' && me.plan_until && me.plan_until * 1000 < Date.now()) plan = 'free';
    C.rank = RANK[plan];
    return await loadRooms();
  }
  function targets() {
    // places you can post: lounges, sessions, official groups and the groups you belong to - each one's #share-analysis
    // channel if it has one, otherwise its chat
    const tops = C.all.filter(r => !r.parent_id && r.kind !== 'channel' && !locked(r) && !r._preview &&
      (r.kind !== 'group' || C.roles[r.id] || (r.official && C.staff)) && (r.kind === 'group' || r.kind === 'lounge' || r.kind === 'session' || r.kind === 'market'));
    const order = r => r.kind === 'group' && !r.official ? 0 : r.kind === 'group' ? 1 : r.kind === 'lounge' ? 2 : 3;
    return tops.sort((x, y) => order(x) - order(y) || (x.sort || 0) - (y.sort || 0)).map(r => {
      const ch = C.all.find(c => c.parent_id === r.id && c.channel_type === 'analysis' && !c.locked);
      const label = r.kind === 'group' && !r.official ? (r.visibility === 'private' ? 'Private group' : 'Public group') : r.kind === 'group' ? 'Official group' : r.kind === 'lounge' ? 'Lounge' : 'Session';
      return { id: (ch || r).id, name: r.name, icon: r.icon, label, chan: ch ? '#' + ch.name : 'chat' };
    });
  }
  async function shareOpen(a) {
    let m = $('#cshm');
    if (!m) {
      document.body.insertAdjacentHTML('beforeend', `<div id="cshm" class="modal"><div class="card indc">
        <div class="tkh"><b style="font-size:17px">Share to the community</b><button class="ghost" id="csh_x" aria-label="Close"><svg class="i"><use href="#i-close"/></svg></button></div>
        <div id="csh_b"></div></div></div>`);
      m = $('#cshm');
      m.onclick = e => { if (e.target === m || e.target.closest('#csh_x')) m.classList.remove('on'); };
    }
    m.classList.add('on'); $('#csh_b').innerHTML = '<p class="muted small">Loading your rooms and groups…</p>';
    let ok = false;
    try { ok = await ensure(); } catch (e) { ok = false; }
    if (!ok) { $('#csh_b').innerHTML = '<p class="muted small">The community isn\'t open for your account yet.</p>'; return; }
    let ack = false; try { ack = (await api('/api/safety')).ack; } catch (e) { }
    if (!ack) {
      m.classList.remove('on');
      if (!(await window.safetyGate('the PipsTribe community', 'Continue'))) return;
      post('/api/safety', {}).catch(() => { }); m.classList.add('on');
    }
    const T = targets(), img = C.rank >= 1 && !!window.PDShare;
    if (!T.length) { $('#csh_b').innerHTML = '<p class="muted small">No rooms you can post in yet. Join a group from Community → Groups.</p>'; return; }
    $('#csh_b').innerHTML = `<div class="cshprev"><pre>${esc(analysisText(a, ''))}</pre>${img ? '<span class="muted small">+ the PipsTribe image card</span>' : '<span class="muted small">Gold and Platinum also attach the PipsTribe image card.</span>'}</div>
      <label class="small muted" style="display:block;margin-top:10px">Add a comment (optional)<textarea id="csh_note" rows="2" maxlength="300" placeholder="e.g. Watching this into London open"></textarea></label>
      <div class="grp">Post to</div><div class="cshlist">${T.map((t, i) => `<label class="cshrow"><input type="radio" name="csh_t" value="${esc(t.id)}" ${i ? '' : 'checked'}><span><b>${esc(t.name)}</b><small>${esc(t.label)} · ${esc(t.chan)}</small></span></label>`).join('')}</div>
      <p class="muted small" style="margin:8px 0 0">Everyone in that room will see it. Never ask for or send money to anyone.</p>
      <button id="csh_go" style="width:100%;margin-top:10px">Share</button>`;
    $('#csh_go').onclick = async () => {
      const room = (m.querySelector('input[name=csh_t]:checked') || {}).value; if (!room) return;
      const b = $('#csh_go'); b.disabled = true; b.textContent = 'Sharing…';
      const row = { room_id: room, body: analysisText(a, $('#csh_note').value) };
      try {
        if (img) {
          const cv = await PDShare.draw(a, ((window.pdProf && pdProf()) || {}).username || '');
          const blob = await new Promise(r => cv.toBlob(r, 'image/png'));
          const path = `${room}/${C.me}/${Date.now()}-${Math.random().toString(36).slice(2, 8)}.png`;
          const { error: up } = await C.sb.storage.from('chat-media').upload(path, blob, { contentType: 'image/png', upsert: false });
          if (!up) Object.assign(row, { attachment_path: path, attachment_type: 'image' });
        }
        const { error } = await C.sb.from('messages').insert(row);
        if (error) throw error;
        m.classList.remove('on');
        const t = T.find(x => x.id === room);
        toast(`Shared to ${esc(t ? t.name : 'the community')} - <a href="#community" id="csh_open">open it</a>`);
        C.want = room; if (C.room && C.room.id === room && C.loaded) openRoom(room);
        setTimeout(() => { const o = document.getElementById('csh_open'); if (o) o.onclick = () => { C.want = room; }; }, 50);
      } catch (e) {
        b.disabled = false; b.textContent = 'Share';
        toast(esc(/Slow down/.test(e.message || '') ? 'Slow down - max 5 messages in 10 seconds.' :
          /row-level security/.test(e.message || '') ? 'You can\'t post there right now - it may be admins-only, or you\'re paused after moderation removals.' : (e.message || 'Could not share')));
      }
    };
  }
  window.SigmaCommunity = { init, open: openGroup, refresh, share: shareOpen };
  if (location.hash === '#community') init();
})();
