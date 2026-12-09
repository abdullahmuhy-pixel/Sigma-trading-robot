// "Share as image": draws an analysis as a branded PipsTribe card (PNG) that Gold and Platinum members can share
// to WhatsApp, Telegram or other groups. Drawn on a canvas in the browser - nothing is uploaded.
(function () {
  const W = 1080, H = 1350;
  const C = { bg: '#0b0e13', card: '#141821', line: '#232a35', text: '#eef1f5', dim: '#8d96a3', gold: '#f5b83d',
    up: '#22c55e', down: '#f0524f', blue: '#5aa9ff' };
  const TF_SEC = { M1: 60, M5: 300, M15: 900, M30: 1800, H1: 3600, H4: 14400, D1: 86400, W1: 604800 };
  let logo = null;
  const loadLogo = () => logo ? Promise.resolve(logo) : new Promise(res => {
    const i = new Image(); i.onload = () => { logo = i; res(i); }; i.onerror = () => res(null); i.src = '/logo-256.png'; });
  const dp = x => Math.abs(x) >= 1000 ? 2 : Math.abs(x) >= 20 ? 3 : 5;
  const f = (x, ref) => x == null || isNaN(x) ? '-' : (+x).toFixed(dp(ref || x));
  const utc = ms => { const d = new Date(ms); const p = n => String(n).padStart(2, '0');
    return `${d.getUTCFullYear()}-${p(d.getUTCMonth() + 1)}-${p(d.getUTCDate())} ${p(d.getUTCHours())}:${p(d.getUTCMinutes())} UTC`; };

  function rr(ctx, x, y, w, h, r) { ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath(); }

  async function draw(a, who) {
    await (document.fonts ? document.fonts.ready : Promise.resolve());
    const img = await loadLogo();
    const cv = document.createElement('canvas'); cv.width = W; cv.height = H;
    const ctx = cv.getContext('2d');
    const font = (w, s) => `${w} ${s}px Inter, system-ui, -apple-system, Segoe UI, Roboto, sans-serif`;
    const buy = /^(BUY|LONG)/.test(a.order_type || a.direction || '');
    const col = buy ? C.up : C.down;

    // background + card
    ctx.fillStyle = C.bg; ctx.fillRect(0, 0, W, H);
    rr(ctx, 40, 40, W - 80, H - 80, 28); ctx.fillStyle = C.card; ctx.fill();
    ctx.save(); rr(ctx, 40, 40, W - 80, H - 80, 28); ctx.clip();

    // the PipsTribe trademark in the background: a large faint logo and a repeated diagonal wordmark
    if (img) { ctx.globalAlpha = 0.06; ctx.drawImage(img, W / 2 - 330, H / 2 - 300, 660, 660); }
    ctx.globalAlpha = 0.045; ctx.fillStyle = C.text; ctx.font = font(800, 46);
    ctx.translate(W / 2, H / 2); ctx.rotate(-Math.PI / 7);
    for (let y = -1100; y < 1100; y += 150) for (let x = -1300; x < 1300; x += 380) ctx.fillText('PIPSTRIBE', x + (y / 150 % 2 ? 190 : 0), y);
    ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.globalAlpha = 1;
    ctx.fillStyle = col; ctx.fillRect(40, 40, W - 80, 12);        // top accent: green for buy, red for sell
    ctx.restore();

    // header: logo + wordmark + time
    let y = 130;
    if (img) ctx.drawImage(img, 96, y - 52, 64, 64);
    ctx.font = font(800, 44); ctx.fillStyle = C.text; ctx.fillText('Pips', 176, y);
    const pw = ctx.measureText('Pips').width; ctx.fillStyle = C.gold; ctx.fillText('Tribe', 176 + pw, y);
    ctx.font = font(600, 26); ctx.fillStyle = C.dim; ctx.textAlign = 'right';
    ctx.fillText('Sigma analysis', W - 96, y - 16); ctx.font = font(500, 24); ctx.fillText(utc(a.created_ms || Date.now()), W - 96, y + 16);
    ctx.textAlign = 'left';

    // market and order
    y = 270; ctx.font = font(800, 104); ctx.fillStyle = C.text; ctx.fillText(a.symbol || '', 96, y);
    ctx.font = font(600, 34); ctx.fillStyle = C.dim; ctx.textAlign = 'right'; ctx.fillText(a.timeframe || '', W - 96, y - 6); ctx.textAlign = 'left';
    y += 80; ctx.font = font(800, 54); ctx.fillStyle = col; const ot = /LIMIT|STOP/.test(a.order_type || '') ? a.order_type : 'AT MARKET';
    ctx.fillText(`${buy ? 'BUY' : 'SELL'}  \u00b7  ${ot}`, 96, y);
    if (a.is_signal != null) {
      const tag = a.is_signal ? 'CONFIRMED SIGNAL' : 'LEAN - NOT A SIGNAL';
      ctx.font = font(700, 24); const tw = ctx.measureText(tag).width + 36;
      rr(ctx, 96, y + 26, tw, 46, 23); ctx.fillStyle = a.is_signal ? 'rgba(34,197,94,.16)' : 'rgba(245,184,61,.14)'; ctx.fill();
      ctx.fillStyle = a.is_signal ? C.up : C.gold; ctx.fillText(tag, 114, y + 58);
    }

    // levels grid (2 columns)
    const tps = (a.take_profits && a.take_profits.length ? a.take_profits : [{ name: 'TP', price: a.take_profit }]).slice(0, 3);
    const risk = Math.abs(a.entry - a.stop_loss);
    const cells = [['Entry', f(a.entry), C.text], ['Stop loss', f(a.stop_loss, a.entry), C.down]];
    tps.forEach((t, i) => cells.push([`${t.name || 'TP' + (i + 1)}${risk ? ` \u00b7 ${(Math.abs(t.price - a.entry) / risk).toFixed(1)}R` : ''}`, f(t.price, a.entry), C.up]));
    const p1 = tps[0] && tps[0].p_reach != null ? tps[0].p_reach : a.p_win_calibrated;
    if (p1 != null) cells.push([`Probability`, `${Math.round(p1 * 100)}% ${tps[0] ? (tps[0].name || 'TP1') : 'TP'} before stop`, C.text]);
    y += 120;
    const cw = (W - 192 - 24) / 2, ch = 128;
    cells.forEach((c, i) => {
      const wide = c[0] === 'Probability' && i % 2 === 0 && i === cells.length - 1;
      const x = 96 + (i % 2) * (cw + 24), yy = y + Math.floor(i / 2) * (ch + 20), w = wide ? cw * 2 + 24 : cw;
      rr(ctx, x, yy, w, ch, 18); ctx.fillStyle = 'rgba(255,255,255,.035)'; ctx.fill();
      ctx.strokeStyle = C.line; ctx.lineWidth = 2; ctx.stroke();
      ctx.font = font(500, 26); ctx.fillStyle = C.dim; ctx.fillText(c[0], x + 26, yy + 44);
      ctx.font = font(800, c[1].length > 16 ? 36 : 48); ctx.fillStyle = c[2]; ctx.fillText(c[1], x + 26, yy + 100);
    });
    y += Math.ceil(cells.length / 2) * (ch + 20) + 20;

    // valid until (pending orders)
    if (a.pending_order_expires_after_candles && /LIMIT|STOP/.test(a.order_type || '')) {
      const until = (a.created_ms || Date.now()) + a.pending_order_expires_after_candles * (TF_SEC[a.timeframe] || 3600) * 1000;
      ctx.font = font(500, 26); ctx.fillStyle = C.dim; ctx.fillText('Valid until', 96, y + 10);
      ctx.font = font(700, 34); ctx.fillStyle = C.text; ctx.fillText(`${utc(until)} - cancel if not filled`, 96, y + 56);
      y += 90;
    }

    // footer
    ctx.fillStyle = C.line; ctx.fillRect(96, H - 210, W - 192, 2);
    ctx.font = font(600, 28); ctx.fillStyle = C.text;
    ctx.fillText(who ? `Shared by @${who}` : 'Shared from PipsTribe', 96, H - 160);
    ctx.font = font(600, 28); ctx.fillStyle = C.gold; ctx.textAlign = 'right'; ctx.fillText(location.host.replace(/^www\./, ''), W - 96, H - 160); ctx.textAlign = 'left';
    ctx.font = font(500, 23); ctx.fillStyle = C.dim;
    ctx.fillText('Analysis and education only, not financial advice. Trading carries a high risk of loss.', 96, H - 112);
    ctx.fillText('PipsTribe\u2122 - market analysis software and trading community.', 96, H - 78);
    return cv;
  }

  // ---------------------------------------------------------------- preview + share / download
  function modal() {
    if (!document.getElementById('shm')) {
      document.body.insertAdjacentHTML('beforeend', `<div id="shm" class="modal"><div class="card shc">
        <div class="tkh"><b style="font-size:17px">Share as image</b><button class="ghost" id="sh_x" aria-label="Close"><svg class="i"><use href="#i-close"/></svg></button></div>
        <img id="sh_img" alt="Analysis card"><p class="muted small" style="margin:0">The image carries the PipsTribe trademark and the not-financial-advice note.</p>
        <div class="row" style="margin:0"><button class="ghost" id="sh_dl">Download</button><button id="sh_go">Share</button></div></div></div>`);
      const m = document.getElementById('shm');
      m.onclick = e => { if (e.target === m) m.classList.remove('on'); };
      document.getElementById('sh_x').onclick = () => m.classList.remove('on');
    }
    document.getElementById('shm').classList.add('on');
  }
  async function open(a, who) {
    const cv = await draw(a, who);
    const blob = await new Promise(r => cv.toBlob(r, 'image/png'));
    const name = `pipstribe-${String(a.symbol || 'analysis').replace(/[^A-Za-z0-9]/g, '')}-${a.timeframe || ''}.png`;
    const url = URL.createObjectURL(blob);
    modal();
    document.getElementById('sh_img').src = url;
    const file = new File([blob], name, { type: 'image/png' });
    const canShare = navigator.canShare && navigator.canShare({ files: [file] });
    document.getElementById('sh_go').style.display = canShare ? '' : 'none';
    document.getElementById('sh_go').onclick = async () => {
      try { await navigator.share({ files: [file], title: `${a.symbol} ${a.order_type} - PipsTribe`, text: 'Analysis from PipsTribe - not financial advice.' }); }
      catch (e) { if (e && e.name !== 'AbortError') window.toast && toast("Couldn't open sharing - use Download"); }
    };
    document.getElementById('sh_dl').onclick = () => { const l = document.createElement('a'); l.href = url; l.download = name; l.click(); };
  }
  window.PDShare = { open, draw };
})();
