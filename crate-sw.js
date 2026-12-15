// The Crate's loading screen when The Crate isn't running (a restart): only a page load that can't reach it gets
// the saved /loading page, which waits and reloads by itself. Everything else goes to the network untouched.
// The phone page (/m/) has its own worker and is left alone.
const CACHE = 'crate-wait-__V__';
self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.add(new Request('/loading', { cache: 'no-store' }))).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys()
    .then(keys => Promise.all(keys.filter(k => k.startsWith('crate-wait-') && k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  const req = e.request, url = new URL(req.url);
  if (req.mode !== 'navigate' || url.origin !== location.origin || url.pathname === '/m' || url.pathname.startsWith('/m/')) return;
  // The screen only when The Crate itself is away: a page that fails while it is up gets the browser's own error,
  // never the screen (which would reload it again and again).
  e.respondWith(fetch(req).catch(() => fetch('/api/ready', { cache: 'no-store' })
    .then(() => Response.error(), () => caches.match('/loading').then(r => r || Response.error()))));
});
