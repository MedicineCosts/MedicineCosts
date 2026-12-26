/* Price charts you can read like a stock chart: a dot and a small label with the date and the price follow the mouse, a finger or the arrow keys.
   The chart itself is drawn at build time and shows without this file. No library, nothing is saved or sent.
   data-c: first month (or first day, when there is one price per week) | last date | last position | x of first and last point | y of zero and of the top value (shares of the picture) | top value
   data-y: height of each point, for charts with their own scale; their prices in data-v are finished texts
   data-v: one price per month, ";" between them. Empty = same as the month before, "-" = no price that month */
(function () {
  "use strict";
  var M = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(" "), dot, tip, now = null;
  function read(s) {
    if (s._c) return s._c;
    var c = s.dataset.c.split("|"), last = "-", v = s.dataset.v.split(";").map(function (p) { return last = p || last; });
    return s._c = { from: c[0].split("-"), end: c[1].split("-"), n: +c[2], x: c[3].split(",").map(Number), y: (c[4] || "").split(",").map(Number), top: +c[5], v: v, at: s.dataset.y && s.dataset.y.split(",") };
  }
  function day(c, i) {
    if (i === c.n) return M[c.end[1] - 1] + " " + +c.end[2] + ", " + c.end[0];
    if (c.from[2]) { var d = new Date(Date.UTC(c.from[0], c.from[1] - 1, +c.from[2] + 7 * i)); return M[d.getUTCMonth()] + " " + d.getUTCDate() + ", " + d.getUTCFullYear(); }
    var m = +c.from[1] - 1 + i; return M[m % 12] + " 1, " + (+c.from[0] + Math.floor(m / 12));
  }
  function cents(s) {   // the same rounding as everywhere: $5.65, or 13.1¢ under a dollar
    return s.replace(/^\$([\d,.]+)/, function (_, v) { v = +v.replace(/,/g, ""); return v >= .9995 ? "$" + v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : v >= .0005 ? (v * 100).toFixed(1) + "\u00a2" : "under 0.1\u00a2"; });
  }
  function hide() { if (now) { dot.hidden = tip.hidden = true; now.classList.remove("on"); now = null; } }
  function show(s, i) {
    var c = read(s), r = s.getBoundingClientRect(), k = -1, j;
    for (j = 0; j < c.v.length; j++) if (c.v[j] !== "-" && (k < 0 || Math.abs(j - i) < Math.abs(k - i))) k = j;
    if (k < 0) return;
    if (!dot) { dot = document.createElement("i"); tip = document.createElement("div"); dot.className = "cdot"; tip.className = "ctip"; tip.setAttribute("aria-live", "polite"); document.body.append(dot, tip); }
    var x = r.left + r.width * (c.x[0] + (c.x[1] - c.x[0]) * k / c.n), y = r.top + r.height * (c.at ? +c.at[k] : c.y[0] + (c.y[1] - c.y[0]) * parseFloat(c.v[k].replace(/,/g, "")) / c.top);
    var b = document.createElement("b"); b.textContent = cents((c.at ? "" : "$") + c.v[k]); tip.textContent = day(c, k); tip.prepend(b);
    if (now && now !== s) hide(); dot.hidden = tip.hidden = false; now = s; s.classList.add("on"); s._k = k; dot.style.color = s.dataset.k;
    var w = tip.offsetWidth, h = tip.offsetHeight, up = y - h - 14, W = document.documentElement.clientWidth;
    dot.style.transform = "translate(" + x + "px," + y + "px)";
    tip.style.transform = "translate(" + Math.max(6, Math.min(W - w - 6, x - w / 2)) + "px," + (up < 6 ? y + 16 : up) + "px)";
  }
  function at(e) {
    var s = document.elementsFromPoint(e.clientX, e.clientY).filter(function (n) { return n.dataset && n.dataset.c; })[0];
    if (!s) return hide();
    var c = read(s), r = s.getBoundingClientRect(); show(s, Math.round(((e.clientX - r.left) / r.width - c.x[0]) / (c.x[1] - c.x[0]) * c.n));
  }
  addEventListener("pointermove", at, { passive: true }); addEventListener("pointerdown", at, { passive: true });
  addEventListener("scroll", hide, { passive: true, capture: true }); addEventListener("resize", hide); document.documentElement.addEventListener("pointerleave", hide);
  var keys = function () { document.querySelectorAll("svg.ix.kx:not([tabindex])").forEach(function (s) {
    s.setAttribute("tabindex", "0"); s.addEventListener("blur", hide);
    s.addEventListener("keydown", function (e) {
      if (e.key === "Escape") return hide();
      if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
      e.preventDefault(); var c = read(s), d = e.key === "ArrowRight" ? 1 : -1, k = now === s ? s._k + d : c.n; while (k >= 0 && k <= c.n && c.v[k] === "-") k += d; if (k >= 0 && k <= c.n) show(s, k);
    });
  }); }; keys(); document.addEventListener("heroswap", keys);
})();

