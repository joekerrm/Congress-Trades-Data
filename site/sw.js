// Lets the site be installed, and reopens pages already visited when offline.
// Always asks the network first, so nobody sees old data while connected.
"use strict";

const CACHE = "knowinfluence-v3";
const SHELL = ["/", "/index.html", "/notable.html", "/members.html", "/member.html", "/companies.html", "/company.html",
  "/committees.html", "/committee.html", "/about.html", "/privacy.html", "/style.css", "/app.js", "/icon.svg"];
const MAX_DATA_FILES = 40;

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL.map((page) => new Request(page, { cache: "reload" })))).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys()
    .then((names) => Promise.all(names.filter((n) => n !== CACHE).map((n) => caches.delete(n))))
    .then(() => self.clients.claim()));
});

// Pages are stored once, without "?id=...".
const keyFor = (url) => url.origin + url.pathname;

async function save(url, response) {
  const cache = await caches.open(CACHE);
  await cache.delete(keyFor(url)); // so that the newest is last
  await cache.put(keyFor(url), response);
  const data = (await cache.keys()).filter((r) => new URL(r.url).pathname.startsWith("/data/"));
  await Promise.all(data.slice(0, -MAX_DATA_FILES).map((r) => cache.delete(r)));
}

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin) return;
  event.respondWith((async () => {
    try {
      const response = await fetch(event.request);
      if (response.ok && !response.redirected) {
        event.waitUntil(save(url, response.clone()).catch(() => {})); // e.g. storage is full
      }
      return response;
    } catch (error) {
      const saved = await caches.match(keyFor(url));
      if (saved) {
        const headers = new Headers(saved.headers);
        headers.set("X-Saved-Copy", "1"); // app.js then tells the reader
        return new Response(saved.body, { status: saved.status, headers });
      }
      throw error;
    }
  })());
});
