const shell = "xr-showtime-shell-v1";

async function cacheShell() {
  const manifest = await fetch("/static/ui/showtime-build.json", { cache: "no-store" });
  if (!manifest.ok) throw new Error("Showtime files are unavailable");
  const files = Object.values(await manifest.json()).flatMap(entry =>
    [entry.file, ...(entry.css || []), ...(entry.assets || [])]);
  const cache = await caches.open(shell);
  await cache.addAll([...new Set(files)].map(file => "/static/ui/" + file));
  await cache.add("/showtime");
}

self.addEventListener("install", event => {
  event.waitUntil(cacheShell().then(() => self.skipWaiting()));
});
self.addEventListener("activate", event => {
  event.waitUntil(self.clients.claim());
});
self.addEventListener("message", event => {
  if (event.data === "cache-showtime") {
    event.waitUntil(cacheShell().then(() => event.ports[0]?.postMessage(true))
      .catch(() => event.ports[0]?.postMessage(false)));
  }
});
self.addEventListener("fetch", event => {
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin || event.request.method !== "GET") return;
  if (event.request.mode === "navigate" && url.pathname === "/showtime") {
    event.respondWith(fetch(event.request).catch(() => caches.match("/showtime")));
  } else if (url.pathname.startsWith("/static/ui/")) {
    event.respondWith(caches.match(event.request).then(response => response || fetch(event.request)));
  }
});