/* Sorting and paging, for every table of the site (boxes with data-list).
   A click on a column header sorts the WHOLE list, a second click flips it. Sorted by real numbers (the exact prices in a row's title, or data-s), never by the text shown.
   The main page only holds the first 25 rows of a list; the rest comes from the list's own page the first time it is needed.
   Without this file: the first 25, biggest change first, and a link (or "Show all") to the full list. Nothing is saved, sent or put in the address. */
(function () {
  "use strict";
  var each = function (l, f) { [].forEach.call(l, f); };
  var money = function (s) { var n = parseFloat(s.replace(/[$,]/g, "")); return s.slice(-1) === "\u00a2" ? n / 100 : n; };
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; }
  function values(tr) {
    if (tr._v) return tr._v;
    if (tr.cells[0].dataset.s !== undefined) return tr._v = [].map.call(tr.cells, function (c, i) { var s = c.dataset.s; return !i ? s : s === "" ? null : isNaN(s) ? s : +s; });
    var c = tr.cells, p = c[1].title.match(/\$([\d.,]+) \u2192 \$([\d.,]+) per (\w+)/), a = money(p[1]), b = money(p[2]), g = c[4].querySelector("svg"), w = null, n = c[0].querySelector(".n");
    if (g) { var v = g.dataset.v.split(";").filter(function (x) { return x && x !== "-"; }); w = v[0].indexOf("under") < 0 ? b / money(v[0]) - 1 : null; }
    return tr._v = [n.nextSibling.textContent.toLowerCase(), b * (p[3] === "pill" ? 30 : 1), -n.textContent, Math.abs(b - a), w];   // change: the place by percent
  }
  function mark(rows) { rows.forEach(function (r, i) { r._i = i; }); }   // the order they came in decides between equal values
  /* THE ADDRESS (owner's rule): the open tab is the #part, the list in it is ?page=2&sort=price&dir=down&show=50, so a link opens the same view and Back and Forward work.
     Lists outside tabs are told apart by list=2, list=3. Nothing about a visitor goes in here: only the view of a public list. */
  var lists = [], KEYS = ["list", "page", "sort", "dir", "show"], TABS = "input[name=pt],input[name=smap]";
  function panes(b) { return b.querySelectorAll(".ptp"); }
  function tabId(r) { if (r.name === "smap") return r.id; var b = r.parentNode, k = [].indexOf.call(b.querySelectorAll("input[name=pt]"), r), p = panes(b)[k]; return p ? p.id || "tab-" + (k + 1) : ""; }
  function keep(list, hash) {
    var q = new URLSearchParams(location.search), s = list ? list.get() : {}; KEYS.forEach(function (k) { q.delete(k); });
    if (list && !list.tab && list.n > 1 && Object.keys(s).length) q.set("list", list.n);
    KEYS.forEach(function (k) { if (s[k]) q.set(k, s[k]); });
    var h = list && list.tab ? "#" + tabId(list.tab) : hash === undefined ? location.hash : hash, u = String(q).replace(/=(?=&|$)/g, "");
    u = location.pathname + (u ? "?" + u : "") + h; if (u !== location.pathname + location.search + location.hash) history.pushState(null, "", u);
  }
  function open(jump) {   // show what the address says
    var id = ""; try { id = decodeURIComponent(location.hash.slice(1)); } catch (e) {}
    var q = new URLSearchParams(location.search), at = id && document.getElementById(id), hit = null;
    each(document.querySelectorAll(TABS), function (r) { if (id && (tabId(r) === id || r.name === "pt" && at && at.closest && at.closest(".ptp") && at.closest(".ptp").id === tabId(r))) hit = r; });
    if (hit) hit.checked = true;
    else if (!id) each(document.querySelectorAll(TABS), function (r, i, v) { if (!i || v[i - 1].name !== r.name) r.checked = true; });
    var want = lists.filter(function (l) { return hit && hit.name === "pt" ? l.tab === hit : l.tab ? l.tab.checked : l.n === (+q.get("list") || 1); })[0];
    lists.forEach(function (l) { l.set(l === want ? { page: q.get("page"), sort: q.get("sort"), dir: q.get("dir"), show: q.get("show") } : {}); });
    if (jump && hit) (hit.closest(".pctabs") || hit.parentNode).scrollIntoView();
  }
  each(document.querySelectorAll(TABS), function (r) { r.addEventListener("change", function () { keep(lists.filter(function (l) { return l.tab === r; })[0], "#" + tabId(r)); }); });
  each(document.querySelectorAll("[data-list]"), function (box) {
    var table = box.querySelector("table"), body = table.tBodies[0], heads = table.tHead.rows[0].cells, rows = [].slice.call(body.rows), total = +box.dataset.n, url = box.dataset.list;
    var rest = box.querySelector(".rest"), more = box.querySelector(".all"), now = table.className === "pch" ? 2 : +(table.dataset.by || -1), dir = -1, size = 25, page = 0, wait = null, now0, me = {};
    now0 = now; me.tab = box.classList.contains("ptp") || box.closest(".ptp") ? box.closest(".pctabs").querySelectorAll("input[name=pt]")[[].indexOf.call(panes(box.closest(".pctabs")), box.closest(".ptp"))] : null; me.n = lists.filter(function (l) { return !l.tab; }).length + 1;
    var names = [].map.call(heads, function (h) { return h.textContent.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").split("-").slice(0, 4).join("-"); });
    if (table.className === "pch") names = ["drug", "price", "change", "dollars", "12-weeks"]; names = names.map(function (n, i) { return names.indexOf(n) < i ? n + "-" + (i + 1) : n; });
    if (rest) { each(rest.querySelectorAll("tbody tr"), function (r) { rows.push(r); }); rest.remove(); }
    mark(rows);
    if (more) more.hidden = true;

    function all(then) {   // every row of the list, fetched once
      if (rows.length >= total) return then();
      var first = !wait; wait = then; if (!first) return;
      box.setAttribute("aria-busy", "true");
      fetch(url).then(function (r) { if (!r.ok) throw 0; return r.text(); }).then(function (t) {
        var got = [].slice.call(new DOMParser().parseFromString(t, "text/html").querySelectorAll("table.pch tbody tr")); if (got.length < total) throw 0;
        rows = got.map(function (r) { return document.importNode(r, true); }); mark(rows); box.removeAttribute("aria-busy"); wait();
      }).catch(function () { location.href = url; });   // cannot load it here: open the list's own page
    }
    function draw() {
      var n = Math.ceil(total / size); page = Math.max(0, Math.min(page, n - 1));
      each(body.querySelectorAll(".dt>summary.on"), function (s) { s.classList.remove("on"); s.setAttribute("aria-expanded", "false"); });   // open Details close with their page
      body.replaceChildren.apply(body, rows.slice(page * size, page * size + size));
      each(heads, function (th, i) { if (i === now) th.setAttribute("aria-sort", dir > 0 ? "ascending" : "descending"); else th.removeAttribute("aria-sort"); });
      if (bar) pager(n);
    }
    function order() {
      rows.sort(function (x, y) {
        if (now === now0 && dir === -1) return x._i - y._i;   // the order they came in
        var a = values(x), b = values(y), p = a[now], q = b[now], tie = x._i - y._i;
        if (p === null || q === null) return (p === null) - (q === null) || tie;   // no price line: always last
        return (typeof p === "string" || typeof q === "string" ? String(p).localeCompare(String(q)) : p - q) * dir || tie;
      });
    }
    function sort(i) { all(function () { dir = i === now ? -dir : 1; now = i; page = 0; order(); draw(); keep(me); }); }
    me.get = function () {
      var s = {}; if (page) s.page = page + 1; if (now !== now0 || dir !== -1) { s.sort = names[now]; s.dir = dir > 0 ? "up" : "down"; } if (size !== 25) s.show = size >= total ? "all" : size; return s;
    };
    me.set = function (s) {
      var i = s.sort ? names.indexOf(s.sort) : -1, n = i < 0 || heads[i].dataset.no !== undefined ? now0 : i, d = n === now0 && i < 0 ? -1 : s.dir === "down" ? -1 : 1, z = !bar ? size : s.show === "all" ? total : Math.min(500, Math.max(1, Math.floor(+s.show) || 25)), g = bar ? Math.max(0, (Math.floor(+s.page) || 1) - 1) : 0;
      if (n === now && d === dir && z === size && g === page) return;
      all(function () { now = n; dir = d; size = z; page = g; order(); draw(); });
    };
    lists.push(me);
    each(heads, function (th, i) {
      if (th.dataset.no !== undefined) return;
      var b = el("button"); b.type = "button"; b.append.apply(b, [].slice.call(th.childNodes)); if (i === 4 && table.className === "pch") b.title = "Sort by the change over the 12 weeks"; th.append(b);
      b.addEventListener("click", function () { sort(i); });
    });

    var bar = null, info, nav, pick, num;
    function go(k, key) {
      all(function () {
        page = k; draw(); keep(me); var f = nav.querySelector('[data-k="' + key + '"]:not([disabled])') || nav.querySelector("[aria-current]"); if (f) f.focus({ preventScroll: true });
        if (table.getBoundingClientRect().top < 0) box.scrollIntoView();
      });
    }
    function resize(v) { all(function () { var top = page * size; size = v; page = Math.floor(top / size); draw(); keep(me); }); }
    function pager(n) {
      var a = page * size + 1, b = Math.min(total, a + size - 1), f = function (x) { return x.toLocaleString("en-US"); }, last = -1;
      info.textContent = "Rows " + f(a) + " to " + f(b) + " of " + f(total); nav.textContent = ""; nav.hidden = n < 2;
      function add(text, k, key, off, label) { var e = el("button", key === "p" || key === "n" ? "pn" : "", text); e.type = "button"; e.dataset.k = key; e.disabled = off; if (label) e.setAttribute("aria-label", label); if (key === k && k === page) e.setAttribute("aria-current", "page"); e.addEventListener("click", function () { go(k, key); }); nav.append(e); }
      add("\u2190 Previous", page - 1, "p", page === 0);
      for (var k = 0; k < n; k++) if (k === 0 || k === n - 1 || Math.abs(k - page) <= 1 || (page < 3 && k < 4) || (page > n - 4 && k > n - 5)) { if (k - last > 1) nav.append(el("span", "", "\u2026")); add(f(k + 1), k, k, false, "Page " + (k + 1)); last = k; }
      add("Next \u2192", page + 1, "n", page === n - 1);
      var v = size >= total && pick.value === "all" ? "all" : String(size), own = pick.querySelector("[data-own]"), std = v === "all" || /^(25|50|100)$/.test(v);
      own.hidden = std; own.value = own.textContent = std ? "" : v; pick.value = v;
    }
    if (total > 25) {
      bar = el("div", "pgr"); var l1 = el("label", "", "Show "), l2 = el("label", "", "or type a number "); pick = el("select"); num = el("input"); info = el("p"); nav = el("nav");
      [["25", "25"], ["50", "50"], ["100", "100"], ["all", "All"]].forEach(function (o) { var e = el("option", "", o[1]); e.value = o[0]; pick.append(e); });
      var own = el("option"); own.dataset.own = ""; own.hidden = true; pick.append(own);
      num.type = "number"; num.min = 1; num.max = 500; num.step = 1; num.inputMode = "numeric"; num.placeholder = "1 to 500"; num.autocomplete = "off";
      l1.append(pick); l2.append(num); info.setAttribute("role", "status"); nav.setAttribute("aria-label", "Pages of this list");
      pick.addEventListener("change", function () { num.value = ""; resize(pick.value === "all" ? total : +pick.value); });
      num.addEventListener("change", function () { var v = Math.floor(+num.value); if (!num.value || !(v >= 1)) { num.value = ""; return; } v = Math.min(500, v); num.value = v; pick.value = ""; resize(v); });
      num.addEventListener("keydown", function (e) { if (e.key === "Enter") num.blur(); });
      var set = el("div", "pgs"); set.append(l1, l2, info); bar.append(nav, set); table.parentNode.after(bar); if (window.mcPick) window.mcPick(pick);
    }
    draw();
  });
  open(true); addEventListener("popstate", function () { open(false); });
  document.addEventListener("click", function (e) {   // a link to a tab on this page
    var a = e.target.closest && e.target.closest('a[href^="#"]'); if (!a || e.defaultPrevented) return;
    var p = document.getElementById(a.getAttribute("href").slice(1)); if (!p || !p.closest(".ptp")) return;
    e.preventDefault(); history.pushState(null, "", location.pathname + a.getAttribute("href")); open(true);
  });
})();
