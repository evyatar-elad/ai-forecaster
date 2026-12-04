// Network first: the forecast must always be fresh. The cache is only a fallback
// when there is no connection (shows the last page, which says how old it is).
const C = "fc-v1";
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (e) => {
  const r = e.request;
  if (r.method !== "GET" || new URL(r.url).origin !== location.origin) return;
  e.respondWith(fetch(r).then((res) => {
    if (res.ok && (r.mode === "navigate" || /\.(png|webmanifest)$/.test(new URL(r.url).pathname))) {
      const copy = res.clone(); caches.open(C).then((c) => c.put(r, copy));
    }
    return res;
  }).catch(() => caches.match(r, { ignoreSearch: true })));
});
