/* Makes the cabinet page work without internet. It only covers /cabinet/ and keeps copies of public files, never what someone picked.
   Always asks the network first, so nobody sees old prices while online. */
var NAME = "cabinet-__V__", FILES = ["/cabinet/", "/style.css?v=__V__", "/app.js?v=__V__", "/chart.js?v=__V__", "/data/cabinet.json?v=__V__", "/data/search.json?v=__V__", "/img/logo.webp", "/img/menu.svg", "/img/bottle-brand.webp?2", "/img/bottle-generic.webp?2", "/img/bottle-brand-s.webp", "/img/bottle-generic-s.webp", "/img/shapes-left.svg", "/img/shapes-right.svg", "/img/shapes-phone.svg"];
self.addEventListener("install", function (e) { e.waitUntil(caches.open(NAME).then(function (c) { return c.addAll(FILES); }).then(function () { return self.skipWaiting(); })); });
self.addEventListener("activate", function (e) { e.waitUntil(caches.keys().then(function (k) { return Promise.all(k.filter(function (n) { return n.indexOf("cabinet-") === 0 && n !== NAME; }).map(function (n) { return caches.delete(n); })); }).then(function () { return self.clients.claim(); })); });
self.addEventListener("fetch", function (e) {
  var u = new URL(e.request.url); if (e.request.method !== "GET" || u.origin !== location.origin) return;
  e.respondWith(fetch(e.request).catch(function () { return caches.match(e.request, { ignoreSearch: true }).then(function (r) { return r || Response.error(); }); }));
});
