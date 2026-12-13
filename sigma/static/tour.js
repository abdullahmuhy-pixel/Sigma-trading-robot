// App tour: a short guided walk through PipsTribe on a member's first sign-in (and any time from Me > Take the tour).
// Each step highlights one part of the app; steps that point at a page switch to it first.
(function () {
  const $ = s => document.querySelector(s);
  const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const nav = p => [`#tabbar a[data-p="${p}"]`, `#nav a[data-p="${p}"]`];

  const STEPS = [
    { title: 'Welcome to PipsTribe', text: "A one-minute tour of where everything is. You can skip it now and take it again any time from <b>Me</b>." },
    { page: 'home', at: nav('home'), title: 'Home', text: 'Your starting point: a live chart, today\'s markets, your demo account, Sigma\'s latest setups and your getting-started checklist.' },
    { page: 'chart', at: nav('chart'), title: 'Chart', text: 'Live charts for forex, gold and crypto. Pick a market at the top and the timeframe next to it.' },
    { page: 'chart', at: ['#ctools'], title: 'Chart tools', text: '<b>Indicators</b> (EMA, RSI, MACD, Bollinger…), drawing tools (lines, rays, Fibonacci, measure) and the <b>bell</b> for price alerts - tap the bell, then tap a level on the chart.' },
    { page: 'chart', at: ['#analyze'], title: 'Ask Sigma to analyse', text: 'Sigma reads the market and draws its entry, stop and targets on the chart, with the probability, the reasons and any news coming up. You can paper-trade it or share it as an image.' },
    { page: 'chart', at: ['#chtrade'], title: 'Place a paper trade', text: 'Open the trade ticket: market, limit or stop orders with paper money. Tap <b>Ask Sigma about this plan</b> and Sigma compares your idea with its own.' },
    { page: 'paper', at: nav('paper'), title: 'Practice', text: 'All your paper trades: close or cancel them, move the stop, and turn on <b>Watch trade</b> so Sigma tells you when the price action turns. Your record and what you learn build up here.' },
    { page: 'community', at: nav('community'), title: 'Community', text: 'Rooms for every market, trade ideas graded against real prices, groups ranked by results, and the leaderboard. Chats holds your private messages - they start as a request the other person accepts.' },
    { page: 'chat', at: nav('chat'), title: 'Sigma', text: 'Chat with Sigma, your AI analyst - ask about any market or send a chart screenshot. <b>Setups</b> has Sigma\'s market scan and its public track record.' },
    { at: ['#bell'], title: 'Alerts', text: 'Sigma\'s setups, your price alerts and plan-watch warnings land here and as phone notifications.' },
    { page: 'me', at: nav('me'), title: 'Me', text: 'Your profile, plan, <b>notifications</b> (choose what you get and quiet hours), <b>invite friends</b> for free Gold days, light/dark mode - and this tour again.' },
    { title: "You're set", text: 'Start with the checklist on Home: open the chart, ask Sigma for an analysis and place your first paper trade. PipsTribe is for analysis and education - not financial advice.', last: true },
  ];

  let i = 0, box, hole, card, mask, onResize;

  function visible(sel) {
    for (const s of sel || []) {
      const el = $(s);
      if (el && el.offsetParent !== null) { const r = el.getBoundingClientRect(); if (r.width && r.height) return el; }
    }
    return null;
  }

  function mount() {
    if (box) return;
    document.body.insertAdjacentHTML('beforeend', `<div id="tour" role="dialog" aria-modal="true" aria-label="App tour">
      <svg class="trmask" aria-hidden="true"><path fill-rule="evenodd"/></svg><div class="trhole"></div><div class="trcard"><div class="trn"></div><h3></h3><p></p>
      <div class="trb"><button class="ghost" data-t="skip">Skip tour</button><span></span><button class="ghost" data-t="back">Back</button><button data-t="next">Next</button></div></div></div>`);
    box = $('#tour'); hole = box.querySelector('.trhole'); card = box.querySelector('.trcard'); mask = box.querySelector('.trmask path');
    box.addEventListener('click', e => {
      const b = e.target.closest('button[data-t]'); if (!b) return;
      if (b.dataset.t === 'next') go(i + 1); else if (b.dataset.t === 'back') go(i - 1); else end(true);
    });
    onResize = () => place(STEPS[i]);
    addEventListener('resize', onResize);
    addEventListener('keydown', key);
  }
  function key(e) {
    if (!box) return;
    if (e.key === 'Escape') end(true); else if (e.key === 'ArrowRight') go(i + 1); else if (e.key === 'ArrowLeft') go(i - 1);
  }

  function place(s) {
    const el = visible(s && s.at), pad = 6, vw = innerWidth, vh = innerHeight;
    const cut = (x, y, w, h) => mask.setAttribute('d', `M0 0H${vw}V${vh}H0Z` + (w ? `M${x} ${y}h${w}v${h}h${-w}Z` : ''));
    if (!el) {
      cut(0, 0, 0, 0);
      hole.style.cssText = 'display:none';
      card.style.cssText = `left:${Math.max(12, (vw - card.offsetWidth) / 2)}px;top:${Math.max(12, (vh - card.offsetHeight) / 2)}px`;
      return;
    }
    const r = el.getBoundingClientRect();
    hole.style.cssText = `left:${r.left - pad}px;top:${r.top - pad}px;width:${r.width + pad * 2}px;height:${r.height + pad * 2}px`;
    cut(r.left - pad, r.top - pad, r.width + pad * 2, r.height + pad * 2);
    const cw = card.offsetWidth, ch = card.offsetHeight;
    let top = r.bottom + 14;
    if (top + ch > vh - 10) top = r.top - ch - 14;          // not enough room below: above it
    if (top < 10) top = Math.max(10, (vh - ch) / 2);
    const left = Math.min(Math.max(10, r.left + r.width / 2 - cw / 2), vw - cw - 10);
    card.style.cssText = `left:${left}px;top:${top}px`;
  }

  async function go(n) {
    if (n < 0) return;
    if (n >= STEPS.length) return end(false);
    i = n; const s = STEPS[i];
    if (s.page && location.hash.replace('#', '') !== s.page) { location.hash = '#' + s.page; await new Promise(ok => setTimeout(ok, 350)); }
    const el = visible(s.at);
    if (el && el.scrollIntoView) { el.scrollIntoView({ block: 'center', behavior: 'instant' }); await new Promise(ok => setTimeout(ok, 60)); }
    card.querySelector('.trn').textContent = `${i + 1} of ${STEPS.length}`;
    card.querySelector('h3').textContent = s.title;
    card.querySelector('p').innerHTML = s.text;
    card.querySelector('[data-t=back]').hidden = i === 0;
    card.querySelector('[data-t=skip]').hidden = !!s.last;
    card.querySelector('[data-t=next]').textContent = s.last ? 'Start trading' : i === 0 ? 'Show me' : 'Next';
    place(s);
    card.querySelector('[data-t=next]').focus({ preventScroll: true });
  }

  function end(skipped) {
    if (!box) return;
    box.remove(); box = null;
    removeEventListener('resize', onResize); removeEventListener('keydown', key);
    try { localStorage.setItem('pd_tour_done', '1'); } catch (e) { }
    if (window.api) window.api('/api/onboarding/tour', { method: 'POST' }).catch(() => { });
    location.hash = '#home';
    if (!skipped && window.toast) window.toast('Tour done - you can take it again from Me');
  }

  function start() { mount(); go(0); }
  window.PDTour = { start };

  // first sign-in: once the member is known and nothing else (profile setup) is open
  async function auto() {
    try { if (localStorage.getItem('pd_tour_done')) return; } catch (e) { }
    for (let k = 0; k < 40 && !document.body.classList.contains('member'); k++) await new Promise(ok => setTimeout(ok, 500));
    if (!document.body.classList.contains('member') || !window.api) return;
    let o; try { o = await window.api('/api/onboarding'); } catch (e) { return; }
    if (o.tour_done) { try { localStorage.setItem('pd_tour_done', '1'); } catch (e) { } return; }
    for (let k = 0; k < 600; k++) {          // wait while the welcome / profile setup or another dialog is open
      if (!document.querySelector('.modal.on, #prof.on, #notif.on')) break;
      await new Promise(ok => setTimeout(ok, 1000));
    }
    if (!box) start();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => setTimeout(auto, 2500)); else setTimeout(auto, 2500);
})();
