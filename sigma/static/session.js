// Sigma member session (Supabase Auth), shared by every page.
// Keeps the access token in the `sigma_at` cookie so the server sees who is signed in on every request,
// including plain download links. Exposes window.Sigma = {sb, ready, signOut, me}.
(function () {
  const COOKIE = 'sigma_at';
  function setCookie(tok, maxAge) {
    document.cookie = `${COOKIE}=${tok || ''}; Path=/; Max-Age=${tok ? maxAge : 0}; SameSite=Lax` +
      (location.protocol === 'https:' ? '; Secure' : '');
  }
  function sync(session) {
    if (session && session.access_token) setCookie(session.access_token, Math.max(60, (session.expires_in || 3600) - 30));
    else setCookie('', 0);
  }
  const ready = (async () => {
    const cfg = await fetch('/api/public-config').then(r => r.json());
    if (!cfg.accounts || !window.supabase) return { cfg, sb: null, session: null };
    const sb = window.supabase.createClient(cfg.supabase_url, cfg.supabase_key, {
      auth: { persistSession: true, autoRefreshToken: true, detectSessionInUrl: true, flowType: 'implicit' }
    });
    const { data } = await sb.auth.getSession();
    sync(data.session);
    sb.auth.onAuthStateChange((_ev, session) => sync(session));
    return { cfg, sb, session: data.session };
  })();
  async function signOut() {
    const { sb } = await ready;
    try { if (sb) await sb.auth.signOut(); } catch (e) {}
    setCookie('', 0);
    try { await fetch('/api/logout', { method: 'POST' }); } catch (e) {}
    location.href = '/login';
  }
  async function me() {
    const r = await fetch('/api/me');
    return r.ok ? r.json() : null;
  }
  window.Sigma = { ready, signOut, me, sync };
})();
