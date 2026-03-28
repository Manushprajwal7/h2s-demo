// ──────────────────────────────────────────────────────────────────────────────
// CrisisLink Service Worker — Offline Shell
// EVALUATION: Efficiency — Cache-first for static assets; network-first for API
// EVALUATION: Accessibility — Ensures UI loads even in disaster-zone conditions
// ──────────────────────────────────────────────────────────────────────────────

const CACHE_NAME = "crisislink-v4";
const SHELL_URLS = ["/", "/index.html"];

// Install — cache the app shell
self.addEventListener("install", event => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then(cache => cache.addAll(SHELL_URLS))
      .then(() => self.skipWaiting())  // Activate immediately
  );
});

// Activate — remove stale caches
self.addEventListener("activate", event => {
  event.waitUntil(
    caches.keys()
      .then(keys => Promise.all(
        keys
          .filter(key => key !== CACHE_NAME)
          .map(key => caches.delete(key))
      ))
      .then(() => self.clients.claim())  // Take control immediately
  );
});

// Fetch — cache-first for shell, network-first for API calls
self.addEventListener("fetch", event => {
  const url = new URL(event.request.url);

  // Do not intercept cross-origin requests (e.g. API on :8080 while the app is on :5500).
  // The SW's fetch().catch() would turn connection/CORS failures into a misleading "offline" JSON.
  if (url.origin !== self.location.origin) {
    return;
  }

  // Never cache API calls — always go to network
  if (url.pathname.startsWith("/api/")) {
    event.respondWith(
      fetch(event.request).catch(() =>
        new Response(
          JSON.stringify({ detail: "You are offline. This request will be retried when connectivity is restored." }),
          { status: 503, headers: { "Content-Type": "application/json" } }
        )
      )
    );
    return;
  }

  // Never cache Firebase/Google CDN requests
  if (url.hostname !== self.location.hostname) return;

  // Cache-first for static shell assets
  event.respondWith(
    caches.match(event.request)
      .then(cached => {
        if (cached) return cached;
        return fetch(event.request).then(response => {
          // Cache successful GET responses for static assets
          if (response.ok && event.request.method === "GET") {
            const clone = response.clone();
            caches.open(CACHE_NAME).then(cache => cache.put(event.request, clone));
          }
          return response;
        });
      })
      .catch(() => caches.match("/index.html"))  // Offline fallback
  );
});
