/* Community search (#search): find traders and groups. Opened from the search button in the Community tabs
   and the magnifier in the top bar. Follow buttons and names reuse the Ideas code's handlers. */
(function () {
  const $ = s => document.querySelector(s);
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const S = { q: '', kind: 'all', seq: 0, timer: null, wired: false };

  const get = url => api(url);                     // the app's own request helper (sign-in cookie, time zone)
  function personRow(x) {
    if (window.SigmaIdeas && SigmaIdeas.personRow) return SigmaIdeas.personRow(x, `${x.followers} follower${x.followers === 1 ? '' : 's'}`);
    return `<div class="prow"><a href="#@${esc(x.username)}" class="nm"><b>${esc(x.display_name || x.username)}</b> <span class="muted small">@${esc(x.username)}</span></a></div>`;
  }
  function groupRow(g) {
    if (window.SigmaGroups && SigmaGroups.card) return SigmaGroups.card(g);
    return `<a href="#groups" class="gcard"><span class="gic">${esc(g.icon)}</span><span class="nm"><b>${esc(g.name)}</b></span></a>`;
  }
  async function run() {
    const q = S.q.trim().replace(/^[@#]/, ''), box = $('#sr_res'), my = ++S.seq;
    if (q.length < 2) {
      box.innerHTML = `<div class="box empty srhint"><svg class="i"><use href="#i-search"/></svg><h4>Find traders and groups</h4>
        <p class="muted">Type at least 2 letters - a username like <b>@gold_hunter</b>, a name, or a group like <b>scalpers</b>.</p></div>`;
      return;
    }
    box.innerHTML = '<p class="muted">Searching…</p>';
    let d;
    try { d = await get(`/api/search?q=${encodeURIComponent(q)}&kind=${S.kind}`); }
    catch (e) { if (my === S.seq) box.innerHTML = `<p class="warn">${esc(e.message)}</p>`; return; }
    if (window.SigmaIdeas && SigmaIdeas.ready) await SigmaIdeas.ready();   // who you are + who you've blocked, for Follow buttons
    if (my !== S.seq) return;                                         // a newer search started
    const blocked = window.PIPDESK_BLOCKED || new Set();
    const ppl = (d.people || []).filter(x => !blocked.has(x.id)), grp = d.groups || [];
    let html = '';
    if (S.kind !== 'groups') html += `<h4 class="srh">People${ppl.length ? ` <span class="muted small">${ppl.length}</span>` : ''}</h4>` +
      (ppl.length ? `<div class="box srlist">${ppl.map(personRow).join('')}</div>` : `<p class="muted small">No traders match "${esc(q)}".</p>`);
    if (S.kind !== 'people') html += `<h4 class="srh">Groups${grp.length ? ` <span class="muted small">${grp.length}</span>` : ''}</h4>` +
      (grp.length ? `<div class="glist">${grp.map(groupRow).join('')}</div>` : `<p class="muted small">No groups match "${esc(q)}". Private groups only show up once you've joined them with an invite link.</p>`);
    box.innerHTML = html;
  }
  function page() {
    const inp = $('#sr_q');
    if (!S.wired) {
      S.wired = true;
      inp.addEventListener('input', () => { S.q = inp.value; clearTimeout(S.timer); S.timer = setTimeout(run, 250); });
      inp.addEventListener('keydown', e => { if (e.key === 'Enter') { clearTimeout(S.timer); run(); inp.blur(); } });
      $('#sr_x').onclick = () => { inp.value = S.q = ''; run(); inp.focus(); };
      $('#sr_kind').addEventListener('click', e => {
        const b = e.target.closest('button[data-k]'); if (!b) return;
        S.kind = b.dataset.k; document.querySelectorAll('#sr_kind button').forEach(x => x.classList.toggle('on', x === b)); run();
      });
      $('#sr_res').addEventListener('click', e => {           // group results open the group page
        const g = e.target.closest('.gcard[data-g]');
        if (g && window.SigmaGroups) { e.preventDefault(); SigmaGroups.open(g.dataset.g); }
      });
    }
    inp.value = S.q; run();
    setTimeout(() => inp.focus(), 60);
  }
  window.SigmaSearch = { page };
  if (location.hash === '#search') page();
})();
