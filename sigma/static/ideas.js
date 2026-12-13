// Sigma community: trade ideas feed, posting, leaderboard and trader profiles.
// Uses helpers from index.html: $, esc, toast, api, post, Sigma.
(function () {
  const I = { manage: {}, room: null, me: null, staff: false, markets: null, filter: 'all', symbol: '', items: [], more: false, days: 30, dir: 'BUY', tf: 'H1' };
  const fmt = (x, ref) => {
    if (x == null) return '-';
    const d = ref >= 1000 ? 2 : ref >= 20 ? 3 : 5;
    return (+x).toFixed(d);
  };
  const flag = c => c && /^[A-Z]{2}$/.test(c) ? String.fromCodePoint(...[...c].map(ch => 127397 + ch.charCodeAt(0))) : '';
  const ago = ts => {
    const s = Date.now() / 1000 - ts;
    return s < 60 ? 'just now' : s < 3600 ? `${Math.floor(s / 60)}m ago` : s < 86400 ? `${Math.floor(s / 3600)}h ago` : `${Math.floor(s / 86400)}d ago`;
  };
  const r = x => x == null ? '' : `${x > 0 ? '+' : ''}${(+x).toFixed(2)}R`;
  function badge(a) {
    if (a.role === 'admin') return '<span class="bdg adm">admin</span>';
    if (a.role === 'moderator') return '<span class="bdg mod">mod</span>';
    return (window.pdSeal ? pdSeal(a) : '') + (a.is_verified && !['gold', 'platinum'].includes(a.plan) ? '<span class="bdg ver">✓</span>' : '');
  }
  function av(a, cls = 'xs') {
    const st = a.avatar_url ? `style="background-image:url('${esc(a.avatar_url)}')"` : '';
    return `<div class="av ${cls}" ${st}>${a.avatar_url ? '' : esc((a.display_name || a.username || '?').slice(0, 1).toUpperCase())}</div>`;
  }
  function statusPill(t) {
    const m = { pending: ['Waiting for entry', 'pend'], open: ['Live', 'live'], won: ['Won ' + r(t.r_multiple), 'won'],
      lost: ['Lost ' + r(t.r_multiple), 'lost'], expired: ['Expired ' + r(t.r_multiple), 'exp'], cancelled: ['Entry never hit', 'exp'],
      closed: ['Closed ' + r(t.r_multiple), (t.r_multiple || 0) > 0 ? 'won' : 'lost'] };
    const [txt, c] = m[t.status] || [t.status, 'exp'];
    return `<span class="st ${c}">${txt}</span>`;
  }

  async function who() {
    if (I.me !== null) return;
    const me = window.Sigma ? await Sigma.me().catch(() => null) : null;
    I.me = (me && me.id) || '';
    I.staff = !!(me && (me.owner || ['admin', 'moderator'].includes(me.role)));
  }

  // ---------------- feed
  const blocked = () => window.PIPDESK_BLOCKED || I.blocked || new Set();
  async function loadBlocks() {
    if (I.blocked || !window.Sigma) return;
    try { const { sb } = await Sigma.ready; const { data } = await sb.from('user_blocks').select('blocked');
      I.blocked = new Set((data || []).map(b => b.blocked)); if (!window.PIPDESK_BLOCKED) window.PIPDESK_BLOCKED = I.blocked; } catch (e) { I.blocked = new Set(); }
  }
  function card(t) {
    if (blocked().has(t.author.id) && !P.viewing) return '';
    const a = t.author, mine = a.id === I.me, buy = t.direction === 'BUY';
    const sig = t.sigma_note ? `<div class="sread ${t.sigma_dir ? (t.sigma_dir === (buy ? 1 : -1) ? 'agree' : 'dis') : ''}"><b>Σ Sigma's read</b> ${esc(t.sigma_note)}</div>`
      : (['pending', 'open'].includes(t.status) ? '<div class="sread"><b>Σ Sigma</b> is reading this market…</div>' : '');
    const rp = t.repost ? `<div class="rphead"><svg class="i"><use href="#i-repost"/></svg><a href="#" class="tlink" data-u="${esc(t.repost.by.username)}"><b>${t.repost.by.id === I.me ? 'You' : '@' + esc(t.repost.by.username)}</b></a> reposted · ${ago(t.repost.at)}</div>`
      + (t.repost.note ? `<div class="rpnote">${esc(t.repost.note)}</div>` : '') : '';
    return `<article class="idea" data-id="${t.id}">${rp}
      <div class="ih">${av(a)}<div class="who"><a href="#" class="tlink" data-u="${esc(a.username)}"><b>${esc(a.display_name || a.username)}</b></a>
        ${badge(a)} ${flag(a.country)}<div class="muted small">@${esc(a.username)} · ${ago(t.created_at)}</div></div>
        <span class="spacer"></span>${statusPill(t)}</div>
      <div class="itop"><span class="isym">${esc(t.symbol)}</span><span class="pill">${esc(t.timeframe)}</span>
        <span class="side ${buy ? 'long' : 'short'}">${t.direction}${t.order_type !== 'MARKET' ? ' ' + t.order_type : ''}</span></div>
      <div class="lv"><div><span>Entry</span><b>${fmt(t.entry, t.entry)}</b></div><div><span>Stop</span><b class="short">${fmt(t.sl, t.entry)}</b></div>
        <div><span>Target</span><b class="long">${fmt(t.tp, t.entry)}</b></div><div><span>R:R</span><b>1:${(+t.rr).toFixed(1)}</b></div></div>
      ${t.body ? `<div class="ibody">${esc(t.body).replace(/\n/g, '<br>')}</div>` : ''}
      ${t.image_path ? `<a class="ichart" data-p="${esc(t.image_path)}" href="#"><div class="muted small" style="padding:14px">Loading chart…</div></a>` : ''}
      ${sig}
      <div class="ifoot"><button class="sa like ${t.liked ? 'on' : ''}" data-act="like" aria-label="Like"><svg class="i"><use href="#i-heart"/></svg><span>${t.likes || 0}</span></button>
        <button class="sa" data-act="comments" aria-label="Comments"><svg class="i"><use href="#i-chat"/></svg><span>${t.comments || 0}</span></button>
        ${!t.room_id || t.room_public !== false ? `<button class="sa ${t.reposted ? 'on' : ''}" data-act="repost" aria-label="Repost"><svg class="i"><use href="#i-repost"/></svg><span>${t.reposts || 0}</span></button>` : ''}
        <button class="sa" data-act="share" aria-label="Share"><svg class="i"><use href="#i-share"/></svg></button>
        ${(mine || I.manage[t.room_id]) && t.status === 'pending' ? `<button data-act="withdraw">${t.room_id ? 'Cancel' : 'Withdraw'}</button>` : ''}
        ${t.room_id && I.manage[t.room_id] && t.status === 'pending' ? '<button data-act="open">▶ Open now</button>' : ''}
        ${t.room_id && I.manage[t.room_id] && t.status === 'open' ? '<button data-act="close">■ Close now</button>' : ''}
        ${I.staff ? '<button data-act="hide">Hide</button>' : ''}
        <span class="spacer"></span><span class="muted small">${t.status === 'open' ? 'Graded automatically when SL or TP is hit' : ''}</span></div>
      <div class="disc">${t.room_id ? 'Group paper trade. ' : 'A member\'s own idea. '}Analysis and education, not financial advice.</div>
    </article>`;
  }

  async function load(more) {
    await who(); await loadBlocks();
    const q = new URLSearchParams();
    if (I.filter === 'live' || I.filter === 'closed') q.set('status', I.filter);
    if (I.filter === 'mine') q.set('mine', 'true');
    if (I.filter === 'following') q.set('following', 'true');
    if (I.symbol) q.set('symbol', I.symbol);
    const last = [...I.items].reverse().find(x => x.cursor);
    if (more && last) q.set('before', last.cursor);
    let rows;
    try { rows = await api('/api/ideas?' + q); } catch (e) { $('#id_list').innerHTML = `<p class="warn">${esc(e.message)}</p>`; return; }
    I.items = more ? I.items.concat(rows) : rows;
    I.more = rows.filter(x => x.cursor).length === 30;
    const fol = I.filter === 'following' && !more;
    const sug = fol ? await suggestBox(!I.items.length) : '';
    $('#id_list').innerHTML = sug + (I.items.length ? I.items.map(card).join('') + (I.more ? '<button class="ghost more" id="id_more">Load more</button>' : '')
      : fol ? '' : `<div class="box empty"><h4>No ideas here yet</h4><p class="muted">Share your first trade idea. Sigma adds its own read and grades
         every idea automatically when it hits the stop or the target - that's how your verified track record builds up.</p>
         <button id="id_new2">+ Post an idea</button></div>`);
  }
  // ---------------- following: follow buttons, follower lists, suggested traders
  function followLabel(x) { return x.i_follow ? 'Following' : x.follows_me ? 'Follow back' : 'Follow'; }
  function fbtn(x) {
    if (!I.me || x.me || x.id === I.me) return '';
    return `<button class="fbtn ${x.i_follow ? 'ghost' : ''}" data-fu="${esc(x.username)}" data-fm="${x.follows_me ? 1 : ''}">${followLabel(x)}</button>`;
  }
  async function follow(btn) {
    const u = btn.dataset.fu;
    if (!I.me) { toast('Sign in to follow traders'); return; }
    if (btn.classList.contains('ghost') && btn.textContent === 'Following' && !confirm(`Unfollow @${u}?`)) return;
    btn.disabled = true;
    try {
      const x = await post(`/api/traders/${encodeURIComponent(u)}/follow`, {});
      document.querySelectorAll(`.fbtn[data-fu="${CSS.escape(u)}"]`).forEach(b => {
        b.classList.toggle('ghost', x.i_follow); b.textContent = followLabel({ i_follow: x.i_follow, follows_me: !!b.dataset.fm }); });
      if (P.d && P.d.profile.username === u) { P.d.follow = { ...P.d.follow, ...x }; const n = $('#pf_nfr'); if (n) n.textContent = x.followers; }
      if (x.i_follow) toast(`Following @${esc(u)} - their new ideas will show in your Following feed`);
    } catch (e) { toast(esc(e.message)); }
    btn.disabled = false;
  }
  function personRow(x, extra = '') {
    return `<div class="prow">${av(x, 'sm')}<a href="#" class="tlink nm" data-u="${esc(x.username)}"><b>${esc(x.display_name || x.username)}</b> ${badge(x)} ${flag(x.country)}
      <span class="muted small">@${esc(x.username)}${extra ? ' · ' + extra : ''}</span></a>${fbtn(x)}</div>`;
  }
  async function suggestBox(empty) {
    let ppl = [];
    try { ppl = (await api('/api/people/suggested')).people || []; } catch (e) { /* not signed in */ }
    const head = empty ? `<div class="box empty"><h4>Your Following feed is empty</h4><p class="muted">Follow traders and their new ideas and reposts show up here -
      and you get a notification when they post. Start with the ones below, or tap any name in the community.</p></div>` : '';
    if (!ppl.length) return head;
    return head + `<div class="box sugg"><h4>Traders to follow</h4><div class="srow">${ppl.map(x => `<div class="scard">${av(x, 'md')}
      <a href="#" class="tlink" data-u="${esc(x.username)}"><b>${esc(x.display_name || x.username)}</b> ${badge(x)}</a>
      <span class="muted small">@${esc(x.username)}</span><span class="small">${esc(x.why)}</span>${fbtn(x)}</div>`).join('')}</div></div>`;
  }
  async function followList(u, which, more) {
    let m = $('#flm');
    if (!m) {
      document.body.insertAdjacentHTML('beforeend', `<div id="flm" class="modal"><div class="card"><div class="tkh"><b style="font-size:17px" id="fl_t"></b><button class="ghost" id="fl_x" aria-label="Close"><svg class="i"><use href="#i-close"/></svg></button></div><div id="fl_b"></div></div></div>`);
      m = $('#flm'); m.addEventListener('click', e => { if (e.target === m || e.target.closest('#fl_x')) m.classList.remove('on'); });
    }
    if (!more) { F.u = u; F.which = which; F.rows = []; F.next = null; $('#fl_t').textContent = which === 'followers' ? 'Followers' : 'Following'; $('#fl_b').innerHTML = '<p class="muted">Loading…</p>'; m.classList.add('on'); }
    let d;
    try { d = await api(`/api/traders/${encodeURIComponent(u)}/${which}` + (more && F.next ? `?before=${F.next}` : '')); }
    catch (e) { $('#fl_b').innerHTML = `<p class="warn">${esc(e.message)}</p>`; return; }
    F.rows = F.rows.concat(d.people.filter(x => !blocked().has(x.id))); F.next = d.next;
    $('#fl_b').innerHTML = F.rows.length ? F.rows.map(x => personRow(x)).join('') + (F.next ? '<button class="ghost more" id="fl_more">Load more</button>' : '')
      : `<p class="muted">${which === 'followers' ? 'No followers yet.' : 'Not following anyone yet.'}</p>`;
  }
  const F = { u: null, which: null, rows: [], next: null };

  async function marketsList() {
    if (!I.markets) I.markets = await api('/api/ideas/markets').catch(() => ({ markets: [], timeframes: ['M15', 'H1', 'H4', 'D1'] }));
    return I.markets;
  }

  async function initIdeas() {
    const m = await marketsList();
    const sel = $('#id_sym');
    if (sel && sel.options.length <= 1) sel.innerHTML = '<option value="">All markets</option>' + m.markets.map(x => `<option value="${esc(x.name)}">${esc(x.display || x.name)}</option>`).join('');
    load(false);
  }

  // ---------------- composer
  async function openComposer(room) {
    await who();
    if (!I.me) return toast('Sign in with your PipsTribe account to post ideas.');
    I.room = room || null;
    $('#ic_title').textContent = room ? `Post a trade to ${room.name}` : 'Share a trade idea';
    const m = await marketsList();
    const groups = [['forex', 'Forex'], ['metal', 'Metals'], ['crypto', 'Crypto']];
    $('#ic_sym').innerHTML = groups.map(([k, l]) => `<optgroup label="${l}">` + m.markets.filter(x => x.class === k)
      .map(x => `<option value="${esc(x.name)}">${esc(x.display || x.name)}</option>`).join('') + '</optgroup>').join('');
    const pref = I.symbol || 'XAUUSD';
    if ([...$('#ic_sym').options].some(o => o.value === pref)) $('#ic_sym').value = pref;
    I.mk = m.markets; pickSym($('#ic_sym').value); $('#ic_symp').hidden = true; clearImg();
    $('#ic_tf').innerHTML = m.timeframes.map(t => `<button type="button" class="tfb ${t === I.tf ? 'on' : ''}" data-tf="${t}">${t}</button>`).join('');
    ['#ic_entry', '#ic_sl', '#ic_tp', '#ic_body'].forEach(s => { $(s).value = ''; });
    setDir(I.dir); $('#ic_msg').textContent = ''; rr();
    $('#icomp').classList.add('on');
  }
  // ---- market picker with search (names, codes and everyday words: gold, silver, bitcoin…)
  const ALIAS = { XAU: 'gold', XAG: 'silver', BTC: 'bitcoin', ETH: 'ethereum', SOL: 'solana', XRP: 'ripple', LTC: 'litecoin',
    EUR: 'euro fiber', GBP: 'pound cable sterling', JPY: 'yen', AUD: 'aussie', NZD: 'kiwi', CAD: 'loonie', CHF: 'swissy franc', USD: 'dollar' };
  const nameOf = x => x.display || x.name;
  function pickSym(v) {
    $('#ic_sym').value = v;
    const x = (I.mk || []).find(m => m.name === v);
    $('#ic_symt').textContent = x ? nameOf(x) : v;
  }
  function drawSyms() {
    const q = $('#ic_symq').value.trim().toLowerCase().replace(/[\s/]/g, '');
    const words = x => (x.name + nameOf(x) + x.name.match(/.{3}/g).map(c => ALIAS[c] || '').join(' ')).toLowerCase().replace(/[\s/]/g, '');
    const L = (I.mk || []).filter(x => !q || words(x).includes(q));
    const groups = [['forex', 'Forex'], ['metal', 'Metals'], ['crypto', 'Crypto']];
    $('#ic_syml').innerHTML = L.length ? groups.map(([k, l]) => { const g = L.filter(x => x.class === k); return g.length ? `<div class="g">${l}</div>` +
      g.map(x => `<button type="button" data-v="${esc(x.name)}" class="${x.name === $('#ic_sym').value ? 'on' : ''}"><span>${esc(nameOf(x))}</span><small>${esc(ALIAS[x.name.slice(0, 3)] && k !== 'forex' ? ALIAS[x.name.slice(0, 3)] : '')}</small></button>`).join('') : ''; }).join('')
      : '<p class="muted small" style="padding:8px">No market matches that.</p>';
  }
  // ---- chart image: shrunk on the phone (max 1600 px, JPEG) and uploaded to your own folder
  function clearImg() { I.img = null; $('#ic_file').value = ''; $('#ic_prev').hidden = true; $('#ic_pick').hidden = false; }
  async function shrink(file) {
    const url = URL.createObjectURL(file);
    try {
      const im = await new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i); i.onerror = no; i.src = url; });
      const k = Math.min(1, 1600 / Math.max(im.width, im.height)), cv = document.createElement('canvas');
      cv.width = Math.round(im.width * k); cv.height = Math.round(im.height * k);
      cv.getContext('2d').drawImage(im, 0, 0, cv.width, cv.height);
      return await new Promise(r => cv.toBlob(r, 'image/jpeg', 0.85));
    } finally { URL.revokeObjectURL(url); }
  }
  async function pickImg(file) {
    if (!file) return;
    if (!/^image\//.test(file.type)) return void toast('Choose an image of your chart');
    try {
      const blob = await shrink(file);
      if (blob.size > 5 * 1024 * 1024) return void toast('That image is too large - try a screenshot instead');
      I.img = blob; $('#ic_prev img').src = URL.createObjectURL(blob); $('#ic_prev').hidden = false; $('#ic_pick').hidden = true;
    } catch (e) { toast('Couldn\'t read that image'); }
  }
  async function uploadImg() {
    if (!I.img) return null;
    const { sb, session } = await Sigma.ready;
    if (!sb || !session) throw new Error('Sign in again to attach a chart.');
    const path = `${session.user.id}/${Date.now()}-${Math.random().toString(36).slice(2, 8)}.jpg`;
    const { error } = await sb.storage.from('idea-charts').upload(path, I.img, { contentType: 'image/jpeg', upsert: false });
    if (error) throw new Error(/row-level|policy/i.test(error.message) ? 'You can\'t post images right now.' : 'Image upload failed: ' + error.message);
    return path;
  }
  // signed links for the chart images on screen (private bucket, links last an hour)
  I.urls = I.urls || {};
  async function chartLinks(root) {
    const els = [...(root || document).querySelectorAll('.ichart[data-p]')].filter(e => !e.dataset.done);
    if (!els.length) return;
    const need = [...new Set(els.map(e => e.dataset.p).filter(p => !I.urls[p]))];
    if (need.length) {
      try {
        const { sb } = await Sigma.ready;
        const { data } = await sb.storage.from('idea-charts').createSignedUrls(need, 3600);
        (data || []).forEach(d => { if (d.signedUrl) I.urls[d.path] = d.signedUrl; });
      } catch (e) { return; }
    }
    els.forEach(e => { const u = I.urls[e.dataset.p]; if (u) { e.dataset.done = 1; e.href = u; e.innerHTML = `<img src="${esc(u)}" alt="Chart for this idea" loading="lazy">`; } });
  }
  function viewImg(u) {
    let v = $('#imgv');
    if (!v) { document.body.insertAdjacentHTML('beforeend', '<div id="imgv" class="modal"><img alt="Chart"></div>'); v = $('#imgv'); v.onclick = () => v.classList.remove('on'); }
    v.querySelector('img').src = u; v.classList.add('on');
  }
  document.addEventListener('click', e => { const a = e.target.closest('.ichart[href]'); if (a) { e.preventDefault(); viewImg(a.href); } });
  new MutationObserver(() => { clearTimeout(I.cl); I.cl = setTimeout(() => chartLinks(), 120); }).observe(document.body, { childList: true, subtree: true });

  function setDir(d) {
    I.dir = d;
    document.querySelectorAll('#ic_dir button').forEach(b => b.classList.toggle('on', b.dataset.d === d));
    rr();
  }
  function rr() {
    const e = parseFloat($('#ic_entry').value), sl = parseFloat($('#ic_sl').value), tp = parseFloat($('#ic_tp').value);
    const out = $('#ic_rr');
    if (!(sl > 0 && tp > 0)) { out.textContent = 'Leave entry empty to enter at the live price now.'; return; }
    if (!(e > 0)) { out.textContent = 'Entry at the live price - R:R is worked out when you post.'; return; }
    const buy = I.dir === 'BUY', ok = buy ? sl < e && e < tp : tp < e && e < sl;
    out.innerHTML = ok ? `Risk ${Math.abs(e - sl).toPrecision(3)} · reward ${Math.abs(tp - e).toPrecision(3)} · <b>R:R 1:${(Math.abs(tp - e) / Math.abs(e - sl)).toFixed(2)}</b>`
      : `<span class="warn">For a ${I.dir} the stop goes ${buy ? 'below' : 'above'} the entry and the target ${buy ? 'above' : 'below'}.</span>`;
  }
  async function submit() {
    const b = $('#ic_post'), num = s => { const v = $(s).value.trim(); return v === '' ? null : parseFloat(v); };
    const body = { symbol: $('#ic_sym').value, timeframe: I.tf, direction: I.dir, entry: num('#ic_entry'),
      sl: num('#ic_sl'), tp: num('#ic_tp'), body: $('#ic_body').value, room_id: I.room ? I.room.id : null };
    if (body.sl == null || body.tp == null) { $('#ic_msg').textContent = 'Set a stop loss and a take profit.'; return; }
    b.disabled = true;
    try {
      if (I.img) { $('#ic_msg').textContent = 'Uploading your chart…'; body.image_path = await uploadImg(); }
      $('#ic_msg').textContent = 'Checking the live price…';
      const t = await post('/api/ideas', body);
      $('#icomp').classList.remove('on'); clearImg();
      toast(t.status === 'open' ? `Posted - live at ${fmt(t.entry, t.entry)}. Sigma is adding its read.` : 'Posted - it goes live when price reaches your entry.');
      if (I.room) { I.room = null; if (window.SigmaGroups) SigmaGroups.reload(); return void (b.disabled = false); }
      I.filter = I.filter === 'closed' ? 'all' : I.filter; drawFilters(); load(false);
      setTimeout(() => load(false), 15000);      // pick up Sigma's read
    } catch (e) { $('#ic_msg').textContent = e.message; }
    b.disabled = false;
  }

  // ---------------- leaderboard & trader profiles
  async function loadLive() {
    $('#ld_list').innerHTML = '<p class="muted">Loading…</p>';
    let d;
    try { d = await api('/api/leaderboard/live'); } catch (e) { $('#ld_list').innerHTML = `<p class="warn">${esc(e.message)}</p>`; return; }
    $('#ld_list').innerHTML = d.rows.length ? `<div class="ldt">${d.rows.map(x => `
      <a href="#" class="ldr tlink" data-u="${esc(x.username)}"><span class="rk ${x.rank <= 3 ? 'top' : ''}">${x.rank <= 3 ? ['🥇', '🥈', '🥉'][x.rank - 1] : x.rank}</span>
        ${av(x)}<span class="nm"><b>${esc(x.display_name || x.username)}</b> <svg class="i" style="width:15px;height:15px;color:var(--up)"><use href="#i-verified"/></svg> ${flag(x.country)}<span class="muted small">@${esc(x.username)} · ${esc(x.broker || '')} · ${x.trades} trades</span></span>
        <span class="num"><b class="${x.return_pct >= 0 ? 'long' : 'short'}">${x.return_pct > 0 ? '+' : ''}${x.return_pct}%</b><span class="muted small">${Math.round((x.win_rate || 0) * 100)}% wins · DD ${x.max_drawdown_pct}%</span></span></a>`).join('')}</div>`
      : `<div class="box empty"><h4>No verified live accounts yet</h4><p class="muted">Real-money MT5 accounts connected read-only appear here after ${d.min_trades} closed trades,
         ranked by time-weighted return. Platinum members can connect one from Me → Verified MT5 account.</p></div>`;
  }
  async function loadPractice() {
    $('#ld_days').querySelectorAll('button').forEach(x => x.classList.toggle('on', +x.dataset.d === I.days));
    $('#ld_list').innerHTML = '<p class="muted">Loading…</p>';
    let d;
    try { d = await api('/api/leaderboard/practice?days=' + I.days); } catch (e) { $('#ld_list').innerHTML = `<p class="warn">${esc(e.message)}</p>`; return; }
    $('#ld_list').innerHTML = d.rows.length ? `<div class="ldt">${d.rows.map(x => `
      <a href="#" class="ldr tlink" data-u="${esc(x.username)}"><span class="rk ${x.rank <= 3 ? 'top' : ''}">${x.rank <= 3 ? ['🥇', '🥈', '🥉'][x.rank - 1] : x.rank}</span>
        ${av(x)}<span class="nm"><b>${esc(x.display_name || x.username)}</b> ${badge(x)} ${flag(x.country)}<span class="muted small">@${esc(x.username)} · ${x.trades} trades · PF ${x.profit_factor == null ? '-' : x.profit_factor}</span></span>
        <span class="num"><b class="${x.total_r >= 0 ? 'long' : 'short'}">${r(x.total_r)}</b><span class="muted small">${Math.round((x.win_rate || 0) * 100)}% wins · DD ${x.max_drawdown_r}R</span></span></a>`).join('')}</div>`
      : `<div class="box empty"><h4>No ranked practice traders yet</h4><p class="muted">Members appear here after ${d.min_trades} closed practice trades in the period.
         Place them from Practice → New trade; they fill at live prices and are graded automatically.</p></div>`;
  }
  async function loadLeaders() {
    if (I.board === 'live') return loadLive();
    if (I.board === 'practice') return loadPractice();
    $('#ld_days').querySelectorAll('button').forEach(x => x.classList.toggle('on', +x.dataset.d === I.days));
    $('#ld_list').innerHTML = '<p class="muted">Loading…</p>';
    let d;
    try { d = await api('/api/leaderboard?days=' + I.days); } catch (e) { $('#ld_list').innerHTML = `<p class="warn">${esc(e.message)}</p>`; return; }
    $('#ld_list').innerHTML = d.rows.length ? `<div class="ldt">${d.rows.map(x => `
      <a href="#" class="ldr tlink" data-u="${esc(x.username)}"><span class="rk ${x.rank <= 3 ? 'top' : ''}">${x.rank <= 3 ? ['🥇', '🥈', '🥉'][x.rank - 1] : x.rank}</span>
        ${av(x)}<span class="nm"><b>${esc(x.display_name || x.username)}</b> ${badge(x)} ${flag(x.country)}<span class="muted small">@${esc(x.username)} · ${x.closed} graded</span></span>
        <span class="num"><b class="${x.total_r >= 0 ? 'long' : 'short'}">${r(x.total_r)}</b><span class="muted small">${Math.round((x.win_rate || 0) * 100)}% wins · avg ${r(x.avg_r)}</span></span></a>`).join('')}</div>`
      : `<div class="box empty"><h4>No ranked traders yet</h4><p class="muted">Traders appear here after ${d.min_closed} graded ideas in the period.
         Ranking is by total R - the sum of every result measured in risk units, so lot size doesn't matter.</p></div>`;
  }

  async function openTrader(u) {
    $('#trd').classList.add('on');
    $('#trd_body').innerHTML = '<p class="muted">Loading…</p>';
    let d;
    try { d = await api('/api/traders/' + encodeURIComponent(u)); } catch (e) { $('#trd_body').innerHTML = `<p class="warn">${esc(e.message)}</p>`; return; }
    const p = d.profile, s = d.all_time, m = d.last_30d;
    const stat = (k, v, c = '') => `<div><span>${k}</span><b class="${c}">${v}</b></div>`;
    const row = x => `<div class="lv">${stat('Graded', x.closed)}${stat('Win rate', x.win_rate == null ? '-' : Math.round(x.win_rate * 100) + '%')}
      ${stat('Total', r(x.total_r) || '0R', x.total_r >= 0 ? 'long' : 'short')}${stat('Average', x.avg_r == null ? '-' : r(x.avg_r))}</div>`;
    $('#trd_body').innerHTML = `<div class="ih">${av(p, 'sm')}<div class="who"><b>${esc(p.display_name || p.username)}</b> ${badge(p)} ${flag(p.country)}
        <div class="muted small">@${esc(p.username)}${p.experience ? ' · ' + esc(p.experience) : ''}</div></div></div>
      ${p.bio ? `<p>${esc(p.bio)}</p>` : ''}
      <h4>Last 30 days</h4>${row(m)}<h4>All time</h4>${row(s)}
      <p class="muted small">Verified by PipsTribe: every idea is graded against real prices, can't be edited, and live ideas can't be deleted.</p>
      <h4>Ideas</h4>${d.ideas.length ? d.ideas.map(card).join('') : '<p class="muted">No ideas yet.</p>'}`;
  }

  function drawBoard() {
    document.querySelectorAll('#ld_kind button').forEach(b => b.classList.toggle('on', b.dataset.k === (I.board || 'ideas')));
    $('#ld_days').style.display = I.board === 'live' ? 'none' : '';
    const n = $('#ld_note');
    if (n) { n.dataset.ideas = n.dataset.ideas || n.textContent;
      n.textContent = I.board === 'live' ? 'Real-money MT5 accounts connected read-only, ranked by time-weighted return (deposits don\'t count). Past results don\'t guarantee future ones.'
        : I.board === 'practice' ? 'Practice trades placed in PipsTribe: filled at live prices, closed at real stop and target hits, ranked by total R. Paper money - results don\'t guarantee future ones.'
        : n.dataset.ideas; }
  }
  // ---------------- events
  function drawFilters() { document.querySelectorAll('#id_filters button').forEach(b => b.classList.toggle('on', b.dataset.f === I.filter)); }
  document.addEventListener('click', async e => {
    const t = e.target;
    const tl = t.closest('.tlink');
    if (tl) { e.preventDefault(); if (!tl.dataset.u) return; ['#gview', '#trd', '#flm', '#ithm'].forEach(m => $(m) && $(m).classList.remove('on')); location.hash = '#@' + tl.dataset.u; return; }
    const fb = t.closest('.fbtn'); if (fb) { e.preventDefault(); e.stopPropagation(); return follow(fb); }
    const fl = t.closest('[data-fl]'); if (fl) { e.preventDefault(); return followList(fl.dataset.flu, fl.dataset.fl); }
    if (t.id === 'fl_more') return followList(F.u, F.which, true);
    const pt = t.closest('.ptabs button'); if (pt) return profTab(pt.dataset.pt);
    const pg = t.closest('.pgroup'); if (pg) { e.preventDefault(); if (window.SigmaGroups) SigmaGroups.open(pg.dataset.g); return; }
    const f = t.closest('#id_filters button'); if (f) { I.filter = f.dataset.f; drawFilters(); return load(false); }
    if (t.id === 'id_more') return load(true);
    if (t.id === 'id_new' || t.id === 'id_new2') return openComposer();
    const dir = t.closest('#ic_dir button'); if (dir) return setDir(dir.dataset.d);
    const tf = t.closest('#ic_tf button'); if (tf) { I.tf = tf.dataset.tf; document.querySelectorAll('#ic_tf button').forEach(b => b.classList.toggle('on', b === tf)); return; }
    if (t.id === 'ic_post') return submit();
    if (t.id === 'ic_cancel' || t.id === 'icomp') return $('#icomp').classList.remove('on');
    if (t.closest('#ic_symb')) { const p = $('#ic_symp'); p.hidden = !p.hidden; if (!p.hidden) { $('#ic_symq').value = ''; drawSyms(); $('#ic_symq').focus(); } return; }
    const sb = t.closest('#ic_syml button[data-v]'); if (sb) { pickSym(sb.dataset.v); $('#ic_symp').hidden = true; rr(); return; }
    if (t.closest('#ic_pick')) return $('#ic_file').click();
    if (t.closest('#ic_rm')) return clearImg();
    if ($('#ic_symp') && !$('#ic_symp').hidden && !t.closest('.msel')) $('#ic_symp').hidden = true;
    if (t.id === 'trd_close' || t.id === 'trd') return $('#trd').classList.remove('on');
    const ld = t.closest('#ld_days button'); if (ld) { I.days = +ld.dataset.d; if (I.board === 'live') I.board = 'ideas'; drawBoard(); return loadLeaders(); }
    const lk = t.closest('#ld_kind button'); if (lk) { I.board = lk.dataset.k; drawBoard(); return loadLeaders(); }
    const act = t.closest('.idea .ifoot button'); if (act) {
      const art = act.closest('.idea'), id = +art.dataset.id, k = act.dataset.act;
      try {
        if (k === 'like') { const x = await post(`/api/ideas/${id}/like`, {}); document.querySelectorAll(`.idea[data-id="${id}"] [data-act=like]`).forEach(b => { b.classList.toggle('on', x.liked); b.querySelector('span').textContent = x.likes; }); }
        if (k === 'comments') return thread(id);
        if (k === 'share') return share(id);
        if (k === 'repost') return repostMenu(act, id);
        if (k === 'withdraw' && confirm('Cancel this before it triggers? It won\'t count.')) { await post(`/api/ideas/${id}/withdraw`, {}); art.remove(); toast('Cancelled'); }
        if (k === 'close' && confirm('Close this trade now at the live price? The result goes on the group\'s record.')) {
          await post(`/api/ideas/${id}/close`, {}); toast('Closed at the live price'); if (window.SigmaGroups) SigmaGroups.reload(); }
        if (k === 'open' && confirm('Open this trade now at the live price instead of waiting for the entry?')) {
          await post(`/api/ideas/${id}/open`, {}); toast('Opened at the live price'); if (window.SigmaGroups) SigmaGroups.reload(); }
        if (k === 'hide' && confirm('Hide this idea from the community?')) { await post(`/api/mod/ideas/${id}/hide`, {}); art.remove(); toast('Hidden'); }
      } catch (err) { toast(esc(err.message)); }
    }
  });
  document.addEventListener('change', e => { if (e.target.id === 'id_sym') { I.symbol = e.target.value; load(false); } });
  document.addEventListener('input', e => { if (['ic_entry', 'ic_sl', 'ic_tp'].includes(e.target.id)) rr(); if (e.target.id === 'ic_symq') drawSyms(); });
  document.addEventListener('change', e => { if (e.target.id === 'ic_file') pickImg(e.target.files[0]); });
  document.addEventListener('keydown', e => { if (e.target.id === 'ic_symq' && e.key === 'Enter') { e.preventDefault(); const f = $('#ic_syml button[data-v]'); if (f) f.click(); } });
  // a group's trades, on its group page
  async function groupTrades(g, box) {
    await who();
    I.manage[g.id] = !!g.can_post_trades;
    box.innerHTML = '<p class="muted">Loading…</p>';
    let rows;
    try { rows = await api(`/api/ideas?room=${encodeURIComponent(g.id)}`); } catch (e) { box.innerHTML = `<p class="warn">${esc(e.message)}</p>`; return; }
    box.innerHTML = (g.can_post_trades ? '<div class="row" style="justify-content:flex-start;margin:0 0 10px"><button id="gt_new">+ Post a trade</button>' +
        '<span class="muted small">Paper-traded and graded automatically; you can also open or close it by hand at the live price.</span></div>' : '') +
      (rows.length ? rows.map(card).join('') : '<p class="muted">No trades posted yet.</p>');
    const b = $('#gt_new'); if (b) b.onclick = () => openComposer(g);
  }
  // ---------------- profile page (#@username): Overview · Ideas · Groups · Badges
  const P = { d: null, tab: 'overview', viewing: false };
  function sparkline(pts) {
    if (pts.length < 2) return '<p class="muted small">The performance curve appears after two graded trades.</p>';
    const W = 600, H = 120, ys = pts.map(p => p.r), lo = Math.min(0, ...ys), hi = Math.max(0, ...ys), span = hi - lo || 1;
    const x = i => (i / (pts.length - 1)) * W, y = v => H - ((v - lo) / span) * (H - 10) - 5;
    const d = pts.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p.r).toFixed(1)}`).join('');
    const up = ys[ys.length - 1] >= 0;
    return `<svg viewBox="0 0 ${W} ${H}" class="spark" preserveAspectRatio="none"><line x1="0" x2="${W}" y1="${y(0)}" y2="${y(0)}" class="zero"/>
      <path d="${d}" class="${up ? 'up' : 'down'}"/></svg><div class="muted small">Cumulative result in R over ${pts.length} graded trades</div>`;
  }
  async function openProfile(u) {
    await who(); await loadBlocks();
    const box = $('#pf_page');
    box.innerHTML = '<p class="muted">Loading…</p>';
    let d;
    try { d = await api('/api/traders/' + encodeURIComponent(u)); } catch (e) { box.innerHTML = `<div class="box empty"><h4>${esc(e.message)}</h4></div>`; return; }
    P.d = d; if (P.u !== u) P.tab = 'overview'; P.u = u;
    const p = d.profile, earned = d.badges.filter(b => b.earned), self = p.id === I.me;
    $('#ptitle').textContent = '@' + p.username;
    box.innerHTML = `<div class="phead">${av(p, 'lg')}<div class="who"><h2>${esc(p.display_name || p.username)} ${badge(p)} ${flag(p.country)}</h2>
        <div class="muted">@${esc(p.username)}${p.experience ? ' · ' + esc(p.experience) : ''}${p.joined ? ' · joined ' + new Date(p.joined).toLocaleDateString([], { month: 'short', year: 'numeric' }) : ''}</div>
        <div class="pstats"><span><b>${d.all_time.ideas}</b> ideas</span><a href="#" data-fl="followers" data-flu="${esc(p.username)}"><b id="pf_nfr">${d.follow.followers}</b> followers</a>
          <a href="#" data-fl="following" data-flu="${esc(p.username)}"><b>${d.follow.following}</b> following</a>${d.follow.follows_me ? '<span class="pill">Follows you</span>' : ''}</div>
        <div class="bstrip">${earned.slice(0, 8).map(b => `<span title="${esc(b.name)}">${b.icon}</span>`).join('')}${earned.length > 8 ? `<span class="muted small">+${earned.length - 8}</span>` : ''}</div></div>
        </div>
      <div class="pacts">${self ? '<button class="ghost" id="pf_edit_me">Edit profile</button>' : I.me ? `${fbtn({ ...d.follow, id: p.id, username: p.username })}<button class="ghost" id="pf_dm" data-uid="${esc(p.id)}">Message</button><button class="ghost" id="pf_block" data-uid="${esc(p.id)}">${blocked().has(p.id) ? 'Unblock' : 'Block'}</button>` : ''}</div>
      ${p.bio ? `<p class="pbio">${esc(p.bio)}</p>` : ''}
      ${(p.markets || []).length ? `<div class="chips">${p.markets.map(m => `<span class="pill">${esc(m)}</span>`).join('')}</div>` : ''}
      <div class="chips ptabs"><button class="tfb" data-pt="overview">Overview</button><button class="tfb" data-pt="ideas">Ideas (${d.all_time.ideas})</button>
        <button class="tfb" data-pt="groups">Groups (${d.groups.length})</button><button class="tfb" data-pt="badges">Badges (${earned.length})</button></div>
      <div id="pf_tab"></div>`;
    const ed = $('#pf_edit_me'); if (ed && window.openProfile) ed.onclick = () => window.openProfile(false);
    const dm = $('#pf_dm'); if (dm) dm.onclick = () => window.PDDM && PDDM.start(dm.dataset.uid);
    const bl = $('#pf_block');
    if (bl) bl.onclick = async () => {
      const { sb } = await Sigma.ready, uid = bl.dataset.uid, on = blocked().has(uid);
      if (!on && !confirm(`Block @${p.username}? You won't see their messages or ideas. They aren't told.`)) return;
      const { error } = on ? await sb.from('user_blocks').delete().eq('blocked', uid) : await sb.from('user_blocks').insert({ blocked: uid });
      if (error && !/duplicate/.test(error.message)) return toast(esc(error.message));
      on ? blocked().delete(uid) : blocked().add(uid); bl.textContent = on ? 'Block' : 'Unblock'; toast(on ? 'Unblocked' : 'Blocked');
    };
    profTab(P.tab);
  }
  function liveHTML(l) {
    const pctx = x => x == null ? '-' : `${x > 0 ? '+' : ''}${x}%`;
    const months = Object.entries(l.monthly || {}).slice(-6);
    return `<div class="box livebox"><h4 style="display:flex;gap:6px;align-items:center"><svg class="i" style="color:var(--up)"><use href="#i-verified"/></svg>Verified live account <span class="pill ${l.account_type === 'real' ? 'off' : ''}">${esc((l.account_type || '').toUpperCase())}</span></h4>
      <div class="muted small">${esc(l.broker || '')} MT5 · read-only connection · ${l.since ? 'trades since ' + new Date(l.since * 1000).toLocaleDateString([], { month: 'short', year: 'numeric' }) : ''}</div>
      <div class="lv" style="margin-top:8px"><div><span>Return</span><b class="${(l.return_pct || 0) >= 0 ? 'long' : 'short'}">${pctx(l.return_pct)}</b></div>
        <div><span>Win rate</span><b>${l.win_rate == null ? '-' : Math.round(l.win_rate * 100) + '%'}</b></div>
        <div><span>Max drawdown</span><b>${l.max_drawdown_pct == null ? '-' : l.max_drawdown_pct + '%'}</b></div><div><span>Trades</span><b>${l.trades}</b></div></div>
      ${months.length ? `<div class="chips" style="margin-top:8px">${months.map(([m, v]) => `<span class="pill ${v >= 0 ? 'off' : ''}">${m}: ${pctx(v)}</span>`).join('')}</div>` : ''}
      <div class="muted small" style="margin-top:6px">Returns are time-weighted (deposits don't count as profit). Real past results don't guarantee future ones.</div></div>`;
  }
  function practiceHTML(p) {
    if (!p || !p.trades) return '';
    const st = (k, v, c = '') => `<div><span>${k}</span><b class="${c}">${v}</b></div>`;
    const months = Object.entries(p.monthly || {}).slice(-6);
    return `<div class="box practicebox"><h4 style="display:flex;gap:6px;align-items:center"><svg class="i" style="color:var(--accent-ink)"><use href="#i-practice"/></svg>Practice record</h4>
      <div class="muted small">${p.trades} trades placed in PipsTribe at live prices${p.since ? ' since ' + new Date(p.since * 1000).toLocaleDateString([], { month: 'short', year: 'numeric' }) : ''}${p.top_symbols && p.top_symbols.length ? ' · mostly ' + p.top_symbols.slice(0, 3).map(esc).join(', ') : ''}</div>
      <div class="lv" style="margin-top:8px">${st('Total', r(p.total_r) || '0R', p.total_r >= 0 ? 'long' : 'short')}${st('Win rate', p.win_rate == null ? '-' : Math.round(p.win_rate * 100) + '%')}
        ${st('Profit factor', p.profit_factor == null ? '-' : p.profit_factor)}${st('Max drawdown', p.max_drawdown_r + 'R')}</div>
      ${months.length ? `<div class="chips" style="margin-top:8px">${months.map(([m, v]) => `<span class="pill ${v >= 0 ? 'off' : ''}">${m}: ${r(v)}</span>`).join('')}</div>` : ''}
      <div class="muted small" style="margin-top:6px">Paper trades: PipsTribe fills them at its own live prices and closes them at real stop and target hits, so they can't be edited or back-filled.</div></div>`;
  }
  function profTab(t) {
    P.tab = t;
    document.querySelectorAll('.ptabs button').forEach(b => b.classList.toggle('on', b.dataset.pt === t));
    const d = P.d, box = $('#pf_tab'); if (!d || !box) return;
    const stat = (k, v, c = '') => `<div><span>${k}</span><b class="${c}">${v}</b></div>`;
    const row = x => `<div class="lv">${stat('Graded', x.closed)}${stat('Win rate', x.win_rate == null ? '-' : Math.round(x.win_rate * 100) + '%')}
      ${stat('Total', r(x.total_r) || '0R', x.total_r >= 0 ? 'long' : 'short')}${stat('Average', x.avg_r == null ? '-' : r(x.avg_r))}</div>`;
    if (t === 'overview') box.innerHTML = `<h4>Last 30 days</h4>${row(d.last_30d)}<h4>All time</h4>${row(d.all_time)}
      <div class="lv two">${stat('Current win streak', d.streak.current + (d.streak.current >= 3 ? ' 🔥' : ''))}${stat('Best win streak', d.streak.best)}</div>
      ${practiceHTML(d.practice)}${d.live ? liveHTML(d.live) : ''}
      <h4>Performance on PipsTribe ideas</h4>${sparkline(d.curve)}
      <p class="muted small">Verified by PipsTribe: every idea and group trade is graded against real prices and can't be edited or deleted once live.
      Analysis and education, not financial advice.</p>`;
    if (t === 'ideas') { P.viewing = true; box.innerHTML = d.ideas.length ? d.ideas.map(card).join('') : '<p class="muted">No public ideas yet.</p>'; P.viewing = false; }
    if (t === 'groups') box.innerHTML = d.groups.length ? d.groups.map(g => `<a href="#" class="gcard pgroup" data-g="${esc(g.id)}"><span class="gic">${esc(g.icon)}</span>
        <span class="nm"><b>${esc(g.name)}</b><span class="muted small">${g.their_role === 'member' ? 'Member' : g.their_role === 'owner' ? '👑 Owner' : '⭐ Admin'} · ${g.members} members</span></span>
        <span class="num">${g.record.ranked ? `<b>${Math.round((g.record.win_rate || 0) * 100)}%</b><span class="muted small">win rate</span>` : '<span class="muted small">not ranked yet</span>'}</span></a>`).join('')
      : '<p class="muted">Not in any public groups yet.</p>';
    if (t === 'badges') box.innerHTML = `<div class="bgrid">${d.badges.map(b => `<div class="bdgc ${b.earned ? 'on' : ''}"><span class="bi">${b.icon}</span>
        <b>${esc(b.name)}</b><span class="muted small">${esc(b.how)}</span>${b.months ? `<span class="small">${b.months.map(esc).join(', ')}</span>` : ''}
        ${!b.earned && b.progress ? `<span class="prog-t">${esc(b.progress)}</span>` : ''}</div>`).join('')}</div>`;
  }
  window.addEventListener('hashchange', () => { if (location.hash.startsWith('#@')) openProfile(decodeURIComponent(location.hash.slice(2))); });
  if (location.hash.startsWith('#@')) openProfile(decodeURIComponent(location.hash.slice(2)));
  // ---------------- social: comments thread, reposts, share links
  function findIdea(id) { return (I.items || []).find(x => x.id === id) || (I.one && I.one.id === id ? I.one : null); }
  function setCount(id, act, n, on) {
    document.querySelectorAll(`.idea[data-id="${id}"] [data-act=${act}]`).forEach(b => { b.querySelector('span').textContent = n; if (on !== undefined) b.classList.toggle('on', on); });
    const t = findIdea(id); if (t) { t[act === 'repost' ? 'reposts' : 'comments'] = n; if (act === 'repost' && on !== undefined) t.reposted = on; }
  }
  async function thread(id) {
    await who();
    let m = $('#ithm');
    if (!m) {
      document.body.insertAdjacentHTML('beforeend', `<div id="ithm" class="modal"><div class="card"><div class="tkh"><b style="font-size:17px">Idea</b><button class="ghost" id="ith_x" aria-label="Close"><svg class="i"><use href="#i-close"/></svg></button></div><div id="ith_b"></div></div></div>`);
      m = $('#ithm'); m.addEventListener('click', e => { if (e.target === m || e.target.closest('#ith_x')) m.classList.remove('on'); });
    }
    m.classList.add('on'); m.dataset.id = id; $('#ith_b').innerHTML = '<p class="muted small">Loading…</p>';
    let t, cs;
    try { [t, cs] = await Promise.all([api(`/api/ideas/${id}/one`), api(`/api/ideas/${id}/comments`)]); }
    catch (e) { $('#ith_b').innerHTML = `<p class="muted">${esc(e.message)}</p>`; return; }
    I.one = t;
    const row = c => `<div class="cmt" data-c="${c.id}">${av(c.author)}<div class="b"><div><a href="#" class="tlink" data-u="${esc(c.author.username)}"><b>${esc(c.author.display_name || c.author.username)}</b></a> ${badge(c.author)}
      <span class="muted small">@${esc(c.author.username)} · ${ago(c.created_at)}</span>${c.can_delete ? '<button class="x" data-cdel="' + c.id + '">Delete</button>' : ''}</div><p>${esc(c.body).replace(/(^|[^\w@])@([A-Za-z0-9_]{3,30})/g, '$1<a href="#" class="tlink ment" data-u="$2">@$2</a>')}</p></div></div>`;
    $('#ith_b').innerHTML = card(t) + `<div class="cmts"><div class="grp">${cs.comments.length ? cs.comments.length + ' comment' + (cs.comments.length > 1 ? 's' : '') : 'No comments yet - start the conversation'}</div>
      <div id="ith_list">${cs.comments.map(row).join('')}</div></div>
      ${I.me ? `<div class="cmtnew"><textarea id="ith_txt" maxlength="500" rows="1" placeholder="Add a comment - your read, a question, a level…"></textarea><button id="ith_send" aria-label="Send"><svg class="i"><use href="#i-send"/></svg></button></div>
      <p class="muted small" style="margin:4px 0 0">Keep it about the trade. No links (TradingView charts are fine), phone numbers or money requests.</p>` : ''}`;
    const send = $('#ith_send');
    if (send) send.onclick = async () => {
      const v = $('#ith_txt').value.trim(); if (!v) return;
      send.disabled = true;
      try { await post(`/api/ideas/${id}/comments`, { body: v }); const fresh = await api(`/api/ideas/${id}/comments`);
        $('#ith_list').innerHTML = fresh.comments.map(row).join(''); $('#ith_txt').value = ''; setCount(id, 'comments', fresh.comments.length);
        m.querySelector('.cmts .grp').textContent = fresh.comments.length + ' comment' + (fresh.comments.length > 1 ? 's' : '');
        const l = $('#ith_list').lastElementChild; if (l) l.scrollIntoView({ block: 'nearest' }); }
      catch (e) { toast(esc(e.message)); } finally { send.disabled = false; }
    };
    $('#ith_list').onclick = async e => {
      const d = e.target.closest('[data-cdel]'); if (!d || !confirm('Delete this comment?')) return;
      try { await post(`/api/ideas/comments/${d.dataset.cdel}/delete`, {}); d.closest('.cmt').remove(); setCount(id, 'comments', $('#ith_list').children.length); } catch (err) { toast(esc(err.message)); }
    };
  }
  function shareText(t) {
    return `${t.direction}${t.order_type !== 'MARKET' ? ' ' + t.order_type : ''} ${t.symbol} (${t.timeframe}) by @${t.author.username} on PipsTribe - entry ${fmt(t.entry, t.entry)}, stop ${fmt(t.sl, t.entry)}, target ${fmt(t.tp, t.entry)}. Not financial advice.`;
  }
  async function share(id) {
    const t = findIdea(id) || await api(`/api/ideas/${id}/one`).catch(() => null);
    const url = `${location.origin}/app/#idea/${id}`, text = t ? shareText(t) : 'A trade idea on PipsTribe';
    try { if (navigator.share) { await navigator.share({ title: 'Trade idea on PipsTribe', text, url }); return; } } catch (e) { return; }
    try { await navigator.clipboard.writeText(text + ' ' + url); toast('Link copied - paste it anywhere'); } catch (e) { prompt('Copy this link', url); }
  }
  function repostMenu(btn, id) {
    document.querySelectorAll('.rpmenu').forEach(x => x.remove());
    const t = findIdea(id);
    const go = async note => {
      try { const x = await post(`/api/ideas/${id}/repost`, note ? { note } : {}); setCount(id, 'repost', x.reposts, x.reposted);
        toast(x.reposted ? 'Reposted to the community feed' : 'Repost removed'); if (!x.reposted || note !== undefined) load(false); }
      catch (e) { toast(esc(e.message)); }
    };
    if (t && t.reposted) return go();                         // tap again: undo
    const r = btn.getBoundingClientRect(), m = document.createElement('div');
    m.className = 'rpmenu';
    m.innerHTML = '<button data-r="plain"><svg class="i"><use href="#i-repost"/></svg>Repost</button><button data-r="note"><svg class="i"><use href="#i-chat"/></svg>Repost with your note</button>';
    m.style.left = Math.min(r.left, innerWidth - 210) + 'px'; m.style.top = (r.top > 140 ? r.top - 100 : r.bottom + 6) + 'px';
    document.body.appendChild(m);
    const close = e => { if (!m.contains(e.target)) { m.remove(); document.removeEventListener('click', close, true); } };
    setTimeout(() => document.addEventListener('click', close, true), 0);
    m.onclick = e => {
      const b = e.target.closest('button'); if (!b) return; m.remove();
      if (b.dataset.r === 'plain') return go('');
      const n = prompt('Add your note (optional, up to 280 characters)', ''); if (n === null) return; go(n.slice(0, 280));
    };
  }
  window.SigmaIdeas = { personRow, ready: async () => { await who(); await loadBlocks(); }, thread, share, init: initIdeas, leaders: loadLeaders, trader: u => { location.hash = '#@' + u; }, groupTrades, profile: openProfile };
  if (location.hash === '#ideas') initIdeas();
  if (location.hash === '#leaders') loadLeaders();
})();
