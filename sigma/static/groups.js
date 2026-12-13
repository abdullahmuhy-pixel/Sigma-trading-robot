// Sigma groups: directory (ranked by win rate), create, join (public or invite link), group page, admin settings.
// Uses helpers from index.html: $, esc, toast, api, post, Sigma.
(function () {
  const G = { sort: 'rank', q: '', me: null, plan: 'free', staff: false, cur: null, tab: 'trades' };
  const pct = x => x == null ? '-' : Math.round(x * 100) + '%';
  const r = x => x == null ? '-' : `${x > 0 ? '+' : ''}${(+x).toFixed(1)}R`;
  const link = code => `${location.origin}/#join=${code}`;

  async function who() {
    if (G.me !== null) return;
    const me = window.Sigma ? await Sigma.me().catch(() => null) : null;
    G.me = (me && me.id) || '';
    G.staff = !!(me && (me.owner || ['admin', 'moderator'].includes(me.role)));
    let p = G.staff ? 'platinum' : (me && me.plan) || 'free';
    if (p !== 'free' && me.plan_until && me.plan_until * 1000 < Date.now()) p = 'free';
    G.plan = p;
  }

  function statTiles(g) {
    const s = g.record;
    return `<div class="lv"><div><span>Win rate</span><b class="${(s.win_rate || 0) >= 0.5 ? 'long' : ''}">${pct(s.win_rate)}</b></div>
      <div><span>Graded trades</span><b>${s.closed}</b></div><div><span>Total</span><b class="${s.total_r >= 0 ? 'long' : 'short'}">${r(s.total_r)}</b></div>
      <div><span>Members</span><b>${g.members}</b></div></div>`;
  }

  function card(g) {
    const s = g.record;
    return `<a href="#" class="gcard" data-g="${esc(g.id)}">
      <span class="rk">${g.rank ? (g.rank <= 3 ? ['🥇', '🥈', '🥉'][g.rank - 1] : '#' + g.rank) : ''}</span>
      <span class="gic">${esc(g.icon)}</span>
      <span class="nm"><b>${esc(g.name)}</b>${g.official ? ' <span class="pill off">✓ official</span>' : ''}${g.visibility === 'private' ? ' <span class="pill">🔒 private</span>' : ''}${g.locked ? ' <span class="pill">📣 channel</span>' : ''}
        <span class="muted small">${g.members} member${g.members === 1 ? '' : 's'}${g.official ? '' : ' · by @' + esc(g.owner.username || '?')}${g.my_role ? ' · <b class="long">joined</b>' : ''}</span>
        ${g.description ? `<span class="muted small one">${esc(g.description)}</span>` : ''}</span>
      <span class="num">${g.official ? (g.my_role ? '<span class="muted small">Open</span>' : '<span class="joinbtn">Join</span>') : s.ranked ? `<b class="${(s.win_rate || 0) >= 0.5 ? 'long' : ''}">${pct(s.win_rate)}</b><span class="muted small">win rate · ${s.closed} trades</span>`
        : `<span class="muted small">${s.closed ? s.closed + ' graded - ' : ''}not ranked yet</span>`}</span></a>`;
  }

  async function load() {
    await who();
    let d;
    try { d = await api(`/api/groups?sort=${G.sort}&q=${encodeURIComponent(G.q)}`); }
    catch (e) { $('#gr_list').innerHTML = `<p class="warn">${esc(e.message)}</p>`; return; }
    G.min = d.min_ranked; G.tpl = d.channel_templates || [];
    document.querySelectorAll('#gr_sort button').forEach(b => b.classList.toggle('on', b.dataset.s === G.sort));
    const free = G.plan === 'free' && !G.staff, offMine = d.official.filter(g => g.my_role && g.id !== 'general').length;
    $('#gr_official').innerHTML = `<div class="idbar"><h3 style="margin:0">Official groups</h3><span class="spacer"></span>
        <span class="muted small">${free ? `Free: General + ${d.free_official} of these (${offMine}/${d.free_official} used) · Gold & Platinum: all` : 'You can join all of them'}</span></div>
      <div class="glist">${d.official.map(card).join('')}</div>`;
    const own = d.mine.filter(g => !g.official);
    $('#gr_mine').innerHTML = own.length ? `<h3>My groups</h3><div class="glist">${own.map(card).join('')}</div>` : '';
    $('#gr_list').innerHTML = d.groups.length ? d.groups.map(card).join('')
      : `<div class="box empty"><h4>${G.q ? 'No groups match' : 'No public groups yet'}</h4><p class="muted">Gold members can start a public group,
         Platinum members public and private ones. Groups are ranked by the win rate of the trades their admins post.</p></div>`;
    $('#gr_new').textContent = G.plan === 'free' ? '+ Create a group (Gold)' : '+ Create a group';
  }

  // ---------------- group page
  async function openGroup(id) {
    await who();
    $('#gview').classList.add('on');
    $('#gv_body').innerHTML = '<p class="muted">Loading…</p>';
    let g;
    try { g = await api('/api/groups/' + encodeURIComponent(id)); }
    catch (e) { $('#gv_body').innerHTML = `<p class="warn">${esc(e.message)}</p>`; return; }
    G.cur = g;
    const admin = g.my_role === 'owner' || g.my_role === 'admin' || G.staff, mod = admin || g.my_role === 'moderator';
    const act = g.my_role ? `<button data-gact="chat">Open chat</button>${g.my_role !== 'owner' ? '<button class="ghost" data-gact="leave">Leave</button>' : ''}`
      : g.visibility === 'public' ? `<button data-gact="join">Join group</button><button class="ghost" data-gact="peek">Preview chat</button>` : '';
    $('#gv_body').innerHTML = `<div class="ih"><span class="gic big">${esc(g.icon)}</span><div class="who"><h2 style="margin:0">${esc(g.name)}</h2>
        <div class="muted small">${g.visibility === 'private' ? '🔒 Private' : '🌍 Public'} group${g.locked ? ' · 📣 only admins post' : ''} · by
        <a href="#" class="tlink" data-u="${esc(g.owner.username || '')}">@${esc(g.owner.username || '?')}</a></div></div></div>
      ${g.description ? `<p>${esc(g.description)}</p>` : ''}
      ${statTiles(g)}
      <p class="muted small">${g.record.ranked ? `Ranked by the win rate of the ${g.record.closed} trades its admins posted, each graded automatically against real prices.`
        : `Gets ranked after ${G.min || 5} graded trades.`} Analysis and education, not financial advice.</p>
      <div class="row">${act}</div>
      <div class="chips gtabs"><button class="tfb" data-gt="trades">Trades</button><button class="tfb" data-gt="members">Members</button>
        ${g.rules ? '<button class="tfb" data-gt="rules">Rules</button>' : ''}${mod ? '<button class="tfb" data-gt="mod">Moderation</button>' : ''}${admin ? '<button class="tfb" data-gt="settings">Settings</button>' : ''}</div>
      <div id="gv_tab"></div>`;
    tab((G.tab === 'settings' && !admin) || (G.tab === 'mod' && !mod) ? 'trades' : G.tab);
  }

  async function tab(t) {
    G.tab = t;
    document.querySelectorAll('.gtabs button').forEach(b => b.classList.toggle('on', b.dataset.gt === t));
    const g = G.cur, box = $('#gv_tab');
    if (t === 'trades') {
      if (window.SigmaIdeas && SigmaIdeas.groupTrades) return SigmaIdeas.groupTrades(g, box);
      box.innerHTML = '<p class="muted">Trades will show here.</p>';
    }
    if (t === 'rules') box.innerHTML = `<div class="box">${esc(g.rules || '').replace(/\n/g, '<br>')}</div>`;
    if (t === 'members') {
      box.innerHTML = '<p class="muted">Loading…</p>';
      let ms;
      try { ms = await api(`/api/groups/${g.id}/members`); } catch (e) { box.innerHTML = `<p class="warn">${esc(e.message)}</p>`; return; }
      const owner = g.my_role === 'owner' || G.staff, admin = owner || g.my_role === 'admin', modr = g.my_role === 'moderator';
      box.innerHTML = ms.map(m => `<div class="mrow"><a href="#" class="tlink" data-u="${esc(m.username || '')}"><b>${esc(m.display_name || m.username || 'member')}</b> ${window.pdSeal ? pdSeal(m) : ''}
          <span class="muted small">@${esc(m.username || '')}</span></a>
          ${m.role !== 'member' ? `<span class="pill">${m.role}</span>` : ''}<span class="spacer"></span>
          ${m.role !== 'owner' && m.user_id !== G.me ? `${owner ? `<button class="ghost" data-mact="${m.role === 'admin' ? 'demote' : 'promote'}" data-uid="${esc(m.user_id)}">${m.role === 'admin' ? 'Remove admin' : 'Make admin'}</button>` : ''}
            ${admin && (m.role === 'member' || m.role === 'moderator') ? `<button class="ghost" data-mact="${m.role === 'moderator' ? 'unmod' : 'make_mod'}" data-uid="${esc(m.user_id)}">${m.role === 'moderator' ? 'Remove moderator' : 'Make moderator'}</button>` : ''}
            ${(admin && (m.role !== 'admin' || owner)) || (modr && m.role === 'member') ? `<button class="ghost danger" data-mact="remove" data-uid="${esc(m.user_id)}">Remove</button>` : ''}` : ''}</div>`).join('');
    }
    if (t === 'mod') {
      const admin = g.my_role === 'owner' || g.my_role === 'admin' || G.staff;
      box.innerHTML = `<div class="box gset"><h4 style="margin-top:0">Who keeps ${esc(g.name)} safe</h4>
        <label class="chk"><input type="checkbox" id="gm_bot" ${g.mod_bot ? 'checked' : ''} ${!admin || g.official ? 'disabled' : ''}> PipsTribe's moderation robot</label>
        <p class="muted small">${g.official ? 'Always on in the official groups. ' : ''}Instantly removes links, phone numbers, WhatsApp/Telegram contacts, crypto wallet addresses,
          "account management" and guaranteed-profit offers and repeated spam. The sender is told why; three removals in a day suspend them from posting for 24 hours.</p>
        <label class="chk"><input type="checkbox" id="gm_links" ${g.allow_links ? 'checked' : ''} ${!admin ? 'disabled' : ''}> Allow members to post links</label>
        <p class="muted small">TradingView, Forex Factory, Investing.com, Babypips and Myfxbook links are always allowed. Admins and moderators can always post links.</p>
        <p class="muted small"><b>Human moderators:</b> ${admin ? 'appoint them in the Members tab (Make moderator). ' : ''}Moderators can remove messages and members, but can't post group trades or change settings.</p>
        <h4>Moderation log</h4><div id="gm_log" class="mlog"><p class="muted small">Loading…</p></div></div>`;
      const lg = $('#gm_log');
      try { const rows = await api(`/api/groups/${g.id}/modlog`);
        lg.innerHTML = rows.length ? rows.map(r => `<div class="mrow"><span class="pill ${r.action === 'blocked' ? '' : 'off'}">${esc(r.action)}</span><div style="flex:1">
          <b>@${esc(r.username || 'member')}</b> <span class="muted small">${new Date(r.created_at).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })} · ${esc(r.reason)}</span>
          ${r.excerpt ? `<div class="ex">"${esc(r.excerpt.slice(0, 160))}"</div>` : ''}</div></div>`).join('') : '<p class="muted small">Nothing removed yet.</p>';
      } catch (e) { lg.innerHTML = `<p class="muted small">${esc(e.message)}</p>`; }
    }
    if (t === 'settings') {
      box.innerHTML = `<div class="box gset">
        <label>Name</label><input id="gs_name" maxlength="40" value="${esc(g.name)}">
        <label>Description</label><textarea id="gs_desc" maxlength="300" rows="2">${esc(g.description || '')}</textarea>
        <label>Rules</label><textarea id="gs_rules" maxlength="1000" rows="3" placeholder="e.g. Be respectful. No selling. Trades are education, not advice.">${esc(g.rules || '')}</textarea>
        <label class="chk"><input type="checkbox" id="gs_locked" ${g.locked ? 'checked' : ''}> Only admins can post in the chat (a channel)</label>
        <label>Visibility</label><select id="gs_vis"><option value="public">Public - listed, anyone can join</option>
          <option value="private" ${g.visibility === 'private' ? 'selected' : ''}>Private - invite link only (Platinum)</option></select>
        <div class="row"><button id="gs_save">Save</button></div>
        <h4>Channels</h4><p class="muted small">Like Discord: each channel is its own chat inside the group. 💬 chat is always there.</p>
        <div id="gs_chans">${chanList(g)}</div>
        <div class="inv"><select id="gs_addkey"><option value="">+ Add a channel…</option>${(G.tpl || []).filter(t => !(g.channels || []).some(c => c.channel_type === t.key))
          .map(t => `<option value="${esc(t.key)}">${t.icon} ${esc(t.name)}</option>`).join('')}<option value="custom">Custom channel…</option></select>
          <input id="gs_addname" placeholder="custom channel name" style="display:none"><button class="ghost" id="gs_add">Add</button></div>
        <h4>Invite link</h4><div class="inv"><input readonly value="${esc(link(g.invite_code || ''))}" id="gs_link"><button class="ghost" id="gs_copy">Copy</button>
          <button class="ghost" id="gs_reset">New link</button></div>
        <p class="muted small">Anyone with this link can join${g.visibility === 'private' ? ' this private group' : ''}. Making a new link stops the old one.</p>
        ${g.my_role === 'owner' || G.staff ? '<h4>Danger zone</h4><button class="ghost danger" id="gs_del">Delete group</button>' : ''}</div>`;
    }
  }

  function chanList(g) {
    return (g.channels || []).map(c => `<div class="mrow"><span>${esc(c.icon || '#')} <b>${esc(c.name)}</b></span><span class="spacer"></span>
      <label class="chk small"><input type="checkbox" data-chlock="${esc(c.id)}" ${c.locked ? 'checked' : ''}> admins only</label>
      <button class="ghost danger" data-chdel="${esc(c.id)}">Remove</button></div>`).join('') || '<p class="muted small">No extra channels yet.</p>';
  }

  // ---------------- create / join
  async function openCreate() {
    await who();
    if (G.plan === 'free' && !G.staff) { if (window.upgradePrompt) upgradePrompt('Creating groups is part of Gold (public) and Platinum (public and private).', 'gold'); return; }
    ['#gc_name', '#gc_desc', '#gc_rules'].forEach(s => { $(s).value = ''; });
    $('#gc_locked').checked = false; $('#gc_ok').checked = false; $('#gc_msg').textContent = '';
    if (!G.tpl) await load();
    $('#gc_chans').innerHTML = (G.tpl || []).map(t => `<label class="chk ch"><input type="checkbox" value="${esc(t.key)}" ${t.default ? 'checked' : ''}>
      <span>${t.icon} <b>${esc(t.name)}</b>${t.admins_only ? ' <span class="muted small">(admins post)</span>' : ''}<br><span class="muted small">${esc(t.description)}</span></span></label>`).join('');
    $('#gc_vis').innerHTML = '<option value="public">Public - listed and ranked, anyone can join</option>' +
      `<option value="private" ${G.plan !== 'platinum' && !G.staff ? 'disabled' : ''}>Private - invite link only${G.plan !== 'platinum' && !G.staff ? ' (Platinum)' : ''}</option>`;
    $('#gcreate').classList.add('on');
  }

  async function joinCode(code) {
    if (!(await window.safetyGate('this group'))) { if (location.hash.startsWith('#join=')) location.hash = '#groups'; return; }
    try {
      const g = await post('/api/groups-join', { code });
      toast(`Welcome to ${esc(g.name)}!`);
      if (window.SigmaCommunity) SigmaCommunity.open(g.id); else location.hash = '#community';
    } catch (e) { toast(esc(e.message)); if (location.hash.startsWith('#join=')) location.hash = '#groups'; }
  }

  document.addEventListener('click', async e => {
    const t = e.target;
    const c = t.closest('.gcard'); if (c) { e.preventDefault(); return openGroup(c.dataset.g); }
    const gi = t.closest('.ginfo'); if (gi) { e.preventDefault(); return openGroup(gi.dataset.group); }
    const s = t.closest('#gr_sort button'); if (s) { G.sort = s.dataset.s; return load(); }
    if (t.id === 'gr_new') return openCreate();
    if (t.id === 'gr_join') { const v = $('#gr_code').value.trim().split('join=').pop(); if (v) joinCode(v); return; }
    if (t.id === 'gc_cancel' || t.id === 'gcreate') return $('#gcreate').classList.remove('on');
    if (t.id === 'gv_close' || t.id === 'gview') return $('#gview').classList.remove('on');
    if (t.id === 'gc_go') {
      if (!$('#gc_ok').checked) { $('#gc_msg').textContent = 'Tick the box to confirm you understand your group will be ranked on its record.'; return; }
      t.disabled = true;
      try {
        const g = await post('/api/groups', { name: $('#gc_name').value, description: $('#gc_desc').value, rules: $('#gc_rules').value,
          visibility: $('#gc_vis').value, locked: $('#gc_locked').checked,
          mod_bot: (document.querySelector('input[name=gc_mod]:checked') || {}).value !== 'human', allow_links: $('#gc_links').checked,
          channels: [...document.querySelectorAll('#gc_chans input:checked')].map(i => i.value) });
        $('#gcreate').classList.remove('on'); toast(`${esc(g.name)} is live. Share the invite link from its settings.`);
        G.tab = 'settings'; load(); openGroup(g.id); if (window.SigmaCommunity) SigmaCommunity.refresh();
      } catch (err) { $('#gc_msg').textContent = err.message; }
      t.disabled = false;
    }
    const gt = t.closest('.gtabs button'); if (gt) return tab(gt.dataset.gt);
    const ga = t.closest('[data-gact]');
    if (ga) {
      const g = G.cur, k = ga.dataset.gact;
      try {
        if (k === 'join') { if (!(await window.safetyGate(g.name))) return; await post(`/api/groups/${g.id}/join`, {}); toast(`You joined ${esc(g.name)}`); if (window.SigmaCommunity) SigmaCommunity.refresh(); openGroup(g.id); load(); }
        if (k === 'leave' && confirm(`Leave ${g.name}?`)) { await post(`/api/groups/${g.id}/leave`, {}); toast('You left the group'); if (window.SigmaCommunity) SigmaCommunity.refresh(); openGroup(g.id); load(); }
        if (k === 'chat' || k === 'peek') { $('#gview').classList.remove('on'); if (window.SigmaCommunity) SigmaCommunity.open(g.id); }
      } catch (err) { toast(esc(err.message)); }
    }
    const ma = t.closest('[data-mact]');
    if (ma) {
      const k = ma.dataset.mact;
      if (k === 'remove' && !confirm('Remove this member from the group?')) return;
      try { await post(`/api/groups/${G.cur.id}/members`, { user_id: ma.dataset.uid, action: k }); tab('members'); }
      catch (err) { toast(esc(err.message)); }
    }
    if (t.id === 'gm_bot' || t.id === 'gm_links') {
      try { G.cur = await post(`/api/groups/${G.cur.id}`, t.id === 'gm_bot' ? { mod_bot: t.checked } : { allow_links: t.checked });
        toast(t.id === 'gm_bot' ? (t.checked ? 'Moderation robot on' : 'Moderation robot off - your moderators keep the group safe') : (t.checked ? 'Links allowed' : 'Links blocked'));
      } catch (err) { t.checked = !t.checked; toast(esc(err.message)); }
      return;
    }
    if (t.id === 'gs_save') {
      try {
        await post(`/api/groups/${G.cur.id}`, { name: $('#gs_name').value, description: $('#gs_desc').value, rules: $('#gs_rules').value,
          locked: $('#gs_locked').checked, visibility: $('#gs_vis').value });
        toast('Saved'); openGroup(G.cur.id); load();
      } catch (err) { toast(esc(err.message)); }
    }
    if (t.id === 'gs_add') {
      const key = $('#gs_addkey').value; if (!key) return;
      try {
        const chs = await post(`/api/groups/${G.cur.id}/channels`, key === 'custom' ? { name: $('#gs_addname').value } : { key });
        G.cur.channels = chs; toast('Channel added'); tab('settings'); if (window.SigmaCommunity) SigmaCommunity.refresh();
      } catch (err) { toast(esc(err.message)); }
    }
    const cd = t.closest('[data-chdel]');
    if (cd && confirm('Remove this channel and its messages?')) {
      try { G.cur.channels = await post(`/api/groups/${G.cur.id}/channels/${cd.dataset.chdel}`, { remove: true }); tab('settings'); if (window.SigmaCommunity) SigmaCommunity.refresh(); }
      catch (err) { toast(esc(err.message)); }
    }
    if (t.id === 'gs_copy') { try { await navigator.clipboard.writeText($('#gs_link').value); toast('Invite link copied'); } catch (err) { $('#gs_link').select(); } }
    if (t.id === 'gs_reset' && confirm('Make a new invite link? The old one stops working.')) {
      try { const x = await post(`/api/groups/${G.cur.id}/invite`, {}); $('#gs_link').value = link(x.invite_code); toast('New link ready'); }
      catch (err) { toast(esc(err.message)); }
    }
    if (t.id === 'gs_del' && confirm(`Delete ${G.cur.name}? The chat and its members go; its graded trades stay on the authors' records.`)) {
      try { await post(`/api/groups/${G.cur.id}/delete`, {}); $('#gview').classList.remove('on'); toast('Group deleted'); load(); if (window.SigmaCommunity) SigmaCommunity.refresh(); }
      catch (err) { toast(esc(err.message)); }
    }
  });
  document.addEventListener('change', async e => {
    if (e.target.id === 'gs_addkey') $('#gs_addname').style.display = e.target.value === 'custom' ? '' : 'none';
    const cl = e.target.dataset && e.target.dataset.chlock;
    if (cl) {
      try { G.cur.channels = await post(`/api/groups/${G.cur.id}/channels/${cl}`, { locked: e.target.checked }); toast(e.target.checked ? 'Only admins post there now' : 'Everyone can post there now'); if (window.SigmaCommunity) SigmaCommunity.refresh(); }
      catch (err) { toast(esc(err.message)); e.target.checked = !e.target.checked; }
    }
  });
  let qt;
  document.addEventListener('input', e => { if (e.target.id === 'gr_q') { clearTimeout(qt); qt = setTimeout(() => { G.q = e.target.value; load(); }, 300); } });

  function fromHash() {
    const m = location.hash.match(/^#join=([A-Za-z0-9]+)/);
    if (m) joinCode(m[1]);
  }
  window.addEventListener('hashchange', fromHash);
  window.SigmaGroups = { card, init: load, open: openGroup, reload: () => G.cur && openGroup(G.cur.id) };
  if (location.hash === '#groups') load();
  fromHash();
})();
