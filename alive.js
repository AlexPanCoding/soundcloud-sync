// The Crate restarting (an update, a merge): the loading screen shows, The Crate is asked quietly once a second
// whether it's ready (/api/ready), and the page reloads itself when it is. The same screen is the page served while
// The Crate starts (app.py's loading_page), and the one the service worker (crate-sw.js) shows when it isn't running.
(() => {
  const W = window, real = W.fetch.bind(W);
  const CSS = `
  #crateWait { position: fixed; inset: 0; z-index: 2147483647; display: grid; place-items: center; background: #0c0c12;
    color: #f0eef8; font: 16px/1.5 -apple-system, "Helvetica Neue", sans-serif; }
  #crateWait b { display: block; font-size: 28px; font-weight: 800; letter-spacing: -.03em; line-height: 1; text-align: center; }
  #crateWait i { display: block; width: 120px; height: 4px; margin: 16px auto 0; border-radius: 6px;
    background: linear-gradient(90deg, #282834 0 35%, #3a3a48 50%, #282834 65% 100%) 0 0 / 300% 100%;
    animation: cwSlide 1.3s ease-in-out infinite; }
  @media (prefers-color-scheme: light) {
    #crateWait { background: #f6f5f9; color: #15151d; }
    #crateWait i { background-image: linear-gradient(90deg, #e2e0ea 0 35%, #c9c6d6 50%, #e2e0ea 65% 100%); }
  }
  @keyframes cwSlide { from { background-position: 100% 0; } to { background-position: 0 0; } }
  @media (prefers-reduced-motion: reduce) { #crateWait i { animation: none; } }`;
  let boot = W.crateBoot || null, waiting = false, probing = false;  // the run that served this page (app.booted)

  function screen() {  // the loading screen, over whatever the page shows
    if (document.getElementById('crateWait')) return;
    const style = document.createElement('style'); style.textContent = CSS;
    const d = document.createElement('div'); d.id = 'crateWait'; d.setAttribute('role', 'status');
    d.setAttribute('aria-label', 'The Crate is loading');
    const name = document.createElement('b'); name.textContent = 'The Crate';
    const box = document.createElement('div'); box.append(name, document.createElement('i'));
    d.append(box);
    (document.head || document.documentElement).append(style);
    (document.body || document.documentElement).append(d);
  }

  async function ready() {  // true once The Crate answers that it's ready; false while it's away or still starting
    try {
      const r = await real('/api/ready', { cache: 'no-store' });
      return r.ok && (await r.json()).ready === true;
    } catch (e) { return false; }
  }

  function wait() {  // the screen, then a reload as soon as The Crate is ready (no button, no error)
    if (waiting) return;
    waiting = true; screen();
    const again = async () => { if (await ready()) W.crateReload(); else setTimeout(again, 1000); };
    // A page that keeps coming back to this screen though The Crate says it's ready (it fails to load for another
    // reason) never reloads in a loop: after 3 reloads within 20 s the next waits 30 s.
    let n = [];
    try { n = JSON.parse(sessionStorage.getItem('crateWait') || '[]').filter(t => Date.now() - t < 20000); } catch (e) {}
    const reload = W.crateReload;
    W.crateReload = () => {
      try { sessionStorage.setItem('crateWait', JSON.stringify(n.concat(Date.now()))); } catch (e) {}
      reload();
    };
    setTimeout(again, n.length >= 3 ? 30000 : 400);
  }
  W.crateWait = wait;
  W.crateReload = () => location.reload();

  function seen(b) {  // every answer says which run of The Crate gave it: another run means it restarted
    if (!b) return;
    if (boot === null) boot = b;
    else if (b !== boot) wait();
  }

  function lost() {  // a request found nobody there: one quiet look before the screen shows (a single blip isn't a restart)
    if (waiting || probing) return;
    probing = true;
    real('/api/ready', { cache: 'no-store' })
      .then(r => { seen(r.headers.get('X-Crate-Boot')); return r.json(); })
      .then(j => { if (!j.ready) wait(); }, () => wait())
      .finally(() => { probing = false; });
  }

  const ours = input => {
    try { return new URL(input instanceof Request ? input.url : String(input), location.href).origin === location.origin; }
    catch (e) { return false; }
  };
  W.fetch = function (input, init) {
    return real(input, init).then(r => { if (ours(input)) seen(r.headers.get('X-Crate-Boot')); return r; },
      e => { if (ours(input) && !(e && e.name === 'AbortError')) lost(); throw e; });
  };

  // This page is open: said on opening, every minute and as it closes (app.py's /api/alive). Your music is shared on
  // Soulseek only while The Crate is open, and The Crate's server runs all the time, so the page says so itself.
  const page = Math.random().toString(36).slice(2) + Date.now().toString(36);
  const open = () => real('/api/alive', { method: 'POST', cache: 'no-store', body: JSON.stringify({ page }),
    headers: { 'Content-Type': 'application/json' } }).catch(() => {});
  if (typeof W.addEventListener === 'function') {  // (a browser's page)
    open(); setInterval(open, 60000);
    W.addEventListener('pagehide', () => {
      try { navigator.sendBeacon('/api/alive', new Blob([JSON.stringify({ page, gone: true })], { type: 'text/plain' })); }
      catch (e) {}
    });
    W.addEventListener('pageshow', e => { if (e.persisted) open(); });  // back from the browser's page cache
  }

  // When The Crate isn't running at all, the loading screen still shows instead of the browser's "can't connect".
  if ('serviceWorker' in navigator && /^(localhost|127\.0\.0\.1)$/.test(location.hostname))
    navigator.serviceWorker.register('/crate-sw.js', { scope: '/' }).catch(() => {});
})();
