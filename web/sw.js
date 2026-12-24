// Build __BUILD__. Shows the offline page when the server isn't running. Everything else goes to the server as usual.
const CACHE = 'offline-__BUILD__';
self.addEventListener('install', e => { self.skipWaiting(); e.waitUntil(caches.open(CACHE).then(c => c.addAll(['/offline.html', '/icon.svg'].map(u => new Request(u, { cache: 'reload' }))))); });
self.addEventListener('activate', e => e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim())));
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.mode === 'navigate' && u.pathname === '/') e.respondWith(fetch(e.request).catch(() => caches.match('/offline.html')));
  else if (u.pathname === '/icon.svg') e.respondWith(fetch(e.request).catch(() => caches.match('/icon.svg')));
});
