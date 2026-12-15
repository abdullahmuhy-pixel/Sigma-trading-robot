// Sigma member session (Supabase Auth), shared by every page.
// Keeps the access token in the `sigma_at` cookie so the server sees who is signed in on every request,
// including plain download links. Exposes window.Sigma = {sb, ready, signOut, me}.
(function () {
  const COOKIE = 'sigma_at', KEEP = 'pd_remember';
  // "Keep me signed in": the session lives in localStorage (survives closing the browser) only when asked;
  // otherwise in sessionStorage, which the browser forgets when it's closed.
  const remember = () => { try { return localStorage.getItem(KEEP) === '1'; } catch (e) { return false; } };
  const store = {
    getItem(k) { try { return localStorage.getItem(k) ?? sessionStorage.getItem(k); } catch (e) { return null; } },
    setItem(k, v) { try { (remember() ? localStorage : sessionStorage).setItem(k, v); (remember() ? sessionStorage : localStorage).removeItem(k); } catch (e) { } },
    removeItem(k) { try { localStorage.removeItem(k); sessionStorage.removeItem(k); } catch (e) { } },
  };
  function setCookie(tok, maxAge) {
    // a remembered session keeps its cookie across restarts; otherwise it's a browser-session cookie
    const age = !tok ? '; Max-Age=0' : remember() ? `; Max-Age=${maxAge}` : '';
    document.cookie = `${COOKIE}=${tok || ''}; Path=/${age}; SameSite=Lax` + (location.protocol === 'https:' ? '; Secure' : '');
  }
  function sync(session) {
    if (session && session.access_token) setCookie(session.access_token, Math.max(60, (session.expires_in || 3600) - 30));
    else setCookie('', 0);
  }
  const ready = (async () => {
    const cfg = await fetch('/api/public-config').then(r => r.json());
    if (!cfg.accounts || !window.supabase) return { cfg, sb: null, session: null };
    const sb = window.supabase.createClient(cfg.supabase_url, cfg.supabase_key, {
      auth: { persistSession: true, storage: store, autoRefreshToken: true, detectSessionInUrl: true, flowType: 'implicit' }
    });
    const { data } = await sb.auth.getSession();
    sync(data.session);
    sb.auth.onAuthStateChange((_ev, session) => sync(session));
    return { cfg, sb, session: data.session };
  })();
  async function dropPush() {
    // this phone must stop getting the signed-out member's private notifications (messages, trade warnings)
    try {
      const reg = 'serviceWorker' in navigator && await navigator.serviceWorker.getRegistration();
      const sub = reg && reg.pushManager && await reg.pushManager.getSubscription();
      if (!sub) return;
      await fetch('/api/push/unsubscribe', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                             body: JSON.stringify({ endpoint: sub.endpoint }) }).catch(() => {});
      await sub.unsubscribe().catch(() => {});
    } catch (e) {}
  }
  async function signOut() {
    await dropPush();
    const { sb } = await ready;
    try { if (sb) await sb.auth.signOut(); } catch (e) {}
    setCookie('', 0);
    try { await fetch('/api/logout', { method: 'POST' }); } catch (e) {}
    location.href = location.pathname.startsWith('/app') ? '/app/login' : '/login';
  }
  async function me() {
    const r = await fetch('/api/me');
    return r.ok ? r.json() : null;
  }
  function setRemember(on) { try { on ? localStorage.setItem(KEEP, '1') : localStorage.removeItem(KEEP); } catch (e) { } }
  window.Sigma = { ready, signOut, me, sync, remember, setRemember };
})();
