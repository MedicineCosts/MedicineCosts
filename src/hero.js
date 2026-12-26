/* Heroes that change by the clock: the home page's every hour, every other page's top 10 every 3 hours, with a countdown to the next one.
   All versions are written at build time (data/hero-pairs.json, data/heroes/PAGE.json); this only picks the one for this hour. Without it a page shows number one. */
(function () {
  var ver = document.currentScript.src.split("v=")[1], two = function (n) { return ("0" + n).slice(-2); };
  function turn(step, url, first, show, say) {
    var list = null, shown = first, busy = false, wait = 0;
    var swap = function (now) { show(list[now % list.length]); shown = now; };
    function tick() {
      var t = Date.now(), now = Math.floor(t / step), s = Math.ceil((step - t % step) / 1000);
      if (now !== shown && !busy) {
        if (list) swap(now);
        else if (t >= wait) { busy = true; fetch(url + "?v=" + ver).then(function (r) { if (!r.ok) throw 0; return r.json(); }).then(function (l) { list = l; busy = false; tick(); }).catch(function () { busy = false; wait = Date.now() + 30000; }); }
      }
      say(s);
    }
    tick(); setInterval(tick, 1000); document.addEventListener("visibilitychange", function () { if (!document.hidden) tick(); });
  }
  var box = document.getElementById("versus"), left = document.getElementById("hcount");
  if (box && left) turn(3600000, "/data/hero-pairs.json", -1, function (d) {
    if (d.slug === box.dataset.slug) return;
    var put = function (id, html) { document.getElementById(id).innerHTML = html; };
    put("hwhat", d.what); put("hnums", d.nums); put("hlook", d.look); box.classList.toggle("long", d.long); box.dataset.slug = d.slug;
  }, function (s) { left.textContent = Math.floor(s / 60) + ":" + two(s % 60); });
  var ph = document.querySelector("[data-hero]"), at = null;
  if (ph) turn(ph.dataset.step ? 3600000 : 10800000, "/data/heroes/" + ph.dataset.hero + ".json", -1, function (html) {
    if (html === at) return; at = html;
    var b = document.createElement("template"); b.innerHTML = html;
    if (b.content.querySelector(".no,.rcd") && b.content.textContent === ph.textContent) return;   // number one is already there
    ph.replaceChildren(b.content); document.dispatchEvent(new Event("heroswap"));
  }, function (s) { ph.querySelectorAll(".hc").forEach(function (e) { e.textContent = ph.dataset.step ? Math.floor(s / 60) + ":" + two(s % 60) : Math.floor(s / 3600) + ":" + two(Math.floor(s / 60) % 60) + ":" + two(s % 60); }); });
})();
