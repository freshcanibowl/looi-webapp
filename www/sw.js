/* $Looi service worker: app shell precache; API always network-first, never cached. */
const SHELL = ['/', '/app.js', '/manifest.webmanifest', '/icons/icon-192.png', '/icons/icon-512.png'];
self.addEventListener('install', e => {
  e.waitUntil(caches.open('looi-shell-v1').then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', e => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.pathname.startsWith('/api') || url.pathname === '/login') return;
  e.respondWith(
    fetch(e.request).then(r => {
      const copy = r.clone();
      caches.open('looi-shell-v1').then(c => c.put(e.request, copy));
      return r;
    }).catch(() => caches.match(e.request))
  );
});
