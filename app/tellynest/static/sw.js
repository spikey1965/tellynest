// Only shows a friendly page when the player can't be reached. Nothing private is stored on the phone.
const KEEP = "mbp-2", PAGE = "/static/offline.html", STYLE = "/static/style.css";
self.addEventListener("install", e => { e.waitUntil(caches.open(KEEP).then(c => c.addAll([PAGE, STYLE]))); self.skipWaiting(); });
self.addEventListener("activate", e => e.waitUntil(caches.keys().then(l => Promise.all(l.filter(k => k !== KEEP).map(k => caches.delete(k)))).then(() => clients.claim())));
self.addEventListener("fetch", e => {
  if (e.request.mode === "navigate") e.respondWith(fetch(e.request).catch(() => caches.match(PAGE)));
  else if (new URL(e.request.url).pathname === STYLE) e.respondWith(fetch(e.request).catch(() => caches.match(STYLE)));
});
