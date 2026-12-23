// ITOC service worker: the app shell works offline; data always comes from
// the server (never cached, so one person's quests are not kept for another).
const CACHE = "itoc-shell-v12";
const SHELL = ["/", "/manifest.webmanifest", "/icon.svg", "/icon-192.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin) return;
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/enter/")) return;
  if (e.request.mode === "navigate") {
    // Keep the newest page as the offline copy: its script names change with every build.
    e.respondWith(fetch(e.request).then((res) => {
      if (res.ok && url.pathname === "/") {
        const copy = res.clone();
        e.waitUntil(caches.open(CACHE).then((c) => c.put("/", copy)));
      }
      return res;
    }).catch(() => caches.match("/")));
    return;
  }
  if (url.pathname.startsWith("/assets/")) {
    e.respondWith(
      caches.match(e.request).then((hit) => hit || fetch(e.request).then((res) => {
        if (!res.ok) return res;
        const copy = res.clone();
        caches.open(CACHE).then((c) => c.put(e.request, copy));
        return res;
      })),
    );
  }
});
