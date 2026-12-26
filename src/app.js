/* Search, medicine cabinet, price check, tabs, menu, state picker and copy-link. Nothing here sends what you type or pick anywhere. */
(function () {
  "use strict";
  var $ = function (s, r) { return (r || document).querySelector(s); }, $$ = function (s, r) { return [].slice.call((r || document).querySelectorAll(s)); };
  var el = function (t, a, x) { var e = document.createElement(t); for (var k in a || {}) e.setAttribute(k, a[k]); if (x != null) e.textContent = x; return e; };
  var usd = function (v) { return "$" + v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }); };
  /* the bottle in front of "brand" and "generic": decorative, the word is always there */
  var ic = function (b) { return el("img", { "class": "bi", src: "/img/bottle-" + (b ? "brand" : "generic") + "-s.webp", alt: "", "aria-hidden": "true", width: 12, height: 20 }); };
  var ty = function (b, w) { var s = el("span", { "class": "ty " + (b ? "b" : "g") }); s.append(ic(b), w || (b ? "Brand" : "Generic")); return s; };
  var cache = {};
  var load = function (u) { return cache[u] = cache[u] || fetch(u).then(function (r) { if (!r.ok) throw 0; return r.json(); }).catch(function () { delete cache[u]; throw 0; }); };
  var ver = document.documentElement.getAttribute("data-v");
  function search(q, list) {
    q = q.toLowerCase().trim(); if (!q) return [];
    var a = [], b = [], c = [];
    for (var i = 0; i < list.length; i++) { var n = list[i][0].toLowerCase(); if (n.indexOf(q) === 0) a.push(list[i]); else if (n.indexOf(" " + q) > 0) b.push(list[i]); else if (q.length > 2 && n.indexOf(q) > 0) c.push(list[i]); }
    a.sort(function (x, y) { return x[3] === y[3] ? x[0].length - y[0].length : y[3] - x[3]; });
    return a.concat(b, c).slice(0, 12);
  }
  /* tables wider than the screen: "fadeend" gives the fade on the right until the end is reached, and lets the keyboard scroll the box */
  window.mcTable = function (t) {
    var look = function () { var over = t.scrollWidth - t.clientWidth; t.classList.toggle("fadeend", over - t.scrollLeft > 4); if (over > 4) { t.tabIndex = 0; t.setAttribute("role", "region"); t.setAttribute("aria-label", "Table, scrolls sideways"); } else { t.removeAttribute("tabindex"); t.removeAttribute("role"); t.removeAttribute("aria-label"); }
t.style.setProperty("--w", t.clientWidth + "px"); };
    var late = 0, soon = function () { cancelAnimationFrame(late); late = requestAnimationFrame(look); };
    t.addEventListener("scroll", function () { t.classList.toggle("fadeend", t.scrollWidth - t.clientWidth - t.scrollLeft > 4); }, { passive: true });
    var o = new ResizeObserver(soon); o.observe(t); o.observe(t.firstElementChild); new MutationObserver(soon).observe(t, { childList: true, subtree: true });
  };
  $$(".t").forEach(window.mcTable);
  /* Details of a table row: a row of its own under it, as wide as the box, not as wide as the table */
  document.addEventListener("click", function (e) {
    var s = e.target.closest(".dt>summary"); if (!s) return; e.preventDefault(); var tr = s.closest("tr"), n = tr.nextElementSibling, on = !(n && n.classList.contains("dr"));
    if (on) { n = el("tr", { "class": "dr" }); var td = el("td", { colspan: tr.cells.length }); td.append(s.nextElementSibling.cloneNode(true)); n.append(td); tr.after(n); } else n.remove();
    s.setAttribute("aria-expanded", on); s.classList.toggle("on", on);
  });
  $$(".dt>summary").forEach(function (s) { s.setAttribute("aria-expanded", "false"); });
  /* days left to a date: counted on the visitor's own calendar, so it is right even on a page that stayed open */
  var left = function () { var n = new Date(); $$("[data-until]").forEach(function (b) { var d = b.dataset.until.split("-"); var k = Math.max(0, Math.round((Date.UTC(d[0], d[1] - 1, d[2]) - Date.UTC(n.getFullYear(), n.getMonth(), n.getDate())) / 864e5)).toLocaleString("en-US"); b.textContent = k; var s = b.nextSibling; if (s && s.nodeType === 3) s.data = s.data.replace(/^ days?/, k === "1" ? " day" : " days"); }); };
  document.addEventListener("heroswap", function () { left(); });
  if ($("[data-until]")) { left(); setInterval(left, 60000); }
  /* the one dropdown of the site. The real <select> stays underneath and keeps the value: with a mouse people see our button and list,
     on touch screens the phone's own picker opens. Code keeps using the select as usual (value, options, disabled, change). */
  window.mcPick = function (s) {
    if (s._dd || !HTMLElement.prototype.showPopover) return s;
    var id = "dd" + (window.mcPick.n = (window.mcPick.n || 0) + 1), box = el("span", { "class": "dd" }), btn = el("button", { type: "button", "class": "ddb", role: "combobox", "aria-haspopup": "listbox", "aria-expanded": "false", "aria-controls": id }), list = el("div", { "class": "ddl", id: id, role: "listbox", popover: "manual" });
    var open = false, at = -1, typed = "", clock, lab = s.labels && s.labels[0], native = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value"), nativeI = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "selectedIndex");
    var name = lab ? [].map.call(lab.childNodes, function (n) { return n.contains(s) ? "" : n.textContent; }).join(" ").trim() : s.getAttribute("aria-label") || "Choose";
    btn.setAttribute("aria-label", name); list.setAttribute("aria-label", name);
    s.parentNode.insertBefore(box, s); box.append(s, btn, list); s._dd = true;
    var items = function () { return $$("[role=option]", list); };
    function sync() { var o = s.options[s.selectedIndex]; btn.textContent = o ? o.text : "\u00a0"; btn.disabled = s.disabled; if (open) close(); }
    function mark(i) { var v = items(); if (!v.length) return; at = Math.max(0, Math.min(i, v.length - 1)); v.forEach(function (o, k) { o.classList.toggle("on", k === at); }); btn.setAttribute("aria-activedescendant", v[at].id); v[at].scrollIntoView({ block: "nearest" }); }
    function show() {
      if (open || s.disabled) return;
      list.textContent = ""; var sel = 0, k = 0;
      [].forEach.call(s.options, function (o, i) { if (o.hidden) return; var e = el("div", { role: "option", id: id + "-" + k, "aria-selected": String(i === s.selectedIndex) }, o.text); e._i = i; if (i === s.selectedIndex) sel = k; k++; list.append(e); });
      open = true; btn.setAttribute("aria-expanded", "true"); list.showPopover();
      place(); mark(sel);
    }
    function place() {
      var r = btn.getBoundingClientRect(), W = document.documentElement.clientWidth, below = innerHeight - r.bottom - 70, up = r.top - 12, down = below >= Math.min(list.scrollHeight, 240) || below >= up;
      if (r.bottom < 0 || r.top > innerHeight) return close();
      list.style.minWidth = r.width + "px"; list.style.maxHeight = Math.max(120, Math.min(340, down ? below : up)) + "px";
      list.style.left = Math.max(8, Math.min(r.left, W - list.offsetWidth - 8)) + "px"; list.style.top = (down ? r.bottom + 6 : r.top - 6 - list.offsetHeight) + "px";
    }
    function close() { if (!open) return; open = false; list.hidePopover(); btn.setAttribute("aria-expanded", "false"); btn.removeAttribute("aria-activedescendant"); }
    function choose() { var o = items()[at], old = s.selectedIndex; close(); if (o && o._i !== old) { s.selectedIndex = o._i; s.dispatchEvent(new Event("change", { bubbles: true })); } }
    btn.addEventListener("click", function () { open ? close() : show(); });
    btn.addEventListener("keydown", function (e) {
      var k = e.key;
      if (k === "Tab") { if (open) choose(); return; }
      if (k === "Escape") { if (open) { e.preventDefault(); e.stopPropagation(); close(); } return; }
      if (k === "Enter" || k === " " && !typed) { e.preventDefault(); open ? choose() : show(); return; }
      if (k === "ArrowDown" || k === "ArrowUp" || k === "Home" || k === "End") { e.preventDefault(); if (!open) { show(); if (k[0] === "A") return; } mark(k === "Home" ? 0 : k === "End" ? 1e9 : at + (k === "ArrowDown" ? 1 : -1)); return; }
      if (k.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) {   // typing jumps to the first match
        e.preventDefault(); show(); clearTimeout(clock); clock = setTimeout(function () { typed = ""; }, 700); typed += k.toLowerCase();
        var hit = items().findIndex(function (o) { return o.textContent.toLowerCase().indexOf(typed) === 0; }); if (hit >= 0) mark(hit);
      }
    });
    btn.addEventListener("keyup", function (e) { if (e.key === " ") e.preventDefault(); }); btn.addEventListener("blur", close);
    list.addEventListener("pointerdown", function (e) { e.preventDefault(); });   // the button keeps the focus
    list.addEventListener("pointermove", function (e) { var o = e.target.closest("[role=option]"); if (o && !o.classList.contains("on")) { at = items().indexOf(o); items().forEach(function (x) { x.classList.toggle("on", x === o); }); btn.setAttribute("aria-activedescendant", o.id); } });
    list.addEventListener("click", function (e) { var o = e.target.closest("[role=option]"); e.preventDefault(); if (o) { at = items().indexOf(o); choose(); } });
    if (lab) lab.addEventListener("click", function (e) { if (!box.contains(e.target) && btn.offsetWidth) { e.preventDefault(); btn.focus(); } });
    addEventListener("scroll", function (e) { if (open && e.target !== list) place(); }, { passive: true, capture: true }); addEventListener("resize", close);
    s.addEventListener("change", sync); new MutationObserver(sync).observe(s, { childList: true, subtree: true, attributes: true, characterData: true });
    Object.defineProperty(s, "value", { get: function () { return native.get.call(s); }, set: function (v) { native.set.call(s, v); sync(); } });
    Object.defineProperty(s, "selectedIndex", { get: function () { return nativeI.get.call(s); }, set: function (v) { nativeI.set.call(s, v); sync(); } });
    s.focus = function (o) { btn.offsetWidth ? btn.focus(o) : HTMLElement.prototype.focus.call(s, o); };
    sync(); return s;
  };
  $$("select").forEach(window.mcPick);
  /* search boxes: data-pick makes a box choose a drug for the cabinet instead of opening its page */
  $$(".find").forEach(function (f) {
    var inp = $("input", f), box = $(".hits", f), on = -1;
    var draw = function () {
      load("/data/search.json?v=" + ver).then(function (l) {
        if (f.dataset.pick != null) l = l.filter(function (r) { return r[4]; });
        var r = search(inp.value, l); box.textContent = ""; on = -1; box.hidden = !inp.value.trim();
        r.forEach(function (x) { var a = el("a", { href: x[1], role: "option" }, x[0]); var w = x[2].match(/^(brand|generic)(.*)$/), k = el("small", {}, w ? null : x[2]); if (w) { var t = el("span", { style: "white-space:nowrap" }, w[1]); t.prepend(ic(w[1] === "brand")); k.append(t, w[2]); } a.appendChild(k); if (f.dataset.pick != null) a.addEventListener("click", function (e) { e.preventDefault(); box.hidden = true; if (f.dataset.pick === "pc") { inp.value = x[0]; pcPick(x[4], x[0]); } else { inp.value = ""; choose(x[4], x[0]); } }); box.appendChild(a); });
        if (!r.length) box.appendChild(el("p", {}, "No drug by that name in the Medicaid or Medicare files."));
      }).catch(function () { box.textContent = ""; box.hidden = false; box.appendChild(el("p", {}, "Search could not load. Use the A-Z list instead.")); });
    };
    inp.addEventListener("input", draw);
    inp.addEventListener("keydown", function (e) {
      var as = $$("a", box); if (e.key === "Escape") { if (!box.hidden) e.preventDefault(); box.hidden = true; return; }
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); if (!as.length) return; if (as[on]) as[on].className = ""; on = (on + (e.key === "ArrowDown" ? 1 : -1) + as.length) % as.length; as[on].className = "on"; as[on].scrollIntoView({ block: "nearest" }); }
      if (e.key === "Enter") { e.preventDefault(); if (as.length) as[Math.max(on, 0)].click(); }
    });
    f.addEventListener("submit", function (e) {
      e.preventDefault(); if (!inp.value.trim()) { inp.focus(); return; }
      load("/data/search.json?v=" + ver).then(function () { setTimeout(function () { var x = $("a", box); if (x) x.click(); else box.hidden = false; }, 0); });
    });
    document.addEventListener("click", function (e) { if (!f.contains(e.target)) box.hidden = true; });
  });
  /* cabinet: saved in this browser only (localStorage "mc-cabinet"). With "Don't remember on this device" nothing goes there: the list lives in the tab
     (sessionStorage) and is gone when the tab closes. If the browser blocks storage it lives in the page. Never sent, never in an address. */
  var KEY = "mc-cabinet", OFF = "mc-cabinet-off", items = [], off = false, saved = true;
  var store = function (s, k, v) { try { s = window[s]; if (v === undefined) return s.getItem(k); if (v === null) s.removeItem(k); else s.setItem(k, v); return true; } catch (e) { return null; } };
  var read = function () {
    off = store("sessionStorage", OFF) === "1";
    try { items = JSON.parse(store(off ? "sessionStorage" : "localStorage", KEY) || "[]"); } catch (e) { items = []; }
    items = (Array.isArray(items) ? items : []).filter(function (i) { return i && typeof i.d === "string" && typeof i.r === "string" && i.n > 0; });
  }; read();
  var count = function () { $$(".ncab").forEach(function (n) { n.textContent = items.length; }); if (window.mcTotal) window.mcTotal(); }; count();
  var save = function () { var v = items.length ? JSON.stringify(items) : null; store(off ? "localStorage" : "sessionStorage", KEY, null); saved = store(off ? "sessionStorage" : "localStorage", KEY, v) !== null; count(); };
  var put = function (d, r, n) { var x = items.filter(function (i) { return i.d === d && i.r === r; })[0]; if (x) x.n = n; else items.push({ d: d, r: r, n: n }); save(); };
  /* privacy page: what this browser holds for this site, with a Clear button. Reads only, sends nothing. The owner's own switch is left alone. */
  var mcs = $("#mcs"), mcx = $("#mcx");
  if (mcs) (function () {
    var skip = { "owner-gradi-7429": 1, "ga-local": 1 }, last = null, sure = false;
    var list = function (s) { try { return Object.keys(window[s]).filter(function (k) { return !skip[k]; }); } catch (e) { return []; } };
    var cook = function () { try { return document.cookie.split(";").map(function (c) { return c.split("=")[0].trim(); }).filter(Boolean); } catch (e) { return []; } };
    var copies = function () { return window.caches ? caches.keys().catch(function () { return []; }) : Promise.resolve([]); };
    var look = function () {
      return copies().then(function (cs) {
        read(); var out = [];
        if (items.length) out.push(["My cabinet", items.length + (items.length === 1 ? " medicine: " : " medicines: ") + items.map(function (i) { return i.d.replace(/-/g, " "); }).join(", ") + (off ? ". Forgotten when you close this tab." : "")]);
        if (off) out.push(["A setting", "Don't remember my cabinet on this device"]);
        cook().forEach(function (c) { out.push(["Cookie " + c, /^_ga/.test(c) ? "Google Analytics: a random number that counts visits" : "Set by this address"]); });
        list("localStorage").concat(list("sessionStorage")).forEach(function (k) { if (k !== KEY && k !== OFF) out.push([k, "Saved by this address"]); });
        if (cs.length) out.push(["Public price list", "A copy, so the cabinet works without internet. Nothing about you."]);
        var now = JSON.stringify(out); if (now === last) return; last = now; sure = false;
        mcs.textContent = ""; mcx.hidden = !out.length; mcx.textContent = "Clear";
        if (!out.length) { var p = document.createElement("p"); p.className = "pvn"; p.textContent = "Nothing. This browser holds nothing from us."; mcs.append(p); return; }
        var dl = document.createElement("dl"); out.forEach(function (o) { var d = document.createElement("div"), a = document.createElement("dt"), b = document.createElement("dd"); a.textContent = o[0]; b.textContent = o[1]; d.append(a, b); dl.append(d); }); mcs.append(dl);
      });
    };
    mcx.onclick = function () {
      if (items.length && !sure) { sure = true; mcx.textContent = "Yes, clear my cabinet too"; return; }
      items = []; save(); ["localStorage", "sessionStorage"].forEach(function (s) { list(s).forEach(function (k) { store(s, k, null); }); }); off = false;
      var h = location.hostname, ds = ["", h, "." + h, "." + h.replace(/^www\./, "")];
      cook().forEach(function (c) { ds.forEach(function (d) { document.cookie = c + "=; Max-Age=0; path=/" + (d ? "; domain=" + d : ""); }); });
      copies().then(function (cs) { return Promise.all(cs.map(function (c) { return caches.delete(c); })); }).then(function () { count(); return look(); });
    };
    look(); setInterval(function () { if (!document.hidden) look(); }, 2000);
  })();
  var add = $("#add");
  if (add) {
    var adP = $("#addp"), adS = $("#adds"), adAll = $$("option", adS), fits = function () { adS.replaceChildren.apply(adS, adAll.filter(function (o) { return o.dataset.p === adP.value; })); adS.selectedIndex = 0; };
    adP.addEventListener("change", fits); fits();
    $("#addgo").addEventListener("click", function () { var n = parseFloat($("#addn").value); if (!(n > 0)) { $("#addmsg").textContent = "Enter how many per month."; return; } put(add.dataset.d, adS.value, n); $("#addmsg").textContent = ""; $("#addmsg").append("Added. ", el("a", { href: "/cabinet/" }, "Open my cabinet"), " (" + items.length + (items.length === 1 ? " medicine)" : " medicines)")); });
  }
  document.addEventListener("click", function (e) { var b = e.target.closest("[data-add]"); if (!b) return;   /* also buttons the hourly hero adds later */
    put(b.dataset.add, b.dataset.row, 30); if (cab) show();
    var l = el("a", { class: "btn alt", href: "/cabinet/" }, "Added. Open my cabinet"); b.replaceWith(l); l.focus();
  });
  /* a product's name with its page linked: brand names go to the brand page, the rest to the drug page. d: drug, s: its address name */
  var named = function (r, d, s) { var w = document.createDocumentFragment(); if (r[6]) { var n = r[5] && r[1].indexOf(r[5]) === 0 ? r[5] : ""; if (n) w.append(el("a", { class: "nl", href: r[9] ? "/brand/" + r[9] + "/" : "/drug/" + s + "/" }, n)); w.append(r[1].slice(n.length)); } else w.append(el("a", { class: "nl", href: "/drug/" + s + "/" }, d), " " + r[1]); return w; };
  /* how much more the brand costs: the same rounding as more() in build_site.py */
  var gap = function (b, g) { var p = (b / g - 1) * 100; if (p >= 1000) { var k = Math.pow(10, Math.floor(Math.log10(p)) - 1); p = Math.floor(p / k + .5) * k; } var s = el("span", { title: "Exactly " + ((b / g - 1) * 100).toLocaleString("en-US", { maximumFractionDigits: 1 }) + "%" }, p >= .5 ? Math.floor(p + .5).toLocaleString("en-US") + "% more" : "under 1% more"); return s; };
  var cab = $("#cabinet"), pend = null;
  function choose(slug, name) {
    load("/data/cabinet.json?v=" + ver).then(function (D) {
      var box = $("#cabpick"), d = D.drugs[slug]; box.textContent = ""; if (!d) return;
      box.appendChild(el("h3", { style: "margin:18px 0 10px" }, "Which " + name + "?")); var w = el("div", { class: "pick" }), mine = d[1].filter(function (r) { return r[6] && r[1].toLowerCase().indexOf(name.toLowerCase()) === 0; }); pend = null;
      (mine.length ? mine : d[1]).forEach(function (r, i) { var b = el("button", { type: "button" }, r[1]); b.onclick = function () { $$("button", w).forEach(function (o) { o.setAttribute("aria-pressed", o === b); }); pend = r; lab.firstChild.textContent = D.units[r[2]] + " per month"; }; w.appendChild(b); });
      var lab = el("label", { class: "fld" }); lab.appendChild(document.createTextNode("")); var n = el("input", { type: "number", min: "1", value: "30", inputmode: "decimal", id: "cabn" }); lab.appendChild(n);
      var go = el("button", { type: "button", class: "btn" }, "Add to my cabinet"); go.onclick = function () { var v = parseFloat(n.value); if (pend && v > 0) { put(slug, pend[0], v); box.textContent = ""; show(); } };
      var row = el("div", { class: "row", style: "margin-top:14px;align-items:end" }); row.append(lab, go); box.append(w, row); w.firstChild.click();
    });
  }
  var row1 = function (D, it) { var d = D && D.drugs[it.d]; return d && d[1].filter(function (x) { return x[0] === it.r; })[0]; };
  /* name and page of a cabinet line: a brand goes by its brand name */
  var who = function (D, it) { var d = D && D.drugs[it.d], r = row1(D, it), b = r && r[6] && r[5]; return el(d ? "a" : "span", d ? { "class": "nl", href: b && r[9] ? "/brand/" + r[9] + "/" : "/drug/" + it.d + "/" } : {}, b || (d ? d[0] : it.d)); };
  var strength = function (r) { return r[6] && r[5] && r[1].indexOf(r[5]) === 0 ? r[1].slice(r[5].length).trim() : r[1]; };
  var few = matchMedia("(max-width:640px)");
  function shelf(D) {   /* one bottle per medicine; every free place is a plus that leads to the search box */
    var u = $("#shelf"), c = few.matches ? 3 : 6, n = Math.max(6, Math.ceil((items.length + 1) / c) * c); u.textContent = ""; $("#cabempty").hidden = !!items.length;
    for (var i = 0; i < n; i++) {
      var it = items[i], li = el("li");
      if (it) { var r = row1(D, it), h = el("span", { "class": r && r[6] ? "b" : "g" }); h.append(el("span", { "class": "bot sm", "aria-hidden": "true" })); li.append(h, who(D, it)); if (r) li.append(el("small", {}, strength(r))); }
      else { var a = el("button", { type: "button", "class": "plus", "aria-label": "Add a medicine" }, "+"); if (i > items.length) a.tabIndex = -1; a.onclick = function () { $("#cabfind").focus(); }; li.append(a); }
      u.append(li);
    }
  }
  function show() {
    var out = $("#cabout"), L = items; out.textContent = ""; shelf(null); note(); $("#cabclear").hidden = !items.length; if (!L.length) return;
    var cell = function (tr, label, x) { var td = el("td", label ? { "data-l": label } : {}); [].slice.call(arguments, 2).forEach(function (n) { td.append(n); }); tr.append(td); return td; }, sm = function () { var s = el("small"); s.append.apply(s, arguments); return s; };
    load("/data/cabinet.json?v=" + ver).then(function (D) {
      if (L !== items) return;
      out.textContent = ""; shelf(D); var g = 0, b = 0, nb = 0, m = 0, nm = 0, ng = 0, nr = 0, wrap = el("div", { "class": "t" }), t = el("table", { "class": "st ns" }), h = el("tr"), body = el("tbody"), H = ["Medicine", "Per month", "Pharmacies pay", "Brand version", "Medicare paid, " + D.year, ""];
      H.forEach(function (x, i) { h.append(i < 5 ? el("th", { scope: "col" }, x) : el("td")); }); var th = el("thead"); th.append(h); t.append(th, body);
      L.forEach(function (it) {
        var d = D.drugs[it.d], r = row1(D, it), tr = el("tr"); body.append(tr); var k = cell(tr, "", who(D, it));
        if (r) { var s = sm(ty(r[6]), ", " + strength(r)); if (r[6]) s.append(", ", el("a", { "class": "nl", href: "/drug/" + it.d + "/" }, d[0].toLowerCase())); k.append(s); }
        var inp = el("input", { type: "number", min: "1", value: it.n, inputmode: "decimal", "aria-label": "Amount per month of " + k.firstChild.textContent });
        inp.onchange = function () { var v = parseFloat(inp.value); if (v > 0) { it.n = v; save(); show(); } else inp.value = it.n; }; k = cell(tr, H[1], inp); if (r) k.append(sm(D.units[r[2]]));
        if (r) {
          var one = r[3] * it.n, br = (r[4] || (r[6] ? r[3] : 0)) * it.n; g += one; nr++; if (!r[6]) ng++;
          cell(tr, H[2], el("b", { "class": r[6] ? "gold" : "grn" }, usd(one)), sm("$" + r[3] + " each"));
          if (br) { b += br; nb++; }
          if (r[4]) { var bl = ty(1, r[5]); if (r[9]) { bl.lastChild.remove(); bl.append(el("a", { "class": "nl", href: "/brand/" + r[9] + "/" }, r[5])); } k = cell(tr, H[3], el("b", { "class": "gold" }, usd(br)), sm(bl)); if (r[4] > r[3]) k.append(sm("costs ", gap(r[4], r[3]), " than the generic")); }
          else { k = cell(tr, H[3], r[6] ? ty(1, "This is the brand") : "No brand price listed"); if (r[6] && r[8]) k.append(sm("costs ", gap(r[3], r[8]), " than the generic")); }
          if (r[7]) { m += r[7] * it.n; nm++; cell(tr, H[4], usd(r[7] * it.n), sm("average, all strengths")); } else cell(tr, H[4], "No Medicare data for this drug");
        } else { k = cell(tr, "", "This strength is no longer in Medicaid's price file."); k.colSpan = 3; }
        var x = el("button", { type: "button", "class": "btn alt noprint", "aria-label": "Remove " + tr.cells[0].firstChild.textContent }, "Remove"); x.onclick = function () { L.splice(L.indexOf(it), 1); save(); show(); var f = $("#cabout .btn") || $("#cabfind"); f.focus(); }; cell(tr, "", x);
      });
      var all = L.length, k = el("div", { "class": "card strip ctot" }), box = function (v, l, c) { var e = el("div"); e.append(el("b", { "class": c || "" }, v), l); k.append(e); };
      box(usd(g), "Pharmacies pay each month" + (nr < all ? ", for " + nr + " of " + all : ""), ng === nr ? "grn" : ng ? "" : "gold"); if (nb) box(usd(b), nb < all ? "Brand versions, for the " + nb + " of " + all + " with a brand price" : "The brand versions", "gold"); if (nm) box(usd(m), "Medicare paid, " + D.year + (nm < all ? ", for " + nm + " of " + all : "")); k.classList.add("n" + k.children.length);
      wrap.append(t); window.mcTable(wrap); var pr = el("button", { type: "button", "class": "btn", id: "cabprint" }, "Print a list for my pharmacist"), rw = el("div", { "class": "row noprint" }); pr.onclick = function () { document.documentElement.classList.add("plp"); plain(D); window.print(); }; rw.append(pr);
      out.append(k, wrap, rw, el("p", { "class": "note" }, "Average pharmacy cost, not your price (Medicaid NADAC, week of " + D.week + "). Medicare's figure is from " + D.year + ", includes dispensing fees and is before manufacturer rebates. Ask your pharmacist about cash prices and generics.")); plain(D);
    }).catch(function () { out.textContent = ""; out.append(el("p", {}, "The price list could not load. Please reload the page.")); });
  }
  function plain(D) {   /* what the printer gets: names, strengths and amounts, nothing about the person */
    var o = $("#plist"); if (o) o.remove(); var L = items; if (!L.length) return; o = el("div", { id: "plist", "aria-hidden": "true" }); o.append(el("h2", {}, "My medicines")); var u = el("ul");
    L.forEach(function (it) { var d = D.drugs[it.d], r = row1(D, it); u.append(el("li", {}, r ? (r[6] ? r[1] + " (" + d[0].toLowerCase() + ")" : d[0] + " " + r[1] + ", generic") + ": " + it.n.toLocaleString("en-US") + " " + D.units[r[2]] + " a month" : d ? d[0] : it.d)); });
    o.append(u, el("p", {}, "Printed " + new Date().toLocaleDateString("en-US", { month: "long", day: "numeric", year: "numeric" }) + " from medicinecosts.com. Amounts were typed in by hand.")); $("#main").append(o);
  }
  function note() { $("#cabsaved").textContent = !saved ? "This browser does not allow saving, so your list lasts only for this visit. Nothing is sent anywhere." : off ? "Not remembered. Your list clears when you close this tab. Nothing is sent anywhere." : "Saved only on this device. Nothing is sent anywhere."; $("#cabno").checked = off; }
  if (cab) {
    $("#cabno").onchange = function () { off = this.checked; if (store("sessionStorage", OFF, off ? "1" : null) === null) saved = false; save(); note(); };
    $("#cabclear").onclick = function () {
      var btn = this, box = $("#cabask"), q = el("span", { "class": "ask", role: "group", "aria-label": "Clear cabinet" }), yes = el("button", { type: "button", "class": "btn" }, "Yes, clear"), no = el("button", { type: "button", "class": "btn alt" }, "Keep"), back = function () { q.remove(); btn.hidden = !items.length; };
      q.append(el("b", {}, items.length === 1 ? "Remove 1 medicine?" : "Remove all " + items.length + " medicines?"), yes, no); btn.hidden = true; box.append(q); no.focus();
      yes.onclick = function () { items = []; save(); back(); show(); $("#cabfind").focus(); }; no.onclick = function () { back(); btn.focus(); }; q.onkeydown = function (e) { if (e.key === "Escape") no.click(); };
    };
    few.addEventListener("change", show); addEventListener("afterprint", function () { if (!cab.classList.contains("own")) document.documentElement.classList.remove("plp"); });
    if (cab.classList.contains("own")) { document.documentElement.classList.add("plp"); if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js", { scope: "/cabinet/" }).catch(function () {}); }
    save(); show();
  }
  /* another tab changed the cabinet, or the page came back from the back button */
  var again = function () { read(); count(); if (cab) show(); };
  addEventListener("storage", function (e) { if (e.key === KEY || e.key === null) again(); }); addEventListener("pageshow", function (e) { if (e.persisted) again(); });
  /* the cabinet button in the header: count, monthly generic total, and a small preview on hover or tap. Read from this device, worked out here, never sent */
  (function () {
    var b = $(".mc"), sum = $("#mct"), box = null, late = 0, usdm = function (v) { return v == null ? "\u2013" : usd(v); };
    if (!b) return;
    var lines = function (D) { return items.map(function (it) { var r = row1(D, it); return { it: it, r: r, g: r ? r[6] ? r[8] ? r[8] * it.n : null : r[3] * it.n : null, b: r ? r[6] ? r[3] * it.n : r[4] ? r[4] * it.n : null : null }; }); };
    var add = function (L, k) { var v = L.filter(function (x) { return x[k] != null; }); return v.length ? { v: v.reduce(function (a, x) { return a + x[k]; }, 0), n: v.length } : null; };
    window.mcTotal = function () {
      if (box) shut(); if (!items.length) { sum.textContent = ""; b.setAttribute("aria-label", "My cabinet, empty"); return; }
      load("/data/cabinet.json?v=" + ver).then(function (D) { var g = add(lines(D), "g"); sum.textContent = g ? " \u00b7 " + usd(g.v) : ""; if (g) sum.append(el("span", { "class": "mo" }, "/mo")); b.setAttribute("aria-label", "My cabinet, " + items.length + (items.length === 1 ? " medicine" : " medicines") + (g ? ", generics " + usd(g.v) + " a month" : "")); }).catch(function () {});
    };
    function shut() { clearTimeout(late); if (box) { box.remove(); box = null; } b.setAttribute("aria-expanded", "false"); }
    function open() {
      clearTimeout(late); if (box) return; box = el("div", { id: "mcp", role: "region", "aria-label": "My cabinet, preview" }); b.after(box); b.setAttribute("aria-expanded", "true"); b.setAttribute("aria-controls", "mcp");
      box.addEventListener("pointerenter", function () { clearTimeout(late); }); box.addEventListener("pointerleave", away);
      var end = function () { box.append(el("a", { "class": "btn go", href: "/cabinet/" }, "Open my cabinet \u2192"), el("small", {}, "Average pharmacy cost, not your price. Read from this device only.")); }, me = box;
      if (!items.length) { box.append(el("p", {}, "Your cabinet is empty. Add a medicine from any drug page.")); return end(); }
      load("/data/cabinet.json?v=" + ver).then(function (D) {
        if (box !== me) return; var L = lines(D), u = el("ul"), g = add(L, "g"), br = add(L, "b"), both = L.filter(function (x) { return x.g != null && x.b != null; }), bg = add(both, "g"), bb = add(both, "b"), all = L.length;
        u.append(el("li", { "class": "mch" }, el("span", {}, "For a month"))); u.firstChild.append(ty(0, "Generic"), ty(1, "Brand"));
        L.forEach(function (x) { var li = el("li"), n = el("span", {}); n.append(who(D, x.it)); if (x.r) n.append(el("small", {}, strength(x.r) + ", " + x.it.n.toLocaleString("en-US"))); li.append(n, el("b", { "class": "grn" }, usdm(x.g)), el("b", { "class": "gold" }, usdm(x.b))); u.append(li); });
        var t = el("div", { "class": "mcs" }), part = function (s) { return s && s.n < all ? " (" + s.n + " of " + all + ")" : ""; }, one = function (l, s, c) { var p = el("p", {}, l + part(s)); p.append(el("b", { "class": c }, s ? usd(s.v) : "\u2013")); t.append(p); };
        one("All as brands", br, "gold"); one("All as generics", g, "grn"); box.append(u, t);
        if (bg && bb.v > bg.v) { var p = el("p", { "class": "mcg" }, "The brands cost "); p.append(gap(bb.v, bg.v), both.length < all ? ", for the " + both.length + " with both prices." : "."); box.append(p); }
        end();
      }).catch(function () { if (box === me) end(); });
    }
    function away(e) { if (e.pointerType !== "mouse") return; clearTimeout(late); late = setTimeout(shut, 260); }
    b.setAttribute("aria-expanded", "false");
    var how = ""; b.addEventListener("pointerdown", function (e) { how = e.pointerType; });
    b.addEventListener("pointerenter", function (e) { if (e.pointerType === "mouse") { clearTimeout(late); late = setTimeout(open, 120); } }); b.addEventListener("pointerleave", away);
    b.addEventListener("click", function (e) { if (how === "mouse") return; e.preventDefault(); how = ""; box ? shut() : open(); });   // tap or keyboard: open the preview; a mouse click goes to the cabinet
    document.addEventListener("pointerdown", function (e) { if (box && !box.contains(e.target) && !b.contains(e.target)) shut(); }); document.addEventListener("keydown", function (e) { if (box && e.key === "Escape") { shut(); b.focus(); } });
    (window.requestIdleCallback || setTimeout)(window.mcTotal);
  })();
  /* price check: worked out here in the browser. Nothing is saved, sent or put in the address, and closing clears it */
  var pc = $("#pc"), sel = $("#pcs"), rows = [], PD = null, line = "";
  var clearRes = function () { $("#pcr").textContent = ""; $("#pcm").hidden = true; $("#pcc").textContent = "Copy result"; line = ""; };
  function pcPick(slug, name) {
    clearRes();
    load("/data/cabinet.json?v=" + ver).then(function (D) {
      var d = D.drugs[slug], n = name.toLowerCase(); if (!d || !pc.open) return; PD = D;
      rows = d[1].filter(function (r) { return r[6] && r[1].toLowerCase().indexOf(n) === 0; });
      if (!rows.length) rows = d[1].filter(function (r) { return !r[6]; }).concat(d[1].filter(function (r) { return r[6]; }));
      rows = rows.map(function (r) { return { r: r, t: r[6] ? r[1] : d[0] + " " + r[1], d: d[0], s: slug }; });
      sel.textContent = ""; rows.forEach(function (x, i) { sel.appendChild(el("option", { value: i }, x.t)); }); sel.disabled = false; unit(); sel.focus();
    }).catch(function () { $("#pcr").textContent = "The price list could not load. Please try again."; });
  }
  var unit = function () { var x = rows[sel.value]; $("#pcu").textContent = "Number of " + (x ? PD.units[x.r[2]] : "pills"); };
  var amt = function (v) { return v > 0 && v < .005 ? "less than 1\u00a2" : usd(v); };
  if (pc && pc.showModal) {
    $("#pcgo").addEventListener("click", function () { pc.showModal(); $("#pcq").focus(); });
    $(".pcx").addEventListener("click", function () { pc.close(); });
    pc.addEventListener("click", function (e) { if (e.target === pc) pc.close(); });
    pc.addEventListener("close", function () { $$("input", pc).forEach(function (i) { i.value = ""; }); $(".hits", pc).textContent = ""; $(".hits", pc).hidden = true; rows = []; sel.textContent = ""; sel.appendChild(el("option", {}, "Pick a drug first")); sel.disabled = true; unit(); clearRes(); $("#pcgo").focus(); });
    sel.addEventListener("change", function () { unit(); clearRes(); });
    ["#pcn", "#pca"].forEach(function (i) { $(i).addEventListener("input", clearRes); });
    $("#pcq").addEventListener("input", function () { if (!rows.length) return; rows = []; sel.textContent = ""; sel.appendChild(el("option", {}, "Pick a drug first")); sel.disabled = true; clearRes(); });
    $("#pcf").addEventListener("submit", function (e) {
      e.preventDefault(); clearRes(); var out = $("#pcr"), x = rows[sel.value], n = parseFloat($("#pcn").value), paid = parseFloat($("#pca").value), miss = !x ? ["#pcq", "Pick a drug from the list first."] : !(n > 0) ? ["#pcn", "Enter how many you got."] : !(paid >= 0) ? ["#pca", "Enter the amount you paid."] : null;
      if (miss) { out.appendChild(el("p", { class: "miss" }, miss[1])); $(miss[0]).focus(); return; }
      var u = PD.units[x.r[2]]; if (n === 1) u = u.replace(/s$/, ""); var q = n.toLocaleString("en-US") + " " + u, cost = x.r[3] * n, dif = Math.round(paid * 100) / 100 - Math.round(cost * 100) / 100;
      var hd = el("p"); hd.append(ty(x.r[6]), ", ", named(x.r, x.d, x.s)); out.append(hd, el("p", { class: "big2" }, "You paid " + usd(paid) + " for " + q + ". Pharmacies paid about " + amt(cost) + " on average (NADAC, week of " + PD.week + ")."));
      if (x.r[6] && x.r[8]) { var gv = el("p", { class: "big2 gn" }, "The generic version: about " + amt(x.r[8] * n) + "."); gv.prepend(ic(0)); out.appendChild(gv); }
      var bp = x.r[6] ? x.r[3] : x.r[4], gp = x.r[6] ? x.r[8] : x.r[3];
      if (bp && gp && bp > gp) { var gl = el("p"); gl.append("The brand costs ", gap(bp, gp), " than the generic. Average pharmacy cost, not your price."); out.appendChild(gl); }
      out.appendChild(el("p", {}, Math.abs(dif) < .005 ? "Difference: none." : "Difference: you paid " + usd(Math.abs(dif)) + (dif > 0 ? " more" : " less") + " than the average pharmacy cost."));
      line = x.t + ", " + q + ": paid " + usd(paid) + ". Average pharmacy cost: " + amt(cost) + " (NADAC, week of " + PD.week + "). https://medicinecosts.com"; $("#pcm").hidden = false; $("#pcm").scrollIntoView({ block: "nearest" });
    });
    $("#pcc").addEventListener("click", function () { var b = this, no = function () { b.textContent = "Copying is not allowed here"; }; if (navigator.clipboard) navigator.clipboard.writeText(line).then(function () { b.textContent = "Copied"; }, no); else no(); });
  } else $("#pcgo").hidden = true;
  /* tabs: one list at a time on phones */
  $$("[data-pane]").forEach(function (b) { b.addEventListener("click", function () { $$("button", b.parentNode).forEach(function (o) { o.setAttribute("aria-pressed", o === b); }); [].forEach.call(b.parentNode.nextElementSibling.children, function (p, i) { p.classList.toggle("on", i === +b.dataset.pane); }); }); });
  /* header and ticker: slide away on the way down, come back on the way up. Always there at the top, with a menu open, or with keyboard focus inside */
  var hd = $("#hd"), last = scrollY, due = false, shut = function (x) { $$("details[open]", hd).forEach(function (d) { if (d !== x) d.open = false; }); };
  var slide = function () {
    due = false; var y = Math.max(0, Math.min(scrollY, document.documentElement.scrollHeight - innerHeight)), d = y - last;
    if (y < 80 || d < 0 || $("details[open],#mcp", hd) || $(":focus-visible", hd)) hd.classList.remove("up"); else if (d > 10) hd.classList.add("up"); else return;
    last = y;
  };
  addEventListener("scroll", function () { if (!due) { due = true; requestAnimationFrame(slide); } }, { passive: true });
  hd.addEventListener("focusin", function () { hd.classList.remove("up"); });
  document.addEventListener("click", function (e) { shut(e.target.closest("a") ? null : e.target.closest("#hd details")); });
  hd.addEventListener("keydown", function (e) { var o = $("details[open]", hd); if (e.key === "Escape" && o) { o.open = false; $("summary", o).focus(); } });
  var st = $("#state"), go = $("#stgo");
  if (st) { var pick = function () { var all = !st.selectedIndex; go.href = st.value; go.textContent = all ? "See all states \u2192" : "Open " + st.options[st.selectedIndex].text + " \u2192"; $$(".us a").forEach(function (a) { a.classList.toggle("on", a.getAttribute("href") === st.value); }); }; st.addEventListener("change", pick); pick(); }
  $$("[data-copy]").forEach(function (b) { b.addEventListener("click", function () { var u = location.origin + location.pathname, ok = function () { b.textContent = "Link copied"; }; if (navigator.clipboard) navigator.clipboard.writeText(u).then(ok, function () { b.textContent = u; }); else b.textContent = u; }); });
})();
