// Keeps the page itself on the phone, so it opens without the USB cable.
"use strict";
const SHELL = ["/", "/common.js", "/common.css", "/deck.js", "/deck.css", "/icon.svg", "/manifest.webmanifest"];
self.addEventListener("install", (e) => {
  self.skipWaiting();
  e.waitUntil(caches.open("deck-shell").then((c) => c.addAll(SHELL)));
});
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (url.origin !== location.origin || !SHELL.includes(url.pathname)) return;
  e.respondWith(fetch(e.request).then((response) => {
    if (response.ok) {
      const copy = response.clone();
      e.waitUntil(caches.open("deck-shell").then((c) => c.put(url.pathname, copy)));
    }
    return response;
  }).catch(() => caches.match(url.pathname)));
});
