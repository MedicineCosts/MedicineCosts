"""Builds every page of the site into site/ from data/build/*.json. No network. Set SITE_URL to change the address."""
import time, base64, csv, gzip, hashlib, math, os, re, shutil, sys
from bisect import bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, timedelta
import html
from html import escape
from jinja2 import Environment, FileSystemLoader
from markupsafe import Markup
from common import *
from names import nice, pack_size, plain
import cards, minis, shapes

SITE = os.environ.get("SITE_URL", "https://medicinecosts.com")
LIVE = ROOT / "site"
OUT = ROOT / "site.new"   # built aside, then swapped in, so the preview never goes blank
TODAY = date.fromisoformat(os.environ["MC_TODAY"]) if os.environ.get("MC_TODAY") else date.today()
VERSION = TODAY.strftime("%y.%m.%d") + "." + hashlib.sha256((ROOT / "src/style.css").read_bytes() + (ROOT / "src/app.js").read_bytes() + (ROOT / "src/chart.js").read_bytes() + (ROOT / "src/hero.js").read_bytes() + (ROOT / "templates/hero.html").read_bytes() + (ROOT / "templates/heroes.html").read_bytes() + (ROOT / "scripts/minis.py").read_bytes() + Path(__file__).read_bytes() + (BUILD / "drugs.json").read_bytes()).hexdigest()[:8]   # changes with every edit, so browsers never keep an old look
DB = read_json(BUILD / "drugs.json"); DRUGS, GRID, WEEK = DB["drugs"], DB["grid"], DB["week"]
CH = read_json(BUILD / "changes.json"); MED = read_json(BUILD / "medicare.json"); ST = read_json(BUILD / "states.json")
FDA = read_json(BUILD / "fda.json"); NEG = read_json(BUILD / "negotiated.json"); OB = read_json(BUILD / "obrands.json")
TITLES = read_json(BUILD / "titles.json"); PACK = read_json(BUILD / "pack.json"); ING = read_json(BUILD / "ingredients.json")
Y = MED["year"]
NOT_YOURS = "Average pharmacy cost, not the price you will pay. Your price depends on your pharmacy, insurance and coupons."
M = Markup
E = lambda s: s if isinstance(s, M) else M(escape(str(s)))   # html.escape would escape a finished link again


# ---------- formatting
def long(d):
    x = date.fromisoformat(d)
    return f"{x:%B} {x.day}, {x.year}"


def short(d):
    x = date.fromisoformat(d)
    return f"{x:%b} {x.day}, {x.year}"


def unit_price(v):
    """The rate exactly as Medicaid lists it (up to 6 decimals), never rounded."""
    s = f"{v:,.6f}".rstrip("0")
    whole, _, dec = s.partition(".")
    return f"${whole}.{dec.ljust(2, '0')}"


def usd(v, d=2):
    return f"${v:,.{d}f}"


def big(v):
    for n, w in ((1e9, "billion"), (1e6, "million")):
        if v >= n:
            return f"${v / n:.1f} {w}"
    return f"${v:,.0f}"


def cnt(v):
    return "n/a" if v is None else f"{v:,.0f}"


def pc(p):
    a = abs(p)
    return f"{a:,.0f}%" if a >= 10 else f"{a:.1f}%" if a >= .05 else "under 0.1%"


def move(p):
    return M(f'<b class="tag {"up" if p > 0 else "down"}">{"Up" if p > 0 else "Down"} {pc(p)}</b>') if p else M("no change")


def more(brand, gen):
    """How much more the brand costs than the generic (owner's wording rule): whole percent, two significant figures from 1,000%."""
    p = (brand / gen - 1) * 100
    if p >= 1000:
        k = 10 ** (math.floor(math.log10(p)) - 1)
        p = math.floor(p / k + .5) * k
    return f"{math.floor(p + .5):,}%" if p >= .5 else "under 1%"


def exact_more(brand, gen):
    p = (brand / gen - 1) * 100
    return f"{p:,.0f}%" if p >= 1000 else f"{p:.1f}%"


def moreh(brand, gen, words=""):
    return M(f'<span title="Exactly {exact_more(brand, gen)}">{more(brand, gen)} more{words}</span>')


def cents(v):
    """One pill in plain money: 2¢, $13.38."""
    return usd(v) if v >= .995 else f"{v * 100:.0f}¢" if v >= .0095 else "under 1¢"


def tiny(v, money=True):
    """Short numbers for small cards: $18.3B, 73.3M."""
    for n, w in ((1e9, "B"), (1e6, "M")):
        if v >= n:
            return f"{'$' if money else ''}{v / n:.1f}{w}"
    return usd(v, 0 if v >= 1000 else 2) if money else f"{v:,.0f}"


UNIT = {"EA": "each", "ML": "mL", "GM": "gram"}


def per(r):
    return "pill" if r["pill"] else UNIT[r["unit"]]


def col(t, c=""):
    return dict(t=t, c=c, l=c == "l" or c.startswith("l "))


def ico(k):
    """The small bottle in front of every "brand" (b, gold) and "generic" (g, green). Decorative: the word is always there."""
    return M(f'<img class="bi" src="/img/bottle-{"brand" if k == "b" else "generic"}-s.webp" alt="" aria-hidden="true" width="12" height="20">')


def ty(k, word=""):
    """The type tag: bottle plus word. Use it wherever a label says brand or generic."""
    return M(f'<span class="ty {k}">{ico(k)}{escape(word or ("Brand" if k == "b" else "Generic"))}</span>')


def tyl(brand, text):
    return ty("b" if brand else "g") + (M(", ") + text if text else "")


def a(u, t, extra=""):
    extra = extra if isinstance(extra, M) else escape(str(extra))
    return M(f'<a href="{escape(u)}">{escape(str(t))}</a>' + (f"<small>{extra}</small>" if extra else "")) if u else M(escape(str(t)) + (f"<small>{extra}</small>" if extra else ""))


def slugify(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


# ---------- which drugs get a page
PAGES = dict.fromkeys(DRUGS)
for s, ix in MED["by_drug"].items():
    if any((MED["partd"][i]["spend"][-1] or 0) > 0 for i in ix):
        PAGES[s] = None
for n in NEG["rows"]:
    PAGES[n["drug_slug"]] = None
durl = lambda s: f"/drug/{s}/" if s in PAGES else None
def undot(n):
    """FDA writes Greek letters as .alpha.; people do not."""
    n = re.sub(r"\.(alpha|beta|gamma|delta|epsilon|omega)\. ?", r"\1", n, flags=re.I); return n[:1].upper() + n[1:] if n[:1].islower() else n


TITLES = {s: undot(x) for s, x in TITLES.items()}
for d_ in DRUGS.values():
    d_["name"] = undot(d_["name"])
dname = lambda s: DRUGS[s]["name"] if s in DRUGS else TITLES[s]
ROWS = {(d["slug"], r["id"]): r for d in DRUGS.values() for r in d["rows"]}
ALLROWS = [(d, r) for d in DRUGS.values() for r in d["rows"]]


def rlabel(r):
    return r["label"] + (f" ({r['extra']})" if r["extra"] else "")


def product(d, r):
    return (r["brand"] if r["cls"] == "B" and r["brand"] else d["name"]), rlabel(r)


# brand rows and the generic Medicaid pairs with them (its own "corresponding generic" price)
for d in DRUGS.values():
    gens = [r for r in d["rows"] if r["cls"] == "G"]
    for r in d["rows"]:
        r["slug"] = d["slug"]
        r["pairs"] = []
    for b in d["rows"]:
        if b["cls"] == "B" and b["generic_price"]:
            hit = [g for g in gens if g["price"] == b["generic_price"] and g["unit"] == b["unit"]]
            lab = [g for g in hit if g["label"].split(" ")[0] == b["label"].split(" ")[0]] or hit
            b["pair"] = lab[0] if lab else None
            if lab:
                lab[0]["pairs"].append(b)

# ---------- brands
BR = defaultdict(list)
for d, r in ALLROWS:
    if r["cls"] == "B" and r["brand"]:
        BR[slugify(re.sub(r"\s+(XL|XR|SR|ER|LA|CD)$", "", r["brand"], flags=re.I))].append(r)
BRANDS = {}
for bs, rs in BR.items():
    nm = Counter(re.sub(r"\s+(XL|XR|SR|ER|LA|CD)$", "", r["brand"], flags=re.I) for r in rs).most_common(1)[0][0]
    ds = Counter(r["slug"] for r in rs)
    BRANDS[bs] = dict(slug=bs, name=nm, rows=rs, drug=ds.most_common(1)[0][0], drugs=list(ds))
burl = lambda b: f"/brand/{slugify(re.sub(r'\s+(XL|XR|SR|ER|LA|CD)$', '', b, flags=re.I))}/"

# ---------- the one name-to-page lookup. Every drug name on the site is linked through it
CUR = None   # address of the page being built, so a page never links to itself
SUFFIX = re.compile(r"\s+(XL|XR|SR|ER|LA|CD)$", re.I)
GENERIC = {dname(s).lower(): s for s in PAGES}
for e_ in MED["partd"]:   # other names Medicare uses for a drug, such as Perseris
    if e_["drug"] in PAGES:
        GENERIC.setdefault(re.sub(r"\s*\(.*?\)|\*", "", e_["name"]).strip().lower(), e_["drug"])
REST = re.compile(r"\.?\d|(ER|XR|SR|DR|HCL|TABLETS?|CAPSULES?|INJECTION|SOLUTION|CREAM|OINTMENT|GEL|SUSPENSION|VIAL|KIT)\b", re.I)


def to(name, drug=None, brand=None):
    """Page for a drug name: the brand page for a brand, else the drug page, else None (shown as plain text).
    drug: the matched drug, when known; a brand page is used only if it holds that drug. brand=False: never a brand page."""
    name = re.sub(r"\s*\(.*?\)|\*", "", str(name)).strip()
    if brand is None and (drug in PAGES and plain(name) == plain(dname(drug))):
        brand = False   # the ingredient's own name
    if brand is not False:
        w = SUFFIX.sub("", name).split()
        for t in [name] + [" ".join(w[:n]) for n in range(len(w), 0 if drug else len(w) - 1, -1)]:   # "Lantus Solostar" is on the Lantus page
            b = BRANDS.get(slugify(t))
            if b and (not drug or drug in b["drugs"]):
                return f"/brand/{b['slug']}/"
    if not drug:   # raw names such as "Perseris Er 90 Mg Syringe Kit": the first words are the name only if a strength or form follows
        w = name.split()
        for n in range(len(w) - 1, 0, -1):
            if REST.match(w[n]):
                t = " ".join(w[:n]).lower(); b = BRANDS.get(slugify(t)) if brand is not False else None
                if b:
                    return f"/brand/{b['slug']}/"
                if t in GENERIC and not re.search(r"\d-\d", name):
                    return f"/drug/{GENERIC[t]}/"
    s = drug if drug in PAGES else GENERIC.get(name.lower())
    return f"/drug/{s}/" if s else None


def nl(name, drug=None, brand=None, text=None):
    """A drug name inside running text, a card or a label: same color as its surroundings, underlined on hover."""
    u = to(name, drug, brand); t = escape(str(text or name))
    return M(f'<a class="nl" href="{u}">{t}</a>') if u and u != CUR else M(t)


def nls(names, drug, brand=True):
    """Several names in one field, as in "Janumet; Janumet XR"."""
    return M("; ").join(nl(x, drug, brand) for x in str(names).split("; "))


def tl(name, drug=None, brand=None, extra=""):
    """A drug name in a table cell, with its small label."""
    return a(to(name, drug, brand), name, extra)


def cover(name, url):
    """The main name of a card: its link covers the whole card, and other names in the card stay above it."""
    return M(f'<a class="go0" href="{escape(url)}">{escape(str(name))}</a>') if url else M(escape(str(name)))


SOLD_REF = {r["ref"] for _, r in ALLROWS if r["cls"] == "G" and r["ref"]} | {r["ref"] for _, r in ALLROWS if r["cls"] == "B" and r["generic_price"] and r["ref"]}


def ob_entry(rows):
    """Orange Book facts for a brand, joined by FDA application number."""
    nda = {m[1].zfill(6) for r in rows for x in r["appl"] for m in [re.match(r"NDA(\d+)$", x)] if m}
    hit = [dict(o, trade=t) for t, o in OB.items() if nda & set(o["nda"])]
    word = plain(rows[0]["brand"]).split(" ")[0]
    hit = [o for o in hit if o["trade"].lower().startswith(word)] or hit
    live = [o for o in hit if o["live"]] or hit
    if not live:
        return None
    ap = [o["approved"] for o in hit]
    return dict(approved="before 1982" if "before 1982" in ap else min(ap), end=max((o["end"] for o in live if o["end"]), default=None),
                generics=max(o["generics"] for o in live), te=sorted({c for o in live for c in o["te"]}), trades=[o["trade"] for o in live])


MOL = {s: x for s, x in read_json(ROOT / "data/molecules/index.json", {}).items() if x.get("w") and (ROOT / f"data/molecules/{s}.svg").exists()}   # a drug without a drawing shows nothing
mol = lambda s: dict(MOL[s], slug=s) if s in MOL else None


def versus(gp, bname, bprice):
    """Brand next to generic, worked out from the two published rates. Only when the generic costs less."""
    if not (bprice and gp and gp < bprice):
        return None
    return dict(brand=bname, more=more(bprice, gp), exact=exact_more(bprice, gp), gw=round(gp / bprice * 100, 2), when=short(WEEK))


def money(d, r, bprice, gp, exact=True):
    """Adds the amounts: for 30 pills, or for one mL, gram or unit."""
    pill = r["pill"]; one = exactly if exact else cents
    return dict(d, drug=r["slug"], pill=pill, pb=usd(bprice * 30) if pill else money2(bprice), pg=usd(gp * 30) if pill else money2(gp), unit="for 30 pills" if pill else f"for one {ONE[r['unit']]}",
                diff=usd(round(bprice * 30, 2) - round(gp * 30, 2)) if pill else money2(round(bprice - gp, 6)), one="pill" if pill else ONE[r["unit"]], bpp=cents(bprice), gpp=cents(gp), b1=one(bprice), g1=one(gp))


def supply(d, r, bprice, gp):
    """How long the generic lasts for the price of one month of the brand, plus who makes it. Exact unit rates; missing facts stay empty."""
    n = math.floor(bprice / gp + 1e-9); y = math.floor(n / 12 * 10 + .5) / 10
    return dict(d, months=n, icons=min(n, 240), span=(f"{y:.1f}".removesuffix(".0") + (" year" if y == 1 else " years")) if n >= 12 else f"{n} month{'' if n == 1 else 's'}",
                rated=r.get("rated", 0), codes=", ".join(r.get("rated_codes", [])), sellers=len(r["sold_by"]))


STATE_MAP = "AK|1.1|Alaska,ME|1.12|Maine,VT|2.11|Vermont,NH|2.12|New Hampshire,WA|3.2|Washington,MT|3.3|Montana,ND|3.4|North Dakota,MN|3.5|Minnesota,WI|3.6|Wisconsin,MI|3.8|Michigan,NY|3.10|New York,MA|3.11|Massachusetts,RI|3.12|Rhode Island,OR|4.2|Oregon,ID|4.3|Idaho,WY|4.4|Wyoming,SD|4.5|South Dakota,IA|4.6|Iowa,IL|4.7|Illinois,IN|4.8|Indiana,OH|4.9|Ohio,PA|4.10|Pennsylvania,NJ|4.11|New Jersey,CT|4.12|Connecticut,CA|5.2|California,NV|5.3|Nevada,UT|5.4|Utah,CO|5.5|Colorado,NE|5.6|Nebraska,MO|5.7|Missouri,KY|5.8|Kentucky,WV|5.9|West Virginia,VA|5.10|Virginia,MD|5.11|Maryland,DE|5.12|Delaware,AZ|6.3|Arizona,NM|6.4|New Mexico,KS|6.5|Kansas,AR|6.6|Arkansas,TN|6.7|Tennessee,NC|6.8|North Carolina,SC|6.9|South Carolina,DC|6.11|District of Columbia,OK|7.5|Oklahoma,LA|7.6|Louisiana,MS|7.7|Mississippi,AL|7.8|Alabama,GA|7.9|Georgia,HI|8.1|Hawaii,TX|8.5|Texas,FL|8.9|Florida"   # letters|row.column|name
ONE = {"EA": "unit", "ML": "mL", "GM": "gram"}


# ---------- charts (plain SVG, readable without scripts)
def live(vals, first, x0, x1, y0, y1, top, color, key=False):
    """What chart.js needs to follow the line: every month's exact price. first: place of the first value on the monthly grid."""
    out, prev = [], None
    for v in vals:
        s = "-" if v is None else unit_price(v)[1:]
        out.append("" if s == prev else s); prev = s
    return f'class="ix{" kx" if key else ""}" data-k="{color}" data-c="{GRID[first][:7]}|{WEEK}|{len(vals) - 1}|{x0:.4f},{x1:.4f}|{y0:.4f},{y1:.4f}|{top:.6g}" data-v="{";".join(out)}"'


def spark(series, cls):
    pts = [(i, v) for i, v in enumerate(series) if v is not None][::4]
    last = [(i, v) for i, v in enumerate(series) if v is not None][-1:]
    pts = [p for p in pts if p != last[0]] + last if last else []
    if len(pts) < 3:
        return M("<small>new</small>")
    mx, n = max(v for _, v in pts), len(series) - 1
    path = " ".join(f"{i / n * 108 + 1:.0f},{26 - v / mx * 23:.1f}" for i, v in pts)
    return M(f'<svg {live(series, 0, 1 / 110, 109 / 110, 26 / 28, 3 / 28, mx, "#b7791f" if cls == "B" else "#006238").replace('class="ix', 'class="sp ix')} viewBox="0 0 110 28" aria-hidden="true"><polyline points="{path}" fill="none" stroke="{"#b7791f" if cls == "B" else "#006238"}" stroke-width="2" stroke-linejoin="round"/></svg>')


def nice_max(v):
    e = 10 ** math.floor(math.log10(v))
    return next(m * e for m in (1, 1.5, 2, 3, 4, 5, 6, 8, 10) if m * e >= v * 0.9999)


def chart(series, color, caption, unit, who="", drug=None):
    pts = [(i, v) for i, v in enumerate(series) if v is not None]
    if len(pts) < 6:
        return None
    W, H, L, R, T, B = 600, 280, 72, 14, 28, 30
    top, n = nice_max(max(v for _, v in pts)), len(series) - 1
    x = lambda i: L + (W - L - R) * i / n
    y = lambda v: T + (H - T - B) * (1 - v / top)
    f = lambda v: f"${v:,.0f}" if top >= 10 and v == int(v) else (f"${v:,.2f}" if top >= .2 else f"${v:,.3f}")
    o = [f'<svg {live(series, 0, L / W, (W - R) / W, (H - B) / H, T / H, top, color, True)} viewBox="0 0 {W} {H}" role="img" aria-label="{escape(caption)}. {short(GRID[pts[0][0]])}: {unit_price(pts[0][1])}. {short(GRID[pts[-1][0]])}: {unit_price(pts[-1][1])}.">']
    for k in range(3):
        v = top * k / 2
        o.append(f'<line x1="{L}" x2="{W - R}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="{"#0b2a55" if not k else "#c9dbf0"}"/><text x="{L - 8}" y="{y(v) + 4:.1f}" text-anchor="end">{f(v)}</text>')
    for i, g in enumerate(GRID[:-1]):
        if g[5:7] == "01" and int(g[:4]) % 2 == 0:
            o.append(f'<text x="{x(i):.0f}" y="{H - 8}" text-anchor="middle">{g[:4]}</text>')
    d, prev = [], None
    for i, v in pts:   # a price holds until the next one, so draw steps; gaps stay gaps
        d.append(f"M{x(i):.1f} {y(v):.1f}" if prev is None or i - prev > 1 else f"H{x(i):.1f}V{y(v):.1f}")
        prev = i
    o.append(f'<path d="{"".join(d)}" fill="none" stroke="{color}" stroke-width="2.5" stroke-linejoin="round"/>')
    i, v = pts[-1]
    o.append(f'<circle cx="{x(i):.1f}" cy="{y(v):.1f}" r="5" fill="{color}" stroke="#fff" stroke-width="2"/><text class="v" x="{W - R}" y="{y(v) - 12 if y(v) > 44 else y(v) + 24:.1f}" text-anchor="end">{money2(v)}</text></svg>')
    return M(f'<figure class="chart"><figcaption>{nl(who, drug, True) + caption[len(who):] if who else escape(caption)}</figcaption>{"".join(o)}</figure>')


def bars(pairs, cls="", fmt=big):
    mx = max((v or 0 for _, v in pairs), default=0) or 1
    return M(f'<div class="bars {cls}">' + "".join(f'<div><span>{escape(str(k))}</span><i style="width:{(v or 0) / mx * 100:.1f}%"></i><b>{fmt(v) if v is not None else "no data"}</b></div>' for k, v in pairs) + "</div>")


# ---------- page writer
env = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=True, trim_blocks=True, lstrip_blocks=True)
GA4 = "G-4KNSFZCLPH"   # Google Analytics id. Loaded directly, never through the Tag Manager container GTM-W5NR9VVK: that one also tracks clicks and forms and picks up emails. See "Health privacy" in CLAUDE.md
NAV = [("/rankings/", "Rankings"), ("/price-changes/", "Price changes"), ("/medicare-spending/", "Medicare")]
MEDNAV = [("/medicare-spending/", "What Medicare spends"), ("/states/", "By state"), ("/medicare-negotiated-prices/", "Negotiated prices"), ("/doctor-office-drugs/", "Doctor-office drugs")]
DRUGNAV = [("/drugs/", "All drugs A-Z"), ("/brands/", "All brands A-Z"), ("/insulin/", "Insulin"), ("/inhalers/", "Inhalers"), ("/shortages/", "Shortages"), ("/recalls/", "Recalls"), ("/going-generic/", "Going generic")]
env.globals.update(brief=lambda h: (lambda x: (M(x[0]), details(x[1])))(shorten(str(h), "Product")), prep=lambda *a: prep(*a), ga4=GA4, nl=nl, cover=cover, ico=ico, ty=ty, site=SITE, nav=NAV, drugnav=DRUGNAV, mednav=MEDNAV, version=VERSION, week_long=long(WEEK))
URLS, CARDS = [], []

# ---------- every table: prices to the cent with the exact rate on hover, and the exact value each cell sorts by
NODATA = {"", "n/a", "not listed then", "not given", "none listed", "none paired", "not yet", "new", "same", "not in CMS file", "no data", "size not clear in FDA's file"}
MON = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}


def sort_value(h):
    """The number behind a cell, from its exact text: None = no data, a str = plain text."""
    h = str(h); g = re.search(r'data-v="([^"]*)"', h)
    if g:   # a price line sorts by its change from the first to the last price
        v = [float(x.replace(",", "")) for x in g[1].split(";") if x and x != "-"]; return v[-1] / v[0] - 1 if v and v[0] else None
    if "<svg" in h:
        return None
    x = re.search(r'title="Exactly ([\d.,]+)%"', h); t = html.unescape(re.sub(r"<[^>]+>", "", h.split("<small>")[0])).strip()
    if x and t.endswith("more"):
        return float(x[1].replace(",", ""))
    if t in NODATA or t == "\u2013":
        return None
    e = re.match(r'(?:<b>)?<span title="(?:Exactly )?\$([\d,]*\.?\d+)">', h)   # a rounded amount sorts by the exact one
    if e:
        return float(e[1].replace(",", ""))
    if t == "no change":
        return 0
    m = re.fullmatch(r"(Up|Down) (under )?([\d.,]+)%", t)
    if m:
        return (1 if m[1] == "Up" else -1) * float(m[3].replace(",", "")) * (.5 if m[2] else 1)
    m = re.fullmatch(r"([+\u2212-]?)\$?([\d,]*\.?\d+)( billion| million|\u00a2|%)?", t)
    if m:
        return (-1 if m[1] in ("\u2212", "-") else 1) * float(m[2].replace(",", "")) * {" billion": 1e9, " million": 1e6, "\u00a2": .01}.get(m[3], 1)
    m = re.fullmatch(r"([A-Z][a-z]{2})[a-z]* (\d+), (\d{4})", t)
    return int(m[3]) * 10000 + MON[m[1]] * 100 + int(m[2]) if m and m[1] in MON else t.lower()


def cents_only(h, keep=False):
    """Rates with more than two decimals are shown to the cent, the exact one stays in the title (and, with keep, in the small line below)."""
    if keep:
        h = re.sub(r"^<b>(\$[\d,]+\.\d{3,})</b><small>per ", r"<b>\1</b><small>\1! per ", h)
    f = lambda m: m[1] or (m[2] if m[3] else f'<span title="Exactly {m[2]}">{money2(float(m[2][1:].replace(",", "")))}</span>')
    return M(re.sub(r"(<[^>]*>)|(\$[\d,]+\.\d{3,})(!?)", f, h))


LONG = 60   # owner's rule: no cell holds more text than this, the rest goes into the row's Details


def words(h):
    return html.unescape(re.sub(r"<[^>]+>", "", re.sub(r'<span class="n">\d+</span>', "", h))).strip()


def trim(h):
    """The first words of a piece of HTML, up to LONG characters, ending in "\u2026"; tags stay closed."""
    out, stack, left = [], [], LONG - 2
    for x in re.findall(r"<[^>]+>|[^<]+", h):
        if x[0] == "<":
            if x[1] == "/":
                stack.pop()
            elif not re.match(r"<(img|br)\b", x):
                stack.append(re.match(r"<(\w+)", x)[1])
            out.append(x); continue
        w = html.unescape(x)
        if len(w) > left:
            out.append(escape(w[:left + 1].rsplit(" ", 1)[0].rstrip(" ,;:(-/") + "\u2026")); break
        out.append(x); left -= len(w)
    return "".join(map(str, out)) + "".join(f"</{s}>" for s in reversed(stack))


def shorten(h, label):
    """(the cell with short text, [(label, full text)] for what did not fit)"""
    if "<svg" in h or len(words(h)) <= LONG:
        return h, []
    more, out = [], []
    for k in re.split(r"(<small>.*?</small>)", h, flags=re.S):
        if len(words(k)) > LONG:
            more.append((label, words(k))); k = trim(k)
        out.append(k)
    return "".join(out), more


def details(more):
    """A row's Details: app.js opens it as a row of its own under the row; without a script it opens in the cell."""
    return M('<details class="dt"><summary>Details</summary><div class="dx">' + "".join(f"<p>{f'<b>{escape(a_)}:</b> ' if a_ else ''}{escape(b_)}</p>" for a_, b_ in more) + "</div></details>") if more else M("")


def prep(cols, rows, keep=False):
    """Rows ready for the table macro: v = what is shown, s = what it sorts by."""
    out, dets, vals = [], [], [[sort_value(c) for c in r] for r in rows]
    text = [any(isinstance(r[i], str) for r in vals) if i < len(vals[0]) else False for i in range(len(cols))] if rows else []
    for i in range(len(text)):   # a word here and there in a number column counts as no data
        if text[i] and i and sum(isinstance(r[i], str) for r in vals) * 2 < len(vals):
            text[i] = False
    for r, w in zip(rows, vals):
        o, more = [], []
        for i, c in enumerate(r):
            h = str(c if isinstance(c, M) else escape(str(c))); s = w[i]
            if h in ("not listed then", "size not clear in FDA&#39;s file"):   # owner: a dash, no words
                h = '<span aria-label="no data">\u2013</span>'
            if not i:
                s = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r'^<span class="n">\d+</span>', "", h).split("<small>")[0])).strip().lower()
            elif s is not None and isinstance(s, str) != text[i]:
                s = None if not text[i] else html.unescape(re.sub(r"<[^>]+>", "", h.split("<small>")[0])).lower()
            name = words(cols[i]["t"]) or "Details"
            if "dt" in cols[i]["c"].split():   # a column that only lives in Details
                if words(h):
                    more += [(name if not k_ else "", words(x_)) for k_, x_ in enumerate(h.split("<br>"))]
                continue
            h, m_ = shorten(h, name); more += m_
            o.append(dict(v=cents_only(h, keep), s="" if s is None else s if isinstance(s, str) else f"{s:.10g}"))
        out.append(o); dets.append(details(more))
    cols = [c for c in cols if "dt" not in c["c"].split()]; can = [any(o[i]["s"] != "" for o in out) for i in range(len(cols))] if out else [False] * len(cols)
    if any(dets):
        cols = cols + [col("Details", "l")]; can.append(False)
        for o, d_ in zip(out, dets):
            o.append(dict(v=d_, s=""))
    return dict(rows=out, can=can, cols=cols)


def page(path, tpl, title, desc, card=None, index=True, **kw):
    global CUR
    CUR = path
    f = OUT / path.strip("/") / "index.html" if not path.endswith(".html") else OUT / path.strip("/")
    f.parent.mkdir(parents=True, exist_ok=True)
    if card:
        CARDS.append((path, card))
        img = f"/img/cards/{cards.name(path)}.jpg"
    else:
        img = "/img/card.jpg"
    f.write_text(env.get_template(tpl).render(path=path, title=title if len(title) > 45 else title + " | MedicineCosts", desc=desc[:300], card=img, noindex=not index, **kw))
    CUR = None
    if index:
        URLS.append(path)


NADAC_SRC = f"Data: Medicaid NADAC, week of {long(WEEK)}. Not affiliated with CMS."


# ---------- drug pages
def feature(rows):
    """The strength shown big: a generic with a paired brand and the most companies, else the most companies."""
    g = [r for r in rows if r["cls"] == "G"] or rows
    return max(g, key=lambda r: (bool(r["pairs"]) and not r["otc"], sum(v is not None for v in r["series"]) >= 24, r["pill"], len(r["ndcs"])))


SHORT_BY, REC_BY, NEG_BY = defaultdict(list), defaultdict(list), defaultdict(list)
for s in FDA["shortages"]:
    SHORT_BY[s["drug"]].append(s)
for r in FDA["recalls"]:
    REC_BY[r["drug"]].append(r)
for n in NEG["rows"]:
    NEG_BY[n["drug_slug"]].append(n)
STATUS = {"Current": "Currently in shortage", "To Be Discontinued": "To be discontinued", "Resolved": "Resolved"}
JAN = [i for i, g in enumerate(GRID[:-1]) if g[5:7] == "01"]


def neg_now(n):
    y = str(max(TODAY.year, n["year"]))
    return n["by_year"].get(y) or (n["negotiated"] if n["negotiated"] else None)


def neg_text(n):
    t = nls(n["drug"], n["drug_slug"]) + f": Medicare's negotiated price is {usd(n['negotiated'])} for a 30-day supply starting January 1, {n['year']}. The {n['list_year']} {n['basis']} was {usd(n['list'], 0)}, so it is {n['pct']}% lower."
    later = [(y, p) for y, p in sorted(n["by_year"].items()) if int(y) > n["year"] and p != n["negotiated"]]
    if later:
        t += " CMS has set " + " and ".join(f"{usd(p)} for {y}" for y, p in later) + " after its yearly inflation adjustment."
    return t


def rate_line(r, brand_rows=False):
    if not r["te"]:
        return "no code listed"
    return M(", ".join(escape(t) for t in r["te"][:3]))


def exactly(v):
    """A rate rounded for reading, the published one in the title."""
    s = money2(v); x = unit_price(v)
    return M(s) if s == x else M(f'<span title="Exactly {x}">{s}</span>')


def split(r):
    """(strength, form) of a row. Kits carry only Medicaid's own name: the strength and the container are read from it."""
    i = r["label"].rfind(r["form"]) if r["form"] else -1
    if i > 0:
        return r["label"][:i].strip(), r["label"][i:]
    if i == 0:
        return r["label"], ""
    m = re.search(r"\d[\d.,-]*\s?(MCG|MG|GM|G|UNITS?|MEQ|IU|%)(/[\d.]*\s?(ML|GM|G|HR|ACT))?", r["label"]); box = next((w for k, w in (("AUTOINJ", "autoinjector"), ("PEN", "pen"), ("SYR", "syringe"), ("VL", "vial"), ("VIAL", "vial")) if re.search(rf"\b{k}", r["label"])), "")
    return (re.sub(r"[a-z]+", lambda x: {"ml": "mL", "meq": "mEq", "iu": "IU", "gm": "g"}.get(x[0], x[0]), m[0].lower()) if m else r["form"].capitalize()), r["form"] + (f" ({box})" if box and box != r["form"] else "")


def common(cols, rows):
    """(cols, rows, facts): a value that is the same on every row leaves the table and becomes one fact above it."""
    out = [i for i in range(1, len(cols)) if len(rows) > 1 and "dt" not in cols[i]["c"].split() and "<svg" not in str(rows[0][i]) and words(str(rows[0][i])) and len({str(r[i]) for r in rows}) == 1]
    keep = [i for i in range(len(cols)) if i not in out]
    return [cols[i] for i in keep], [[r[i] for i in keep] for r in rows], [M(f"<b>{cols[i]['t']}:</b> ") + (rows[0][i] if isinstance(rows[0][i], M) else escape(str(rows[0][i]))) for i in out]


def price_table(rows, d, brand):
    any_ = lambda k: any(r[k] for r in rows); per_ = {per(r) for r in rows}; dash = M('<span aria-label="no data">\u2013</span>')
    names = brand and len({r["brand"] for r in rows}) > 1
    cols = ([col("Brand")] if names else []) + [col("Strength", "l" if names else ""), col("Form", "l"), col(f"Pharmacies pay per {next(iter(per_))}" if len(per_) == 1 else "Pharmacies pay")] + ([] if len(per_) == 1 else [col("For one", "l")]) + ([col("For 30 pills")] if any_("pill") else []) + \
        ([col("A year ago"), col("Change in a year")] if any_("year_ago") else []) + ([col(ico("g") + "Its generic"), col("Brand costs more by")] if brand and any_("generic_price") else []) + [col("Since 2013", "l")] + \
        ([col(f"Medicare paid per pill, {Y}, all strengths together")] if any_("medicare") else []) + ([col("Medicaid's upper limit")] if any_("ful") else []) + ([] if brand else [col("FDA rating", "l")]) + [col("Medicaid's name", "l dt")]
    out = []
    for r in rows:
        s, f = split(r); g = r["generic_price"] if brand else None
        c = ([M(f"<b>{ico('b')}{nl(r['brand'], r['slug'], True)}</b>")] if names else []) + [M(f"<b>{'' if names else ico('b' if brand else 'g')}{escape(s)}</b>"), M(escape(f) + (f"<small>{escape(r['extra'])}</small>" if r["extra"] else "")), M(f"<b>{exactly(r['price'])}</b>")] + ([] if len(per_) == 1 else [per(r)])
        if any_("pill"):
            c.append(usd(r["price"] * 30) if r["pill"] else dash)
        if any_("year_ago"):
            c += [exactly(r["year_ago"]), move((r["price"] - r["year_ago"]) / r["year_ago"] * 100)] if r["year_ago"] else [dash, dash]
        if brand and any_("generic_price"):
            c += [exactly(g) if g else dash, moreh(r["price"], g).removesuffix(" more") if g and g < r["price"] else dash]
        c.append(spark(r["series"], r["cls"]))
        if any_("medicare"):
            c.append(usd(r["medicare"]["per_unit"]) if r["medicare"] else dash)
        if any_("ful"):
            c.append(exactly(r["ful"]) if r["ful"] else dash)
        if not brand:
            c.append(rate_line(r))
        out.append(c + [r["desc"]])
    cols, out, facts = common(cols, out)
    if brand and not names and rows[0]["brand"]:
        facts.insert(0, M("<b>Brand:</b> ") + nl(rows[0]["brand"], rows[0]["slug"], True))
    return cols, out, M(" &nbsp; ").join(facts)


def rating_sentence(d):
    ref = Counter(nice(r["ref"]) for r in d["rows"] if r["cls"] == "G" and r["ref"] and any(t.startswith("A") for t in r["te"]))
    out = []
    if ref:
        nm = ref.most_common(1)[0][0]
        codes = sorted({t for r in d["rows"] if r["cls"] == "G" and nice(r["ref"]) == nm for t in r["te"] if t.startswith("A")})
        out.append(M("FDA rates generics here as therapeutically equivalent to ") + nl(nm, d["slug"], True) + f" (code {', '.join(codes[:4])}). Ask your doctor or pharmacist before changing medicines.")
    b = sorted({t for r in d["rows"] if r["cls"] == "G" for t in r["te"] if t.startswith("B")})
    if b:
        out.append(f"Some products are not rated equivalent by FDA (code {', '.join(b)}).")
    return out


def fda_boxes(slug):
    out = []
    ss = [s for s in SHORT_BY.get(slug, []) if s["status"] != "Resolved"]
    if ss:
        p = [nl(s["name"], slug, False) + f": {STATUS[s['status']]} ({'since' if s['status'] == 'Current' else 'posted'} {long(s['since'])})." + (f" FDA's listed reason: {s['reason']}." if s["reason"] else "") for s in sorted(ss, key=lambda s: s["status"])[:5]]
        cur = any(s["status"] == "Current" for s in ss)
        out.append(dict(h="FDA shortage status" if cur else "FDA discontinuation notice", p=p + [M(f'FDA list of {long(FDA["shortages_updated"])}. <a href="https://dps.fda.gov/drugshortages">Check it at FDA</a>.')], alert=cur))
    rs = REC_BY.get(slug, [])
    if rs:
        r = rs[0]
        out.append(dict(h=f"{len(rs)} recall report{'s' if len(rs) > 1 else ''} in the last two years", p=[f"Latest: {r['cls']}, {long(r['date'])}, {r['firm']}. {r['reason'][:220]}{'...' if len(r['reason']) > 220 else ''}", M('Check with your pharmacist whether your medicine is affected. <a href="https://www.fda.gov/drugs/drug-safety-and-availability/drug-recalls">FDA recalls</a>.')], alert=False))
    return out


def medicare_block(slug):
    es = [MED["partd"][i] for i in MED["by_drug"].get(slug, []) if any(MED["partd"][i]["spend"])]
    if not es:
        return None, None
    es.sort(key=lambda e: -(e["spend"][-1] or 0))
    tot = [sum(e["spend"][k] or 0 for e in es) for k in range(5)]
    claims = sum(e["claims"] or 0 for e in es)
    if not tot[-1]:
        return None, None
    who = f"for {cnt(es[0]['people'])} people ({cnt(claims)} prescriptions)" if len(es) == 1 and es[0]["people"] else f"on {cnt(claims)} prescriptions"
    line = f"Medicare Part D spent {big(tot[-1])} on this drug in {Y} {who}, before rebates."
    rows = [[M(f"<b>{nl(e['name'], slug, brand_name(e))}</b><small>{escape(e['generic'])}</small>"), usd(e["spend"][-1], 0) if e["spend"][-1] else "none", cnt(e["claims"]), cnt(e["people"]), usd(e["per_claim"]) if e["per_claim"] else "n/a", usd(e["per_unit"]) if e["per_unit"] else "n/a"] for e in es]
    st = ST["by_drug"].get(slug)
    o = dict(line=line, chart=M(f"<h3>Spending by year</h3>{bars(list(zip(MED['years'], tot)))}"), cols=[col("Name in Medicare's file"), col(f"Spent in {Y}"), col("Prescriptions"), col("People"), col("Per prescription"), col("Per unit")], rows=rows, states=None)
    if st:
        s = sorted(st.items(), key=lambda t: -t[1][0]); mx = s[0][1][0] or 1
        o.update(sy=ST["years"][-1], states=[dict(name=k, slug=slugify(k), w=round(v[0] / mx * 100, 1), cost=big(v[0])) for k, v in s],
                 scols=[col("State"), col("Spent"), col("Prescriptions")], srows=[[a(f"/state/{slugify(k)}/", k), usd(v[0], 0), cnt(v[1])] for k, v in s])
    return o, tot[-1]


def badge(c):
    """FDA's recall class as a colored badge: I red, II amber, III gray."""
    k = {"Class I": "c1", "Class II": "c2", "Class III": "c3"}.get(c, "c0"); return M(f'<b class="cb {k}">{escape(c)}</b>')


def recall_table(rs, n, link=False):
    return dict(cols=([col("Drug")] if link else []) + [col("Class", "l"), col("Reported", "l"), col("Company", "l wr"), col("Reason", "l wr"), col("Product", "l wr dt")],
                rows=[([tl(dname(r["drug"]), r["drug"], False) if r["drug"] in PAGES else E(re.split(r"[,(]", r["product"])[0].strip())] if link else []) + [badge(r["cls"]), short(r["date"]), r["firm"], r["reason"], r["product"]] for r in rs[:n]],
                more=f"Showing the latest {n} of {len(rs)}." if len(rs) > n else "")


def recall_groups(rs, n):
    """Recalls of one drug: reports of the same recall (FDA files one per product) become one row with a count, every product under Details."""
    g = {}
    for r in rs:
        g.setdefault((r["event"], r["cls"], r["firm"], r["reason"]), []).append(r)
    v = list(g.values()); dates = lambda x: sorted({r["date"] for r in x}, reverse=True)
    return dict(cols=[col("Class"), col("Reported", "l"), col("Company", "l wr"), col("Products"), col("Reason", "l wr"), col("Products recalled", "l wr dt")],
                rows=[[badge(x[0]["cls"]), short(dates(x)[0]), x[0]["firm"], str(len(x)), x[0]["reason"], M("<br>").join(escape(r["product"]) for r in x)] for x in v[:n]],
                more=f"{len(rs)} FDA reports from {len(v)} recall{'s' if len(v) > 1 else ''}. FDA files one report per product." + (f" Showing the latest {n} recalls." if len(v) > n else "") if len(rs) > len(v) or len(v) > n else "")


def plain_reason(t):
    """FDA's reason in everyday words, for the recall cards only. Nothing is guessed: a reason without a rule here keeps FDA's own words. The full FDA text is in the title and in the table."""
    lt = " ".join(t.split()); after = lambda p: (lambda m: m[1].strip(" .:;") if m else "")(re.search(p, lt, re.I))
    x = after(r"(?:tainted with|undeclared)(?: undeclared)?(?: ingredients| drug ingredients)?:? (.+)")
    if re.search(r"tainted|undeclared", lt, re.I) and x:
        return "Contains drugs that are not on the label: " + x.lower()
    if re.match(r"(presence of )?particulate", lt, re.I):
        x = after(r"identified as (.+)"); return "Small particles were found in it" + (": " + x if x else "")
    if re.match(r"microbial contamination of sterile", lt, re.I):
        return "Germs or toxins found in a sterile product"
    if re.match(r"microbial contamination", lt, re.I):
        return "Germs were found in the product"
    if re.match(r"(non-sterility|lack of (sterility )?assurance)", lt, re.I):
        return "It may not be sterile"
    if re.match(r"product mix", lt, re.I):
        return "A different product may be in the package"
    if re.match(r"superpotent", lt, re.I):
        return "Stronger than the label says"
    if re.match(r"subpotent", lt, re.I):
        return "Weaker than the label says"
    if re.match(r"(cgmp|gmp) deviations", lt, re.I):
        return "Manufacturing rule violations"
    if re.match(r"unapproved (new )?drug", lt, re.I):
        return "Sold without FDA approval"
    if re.match(r"(presence of|discoloration|foreign)", lt, re.I) and len(lt) > 90:
        return lt[:lt.find(".")] if 0 < lt.find(".") < 90 else lt
    if re.match(r"marketed without", lt, re.I):
        return "Sold without FDA approval"
    return lt


def drug_page(slug):
    d = DRUGS.get(slug)
    name = dname(slug)
    med, spent = medicare_block(slug)
    boxes = fda_boxes(slug)
    for n in NEG_BY.get(slug, []):
        boxes.insert(0, dict(h="Medicare negotiated price", p=[neg_text(n), "Applies to Medicare drug coverage; your copay depends on your plan."], alert=False))
    rs = REC_BY.get(slug, [])
    recalls = recall_groups(rs, 15) if rs else None
    path = f"/drug/{slug}/"
    if not d:
        names = [MED["partd"][i]["name"] for i in MED["by_drug"].get(slug, [])]
        page(path, "drug.html", f"{name}: what Medicare spends", f"{name}: Medicare Part D spending, FDA shortages and recalls. No average pharmacy cost is published for this drug.", h1=name,
             sub=("Sold as " + ", ".join(sorted(set(names))[:6]) + ".") if names and plain(names[0]) != plain(name) else "", facts=[], slug=slug, mol=mol(slug), molname=name, duo=None,
             rx=dict(label=name, when="", boxes=[], save="Medicaid's pharmacy survey does not list a price for this drug.", no="That is common for medicines sold through specialty pharmacies or given in clinics. " + NOT_YOURS),
             boxes=boxes, tables=[], charts=[], add=None, med=med, makers=None, recalls=recalls, source=f"Data: CMS Medicare Part D Spending by Drug, {Y}, and FDA. Not affiliated with CMS.")
        return
    rows = d["rows"]; f = feature(rows)
    gen, br = [r for r in rows if r["cls"] == "G"], [r for r in rows if r["cls"] == "B"]
    b = max(f["pairs"], key=lambda r: r["price"]) if f["pairs"] else None
    mult, unit = (30, "for 30 pills") if f["pill"] else (1, f"per {per(f)}")
    show = lambda r: usd(r["price"] * 30) if r["pill"] else money2(r["price"])
    sm = lambda r: M(f"{unit}, {exactly(r['price'])} each") if r["pill"] else unit
    bx = [dict(who=("Generic" if f["cls"] == "G" else f["brand"] or "Brand"), cls="" if f["cls"] == "G" else "b", big=show(f), small=sm(f), pill=f["pill"])]
    if b:
        bx.append(dict(who=b["brand"], cls="b", big=show(b), small=sm(b), pill=b["pill"]))
    duo = versus(f["price"], b["brand"], b["price"]) if b else None
    if duo:
        duo = money(duo, f, b["price"], f["price"])
    save = f"The brand costs pharmacies {more(b['price'], f['price'])} more than the generic." if b and b["price"] > f["price"] else ""
    facts = []
    bnames = list(dict.fromkeys(r["brand"] for r in br if r["brand"]))
    if bnames:
        links = M(", ").join(nl(x, d["slug"], True) for x in bnames[:8])
        facts.append(M(f"Brands: {links}") + (f" and {len(bnames) - 8} more" if len(bnames) > 8 else ""))
    refs = Counter(r["ref"] for r in rows if r["ref"])
    if refs:
        t = refs.most_common(1)[0][0]
        if t in OB:
            facts.append(nl(nice(t), d["slug"], True) + f": FDA approved {'before 1982' if OB[t]['approved'] == 'before 1982' else 'since ' + OB[t]['approved']}")
    facts += rating_sentence(d)
    if f["ful"]:
        facts.append(M("Medicaid's Federal Upper Limit: ") + exactly(f["ful"]) + f" per {per(f)} ({rlabel(f)}). It is the most Medicaid pays for that generic, not a retail price.")
    if med:
        facts.append(med["line"])
    tables = []
    if gen:
        c, r, same = price_table(gen, d, False)
        tables.append(dict(h=ico("g") + f"Generic {d['name'][0].lower() + d['name'][1:] if br else d['name'][0].lower() + d['name'][1:]}", p="Average pharmacy cost, rounded to cents.", same=same, cols=c, rows=r))
    if br:
        c, r, same = price_table(br, d, True)
        tables.append(dict(h=ico("b") + "Brand versions", p="The generic price beside a brand is the one Medicaid itself pairs with it.", same=same, cols=c, rows=r))
    charts = [chart(f["series"], "#006238" if f["cls"] == "G" else "#b7791f", ("Generic " if f["cls"] == "G" else f["brand"] + " ") + rlabel(f), per(f), f["brand"] if f["cls"] == "B" else "", d["slug"])]
    if b:
        charts.append(chart(b["series"], "#b7791f", b["brand"] + " " + rlabel(b), per(b), b["brand"], d["slug"]))
    charts = [c for c in charts if c]
    both = len({r["brand"] if r["cls"] == "B" else "" for r in rows}) > 1
    hc, hr, hs = common([col("Strength"), col("Form", "l")] + ([col("Product", "l")] if both else []) + [col(GRID[i][:4]) for i in JAN] + [col("Now")],
                        [[split(r)[0], M(escape(split(r)[1]) + (f"<small>{escape(r['extra'])}</small>" if r["extra"] else ""))] + ([M(ico("b") + nl(r["brand"], d["slug"], True)) if r["cls"] == "B" else M(ico("g") + "Generic")] if both else []) + [unit_price(r["series"][i]) if r["series"][i] else M('<span aria-label="no data">\u2013</span>') for i in JAN] + [unit_price(r["price"])] for r in rows])
    hist = dict(cols=hc, rows=hr, same=M(" &nbsp; ").join(hs))
    makers = {}   # one dropdown per strength; inside, one line per form and per brand
    for r in gen + br:
        if r["sold_by"]:
            s, f_ = split(r); x = makers.setdefault(s.lower(), dict(t=s, co=set(), lines={})); x["co"] |= set(r["sold_by"])
            k = ("b" if r["cls"] == "B" else "g", (r["brand"] + " " if r["cls"] == "B" else "Generic ") + f_ + (f", {r['extra']}" if r["extra"] and not r["extra"].startswith("by ") else ""))
            x["lines"].setdefault(k, {}).update({c_: v for c_, v in r["sold_by"].items()})
    makers = [dict(t=x["t"], n=f"{len(x['co'])} compan{'y' if len(x['co']) == 1 else 'ies'}", lines=[(k[1], "; ".join(nice_co(c_) + (f" ({', '.join(v)})" if v else "") for c_, v in w.items())) for k, w in x["lines"].items()]) for x in makers.values()]
    desc = f"Pharmacies pay about {show(f)} {unit} of {d['name'].lower()} ({f['label']})" + (f"; brand {b['brand']} {show(b)}" if b else "") + ". Price history since 2013, Medicare spending, shortages and recalls."
    c = None
    if slug in TOP:
        c = dict(kind="drug", name=d["name"], label=rlabel(f), gen=show(f), who=bx[0]["who"], unit=unit, brand=(b["brand"], show(b)) if b else None, save=save, week=long(WEEK))
    page(path, "drug.html", f"{d['name']} cost: what pharmacies pay", desc, card=c, h1=ingr(d["name"]), sub="", facts=facts, slug=slug, mol=mol(slug), molname=d["name"], duo=duo,
         rx=dict(label=rlabel(f), when="Week of " + short(WEEK), boxes=bx, save="" if duo else save, no=NOT_YOURS), boxes=boxes, tables=tables, charts=charts, charts_unit=per(f), hist=hist,
         solo=solo(f, bx[0]["who"]) if len(bx) == 1 else None, add=[dict(id=r["id"], p=r["brand"] if r["cls"] == "B" and r["brand"] else "Generic " + d["name"][0].lower() + d["name"][1:] if r["cls"] == "G" else "Brand", t=rlabel(r)) for r in sorted(rows, key=lambda r: r is not f)], med=med, makers=makers, recalls=recalls, source=NADAC_SRC)


def nice_co(s):
    s = " ".join(w.capitalize() if w.isupper() and len(w.strip(",.")) > 3 else w for w in s.split())
    return s


# inhalers with two foil strips, "a blister from each strip is used to create 1 dose" (section 16 of their FDA labels, read December 25, 2026): Anoro, Trelegy, Breo and the generics of Anoro and Breo
TWO_STRIPS = {"001730869", "001730887", "001730893", "001730859", "001730916", "001730882", "669930134", "669930135", "669930136"}

def packs(r):
    c = Counter()
    for n in r["ndcs"]:
        z = pack_size(PACK.get(n))
        if z and ((r["unit"], z[1]) in (("ML", "mL"), ("GM", "g")) or r["unit"] == "EA" and z[1] not in ("mL", "g", "L")):
            c[z] += 1
    z = c.most_common(1)[0][0] if c else None
    if z and any(n[:9] in TWO_STRIPS for n in r["ndcs"]):   # Medicaid prices each blister, FDA's file counts doses, and a dose is two blisters
        z = (z[0] * 2, z[1], f"1 inhaler, {z[0]:g} doses")
    elif z and z[1] in ("powder", "aerosol") and r["unit"] == "EA" and "x" not in z[2]:
        z = (z[0], z[1], f"1 inhaler, {z[0]:g} doses")
    return z


def grade(n):
    """("Hypromellose", "2910 4000 mPa.s"): the plain ingredient and its grade. FDA's "unspecified" says nothing and is left out."""
    m = re.match(r"^([^,]+?)[ ,]+(unspecified|natural|synthetic|\d.*)$", n)
    return (n, "") if not m or " and " in n or "virus" in n.lower() else (m[1], "" if m[2] == "unspecified" else m[2].replace("mpa.s", "mPa.s"))


def ingr(n, html_=None):
    """An ingredient's name with the grade in small text. html_: the same name as a link."""
    a_, b_ = grade(n); return (M(str(html_).replace(str(escape(n)), str(escape(a_)))) if html_ else escape(a_)) + (M(f' <small class="grd">{escape(b_)}</small>') if b_ else "")


def one_line(r, h=132):
    """The price since 2013 as a small line for a card with one price."""
    k0 = next((i for i, v in enumerate(r["series"]) if v is not None), None)
    pts = [(i - k0, v) for i, v in enumerate(r["series"]) if v is not None] if k0 is not None else []
    if len(pts) < 3:
        return ""
    a_, b_ = pts[0][1], pts[-1][1]; up = b_ > a_
    c = "#B7791F" if r["cls"] == "B" else "#006238"   # brand or generic color: red and green would argue with the change in a year beside it
    return M(minis.line(pts, len(GRID) - 1 - k0, up, f"Price went from {unit_price(a_)} on {long(GRID[k0])} to {unit_price(b_)} now", h, lambda x0, x1, y0, y1, top: live(r["series"][k0:], k0, x0, x1, y0, y1, top, c, True), ((money2(a_), short(GRID[k0])), (money2(b_), "Now"))).replace(minis.RED if up else minis.GREEN, c))


def solo(r, who):
    """Everything known about one price: big price, package price when FDA's text is clear, change in a year, small line."""
    z = packs(r); y = r["year_ago"]
    return dict(cls="b" if r["cls"] == "B" else "g", who=who, big=usd(r["price"] * 30) if r["pill"] else exactly(r["price"]), unit="for 30 pills" if r["pill"] else "each" if per(r) == "each" else f"per {per(r)}", one=M("") + exactly(r["price"]) + " a pill" if r["pill"] else "",
                pack=(usd(r["price"] * z[0]), re.sub(r"^(\d{2,}|[2-9]) (tablet|capsule|patch|vial|syringe|pen|kit|suppository)$", lambda m: f"{m[1]} " + {"patch": "patches", "suppository": "suppositories"}.get(m[2], m[2] + "s"), z[2])) if z else None, change=move((r["price"] - y) / y * 100) if y else None, was=exactly(y) if y else None, line=one_line(r))


def brand_page(bs):
    b = BRANDS[bs]; rows = b["rows"]; d = DRUGS[b["drug"]]; nm = b["name"]
    paired = [r for r in rows if r["generic_price"]]
    f = max(paired or rows, key=lambda r: (r["pill"], len(r["ndcs"])))
    bio = any(x.startswith("BLA") for r in rows for x in r["appl"])
    o = ob_entry(rows)
    unit = "for 30 pills" if f["pill"] else f"per {per(f)}"
    show = lambda v: usd(v * 30) if f["pill"] else money2(v)
    gname = d["name"][0].lower() + d["name"][1:]
    bx = [dict(who=nm, cls="b", big=show(f["price"]), small=unit, pill=f["pill"])]
    if f["generic_price"]:
        bx.append(dict(who=f"Generic {gname}", whol=M("Generic ") + nl(gname, b["drug"], False), cls="", big=show(f["generic_price"]), small=unit, pill=f["pill"]))
    duo = versus(f["generic_price"], nm, f["price"]) if f["generic_price"] else None
    if duo:
        duo = money(duo, f, f["price"], f["generic_price"])
    gen_same = [r for r in d["rows"] if r["cls"] == "G"]
    trades = set(o["trades"]) if o else set()
    sold = bool(paired) or any(r["ref"] in trades for r in gen_same)
    p = []
    if bio:
        p.append("This is a biologic medicine. FDA lists its patents and similar products outside the Orange Book, so no generic date is shown here.")
    elif sold:
        n = o["generics"] if o else 0
        p.append(f"Generic available: yes" + (f" ({n} compan{'y' if n == 1 else 'ies'} with FDA-approved generics)." if n else "."))
        if o and o["te"]:
            p.append(f"{n} generic{'s' if n != 1 else ''} rated by FDA, code {', '.join(o['te'])}. Codes starting with A mean FDA rates it as therapeutically equivalent. Ask your doctor or pharmacist before changing medicines.")
    elif o:
        if o["generics"]:
            p.append(f"FDA has approved generics from {o['generics']} compan{'y' if o['generics'] == 1 else 'ies'}, but Medicaid's pharmacy price file does not list one yet.")
        else:
            p.append("No generic yet.")
        if o["end"] and o["end"][0] >= TODAY.isoformat():
            p.append(f"Latest listed {o['end'][1]} ends {long(o['end'][0])}.")
        else:
            p.append("FDA lists no patent or exclusivity still running.")
        p.append("Patents can be challenged or extended; a generic may come earlier or later.")
    else:
        p.append("Generic available: yes." if gen_same else "FDA's Orange Book does not list this product.")
    exists = not bio and (sold or bool(gen_same)); cheap = min((r_ for r_ in gen_same if r_["pill"] == f["pill"] and r_["unit"] == f["unit"]), key=lambda r_: r_["price"], default=None)
    if exists:
        boxes = [dict(green=True, h=cover("A generic version exists", f"/drug/{b['drug']}/"), p=[M("See ") + grade(d["name"])[0] + ", every strength and price." + (f" From {money2(cheap['price'])} per {per(cheap)}." if cheap and per(cheap) != "each" else "")] + ([p[1]] if len(p) > 1 and p[1].startswith(("1 generic", *(f"{k} generic" for k in range(2, 99)))) else ["Ask your doctor or pharmacist if a generic is right for you."]), alert=False)]
    else:
        boxes = [dict(h=ico("g") + "When will it go generic?", p=p, alert=False)]
    for n in NEG_BY.get(b["drug"], []):
        if bs in [slugify(x) for x in re.split(r"; ", n["drug"])] or slugify(n["drug"].split(";")[0]) == bs:
            boxes.append(dict(h="Medicare negotiated price", p=[neg_text(n), "Applies to Medicare drug coverage; your copay depends on your plan."], alert=False))
    boxes += fda_boxes(b["drug"])
    c, r, same = price_table(rows, d, True)
    facts = []
    if o:
        facts.append(f"FDA approved {'before 1982' if o['approved'] == 'before 1982' else 'since ' + o['approved']}")
    facts.append(M("Sold by ") + ", ".join(sorted({nice_co(k) for r_ in rows for k in r_["sold_by"]})[:4]) if any(r_["sold_by"] for r_ in rows) else "Company not listed")
    charts = [chart(f["series"], "#b7791f", f"{f['brand']} {rlabel(f)}", per(f))]
    if f.get("pair"):
        charts.append(chart(f["pair"]["series"], "#006238", f"Generic {rlabel(f['pair'])}", per(f)))
    link = ingr(d["name"], a(f"/drug/{b['drug']}/", d["name"]))
    page(f"/brand/{bs}/", "drug.html", f"{nm} cost and generic: what pharmacies pay",
         f"{nm}: pharmacies pay about {show(f['price'])} {unit}." + (f" The generic, {gname}, costs them {show(f['generic_price'])}." if f["generic_price"] else ""), h1=nm,
         sub=(M(f"{escape(nm)}'s generic is ") if sold else M("Active ingredient: ")) + link + ".", facts=facts, slug=b["drug"], mol=mol(b["drug"]), molname=d["name"], duo=duo,
         rx=dict(label=rlabel(f), when="Week of " + short(WEEK), boxes=bx, save=f"The brand costs pharmacies {more(f['price'], f['generic_price'])} more than the generic." if not duo and f["generic_price"] and f["generic_price"] < f["price"] else "", no=NOT_YOURS),
         boxes=boxes, tables=[dict(h=f"Every {nm} strength", p=M("All generic strengths, companies and Medicare spending are on the ") + link + " page.", same=same, cols=c, rows=r)], charts=[x for x in charts if x], charts_unit=per(f), hist=None,
         solo=solo(f, nm) if not f["generic_price"] else None, add=[dict(id=r_["id"], p=r_["brand"], t=rlabel(r_)) for r_ in rows if r_["slug"] == b["drug"]], med=None, makers=None, recalls=None, source=NADAC_SRC)


# ---------- lists
def change_rows(es, usd_first=False):
    out = []
    for i, e in enumerate(es, 1):
        r = ROWS.get((e["drug"], e.get("row")))
        t = (r["brand"] if e["brand"] and r and r["brand"] else dname(e["drug"])) if e["drug"] else e["desc"].title()
        u = {"EA": "pill" if r and r["pill"] else "unit", "ML": "mL", "GM": "gram"}.get(e["unit"], "unit")
        out.append([M(f'<span class="n">{i}</span>') + tl(t, e["drug"], bool(e["brand"]), tyl(e["brand"], rlabel(r) if r else e["desc"])), unit_price(e["old"]), M(f"<b>{unit_price(e['new'])}</b>"), move(e["pct"]), ("+" if e["new"] > e["old"] else "-") + unit_price(round(abs(e["new"] - e["old"]), 5)), "per " + u])
    return out


CHG = [col("Drug"), col("Old price"), col("New price"), col("Change"), col("In dollars"), col("Unit")]


def change_secs(top, word, dollars=True):
    out = []
    for who, wl in (("generic", "Generics"), ("brand", "Brands")):
        for k, t in (("up", "up"), ("down", "down")):
            out.append(dict(id=f"{who}-{k}", h=ico(who[0]) + f"{wl} that went {t} the most", t=f"{wl} {t}", p=f"By percent, {word}.", cols=CHG, rows=change_rows(top[who][k])))
    if dollars:
        for who, wl in (("generic", "Generics"), ("brand", "Brands")):
            for k, t in (("up_usd", "up"), ("down_usd", "down")):
                out.append(dict(id=f"{who}-{k}", h=ico(who[0]) + f"{wl}: most dollars {t} per unit", t=f"{wl} {t}, $", p=f"By dollars per unit, {word}.", cols=CHG, rows=change_rows(top[who][k])[:25]))
    return out


def money2(v):
    """Price format of the price changes page: $5.65 from $1, 13.1\u00a2 below."""
    return usd(v) if v >= .9995 else f"{v * 100:.1f}\u00a2" if v >= .0005 else "under 0.1\u00a2"


def weekly_prices(es, end, weeks=12):
    """The price in effect on each of the last weeks, straight from Medicaid's files: {product code: [prices]}."""
    want = {e["ndc"] for e in es}; last = date.fromisoformat(end); days = [(last - timedelta(days=7 * k)).isoformat() for k in range(weeks, -1, -1)]
    ev = defaultdict(dict)
    for y in range(int(days[0][:4]), last.year + 1):
        f = ROOT / f"data/history/{y}.csv.gz"
        if f.exists():
            with gzip.open(f, "rt", newline="") as fh:
                for n, eff, p in csv.reader(fh):
                    if n in want and eff <= end:
                        ev[n][eff] = float(p)
    out = {}
    for n, h in ev.items():
        ks = sorted(h)
        out[n] = [h[ks[k - 1]] if (k := bisect_right(ks, d)) else None for d in days]
    return days[0], out


def week_line(v, first, end, e):
    """A tiny line of the last 12 weeks: red up, green down. It has its own scale, at least a tenth of the price tall."""
    pts = [(i, p) for i, p in enumerate(v or []) if p is not None]
    if len(pts) < 2 or pts[-1][1] != e["new"]:
        return M('<small>no price line</small>')
    lo, hi = min(p for _, p in pts), max(p for _, p in pts); r = max(hi - lo, hi * .1); mid = (hi + lo) / 2; lo, top = mid - r / 2, mid + r / 2
    n = len(v) - 1; X = lambda i: 4 + i / n * 102; Y = lambda p: 24 - (p - lo) / r * 20; c = "#c4170f" if e["pct"] > 0 else "#006238"
    vals, prev = [], None
    for p in v:
        s = "-" if p is None else money2(p) if p >= .9995 else f"{p * 100:.1f}\u00a2"
        vals.append("" if s == prev else s); prev = s
    pos = ",".join("" if p is None else f"{Y(p) / 28:.3f}" for p in v)
    path = " ".join(f"{X(i):.0f},{Y(p):.1f}" for i, p in pts)
    return M(f'<svg class="sp ix" data-k="{c}" data-c="{first}|{end}|{n}|{4 / 110:.4f},{106 / 110:.4f}" data-v="{";".join(vals)}" data-y="{pos}" viewBox="0 0 110 28" aria-hidden="true"><polyline points="{path}" fill="none" stroke="{c}" stroke-width="2" stroke-linejoin="round"/><circle cx="{X(pts[-1][0]):.0f}" cy="{Y(pts[-1][1]):.1f}" r="3" fill="{c}"/></svg>')


def changes_pages(w, w0, wk, ys):
    """/price-changes/: a one-screen hero, then one list at a time in tabs. Each list also has its own page."""
    full = w0["full"]; first, hist = weekly_prices([e for v in full.values() for es in v.values() for e in es], w)
    fresh = (TODAY - date.fromisoformat(w)).days < 7; up, down = cnt(w0["up"]), cnt(w0["down"])

    def row(i, e):
        r = ROWS.get((e["drug"], e.get("row"))); pill = bool(r and r["pill"])
        nm = (r["brand"] if e["brand"] and r and r["brand"] else dname(e["drug"])) if e["drug"] else e["desc"].title()
        u = {"EA": "pill" if pill else "unit", "ML": "mL", "GM": "gram"}.get(e["unit"], "unit"); a_, b_ = money2(e["old"]), money2(e["new"])
        return dict(drug=M(f'<span class="n">{i}</span>') + tl(nm, e["drug"], bool(e["brand"]), tyl(e["brand"], rlabel(r) if r else e["desc"])), a=usd(e["old"] * 30) if pill else a_, b=usd(e["new"] * 30) if pill else b_,
                    sub=f"{a_} \u2192 {b_} a pill" if pill else f"per {u}", exact=f"Exactly {unit_price(e['old'])} \u2192 {unit_price(e['new'])} per {u}", move=move(e["pct"]), dir="up" if e["pct"] > 0 else "down",
                    diff=("+" if e["new"] > e["old"] else "\u2212") + money2(abs(e["new"] - e["old"])), per=f"per {u}", trend=week_line(hist.get(e["ndc"]), first, w, e))

    base = "/price-changes/"; tabs = []
    for who, wl in (("generic", "Generics"), ("brand", "Brands")):
        for k in ("up", "down"):
            es = full[who][k]
            tabs.append(dict(id=f"{who}s-{k}", t=f"{wl} {k}", h=ico(who[0]) + f"{wl} that went {k} the most", p=f"By percent, since the week before. {len(es):,} products.", url=f"{base}{who}s-{k}/", n=len(es), rows=[row(i, e) for i, e in enumerate(es, 1)], plain=f"{wl} that went {k} the most"))
    years = []
    for y in ys:
        x = CH["yearly"][y]; e = max(x["top"]["generic"]["up"] + x["top"]["brand"]["up"], key=lambda e: e["pct"], default=None)
        nm = e and ((ROWS[e["drug"], e["row"]]["brand"] if e["brand"] and (e["drug"], e["row"]) in ROWS and ROWS[e["drug"], e["row"]]["brand"] else dname(e["drug"])) if e["drug"] else e["desc"].title())
        years.append(dict(y=y, url=f"{base}{y}/", up=cnt(x["up"]), down=cnt(x["down"]), name=nl(nm, e["drug"], bool(e["brand"])) if e else "", pct=pc(e["pct"]) if e else ""))
    tabs.append(dict(id="past-years", t="Past years", h="Past years", p="How many prices rose and fell each year.", url=base + "past-years/", plain="Drug price changes, past years"))
    fine = "What pharmacies paid on average, not your price. Products under 10\u00a2 a unit are not listed."
    kw = dict(fine=fine, ys=years, ups=wk, first=wk[-1][1], up=up, down=down, source=NADAC_SRC)
    def spot_(i, e, charts):
        r = ROWS.get((e["drug"], e.get("row"))); pill = bool(r and r["pill"]); q = 30 if pill else 1; f_ = usd if pill else money2; chart, small = charts(e)
        nm = (r["brand"] if e["brand"] and r and r["brand"] else dname(e["drug"])) if e["drug"] else e["desc"].title()
        return dict(rank=i, what="this week" if fresh else "biggest jump", name=nl(nm, e["drug"], bool(e["brand"])), mark="b" if e["brand"] else "g", sub=rlabel(r) if r else e["desc"].lower(), value=f"Up {pc(e['pct'])}", a=f_(e["old"] * q), b=f_(e["new"] * q),
                    unit="for 30 pills" if pill else "per " + {"ML": "mL", "GM": "gram"}.get(e["unit"], "unit"), chart=chart, small=small)
    ten = sorted(full["generic"]["up"] + full["brand"]["up"], key=lambda e: -e["pct"])[:10]
    head = "This week at the pharmacy counter." if fresh else "The latest week at the pharmacy counter."
    CH["hero"] = lambda charts: page(base, "changes.html", f"Drug price changes, {long(w)}", f"{up} drug prices up and {down} down in Medicaid's update of {long(w)}: biggest jumps and drops, brand and generic.", dict(kind="list", name="Drug price changes", sub=f"{up} prices up, {down} down, {long(w)}", week=long(WEEK)),
                                    h1=head, line=f"Medicaid's update of {long(w)}.", **rotate(base, "cspot", [spot_(i, e, charts) for i, e in enumerate(ten, 1)]), tabs=[dict(t, rows=t["rows"][:25]) if "rows" in t else t for t in tabs], dollars=f"{base}{w}/#generic-up_usd", **kw)
    for t in tabs:
        n = t.get("n"); part = {} if "rows" not in t else dict(rows=t["rows"][:25], rest=t["rows"][25:])
        page(t["url"], "changes.html", t["plain"] + (f", {long(w)}" if n is not None else ""), f"{t['plain']} in Medicaid's update of {long(w)}, with the price for 30 pills before and after." if n is not None else "Drug prices that rose and fell each year since 2014, from what pharmacies paid.",
             dict(kind="list", name=t["plain"], sub=long(w) if n is not None else "Since 2014", week=long(WEEK)), hero=False, h1=t["plain"], line=f"{n:,} products, by percent, since the week before. Medicaid's update of {long(w)}." if n is not None else t["p"], tabs=tabs, tab={**{k: v for k, v in t.items() if k != "rows"}, **part}, **kw)


FLOOR = "Only products costing at least $0.10 per unit before or after are ranked, so penny pills do not crowd the list."
NADAC_NOTE = "These are changes in what pharmacies paid, not a manufacturer's list price."


def rotate(path, macro, items):
    """Every page hero turns through its top 10, a new one every 3 hours (hero.js). Number one is in the page itself; all of them go to data/heroes."""
    key = path.strip("/").replace("/", "-"); f = getattr(env.get_template("heroes.html").module, macro); items = items[:10]
    (OUT / "data/heroes").mkdir(parents=True, exist_ok=True); write_json(OUT / f"data/heroes/{key}.json", [str(f(x)) for x in items])
    return dict(hkey=key, hero=items[0])


def lister(path, title, desc, h1, intro, secs, card=None, **kw):
    if kw.get("slides"):
        kw.update(rotate(path, "medslide", kw.pop("slides")))
    elif kw.get("hero"):
        kw.update(rotate(path, "hero", kw["hero"]))
    jump = kw.pop("jump", None) or []; names = {u[1:]: t for u, t in jump if u[0] == "#"}
    for s in secs:
        s["t"] = names.get(s["id"]) or s.get("t") or s["h"]
    kw["tabs"] = [dict(id=s["id"], t=s["t"], h=s["h"], s=s) for s in secs]
    kw["jump"] = [x for x in jump if x[0][0] != "#"] if len(secs) > 1 else jump   # the tabs take the place of the links to the sections
    page(path, "list.html", title, desc, card=dict(kind="list", name=h1, sub=card, week=long(WEEK)) if card else None, h1=h1, intro=intro, secs=secs, source=kw.pop("source", NADAC_SRC), **kw)


def drug_cell(i, d, r):
    n, l = product(d, r)
    return M(f'<span class="n">{i}</span>') + tl(n, d["slug"], r["cls"] == "B", tyl(r["cls"] == "B", l))


def uniq(items, key, n=50):
    seen, out = set(), []
    for x in items:
        if key(x) not in seen:
            seen.add(key(x)); out.append(x)
            if len(out) == n:
                break
    return out


GNAMES = {n.lower() for _, r in ALLROWS if r["cls"] == "G" for n in r["names"]} - {n.lower() for _, r in ALLROWS if r["cls"] == "B" for n in r["names"] + [r["brand"] or ""]}


def brand_name(e):
    """True for a brand in Medicare's list. Names like Apri or Wixela sound like brands, but Medicaid's price file classes them as generics."""
    return not e["is_generic"] and re.sub(r"\s*\(.*?\)", "", e["name"]).lower() not in GNAMES


def short_usd(v):
    """$20.8B, with the full number in the title"""
    return M(f'<span title="{usd(v, 0)}">{tiny(v)}</span>') if v >= 1e6 else usd(v, 0)


def grew(es):
    v = sorted((e for e in es if e["spend"][-2] and e["spend"][-1]), key=lambda e: e["spend"][-2] - e["spend"][-1])[:50]
    return [[M(f'<span class="n">{i}</span>') + tl(e["name"], e["drug"], brand_name(e), med_label(e)), M(f"<b>+{short_usd(e['spend'][-1] - e['spend'][-2])}</b>"), short_usd(e["spend"][-2]), short_usd(e["spend"][-1]), cnt(e["claims"])] for i, e in enumerate(v, 1)]


USED_FOR = {"apixaban": "blood thinner", "rivaroxaban": "blood thinner", "semaglutide": "diabetes drug", "empagliflozin": "diabetes drug", "tirzepatide": "diabetes drug", "dulaglutide": "diabetes drug", "dapagliflozin": "diabetes drug", "fluticasone": "inhaler", "lenalidomide": "cancer drug"}   # by hand, only for the headline


def spend_hero(sp, pd):
    """Medicare's top drug as a slice of the whole Part D bill, true to scale, and the next four."""
    tot = sum(e["spend"][-1] or 0 for e in pd); share = lambda e: e["spend"][-1] / tot * 100
    f = lambda e: dict(name=nl(e["name"], e["drug"], brand_name(e)), gen=e["generic"].lower(), amt=short_usd(e["spend"][-1]), exact=usd(e["spend"][-1], 0), share=f"{share(e):.1f}%", w=f"{share(e):.3f}")
    v = [f(e) for e in sp[:14]]; word = lambda e: USED_FOR.get(re.split(r"[ /]", e["generic"].lower())[0], "drug")
    return [dict(kind="spend", rank=i + 1, h1=f"One {word(e)}, {big(e['spend'][-1])}.", one=v[i], bar=[dict(w=x["w"], hot=k == i) for k, x in enumerate(v[:max(5, i + 1)])], next=v[i + 1:i + 5], total=big(tot), exact=usd(tot, 0), year=Y, claims=cnt(e["claims"]), people=cnt(e["people"])) for i, e in enumerate(sp[:10])]


def med_label(e):
    """Medicare's name is a brand when it is not the ingredient's name. Supplies and names we cannot match get no label."""
    d = DRUGS.get(e["drug"]) if e["drug"] else None
    if e["drug"] and brand_name(e):
        return tyl(True, nl(e["generic"], e["drug"], False))
    g = nl(e["generic"], e["drug"], False)
    return tyl(False, g) if d and any(r["cls"] == "G" for r in d["rows"]) else g


def med_rows(es, main):
    f = {"spend": lambda e: short_usd(e["spend"][-1]), "claims": lambda e: cnt(e["claims"]), "people": lambda e: cnt(e["people"]), "per_person": lambda e: usd(e["per_person"]) if e["per_person"] else "n/a", "per_claim": lambda e: usd(e["per_claim"]) if e["per_claim"] else "n/a"}
    return [[M(f'<span class="n">{i}</span>') + tl(e["name"], e["drug"], brand_name(e), med_label(e))] + [M(f"<b>{f[k](e)}</b>") if k == main else f[k](e) for k in f] for i, e in enumerate(es, 1)]


MCOL = [col("Drug"), col(f"Spent in {Y}"), col("Prescriptions"), col("People"), col("Per person"), col("Per prescription")]
MSRC = f"Data: CMS Medicare Part D Spending by Drug, {Y}, before manufacturer rebates. Not affiliated with CMS."


FEATURED = [("atorvastatin", "Lipitor"), ("sertraline", "Zoloft"), ("montelukast", "Singulair"), ("clopidogrel", "Plavix"), ("rosuvastatin", "Crestor"), ("sildenafil", "Viagra"), ("escitalopram", "Lexapro"), ("amlodipine", "Norvasc"), ("celecoxib", "Celebrex"),
            ("fluoxetine", "Prozac"), ("losartan", "Cozaar"), ("pregabalin", "Lyrica"), ("simvastatin", "Zocor"), ("duloxetine", "Cymbalta"), ("aripiprazole", "Abilify"), ("valsartan", "Diovan"), ("quetiapine", "Seroquel"), ("tadalafil", "Cialis"),
            ("gabapentin", "Neurontin"), ("zolpidem", "Ambien"), ("pantoprazole", "Protonix"), ("alprazolam", "Xanax"), ("topiramate", "Topamax"), ("lamotrigine", "Lamictal"), ("olmesartan", "Benicar"), ("ezetimibe", "Zetia"), ("finasteride", "Proscar"),
            ("citalopram", "Celexa"), ("carvedilol", "Coreg"), ("furosemide", "Lasix"), ("donepezil", "Aricept"), ("levetiracetam", "Keppra"), ("sitagliptin", "Januvia"), ("famotidine", "Pepcid"), ("levothyroxine", "Synthroid"), ("warfarin", "Coumadin")]


def state_map(paths, spot):
    """The colored US map: three measures, five navy steps by rank, numbered badges, top and bottom five. All worked out here; the tabs are CSS."""
    S = ST["states"]; yr = ST["years"][-1]
    val = {"p": {s: t["total"][-1] / t["enrolled"] for s, t in S.items()}, "t": {s: t["total"][-1] for s, t in S.items()}, "c": {s: t["claims"][-1] for s, t in S.items()}}
    say = {"p": lambda v: usd(v, 0), "t": big, "c": lambda v: f"{v / 1e6:.1f} million"}
    order = {k: sorted(v, key=lambda s: (-v[s], s)) for k, v in val.items()}; N = len(S); rank = {k: {s: i for i, s in enumerate(o, 1)} for k, o in order.items()}
    step = lambda k, s: 5 - (rank[k][s] - 1) * 5 // N   # 5 = the highest fifth
    tabs = []
    for k, tab, what in (("p", "Per person", "Spent per Part D enrollee"), ("t", "Total spent", "Total Part D spending"), ("c", "Most prescriptions", "Part D prescriptions filled")):
        o, v, f = order[k], val[k], say[k]; legend = []
        for q in range(1, 6):
            z = [v[s] for s in o if step(k, s) == q]; lo, hi = f(min(z)), f(max(z)); w = lo.split(" ")[-1]
            legend.append((q, f"{lo.removesuffix(' ' + w)} to {hi}" if " " in lo and hi.endswith(w) else f"{lo} to {hi}"))
        pins = []
        for i, s in enumerate(o[:5], 1):
            x, y, tiny = spot[s]; pins.append(dict(i=i, x=x, y=y, bx=x + (62 if tiny else 0), by=y + (14 if tiny else 0), tiny=tiny))
        for _ in range(60):   # push overlapping badges apart, the ones at sea first
            for a_ in pins:
                for b_ in pins:
                    if a_ is not b_ and abs(a_["bx"] - b_["bx"]) < 40 and abs(a_["by"] - b_["by"]) < 38 and a_["by"] >= b_["by"]:
                        a_["by"] += 1.5; b_["by"] -= 1.5
        row = lambda s: dict(url=f"/state/{slugify(s)}/", name=s, n=rank[k][s], v=f(v[s]))
        tabs.append(dict(k=k, tab=tab, what=what, legend=legend, pins=[dict(p, **{c: round(p[c], 1) for c in ("x", "y", "bx", "by")}) for p in pins], top=[row(s) for s in o[:5]], low=[row(s) for s in o[-5:]]))
    the = lambda s: ("the " if s.startswith("District") else "") + s
    return dict(year=yr, tabs=tabs, high=the(order["p"][0]), least=the(order["p"][-1]), n=N,
                states=[dict(url=f"/state/{slugify(s)}/", d=paths[s], cls=" ".join(f"{k}{step(k, s)}" for k in "ptc"),
                             t=f"{s}: {usd(val['p'][s], 0)} per person, #{rank['p'][s]}, top drug {S[s]['top'][0]['name']}. Total {big(val['t'][s])}, #{rank['t'][s]}. {say['c'](val['c'][s])} prescriptions, #{rank['c'][s]}.") for s in sorted(S)])


def main():
    global TOP
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "data").mkdir(parents=True); (OUT / "img").mkdir()
    face = lambda w, f: f'@font-face{{font-family:Atkinson;font-weight:{w};font-display:swap;src:url(data:font/woff2;base64,{base64.b64encode((ROOT / "src/fonts" / f).read_bytes()).decode()}) format("woff2")}}\n'
    css = (ROOT / "src/style.css").read_text()
    (OUT / "style.css").write_text(face(400, "atkinson-regular.woff2") + face(700, "atkinson-bold.woff2") + css)
    shutil.copy(ROOT / "src/app.js", OUT / "app.js"); shutil.copy(ROOT / "src/chart.js", OUT / "chart.js"); shutil.copy(ROOT / "src/hero.js", OUT / "hero.js"); (OUT / "sw.js").write_text((ROOT / "src/sw.js").read_text().replace("__V__", VERSION))
    for f in (ROOT / "src/root").iterdir():   # icons and manifest, served from the top folder
        shutil.copy(f, OUT / f.name)
    for f in (ROOT / "src/img").iterdir():
        shutil.copy(f, OUT / "img" / f.name)
    (OUT / "img/m").mkdir()
    outline, upath, uspot = shapes.make(OUT / "img", list(ST["states"]))   # state outlines from the Census Bureau
    for x in MOL:
        shutil.copy(ROOT / f"data/molecules/{x}.svg", OUT / "img/m")

    claims = {s: sum(MED["partd"][i]["claims"] or 0 for i in ix) for s, ix in MED["by_drug"].items()}
    TOP = set(sorted(DRUGS, key=lambda s: -claims.get(s, 0))[:1000])
    pd = [e for e in MED["partd"] if e["spend"][-1]]

    for s in PAGES:
        drug_page(s)
    for b in BRANDS:
        brand_page(b)

    # weekly and yearly price changes
    weeks = sorted(CH["weekly"], reverse=True); main_w = next(w for w in weeks if CH["weekly"][w]["total"] >= 1000)
    wk = [(f"/price-changes/{w}/", short(w)) for w in weeks]; ys = sorted(CH["yearly"], reverse=True)
    yr = [(f"/price-changes/{y}/", y) for y in ys]
    jump = [("#generic-up", "Generics up"), ("#generic-down", "Generics down"), ("#brand-up", "Brands up"), ("#brand-down", "Brands down")]
    w0 = CH["weekly"][main_w]
    changes_pages(main_w, w0, wk, ys)
    for w in weeks:
        x = CH["weekly"][w]
        lister(f"/price-changes/{w}/", f"Drug price changes for {long(w)}", f"Drug prices that changed in Medicaid's update of {long(w)}.", f"Price changes, {long(w)}", [NADAC_NOTE + " " + FLOOR],
               [s for s in change_secs(x["top"], "since the week before", dollars=x["total"] >= 1000) if s["rows"]] or [dict(id="none", h="Changes", cols=CHG, rows=[], p=f"{x['total']} small changes, none above $0.10 per unit.")], crumb=("/price-changes/", "All price changes"), key=[(cnt(x["up"]), "prices went up"), (cnt(x["down"]), "prices went down")])
    for y in ys:
        x = CH["yearly"][y]; now = y == ys[0]
        span = f"January 1 to {long(x['end'])}"
        lister(f"/price-changes/{y}/", f"Drugs that went up the most in {y}", f"The biggest drug price increases and decreases of {y}, brand and generic, from what pharmacies paid.", f"Drugs that went up the most in {y}",
               [f"And the ones that went down the most. Price per unit, {span}" + (", so far." if now else "."), NADAC_NOTE + " " + FLOOR], change_secs(x["top"], f"{span}") + [dict(id="years", h="Other years", years=yr)],
               crumb=("/price-changes/", "All price changes"), jump=jump[:4], card=f"Biggest price moves, {span}", key=[(cnt(x["up"]), f"products cost more at the end of {y}" if not now else "products cost more now"), (cnt(x["down"]), "cost less"), (cnt(x["total"]), "products compared")])

    # rankings
    pills = [(d, r) for d, r in ALLROWS if r["pill"]]
    split = lambda key, rev: {c: uniq(sorted(((d, r) for d, r in pills if r["cls"] == c), key=lambda t: key(t[1]), reverse=rev), lambda t: (t[0]["slug"], t[1]["brand"])) for c in "GB"}
    pcol = [col("Drug"), col("Per pill"), col("For 30 pills"), col("A year ago"), col("Change in a year")]
    prow = lambda v: [[drug_cell(i, d, r), M(f"<b>{unit_price(r['price'])}</b>"), usd(r["price"] * 30), unit_price(r["year_ago"]) if r["year_ago"] else "not listed then", move((r["price"] - r["year_ago"]) / r["year_ago"] * 100) if r["year_ago"] else ""] for i, (d, r) in enumerate(v, 1)]
    psec = lambda s: [dict(id="brand", h="Brands", p="Highest-ranked strength of each drug.", cols=pcol, rows=prow(s["B"])), dict(id="generic", h="Generics", p="Highest-ranked strength of each drug.", cols=pcol, rows=prow(s["G"]))]
    hi, lo = split(lambda r: r["price"], True), split(lambda r: r["price"], False)
    month = {c: v for c, v in hi.items()}
    gap = [(d, r) for d, r in ALLROWS if r["cls"] == "B" and r["brand"] and r["generic_price"] and r["generic_price"] < r["price"]]
    gcol = [col("Drug"), col(ico("b") + "Brand, for 30 pills"), col(ico("g") + "Generic, for 30 pills"), col("The brand costs"), col(ico("b") + "Brand, per unit"), col(ico("g") + "Generic, per unit"), col("Difference per unit")]
    seal_ = lambda r, big="": M(f'<b class="sl{big}">{moreh(r["price"], r["generic_price"])}</b>')   # the small gold seal
    p30 = lambda v: M(f'<span title="Exactly {unit_price(v * 30)}">{f"{v * 3000:.0f}¢" if v * 30 < .995 else usd(v * 30, 0 if v * 30 >= 100 else 2)}</span>')
    grow = lambda v: [[M(f'<span class="n">{i}</span>') + tl(r["brand"], d["slug"], True, tyl(True, rlabel(r)))] + ([usd(r["price"] * 30), usd(r["generic_price"] * 30)] if r["pill"] else ["n/a", "n/a"]) + [seal_(r), unit_price(r["price"]), unit_price(r["generic_price"]), usd(r["price"] - r["generic_price"])] for i, (d, r) in enumerate(v, 1)]
    g_pct = uniq(sorted((t for t in gap if t[1]["price"] >= .1), key=lambda t: t[1]["generic_price"] / t[1]["price"]), lambda t: t[1]["brand"])
    g_usd = uniq(sorted(gap, key=lambda t: t[1]["generic_price"] - t[1]["price"]), lambda t: t[1]["brand"])
    few = [(d, r) for d, r in ALLROWS if r["cls"] == "G" and not r["otc"] and 1 <= r["makers"] <= 2 and r["te"]]
    few = uniq(sorted(few, key=lambda t: (t[1]["makers"], -t[1]["price"])), lambda t: (t[0]["slug"], t[1]["form"]), 100)
    fewrow = lambda v: [[drug_cell(i, d, r), M(f"<b>{r['makers']}</b>"), unit_price(r["price"]), "per " + per(r), move((r["price"] - r["year_ago"]) / r["year_ago"] * 100) if r["year_ago"] else "not listed then"] for i, (d, r) in enumerate(v, 1)]
    def merged(status):
        """One line per name on FDA's list. Our data splits a name when its packages hold different ingredients; n says how many of those there are."""
        same = {}
        for s in sorted((s for s in FDA["shortages"] if s["status"] == status), key=lambda s: (-len(s["companies"]), s["since"])):
            o = same.setdefault(s["name"], dict(s, companies=[], reason="", n=0, main=s["drug"]))
            o["companies"] = sorted({*o["companies"], *s["companies"]}); o["drug"] = o["drug"] or s["drug"]; o["since"] = min(o["since"], s["since"]); o["n"] += 1
            o["reason"] = "; ".join(dict.fromkeys(x for x in (o["reason"] + "; " + (s["reason"] or "")).split("; ") if x))
        return list(same.values())
    cur = one_name = sorted(merged("Current"), key=lambda s: (s["since"], -len(s["companies"]), s["name"]))
    days = lambda s: (TODAY - date.fromisoformat(s["since"])).days
    scol = [col("Drug"), col("First posted", "l"), col("Days"), col("Companies"), col("FDA's listed reason", "l wr")]
    LEFT = M("Products whose code is missing from FDA's product directory, such as ") + nl("Emverm") + ", are left out."
    if not any("EMVERM" in x for x in DB["dropped"]):
        LEFT = "Products whose code is missing from FDA's product directory are left out."
    srow = lambda v: [[M(f'<span class="n">{i}</span>') + tl(s["name"], s["drug"], False, f"{s['n']} versions" if s.get("n", 1) > 1 else ""), short(s["since"]), cnt(days(s)), str(len(s["companies"])), s["reason"] or "not given"] for i, s in enumerate(v, 1)]
    SSRC = f"Data: FDA drug shortage list, {long(FDA['shortages_updated'])}. Not affiliated with FDA."
    RSRC = f"Data: FDA enforcement reports, last two years, updated {long(FDA['recalls_updated'])}. Not affiliated with FDA."
    rc = Counter(r["drug"] for r in FDA["recalls"] if r["drug"])
    rc_rows = [[M(f'<span class="n">{i}</span>') + tl(dname(s) if s in PAGES else TITLES[s], s, False), M(f"<b>{n}</b>"), str(sum(r["cls"] == "Class I" for r in REC_BY[s])), short(REC_BY[s][0]["date"]), str(len({r["firm"] for r in REC_BY[s]}))] for i, (s, n) in enumerate(rc.most_common(50), 1)]
    # going generic
    lim = (TODAY + timedelta(days=730)).isoformat(); soon = []
    for t, o in OB.items():
        if o["live"] and o["rx"] and o["end"] and TODAY.isoformat() <= o["end"][0] <= lim and t not in SOLD_REF:
            soon.append((o["end"][0], t, o))
    soon.sort(key=lambda t: t[:2])
    gg = [[tl(nice(t), o["drug"], True, tyl(True, nl(o["drug_name"], o["drug"], False))), long(e), o["end"][1], f"approved for {o['generics']}, not in the price file yet" if o["generics"] else "none listed"] for e, t, o in soon]
    GSRC = f"Data: FDA Orange Book, files dated {long(read_json(RAW / 'orangebook.json')['date'])}. Not affiliated with FDA."
    PAT = "These are the dates FDA lists. Patents can be challenged or extended; a generic may come earlier or later."
    # negotiated
    nr = lambda v: [[nls(n["drug"], n["drug_slug"]) + M(f"<small>{tyl(True, nl(n['ingredient'], n['drug_slug'], False))}</small>"), usd(n["list"], 0), M(f"<b>{usd(n['negotiated'])}</b>"), M(f"<b>{n['pct']}%</b>"), usd(n["by_year"]["2027"]) if n["by_year"].get("2027") and n["year"] < 2027 else ("same" if n["year"] == 2027 else "not yet" if n["year"] > 2027 else "not in CMS file")] for n in v]
    nsec = []
    for y in (2026, 2027, 2028):
        v = sorted((n for n in NEG["rows"] if n["year"] == y), key=lambda n: -n["pct"]); b0 = v[0]
        c = [col("Drug"), col(f"{b0['list_year']} {b0['basis']}, 30 days"), col(f"Negotiated price, {y}"), col("Lower by"), col("Price in 2027")]
        nsec.append(dict(id=f"y{y}", h=f"{'In effect since' if date(y, 1, 1) <= TODAY else 'Starts'} January 1, {y}: {len(v)} drugs", p="" if y < 2028 else M("For 2028 CMS compares with Medicare's gross cost instead of the list price. ") + nl("Tradjenta") + " was negotiated a second time. " + nl("Xeljanz") + " and " + nl("Xolair") + " were selected but get no negotiated price, because a generic or biosimilar is on the market. " + nl("Botox") + " is on hold under a court order.", cols=c if y == 2026 else c[:4], rows=nr(v) if y == 2026 else [r[:4] for r in nr(v)]))
    nintro = ["What Medicare agreed to pay for a 30-day supply, next to the list price.", "Applies to Medicare drug coverage; your copay depends on your plan."]
    NSRC = f"Data: CMS negotiated price file of {long(NEG['file_date'])} and CMS fact sheets. Not affiliated with CMS or Medicare."
    lister("/medicare-negotiated-prices/", "Medicare negotiated drug prices, 2026 to 2028", "Every drug with a Medicare negotiated price: 30-day list price next to the negotiated price.", "Medicare negotiated prices", nintro, nsec, card="List price next to negotiated price", source=NSRC, jump=[(f"#y{y}", str(y)) for y in (2026, 2027, 2028)])
    allneg = sorted((n for n in NEG["rows"] if n["pct"]), key=lambda n: -n["pct"])

    sp, cl, pp = sorted(pd, key=lambda e: -e["spend"][-1]), sorted((e for e in pd if e["claims"]), key=lambda e: -e["claims"]), sorted((e for e in pd if e["per_person"]), key=lambda e: -e["per_person"])
    ysec = {}
    x = CH["yearly"][ys[0]]
    R = [("price-jumps-this-week", "Biggest price jumps this week", "Latest Medicaid update", change_secs(w0["top"], "since last week")[0::2], NADAC_SRC, [NADAC_NOTE, FLOOR]),
         ("price-drops-this-week", "Biggest price drops this week", "Latest Medicaid update", change_secs(w0["top"], "since last week")[1::2], NADAC_SRC, [NADAC_NOTE, FLOOR]),
         ("price-jumps-this-year", f"Biggest price jumps of {ys[0]}", f"January 1 to {short(x['end'])}", change_secs(x["top"], f"January 1 to {long(x['end'])}")[0::2], NADAC_SRC, [NADAC_NOTE, FLOOR]),
         ("price-drops-this-year", f"Biggest price drops of {ys[0]}", f"January 1 to {short(x['end'])}", change_secs(x["top"], f"January 1 to {long(x['end'])}")[1::2], NADAC_SRC, [NADAC_NOTE, FLOOR]),
         ("most-expensive-per-pill", "Most expensive per pill", "Tablets and capsules", psec(hi), NADAC_SRC, ["What pharmacies pay for one tablet or capsule.", LEFT]),
         ("most-expensive-per-month", "Most expensive for 30 pills", "Tablets and capsules", [dict(s, cols=[pcol[0], pcol[2], pcol[1]] + pcol[3:], rows=[[r[0], M(f"<b>{r[2]}</b>"), M(re.sub("</?b>", "", str(r[1])))] + r[3:] for r in s["rows"]]) for s in psec(month)], NADAC_SRC, ["Pharmacy cost for 30 pills: the per-pill price times 30. Some medicines are not taken once a day.", LEFT]),
         ("cheapest-drugs", "Cheapest drugs", "Pennies per pill", [dict(s, p="Lowest-priced strength of each drug.") for s in reversed(psec(lo))], NADAC_SRC, ["The lowest pharmacy cost for one tablet or capsule."]),
         ("brand-generic-gap", "Biggest brand vs generic gap", "Same drug, two prices", [dict(id="pct", h="By percent", cols=gcol, rows=grow(g_pct)), dict(id="usd", h="By dollars per unit", cols=gcol, rows=grow(g_usd))], NADAC_SRC, [nl(g_pct[0][1]["brand"], g_pct[0][0]["slug"], True) + f" costs {more(g_pct[0][1]['price'], g_pct[0][1]['generic_price'])} more than its generic. Average pharmacy cost, not your price.", "Each brand next to the generic price Medicaid pairs with it.", "Ask your doctor or pharmacist if a generic is right for you."]),
         ("negotiated-discounts", "Biggest Medicare negotiated discounts", "List price vs negotiated price", [dict(id="all", h="Lowest compared with the earlier price", p="2028 prices are compared with Medicare's gross cost, earlier ones with the list price.", cols=[col("Drug"), col("Earlier price, 30 days"), col("Negotiated"), col("Lower by"), col("Starts")], rows=[[nls(n["drug"], n["drug_slug"]) + M(f"<small>{tyl(True, nl(n['ingredient'], n['drug_slug'], False))}</small>"), usd(n["list"], 0), usd(n["negotiated"]), M(f"<b>{n['pct']}%</b>"), str(n["year"])] for n in allneg])], NSRC, nintro),
         ("medicare-top-spending", "What Medicare spends the most on", f"Part D, {Y}", [dict(id="all", t="Most spending", h=f"Top 50 drugs by spending, {Y}", cols=MCOL, rows=med_rows(sp[:50], "spend")), dict(id="grew", t="Grew the most", h=f"Top 50 by growth in dollars, {Y - 1} to {Y}", p="How much more Medicare spent than the year before.", cols=[col("Drug"), col("More than the year before"), col(f"Spent in {Y - 1}"), col(f"Spent in {Y}"), col("Prescriptions")], rows=grew(pd)), dict(id="people", t="Per person", h=f"Top 50 by spending per person, {Y}", cols=MCOL, rows=med_rows(pp[:50], "per_person"))], MSRC, ["Medicare Part D spending before manufacturer rebates."]),
         ("most-prescribed-medicare", "Most prescribed in Medicare", f"Part D, {Y}", [dict(id="all", h=f"Top 50 drugs by prescriptions, {Y}", cols=MCOL, rows=med_rows(cl[:50], "claims"))], MSRC, ["Prescriptions filled in Medicare Part D, including refills."]),
         ("highest-cost-per-person", "Highest Medicare cost per person", f"Part D, {Y}", [dict(id="all", h=f"Top 50 drugs by spending per person, {Y}", cols=MCOL, rows=med_rows(pp[:50], "per_person"))], MSRC, ["Average Medicare Part D spending for each person who used the drug, before rebates."]),
         ("going-generic-soon", "Going generic soon", "Patents ending in 24 months", [dict(id="all", h="Next 50 dates", cols=[col("Brand"), col("Last listed date"), col("What ends"), col("Generic approved by FDA", "l wr")], rows=gg[:50])], GSRC, [PAT]),
         ("few-makers", "Generics with only 1 or 2 makers", "Fewest approved makers", [dict(id="all", h="One maker first, then two", p="Companies with an FDA-approved generic of that strength and form that is not discontinued.", cols=[col("Generic"), col("Makers"), col("Pharmacies pay"), col("Unit"), col("Change in a year")], rows=fewrow(few))], "Data: FDA Orange Book and Medicaid NADAC, week of " + long(WEEK) + ". Not affiliated with FDA or CMS.", ["With few companies making a drug, its price can move more."]),
         ("longest-shortages", "Longest drug shortages", "Still in shortage", [dict(id="all", h="Days since FDA first posted it", cols=scol, rows=srow(one_name[:50]))], SSRC, ["Drugs FDA still lists as currently in shortage. One line per name on FDA's list."]),
         ("most-recalls", "Most recall reports", "Last two years", [dict(id="all", h="Reports per drug", cols=[col("Drug"), col("Reports"), col("Class I"), col("Latest"), col("Companies")], rows=rc_rows)], RSRC, ["A recall usually covers specific lots. Check with your pharmacist whether your medicine is affected.", "FDA files one report per product, so a single recall can count more than once.", "Compounded pellets are not counted."])]
    # teaser cards: the first three of every list
    def chg(tp, w):
        es = sorted(tp["generic"][w] + tp["brand"][w], key=lambda e: -abs(e["pct"])); out = []
        for e in es[:3]:
            r = ROWS.get((e["drug"], e.get("row"))); n = (r["brand"] if e["brand"] and r and r["brand"] else dname(e["drug"])) if e["drug"] else e["desc"].title()
            out.append((nl(n, e["drug"], bool(e["brand"])), rlabel(r) if r else "", f"{'Up' if w == 'up' else 'Down'} {pc(e['pct'])}", "b" if e["brand"] else "g", ("+" if w == "up" else "\u2212") + pc(e["pct"])))
        return out, len(es)
    def drugs3(v, f, rev=False):
        v = sorted(v, key=lambda x: x[1]["price"], reverse=rev)
        return [(nl(product(d, r)[0], d["slug"], r["cls"] == "B"), rlabel(r), f(r["price"]), "b" if r["cls"] == "B" else "g") for d, r in v[:3]], len(v)
    med3 = lambda es, f: ([(nl(e["name"], e["drug"], brand_name(e)), "" if e["generic"].lower() == e["name"].lower() else nl(e["generic"], e["drug"], False), f(e), "navy") for e in es[:3]], len(es[:50]))
    three = {"price-jumps-this-week": chg(w0["top"], "up"), "price-drops-this-week": chg(w0["top"], "down"), "price-jumps-this-year": chg(x["top"], "up"), "price-drops-this-year": chg(x["top"], "down"),
             "most-expensive-per-pill": drugs3(hi["B"] + hi["G"], tiny, True), "most-expensive-per-month": drugs3(hi["B"] + hi["G"], lambda v: tiny(v * 30), True), "cheapest-drugs": drugs3(lo["B"] + lo["G"], unit_price),
             "brand-generic-gap": ([(nl(r["brand"], d["slug"], True), rlabel(r), more(r["price"], r["generic_price"]) + " more", "b") for d, r in g_pct[:3]], len(g_pct)),
             "negotiated-discounts": ([(nls(n["drug"], n["drug_slug"]), "", f"{n['pct']}% below {'list price' if n['basis'] == 'list price' else 'earlier cost'}", "b", f"{n['pct']}% below") for n in allneg[:3]], len(allneg)),
             "medicare-top-spending": med3(sp, lambda e: tiny(e["spend"][-1])), "most-prescribed-medicare": med3(cl, lambda e: tiny(e["claims"], False)), "highest-cost-per-person": med3(pp, lambda e: tiny(e["per_person"])),
             "going-generic-soon": ([(nl(nice(q), o["drug"], True), nl(o["drug_name"].lower(), o["drug"], False), short(d), "navy") for d, q, o in soon[:3]], len(gg[:50])),
             "few-makers": ([(nl(d["name"], d["slug"], False), rlabel(r), f"{r['makers']} maker{'' if r['makers'] == 1 else 's'}", "navy") for d, r in few[:3]], len(few)),
             "longest-shortages": ([(nl(s["name"], s["drug"], False), "", f"{days(s):,} days", "navy") for s in one_name[:3]], len(one_name[:50])),
             "most-recalls": ([(nl(dname(s) if s in PAGES else TITLES[s], s, False), "", f"{n} report{'' if n == 1 else 's'}", "navy") for s, n in rc.most_common(3)], len(rc_rows))}
    # one small chart per card
    k0 = min(range(len(GRID)), key=lambda i: abs((date.fromisoformat(GRID[i]) - date.fromisoformat(WEEK)).days + 365)); span = len(GRID) - 1 - k0
    trend_of = lambda tp, w, h=60, big_=False: trend(max(tp["generic"][w] + tp["brand"][w], key=lambda e: abs(e["pct"])), w, h, big_)

    def trend(e, w, h=60, big_=False):
        r = ROWS.get((e["drug"], e.get("row"))); up = w == "up"
        pts = [(i - k0, r["series"][i]) for i in range(k0, len(GRID)) if r["series"][i] is not None] if r and r["series"][-1] == e["new"] else []
        when = [GRID[k0 + i] for i, _ in pts]
        if len(pts) < 3 or (pts[-1][1] > pts[0][1]) != up:   # no year of prices for it: just before and after
            pts, when = [(0, e["old"]), (1, e["new"])], None
        a_, b_ = pts[0][1], pts[-1][1]; m_ = round((date.fromisoformat(when[-1]) - date.fromisoformat(when[0])).days / 30.4) if when else 0
        say = f"Price {'rose' if up else 'fell'} from {unit_price(a_)} to {unit_price(b_)}" + (f" over {m_} month{'' if m_ == 1 else 's'}" if when else " in this update")
        return e, r, minis.line(pts, span if when else 1, up, say, h, (lambda x0, x1, y0, y1, top: live(r["series"][k0:], k0, x0, x1, y0, y1, top, "#c4170f" if up else "#006238", big_)) if when else None, (((money2(a_), short(when[0])), (money2(b_), "Now")) if when else ((money2(a_), "Before"), (money2(b_), "Now"))) if big_ else None)
    CH["hero"](lambda e: (M(trend(e, "up", 190, True)[2]), M(trend(e, "up")[2])))
    def three_bars(vals, names, f, what):
        says = [f"{n}: {f(v)}" for n, v in zip(names, vals)]
        return minis.bars(vals, says, f"{what}. " + "; ".join(f"{i}. {s}" for i, s in enumerate(says, 1)))
    pill3 = lambda v, rev, f, what, k=1: three_bars([r["price"] * k for _, r in v], [product(d, r)[0] for d, r in v], f, what) if (v := sorted(v, key=lambda x: x[1]["price"], reverse=rev)[:3]) else ""
    med_bar = lambda es, val, f, what: three_bars([val(e) for e in es[:3]], [e["name"] for e in es[:3]], f, what)
    g0, n0, s0 = g_pct[0][1], allneg[0], one_name[0]; r0, rn = rc.most_common(1)[0]; yrs = days(s0) / 365.25
    ends = [(date.fromisoformat(d) - TODAY).days for d, _, _ in soon[:3]]; mon = next(m for m in (3, 6, 12, 24) if ends[-1] * 1.15 <= m * 30.44 or m == 24); lastd = TODAY + timedelta(days=round(mon * 30.44))
    cls_n = Counter(r["cls"] for r in REC_BY[r0]); base0 = "list price" if n0["basis"] == "list price" else "Medicare gross cost"
    MINI = {"price-jumps-this-week": trend_of(w0["top"], "up")[2], "price-drops-this-week": trend_of(w0["top"], "down")[2], "price-jumps-this-year": trend_of(x["top"], "up")[2], "price-drops-this-year": trend_of(x["top"], "down")[2],
            "most-expensive-per-pill": pill3(hi["B"] + hi["G"], True, usd, "Cost of one pill"), "most-expensive-per-month": pill3(hi["B"] + hi["G"], True, usd, "Cost of 30 pills", 30), "cheapest-drugs": pill3(lo["B"] + lo["G"], False, unit_price, "Cost of one pill"),
            "brand-generic-gap": minis.pair(g0["price"], g0["generic_price"], usd(g0["price"]), cents(g0["generic_price"]), minis.GOLD, minis.GREEN, f"{g0['brand']} costs pharmacies {unit_price(g0['price'])} per {per(g0)}, its generic {unit_price(g0['generic_price'])}"),
            "negotiated-discounts": minis.pair(n0["list"], n0["negotiated"], usd(n0["list"], 0), usd(n0["negotiated"], 0), minis.INK, minis.GREEN, f"{n0['drug']}, 30 days: {base0} {usd(n0['list'], 0)}, negotiated price {usd(n0['negotiated'], 0)}, {n0['pct']}% below {base0}"),
            "medicare-top-spending": med_bar(sp, lambda e: e["spend"][-1], big, "Medicare Part D spending"), "most-prescribed-medicare": med_bar(cl, lambda e: e["claims"], cnt, "Prescriptions"), "highest-cost-per-person": med_bar(pp, lambda e: e["per_person"], lambda v: usd(v, 0), "Spending per person"),
            "going-generic-soon": minis.timeline([(d_ / (mon * 30.44), short(t[0])) for d_, t in zip(ends, soon)], mon, f"{nice(soon[0][1])}: last listed date {long(soon[0][0])}. The line runs from today to {long(lastd.isoformat())}", lastd.strftime("%b %Y")),
            "few-makers": minis.dots([r["makers"] for _, r in few[:3]], "Makers with an FDA-approved generic. " + "; ".join(f"{i}. {d['name']}: {r['makers']}" for i, (d, r) in enumerate(few[:3], 1))),
            "longest-shortages": minis.years(yrs, f"{s0['name']} has been in shortage for {yrs:.1f} years"),
            "most-recalls": minis.chips([(c_, cls_n.get(c_, 0)) for c_ in ("Class I", "Class II", "Class III")], f"{dname(r0) if r0 in PAGES else TITLES[r0]}: " + ", ".join(f"{cls_n.get(c_, 0)} {c_}" for c_ in ("Class I", "Class II", "Class III")) + " recall reports")}
    # larger charts for a card that can end up alone in a row: the last of each group, here and on the home page
    lo3 = sorted(lo["B"] + lo["G"], key=lambda x: x[1]["price"])[:3]
    WIDE = {"cheapest-drugs": minis.rows([(product(d, r)[0], unit_price(r["price"]), r["price"] / lo3[-1][1]["price"]) for d, r in lo3], "Cost of one pill"),
            "negotiated-discounts": minis.rows([(n_["drug"], f"{usd(n_['negotiated'], 0)}, was {usd(n_['list'], 0)}", n_["negotiated"] / n_["list"]) for n_ in allneg[:3]], "Negotiated price as a share of the earlier price", minis.GREEN, track=True),
            "highest-cost-per-person": minis.rows([(e["name"], usd(e["per_person"], 0), e["per_person"] / pp[0]["per_person"]) for e in pp[:3]], "Spending per person"),
            "going-generic-soon": minis.rows([(nice(t_), short(d_), e_ / ends[-1] * .97) for (d_, t_, _), e_ in zip(soon, ends)], "Time from today to the last listed date", minis.INK, marker=True, track=True),
            "longest-shortages": minis.rows([(z["name"], f"{days(z) / 365.25:.1f} years", days(z) / days(one_name[0])) for z in one_name[:3]], "Years in shortage", minis.RED)}
    GROUPS = [("price", "Price", "changes", "What went up, what came down, and what a pill costs.", [r[0] for r in R[:7]]), ("gaps", "Gaps", "drugs", "The brand next to its generic, and the list price next to Medicare's price.", ["brand-generic-gap", "negotiated-discounts"]),
              ("medicare", "Medicare", "medicare", f"Part D, {Y}, before manufacturer rebates.", ["medicare-top-spending", "most-prescribed-medicare", "highest-cost-per-person"]), ("supply", "Supply", "shortages", "Hard to get, pulled back, made by few, or about to get cheaper copies.", ["longest-shortages", "most-recalls", "few-makers", "going-generic-soon"])]
    TONE = {"price-jumps-this-week": "up", "price-jumps-this-year": "up", "price-drops-this-week": "down", "price-drops-this-year": "down", "brand-generic-gap": "b", "negotiated-discounts": "down", "longest-shortages": "up", "most-recalls": "up", "few-makers": "g"}
    WHEN = {"price": f"Medicaid NADAC, {short(WEEK)}", "gaps": f"Medicaid NADAC, {short(WEEK)}", "medicare": f"CMS Medicare Part D, {Y}", "negotiated-discounts": f"CMS, file of {short(NEG['file_date'])}", "longest-shortages": f"FDA, {short(FDA['shortages_updated'])}",
            "brand-generic-gap": f"Average pharmacy cost, not your price. Medicaid NADAC, {short(WEEK)}", "most-recalls": f"FDA, {short(FDA['recalls_updated'])}", "few-makers": f"FDA Orange Book, {short(read_json(RAW / 'orangebook.json')['date'])}", "going-generic-soon": f"FDA Orange Book, {short(read_json(RAW / 'orangebook.json')['date'])}"}
    title = {r[0]: r[1] for r in R}; tcards = {}
    for gid, gname, icon, _, slugs in GROUPS:
        for s in slugs:
            it, n = three[s]; k = it[0][3]
            tcards[s] = dict(chart=M(MINI[s]), wide=M(WIDE.get(s, "")), slug=s, url=f"/rankings/{s}/", group=gname, icon=icon, title=title[s], tone=TONE.get(s) or ("n" if k == "navy" else k), mark="navy" if gid in ("medicare", "supply") else k, one=it[0], rest=[(i, x_[0] + (M(" ") + x_[1] if x_[1] and x_[0] in [z[0] for z in it[:i - 1]] else ""), x_[4] if len(x_) > 4 else x_[2]) for i, x_ in enumerate(it[1:], 2)], n=n, when=WHEN.get(s) or WHEN[gid])
    assert set(tcards) == {r[0] for r in R}
    tiles = [(f"/rankings/{s}/", h, sub) for s, h, sub, *_ in R]
    for s, h, sub, secs, src, intro in R:
        extra = {}
        if s == "brand-generic-gap":
            top6 = [x for x in g_pct if x[1]["pill"]][:15]; f_ = lambda d, r: dict(name=nl(r["brand"], d["slug"], True), gen=nl(d["name"], d["slug"], False), label=rlabel(r), pb=p30(r["price"]), pg=p30(r["generic_price"]), w=f"{r['generic_price'] / r['price'] * 96:.3f}", seal=seal_(r, " mid"), more=more(r["price"], r["generic_price"]), exact=exact_more(r["price"], r["generic_price"]))
            v15 = [f_(*x) for x in top6]; extra = dict(hero=[dict(kind="vs", rank=i + 1, h1="The biggest brand vs generic gaps", x=v15[i], next=v15[i + 1:i + 6], week=long(WEEK)) for i in range(10)])
        if s == "medicare-top-spending":
            extra = dict(hero=spend_hero(sp, pd))
        if s in ("cheapest-drugs", "most-expensive-per-pill"):
            up_ = s[0] == "m"; v6 = sorted((hi if up_ else lo)["B"] + (hi if up_ else lo)["G"], key=lambda x: x[1]["price"], reverse=up_)[:15]
            f_ = lambda d, r: dict(mark=r["cls"].lower(), name=nl(product(d, r)[0], d["slug"], r["cls"] == "B"), label=rlabel(r), one=M(f'<span title="Exactly {unit_price(r["price"])}">{money2(r["price"])}</span>'), m30=p30(r["price"]))
            head = lambda r: "One pill, one price" if up_ else "Less than a penny a pill" if round(r["price"] * 100, 1) < 1 else f"Less than {math.floor(round(r['price'] * 100, 1)) + 1} cents a pill"
            v15 = [f_(*x) for x in v6]; extra = dict(hero=[dict(kind="pill" if up_ else "penny", rank=i + 1, h1=head(v6[i][1]), one=v15[i], next=v15[i + 1:i + 6], week=long(WEEK)) for i in range(10)])
        if s == "price-jumps-this-week":
            t5 = sorted(w0["top"]["generic"]["up"] + w0["top"]["brand"]["up"], key=lambda e: -e["pct"])[:14]
            def gainer(e):
                r = ROWS.get((e["drug"], e.get("row"))); nm = (r["brand"] if e["brand"] and r and r["brand"] else dname(e["drug"])) if e["drug"] else e["desc"].title(); k = 30 if r and r["pill"] else 1
                ser = [(i - k0, r["series"][i]) for i in range(k0, len(GRID)) if r["series"][i] is not None] if r and r["series"][-1] == e["new"] else []
                ser = ser if len(ser) > 1 else [(0, e["old"]), (1, e["new"])]; lo_, hi_ = min(v for _, v in ser), max(v for _, v in ser); n_ = ser[-1][0] - ser[0][0]
                pts = " ".join(f"{(i - ser[0][0]) / n_ * 100:.1f},{26 - (v - lo_) / ((hi_ - lo_) or 1) * 22:.1f}" for i, v in ser)
                return dict(name=nl(nm, e["drug"], bool(e["brand"])), mark="b" if e["brand"] else "g", label=rlabel(r) if r else e["desc"].lower(), pct=pc(e["pct"]), a=money2(e["old"] * k), b=money2(e["new"] * k), per="30 pills" if k == 30 else "one " + ONE.get(e["unit"], "unit"), exact=f"Exactly {unit_price(e['old'])} \u2192 {unit_price(e['new'])} per {per(r) if r else ONE.get(e['unit'], 'unit')}",
                            spark=M(f'<svg class="gs" viewBox="0 0 100 30" preserveAspectRatio="none" aria-hidden="true"><polyline points="{pts}" fill="none" stroke="currentColor" stroke-width="2.5" vector-effect="non-scaling-stroke" stroke-linejoin="round"/></svg>'))
            white = lambda c: M(str(c).replace("var(--up)", "#fff").replace("#c4170f", "#ffffff").replace("var(--ink)", "#fff").replace("var(--line)", "#ffffff66").replace('opacity=".1"', 'opacity=".22"'))
            g15 = [gainer(e) for e in t5]; extra = dict(hero=[dict(kind="gain", rank=i + 1, h1=h if (TODAY - date.fromisoformat(main_w)).days < 7 else "Biggest price jumps, " + long(main_w), when="this week" if (TODAY - date.fromisoformat(main_w)).days < 7 else "in the last update", one=g15[i], rest=g15[i + 1:i + 5], chart=white(re.sub(r">\$([\d,.]+)</text>", lambda m: f">{money2(float(m[1].replace(',', '')))}</text>", str(trend(e, "up", 210, True)[2]))), small=white(trend(e, "up", 40)[2]), week=long(main_w)) for i, e in enumerate(t5[:10])])
        lister(f"/rankings/{s}/", f"{h}: drug price ranking", f"{h}. " + html.unescape(re.sub(r"<[^>]+>", "", str(intro[0]))), h, intro, secs, card=sub, crumb=("/rankings/", "All rankings"), source=src, **extra)
    def rspot(i, e):
        _, r, sc = trend(e, "up", 250, True); snm = (r["brand"] if e["brand"] and r and r["brand"] else dname(e["drug"])) if e["drug"] else e["desc"].title()
        return dict(rank=i, what="this week" if (TODAY - date.fromisoformat(main_w)).days < 7 else "jump, " + short(main_w), name=nl(snm, e["drug"], bool(e["brand"])), short=snm if len(snm) < 22 else "the drug", sub=rlabel(r) if r else e["desc"].lower(), mark="b" if e["brand"] else "g", dir="up",
                    value="Up " + pc(e["pct"]), old=money2(e["old"]), new=money2(e["new"]), exact=f"Exactly {unit_price(e['old'])} \u2192 {unit_price(e['new'])}", unit="for one " + ("pill" if r and r["pill"] else ONE.get(e["unit"], "unit")), url=to(snm, e["drug"], bool(e["brand"])), list="/rankings/price-jumps-this-week/", chart=M(sc))
    ten = sorted(w0["top"]["generic"]["up"] + w0["top"]["brand"]["up"], key=lambda e: -e["pct"])[:10]
    page("/rankings/", "rankings.html", "Drug price rankings: 16 lists", "Sixteen lists: biggest price jumps, most expensive pills, cheapest generics, Medicare spending, shortages and recalls.", dict(kind="list", name="Rankings", sub="Sixteen lists from public data", week=long(WEEK)), lead="Sixteen lists from government files. Average pharmacy cost, not your price.", **rotate("/rankings/", "rspot", [rspot(i, e) for i, e in enumerate(ten, 1)]), source=NADAC_SRC,
         groups=[dict(id=gid, h=gname, p=line, cards=[tcards[s] for s in slugs]) for gid, gname, _, line, slugs in GROUPS])

    # Medicare, Part B, states
    growth = sorted((e for e in pd if e["spend"][-2] and e["spend"][-1] >= 5e7 and e["spend"][-1] > e["spend"][-2]), key=lambda e: e["spend"][-2] - e["spend"][-1])[:50]
    grw = lambda es, y0: [[M(f'<span class="n">{i}</span>') + tl(e["name"], e["drug"], brand_name(e), med_label(e)), usd(e["spend"][-2], 0), usd(e["spend"][-1], 0), M(f"<b>+{usd(e['spend'][-1] - e['spend'][-2], 0)}</b>"), move((e["spend"][-1] - e["spend"][-2]) / e["spend"][-2] * 100)] for i, e in enumerate(es, 1)]
    tot = [sum(e["spend"][k] or 0 for e in MED["partd"]) for k in range(5)]
    pclaim = sorted((e for e in pd if e["per_claim"] and e["claims"] >= 1000), key=lambda e: -e["per_claim"])[:50]
    BY = MED["partb_year"]; pb = [e for e in MED["partb"] if e["spend"][-1]]
    clean = lambda s: re.sub(r"\s*\([A-Z]\d{4}\)", "", s).strip()
    mini = lambda v: M('<svg class="sp" viewBox="0 0 110 28" role="img" aria-label="{}">{}</svg>'.format(escape("; ".join(f"{BY - 4 + i}: {big(q) if q else 'no data'}" for i, q in enumerate(v))), "".join(f'<rect x="{i * 22 + 1}" y="{27 - (q or 0) / max(z or 0 for z in v) * 25:.1f}" width="18" height="{(q or 0) / max(z or 0 for z in v) * 25 + 1:.1f}" rx="2" fill="#2c4f86"/>' for i, q in enumerate(v))))
    bc = [col("Drug"), col(f"Spent in {BY}"), col("People"), col("Per person"), col("Five years", "l"), col(f"Since {BY - 1}")]
    brow = lambda es, k: [[M(f'<span class="n">{i}</span>') + tl(clean(e["name"]), e["drug"], None, (nl(clean(e["generic"]), e["drug"], False) + ", " if e["generic"] else M("")) + "code " + e["code"]), M(f"<b>{usd(e['spend'][-1], 0)}</b>") if k != "p" else usd(e["spend"][-1], 0), cnt(e["people"]), (M(f"<b>{usd(e['per_person'])}</b>") if k == "p" else usd(e["per_person"])) if e["per_person"] else "n/a", mini(e["spend"]), move((e["spend"][-1] - e["spend"][-2]) / e["spend"][-2] * 100) if e["spend"][-2] else "not listed then"] for i, e in enumerate(es, 1)]
    bg = sorted((e for e in pb if e["spend"][-2] and e["spend"][-1] >= 1e7 and e["spend"][-1] > e["spend"][-2]), key=lambda e: e["spend"][-2] - e["spend"][-1])[:50]
    lister("/doctor-office-drugs/", f"Medicare Part B drug spending {BY}: doctor-office drugs", f"Drugs given in doctors' offices and clinics: what Medicare Part B spent in {BY}, per person and over five years.", "Drugs given at the doctor's office", [f"Infusions, shots and many cancer drugs, billed to Medicare Part B in {BY}.", "Part B spending includes what Medicare paid plus the patient's share."],
           [dict(id="top", h="Top 100 by spending", cols=bc, rows=brow(sorted(pb, key=lambda e: -e["spend"][-1])[:100], "s")), dict(id="growth", h=f"Biggest growth since {BY - 1}", p="At least $10 million in spending, by dollars added.", cols=bc, rows=brow(bg, "s")), dict(id="person", h="Highest cost per person", cols=bc, rows=brow(sorted((e for e in pb if e["per_person"]), key=lambda e: -e["per_person"])[:50], "p"))],
           card=f"Medicare Part B, {BY}", source=f"Data: CMS Medicare Part B Spending by Drug, {BY}. Not affiliated with CMS.", jump=[("#top", "Top 100"), ("#growth", "Biggest growth"), ("#person", "Per person")])
    SY = ST["years"]; sts = sorted(ST["states"])
    trend = lambda v: M('<svg class="sp" viewBox="0 0 110 28" role="img" aria-label="{}">{}</svg>'.format(escape("; ".join(f"{SY[i]}: {big(q) if q else 'no data'}" for i, q in enumerate(v))), "".join(f'<rect x="{i * 22 + 1}" y="{27 - (q or 0) / max(z or 0 for z in v) * 25:.1f}" width="18" height="{(q or 0) / max(z or 0 for z in v) * 25 + 1:.1f}" rx="2" fill="#2c4f86"/>' for i, q in enumerate(v))))
    for s in sts:
        t = ST["states"][s]; sc = [col("Drug"), col(f"Spent in {SY[-1]}"), col("Prescriptions"), col("People"), col("Per person"), col("Five years", "l")]
        rw = lambda es, k: [[M(f'<span class="n">{i}</span>') + tl(e["name"], e["drug"], None, nl(e["generic"], e["drug"], False)), M(f"<b>{short_usd(e['cost'][-1])}</b>") if k == "c" else short_usd(e["cost"][-1]), M(f"<b>{cnt(e['claims'])}</b>") if k == "n" else cnt(e["claims"]), cnt(e["people"]) if e["people"] else "too few to show", (M(f"<b>{usd(e['cost'][-1] / e['people'])}</b>") if k == "p" else usd(e["cost"][-1] / e["people"])) if e["people"] else "n/a", trend(e["cost"])] for i, e in enumerate(es, 1)]
        the = "the " if s.startswith("District") else ""; each_ = lambda x: ST["states"][x]["total"][-1] / ST["states"][x]["enrolled"]; rank = 1 + sum(each_(x) > each_(s) for x in sts); dn = lambda e: nl(e["name"], e["drug"])
        up3 = lambda es, f, s_: [(dn(e), s_(f(e)), f"{f(e) / f(es[0]) * 100:.1f}") for e in es[:3]]; o1, o2, o3 = t["top"][0], t["most"][0], t["per_person"][0]; pp1 = lambda e: e["cost"][-1] / e["people"]
        slides = [dict(id="top", tab="Top 100", name=dn(o1), big=short_usd(o1["cost"][-1]), what=f"spent in {s.replace('District of Columbia', 'D.C.')}", bars=up3(t["top"], lambda e: e["cost"][-1], tiny)),
                  dict(id="most", tab="Most prescribed", name=dn(o2), big=M(f'<span title="{cnt(o2["claims"])}">{tiny(o2["claims"], False)}</span>'), what="prescriptions", bars=up3(t["most"], lambda e: e["claims"], lambda v: tiny(v, False))),
                  dict(id="person", tab="Per person", name=dn(o3), big=usd(pp1(o3), 0), what="per person", bars=up3(t["per_person"], pp1, lambda v: usd(v, 0)))]
        mh = dict(up=f"{'Up' if t['total'][-1] > t['total'][0] else 'Down'} {abs(t['total'][-1] / t['total'][0] - 1) * 100:.0f}% since {SY[0]}", year=SY[-1], bars=[dict(y=y, v=short_usd(v), h=f"{v / max(t['total']) * 100:.2f}") for y, v in zip(SY, t["total"])],
                  tiles=[(f"#{rank}", f"of {len(sts)} per person, {usd(each_(s), 0)} each", f"Medicare drug spending per Part D enrollee, rank among the 50 states and Washington, D.C."), (tiny(t["claims"][-1], False), "prescriptions", cnt(t["claims"][-1]))])
        lister(f"/state/{slugify(s)}/", f"What Medicare spends on drugs in {the}{s}", f"Medicare Part D spent {big(t['total'][-1])} on drugs prescribed in {the}{s} in {SY[-1]}. Top 100 drugs, most prescribed and cost per person.", f"{big(t['total'][-1])} on drugs in {s.replace("District of Columbia", "Washington, D.C")}.", [f"Medicare Part D, {SY[-1]}, by where the prescriber works, before manufacturer rebates."],
               [dict(id="top", h="Top 100 drugs by spending", cols=sc, rows=rw(t["top"], "c")), dict(id="most", h="Most prescribed", cols=sc, rows=rw(t["most"], "n")), dict(id="person", h="Highest cost per person", cols=sc, rows=rw(t["per_person"], "p"))],
               geo=dict(slug=slugify(s), w=outline[s][0], h=outline[s][1]), crumb=("/states/", "All states"), mh=mh, slides=slides,
               jump=[("#top", "Top 100"), ("#most", "Most prescribed"), ("#person", "Per person")], source=f"Data: CMS Medicare Part D Prescribers by Geography and Drug, {SY[-1]}. Drugs with very few prescriptions are left out by CMS. Not affiliated with CMS.")
    so = sorted(sts, key=lambda s: -ST["states"][s]["total"][-1])
    USMAP = state_map(upath, uspot)
    lister("/states/", "Medicare drug spending by state", f"Medicare Part D drug spending in every state, {SY[-1]}.", "Medicare drug spending by state", [f"Medicare Part D, {SY[-1]}, before manufacturer rebates. The 50 states and Washington, D.C."], usmap=USMAP, secs=
           [dict(id="all", h="Every state", cols=[col("State"), col("Spent"), col("Prescriptions"), col("Per person"), col("Per prescription"), col("Five years", "l")], rows=[[a(f"/state/{slugify(s)}/", s), M(f"<b>{short_usd(ST['states'][s]['total'][-1])}</b>"), cnt(ST["states"][s]["claims"][-1]), usd(ST["states"][s]["total"][-1] / ST["states"][s]["enrolled"], 0), usd(ST["states"][s]["total"][-1] / ST["states"][s]["claims"][-1]), trend(ST["states"][s]["total"])] for s in so])], source=f"Data: CMS Medicare Part D Prescribers by Geography and Drug, {SY[-1]}. Not affiliated with CMS.")

    # /medicare-spending/: five tabs, one table at a time. Every cell carries its exact number, big money is shortened
    c_ = lambda v, s, t="": dict(v=v, s="" if s is None else s, t=t)
    mon = lambda v, main=False: c_("n/a", None) if not v else c_(M(f"<b>{tiny(v)}</b>") if main else tiny(v), round(v, 4), usd(v, 0 if v >= 1e6 else 2) if v >= 1000 else "")
    num = lambda v: c_(cnt(v), v)
    drg = lambda i, name, link: c_(M(f'<span class="n">{i}</span>') + link, name.lower())
    def mtab(es, by):
        return [[drg(i, e["name"], tl(e["name"], e["drug"], brand_name(e), med_label(e))), mon(e["spend"][-1], by == 1), num(e["claims"]), num(e["people"]), mon(e["per_person"]), mon(e["per_claim"], by == 5)] for i, e in enumerate(es, 1)]
    def pct_(new, old):
        return c_(move((new - old) / old * 100), round((new - old) / old * 100, 4)) if old else c_("not listed then", None)
    mc = [x["t"] for x in MCOL]; pbt = sorted(pb, key=lambda e: -e["spend"][-1])[:100]; S_ = ST["states"]
    # the hero's five slides, one an hour: the first row of each tab
    yrs3 = lambda e, ys_: [(str(y), tiny(v), f"{v / max(e['spend'][-3:]) * 100:.1f}") for y, v in zip(ys_[-3:], e["spend"][-3:]) if v]
    top3 = lambda es, f, n_, s_: [(n_(e), s_(f(e)), f"{f(e) / f(es[0]) * 100:.1f}") for e in es[:3]]
    g0_, r0_, o0_ = growth[0], pclaim[0], pbt[0]; pp_ = sorted(so, key=lambda s: -S_[s]["total"][-1] / S_[s]["enrolled"]); each_ = lambda s: S_[s]["total"][-1] / S_[s]["enrolled"]; dn = lambda e: nl(e["name"], e["drug"], brand_name(e))
    slides = [dict(id="t100", tab="Top 100", name=dn(sp[0]), big=short_usd(sp[0]["spend"][-1]), what=f"spent in {Y}", bars=yrs3(sp[0], MED["years"])),
              dict(id="growth", tab="Biggest growth", name=dn(g0_), big=f"Up {pc((g0_['spend'][-1] / g0_['spend'][-2] - 1) * 100)}", what=f"in a year, {tiny(g0_['spend'][-2])} to {tiny(g0_['spend'][-1])}", bars=yrs3(g0_, MED["years"])),
              dict(id="rx", tab="Per prescription", name=dn(r0_), big=usd(r0_["per_claim"], 0), what="per prescription", bars=top3(pclaim, lambda e: e["per_claim"], dn, lambda v: usd(v, 0))),
              dict(id="bystate", tab="By state", name=a(f"/state/{slugify(pp_[0])}/", pp_[0]), big=usd(each_(pp_[0]), 0), what=M('per person<span class="xs">, counted where the prescriber works</span>'), bars=top3(pp_, each_, lambda s: a(f"/state/{slugify(s)}/", s), lambda v: usd(v, 0))),
              dict(id="office", tab="Doctor-office drugs", name=tl(clean(o0_["name"]), o0_["drug"], None), big=short_usd(o0_["spend"][-1]), what=f"spent in {BY}, Part B", bars=top3(pbt, lambda e: e["spend"][-1], lambda e: tl(clean(e["name"]), e["drug"], None), tiny))]
    page("/medicare-spending/", "medicare.html", f"Medicare drug spending {Y}: top 100 drugs", f"The 100 drugs Medicare Part D spent the most on in {Y}, the fastest growing, and the cost per prescription.",
         dict(kind="list", name="What Medicare spends on drugs", sub=f"{big(tot[-1])} in {Y}, before rebates", week=long(WEEK)), h1=f"{big(tot[-1])} on drugs in one year.", mh=dict(up=f"{'Up' if tot[-1] > tot[0] else 'Down'} {abs(tot[-1] / tot[0] - 1) * 100:.0f}% since {MED['years'][0]}", year=Y, bars=[dict(y=y, v=short_usd(v), h=f"{v / max(tot) * 100:.2f}") for y, v in zip(MED["years"], tot)],
                 tiles=[(f"{claims_ / 1e9:.1f} billion" if (claims_ := sum(e["claims"] or 0 for e in pd)) >= 1e9 else cnt(claims_), "prescriptions", cnt(claims_)), (cnt(len(pd)), "drug names", "")]),
         **rotate("/medicare-spending/", "medslide", slides), source=MSRC + f" Doctor-office drugs: Part B, {BY}. States: Part D Prescribers by Geography and Drug, {SY[-1]}.",
         tabs=[dict(id="t100", t="Top 100", h="Top 100 by spending", p=f"Part D, {Y}.", by=1, cols=mc, rows=mtab(sp[:100], 1)),
               dict(id="growth", t="Biggest growth", h=f"Biggest growth, {Y - 1} to {Y}", p="Drugs with at least $50 million in spending, by dollars added.", by=3, cols=["Drug", f"{Y - 1}", f"{Y}", "Added", "Change"],
                    rows=[[drg(i, e["name"], tl(e["name"], e["drug"], brand_name(e), med_label(e))), mon(e["spend"][-2]), mon(e["spend"][-1]), c_(M(f"<b>+{tiny(e['spend'][-1] - e['spend'][-2])}</b>"), round(e["spend"][-1] - e["spend"][-2], 2), "+" + usd(e["spend"][-1] - e["spend"][-2], 0)), pct_(e["spend"][-1], e["spend"][-2])] for i, e in enumerate(growth, 1)]),
               dict(id="rx", t="Per prescription", h="Highest cost per prescription", p="Drugs with at least 1,000 prescriptions.", by=5, cols=mc, rows=mtab(pclaim, 5)),
               dict(id="bystate", t="By state", h=f"Spending by state, {SY[-1]}", p="Counted where the prescriber works.", url="/states/", by=1, cols=["State", "Spent", "Prescriptions", "Per person", "Per prescription", f"Since {SY[-2]}"],
                    rows=[[drg(i, s, a(f"/state/{slugify(s)}/", s)), mon(S_[s]["total"][-1], True), num(S_[s]["claims"][-1]), mon(S_[s]["total"][-1] / S_[s]["enrolled"]), mon(S_[s]["total"][-1] / S_[s]["claims"][-1]), pct_(S_[s]["total"][-1], S_[s]["total"][-2])] for i, s in enumerate(so, 1)]),
               dict(id="office", t="Doctor-office drugs", h="Drugs given at the doctor's office", p=f"Top 100 by spending, Medicare Part B, {BY}.", url="/doctor-office-drugs/", by=1, cols=["Drug", f"Spent in {BY}", "People", "Per person", f"Since {BY - 1}"],
                    rows=[[drg(i, clean(e["name"]), tl(clean(e["name"]), e["drug"], None, (nl(clean(e["generic"]), e["drug"], False) + ", " if e["generic"] else M("")) + "code " + e["code"])), mon(e["spend"][-1], True), num(e["people"]), mon(e["per_person"]), pct_(e["spend"][-1], e["spend"][-2])] for i, e in enumerate(pbt, 1)])])

    # FDA lists
    disc = sorted(sorted(merged("To Be Discontinued"), key=lambda s: s["name"].lower()), key=lambda s: s["since"], reverse=True); res = merged("Resolved")
    def lasting(s):
        """Whole years, "almost" in the last month before the next one: a day short of 15 years is not 15 years."""
        a_ = date.fromisoformat(s["since"]); y = TODAY.year - a_.year - ((TODAY.month, TODAY.day) < (a_.month, a_.day)); k = TODAY + timedelta(days=31); near = k.year - a_.year - ((k.month, k.day) < (a_.month, a_.day)) > y
        return ("almost " if near else "") + f"{y + near} years"
    s0_ = one_name[0]; sname = lambda s: nl(dname(s["drug"]) if s["drug"] in PAGES else re.sub(" Injection$", "", s["name"]), s["drug"], False)
    top10 = one_name[:10]; five_ = [(sname(s), f"{days(s) / 365.25:.1f} years", f"{days(s) / days(s0_) * 100:.1f}") for s in one_name[:5]]
    shero = [dict(kind="short", rank=i, h1="Some medicines have been short for years." if days(top10[-1]) > 730 else "Medicines that are hard to get.", name=sname(s), value=lasting(s) + " and counting", full=s["name"], since=long(s["since"]),
                  bars=five_, counts=[(len(cur), "in shortage now"), (len(disc), "to be discontinued"), (len(res), "resolved")], when=long(FDA["shortages_updated"])) for i, s in enumerate(top10, 1)]
    SV = "One line per name on FDA's list. \u201cVersions\u201d are different mixes or ingredients under the same name."
    SL = M('This is FDA\'s own status. <a href="https://dps.fda.gov/drugshortages">Check it at FDA</a>.')
    lister("/shortages/", "Current drug shortages (FDA list)", f"{len(cur)} drugs FDA lists as currently in shortage, with dates and reasons.", "Drug shortages", [f"FDA's list as of {long(FDA['shortages_updated'])}.", SL],
           [dict(id="cur", h=f"{len(cur)} medicines in shortage now", p=SV, cols=scol, rows=srow(sorted(cur, key=lambda s: s["name"].lower()))), dict(id="disc", h="To be discontinued", p="A company told FDA it will stop making a version. Other versions may still be sold.", cols=scol, rows=srow(disc)), dict(id="long", h="Longest shortages", p="Counted from the day FDA first posted it.", cols=scol, rows=srow(one_name)), dict(id="res", h="Resolved", cols=scol, rows=srow(res))],
           card=f"{len(cur)} currently in shortage", source=SSRC, hero=shero, jump=[("#cur", "In shortage"), ("#disc", "To be discontinued"), ("#long", "Longest"), ("#res", "Resolved")])
    RC = FDA["recalls"]; ones = [r for r in RC if r["cls"] == "Class I"]; new3 = []
    for r in ones:   # one company's recall of several packages is one card
        if len(new3) < 12 and (r["event"], r["drug"]) not in {(x["event"], x["drug"]) for x in new3}:
            new3.append(r)
    rtab = lambda id_, t_, rs, n, p: (lambda x: dict(id=id_, t=t_, h=f"Latest {n} of {len(rs):,} reports" if len(rs) > n else f"All {len(rs):,} reports", p=p, cols=x["cols"], rows=x["rows"]))(recall_table(rs, n, True))
    rcards_ = [dict(name=nl(dname(r["drug"]), r["drug"], False) if r["drug"] in PAGES else re.split(r"[,(]", r["product"])[0].strip(), firm=r["firm"], why=plain_reason(r["reason"]), fda=r["reason"], date=f"{date.fromisoformat(r['date']):%b} {int(r['date'][8:])}, {r['date'][:4]}", event=r["event"], number=r["number"]) for r in new3]
    rhero = [dict(kind="recall", rank=i + 1, h1="The most serious recalls, newest first.", n=len(ones), when=long(FDA["recalls_updated"]), cards=rcards_[i:i + 3]) for i in range(min(10, len(rcards_) - 2))]
    lister("/recalls/", "Drug recalls (FDA reports)", "The latest FDA drug recall reports with class, company and reason.", "Drug recalls", [],
           [rtab("all", "All", RC, 300, "FDA enforcement reports of the last two years, newest first. One report per product, so one recall can fill several rows."), rtab("class1", "Class I", ones, 300, "FDA's most serious class: it could cause serious harm or death."),
            rtab("class2", "Class II", [r for r in RC if r["cls"] == "Class II"], 300, "It may cause a temporary or reversible problem, or serious harm is unlikely."), rtab("class3", "Class III", [r for r in RC if r["cls"] == "Class III"], 300, "It is not likely to cause harm.")],
           card="Latest FDA recall reports", source=RSRC, hero=rhero)

    # topics
    top = defaultdict(list)
    for t in csv.DictReader(open(LOOKUP / "topics.csv")):
        top[t["topic"]].append(t["ingredient"])

    def insulin_hero(best):
        """One screen: the biggest drop in a year with its line, Medicare's $35 cap, the cheapest vial and the cheapest pens."""
        ch = [((r["price"] - r["year_ago"]) / r["year_ago"] * 100, d, r, l) for d, r, z, n, l in best if r["year_ago"]]
        ch.sort(key=lambda t: t[0]); fell = ch[0][0] <= -25 and sum(c[0] < 0 for c in ch) > sum(c[0] > 0 for c in ch)
        def line(r, h):
            k0 = next(i for i, v in enumerate(r["series"]) if v is not None); pts = [(i - k0, v) for i, v in enumerate(r["series"]) if v is not None]
            ends = ((unit_cents(pts[0][1]), short(GRID[k0])), (unit_cents(pts[-1][1]), "Now")) if h > 100 else None
            return M(minis.line(pts, len(GRID) - 1 - k0, False, f"Price went from {unit_price(pts[0][1])} on {long(GRID[k0])} to {unit_price(pts[-1][1])} now", h, lambda x0, x1, y0, y1, top: live(r["series"][k0:], k0, x0, x1, y0, y1, top, "#006238", h > 100), ends)), GRID[k0][:4]
        unit_cents = lambda v: usd(v)
        def cheapest(kind):   # 100 units/mL only, so the prices compare like with like
            d, r, z, n, l = min((x for x in best if x[2] and x[1]["unit"] == "ML" and re.match(r"100 units/mL injection", x[4]) and re.search(kind, x[4] + " " + x[1]["desc"], re.I)), key=lambda x: x[1]["price"])
            b = r["cls"] == "B"
            return dict(mark="b" if b else "g", name=nl(n, d["slug"], b), price=usd(r["price"] * z[0]), size=z[2], per=f"{usd(r['price'])} per mL", exact=unit_price(r["price"]))
        seen, out = set(), []; vial, pen = cheapest("vial"), cheapest(r"\bpen\b|kwikpen|solostar")
        for p, d, r, l in ch:
            if p >= 0 or len(out) == 10:
                break
            if (nm := product(d, r)[0]) in seen:   # one line per insulin, its biggest drop
                continue
            seen.add(nm); big_, since = line(r, 190); out.append(dict(kind="insulin", rank=len(out) + 1, h1="Insulin got cheaper." if fell else "What insulin costs pharmacies.", name=nl(product(d, r)[0], d["slug"], r["cls"] == "B"), value="down " + pc(p) if p < 0 else "up " + pc(p), up=p >= 0, mark="b" if r["cls"] == "B" else "g", label=l,
                    a=usd(r["year_ago"]), b=usd(r["price"]), exact=f"Exactly {unit_price(r['year_ago'])} \u2192 {unit_price(r['price'])} per {per(r)}", unit="per " + per(r), chart=big_, small=line(r, 44)[0], since="since 2013" if since == "2013" else f"on Medicaid's list since {since}",
                    vial=vial, pen=pen, week=long(WEEK)))
        return out

    def inhaler_hero(best, ms):
        """One screen: the inhaler Medicare spends the most on, the top five, and Anoro Ellipta next to its generic."""
        pair_ = max((x for x in best if x[1]["cls"] == "B" and x[1]["generic_price"] and x[2] and x[1]["unit"] == "EA"), key=lambda x: (x[1]["brand"] == "Anoro Ellipta", x[1]["price"])); d, r, z, n, l = pair_
        k = lambda v: usd(v * z[0])
        return [dict(kind="inhaler", rank=i + 1, h1=f"Medicare spent {big(e['spend'][-1])} on one inhaler.", name=nl(e["name"], e["drug"], True), total=big(e["spend"][-1]), exact=usd(e["spend"][-1], 0), claims=tiny(e["claims"], False), year=Y,
                    bars=[(nl(x["name"], x["drug"], brand_name(x)), big(x["spend"][-1]), f"{x['spend'][-1] / e['spend'][-1] * 100:.1f}") for x in ms[i:i + 5]],
                    brand=nl(r["brand"], d["slug"], True), pb=k(r["price"]), pg=k(r["generic_price"]), eb=unit_price(r["price"]), eg=unit_price(r["generic_price"]), gen=nl(d["name"], d["slug"], False), more=moreh(r["price"], r["generic_price"]), size=z[2], blisters=f"{z[0]:g}", week=long(WEEK)) for i, e in enumerate(ms[:10])]

    def topic(path, h1, keys, ok, intro, facts, name):
        rs = [(d, r) for d, r in ALLROWS if ok(r) and any(i == k or i.startswith(k + " ") for i in d["ingredients"] for k in keys)]
        rs.sort(key=lambda t: (t[0]["name"], t[1]["cls"] == "B", t[1]["price"]))
        c = [col("Product"), col("Strength and form", "l"), col("Pharmacies pay, per unit"), col("Per package"), col("Change in a year"), col("Since 2013", "l"), col("Name in Medicaid's file", "l")]
        body, best = [], []
        for d, r in rs:
            z = packs(r); n, l = product(d, r)
            if z and r["unit"] == "EA" and r["price"] > 20 and z[1] in ("powder", "inhalant", "aerosol"):
                z = None   # FDA counts doses, but this price is for the whole inhaler (Asmanex costs more with more doses), so never multiply
            body.append([tl(n if r["cls"] == "B" else d["name"], d["slug"], r["cls"] == "B", (ty("b") if r["cls"] == "B" else ty("g", "Generic or unbranded"))), l, M(f"<b>{unit_price(r['price'])}</b><small>per {per(r)}</small>"), M(f"{usd(r['price'] * z[0])}<small>{escape(z[2])}</small>") if z else "size not clear in FDA's file",
                         move((r["price"] - r["year_ago"]) / r["year_ago"] * 100) if r["year_ago"] else "not listed then", spark(r["series"], r["cls"]), r["desc"]])
            best.append((d, r, z, n, l))
        hero = insulin_hero(best) if path == "/insulin/" else None
        ds = {d["slug"] for d, _ in rs}
        ms = sorted((e for e in pd if e["drug"] in ds), key=lambda e: -e["spend"][-1])
        if path == "/inhalers/":
            ms = [e for e in ms if not re.search(r"nasal|nose|flonase|cream|ointment|rhinocort", e["name"], re.I)]
        sh = [s for s in FDA["shortages"] if s["drug"] in ds and s["status"] != "Resolved"]
        if path == "/inhalers/":
            hero = inhaler_hero(best, ms)
        lister(path, f"{h1} prices: what pharmacies pay, side by side", f"Every {name} in Medicaid's price file side by side: what pharmacies pay per unit and per package, brand and generic.", h1, intro,
               [dict(id="all", h=f"{len(rs)} products side by side", p="Package price is the per-unit price times the package size in FDA's directory.", cols=c, rows=body), dict(id="medicare", h=f"What Medicare Part D spent, {Y}", p="Before manufacturer rebates. Names cover every form Medicare lists under them.", cols=MCOL, rows=med_rows(ms[:40], "spend")), dict(id="short", h="FDA shortage list", p="FDA's own status and dates.", cols=[scol[0], col("Status", "l")] + scol[1:], rows=[[r_[0], STATUS[s_["status"]]] + r_[1:] for r_, s_ in zip(srow(sh), sh)])],
               card="Every product side by side", key=facts, hero=hero, jump=[("#all", "Prices"), ("#medicare", "Medicare spending"), ("#short", "Shortages")])
    # going generic: hero, a timeline by month, and the table
    flat = lambda s: re.sub(r"[^a-z0-9]", "", re.sub(r"\(.*?\)", "", s).lower()); by_brand, spent = defaultdict(list), {}
    for d, r in ALLROWS:
        if r["cls"] == "B" and r["brand"]:
            by_brand[flat(r["brand"])].append(r)
    for part, es in (("Part B", MED["partb"]), ("Part D", MED["partd"])):
        for e in es:
            if e["spend"][-1] and e["spend"][-1] > spent.get(flat(e["name"]), (0,))[0]:
                spent[flat(e["name"])] = (e["spend"][-1], part)
    tl_ = []
    for e, q, o in soon:
        r = feature(by_brand[flat(q)]) if by_brand.get(flat(q)) else None; z = packs(r) if r and not r["pill"] else None
        if z and r["form"] in ("inhaler", "aerosol", "inhalation powder"):   # the normal pack, not the small one for hospitals
            r, z = max(((x, packs(x)) for x in by_brand[flat(q)] if x["label"] == r["label"] and packs(x)), key=lambda x: x[1][0])
        k = next((spent[flat(x)] for x in (q, re.sub(r"\s+kit$|\s*\d+%$", "", q, flags=re.I), q + " ER") if flat(x) in spent), None); gk = spent.get(flat(o["drug_name"]))
        if k and k[1] == "Part D" and gk and gk[1] == "Part B" and gk[0] > k[0]:   # most of it is filed under the ingredient's name in Part B: no amount is better than a misleading one
            k = None
        price = (usd(r["price"] * 30), "30 pills") if r and r["pill"] else (usd(r["price"] * z[0]), z[2]) if z else (money2(r["price"]), "each" if per(r) == "each" else "per " + per(r)) if r else None
        tl_.append(dict(name=nl(nice(q), o["drug"], True), gen=nl(o["drug_name"].lower(), o["drug"], False), iso=e, date=long(e), end=o["end"][1], price=price, exact=f"Exactly {unit_price(r['price'])} per {per(r)}, {rlabel(r)}" if r else "", med=tiny(k[0]) if k else None, medx=f"{usd(k[0], 0)}, Medicare {k[1]}, {Y if k[1] == 'Part D' else BY}, before rebates" if k else "", n=o["generics"], left=(date.fromisoformat(e) - TODAY).days))
    months = [dict(m=date.fromisoformat(k + "-01").strftime("%B %Y"), rows=list(v)) for k, v in __import__("itertools").groupby(tl_, key=lambda x: x["iso"][:7])]
    g10 = [x for x in tl_ if x["price"]][:10]; before = tl_[:tl_.index(g10[0])]
    lister("/going-generic/", "Drugs going generic soon: patent dates", f"{len(gg)} brands whose last listed patent or exclusivity ends in the next 24 months.", "Going generic soon", [],
           [dict(id="time", h=f"{len(gg)} brands, month by month", p=f"Last listed patent or exclusivity ends by {long(lim)}, and no generic is in Medicaid's price file yet.", months=months), dict(id="all", h="By date", p=PAT, cols=[col("Brand"), col("Last listed date"), col("What ends"), col("Generic approved by FDA", "l wr")], rows=gg)],
           card="Patents and exclusivity ending within 24 months", source=GSRC, jump=[("#time", "Timeline"), ("#all", "Table")], hero=[dict(kind="gg", rank=i, h1="Going generic soon", x=x, before=M(", ").join(b_["name"] + f" ({short(b_['iso'])})" for b_ in before) if i == 1 else "", pat=PAT, week=long(WEEK)) for i, x in enumerate(g10, 1)])
    topic("/insulin/", "Insulin", top["insulin"], lambda r: True, ["Every insulin in Medicaid's price file, brand and unbranded, vial and pen.", M('With Medicare drug coverage, a one-month supply of each covered insulin is no more than $35, with no deductible. <a href="https://www.medicare.gov/coverage/insulin" style="color:inherit;text-decoration:underline">Medicare.gov explains it</a>.'), NOT_YOURS], None, "insulin")
    topic("/inhalers/", "Inhalers", top["inhalers"], lambda r: r["form"] in ("inhaler", "inhalation solution"), ["Inhalers and nebulizer solutions, brand and generic.", NOT_YOURS], None, "inhaler")

    # A-Z
    letters, combo = defaultdict(list), []
    for s in PAGES:
        n = dname(s); w_ = re.sub(r"^\W+", "", n); r = feature(DRUGS[s]["rows"]) if s in DRUGS else None
        many = len(DRUGS[s]["ingredients"]) if s in DRUGS else int(m_[1]) + 3 if (m_ := re.search(r"and (\d+) more ingredients$", n)) else len(re.split(r", | and ", n))
        (combo if many > 3 else letters[w_[0].lower() if w_[0].isalpha() else "0"]).append((durl(s), ingr(n), M(f"{exactly(r['price'])} per {per(r)}") if r else "Medicare data"))
    az = sorted(letters); groups = [(l, "0-9" if l == "0" else l.upper(), letters[l]) for l in az]
    for _, _, v in groups + [("", "", combo)]:
        v.sort(key=lambda t: re.sub(r"^\W+", "", words(str(t[1]))).lower())
    lead_ = f"{len(PAGES):,} drugs. The price shown is what pharmacies pay for the most common strength."
    VIT = "Vitamins and combination products"
    for u, l, h, v in [("/drugs/", "a", "A", letters["a"])] + [(f"/drugs/{l}/", l, h, v) for l, h, v in groups] + [("/drugs/combinations/", "combinations", VIT, combo)]:
        kind = VIT if l == "combinations" else f"Drugs starting with {h if l != '0' else 'a number'}"
        page(u, "az.html", "Every drug A to Z" if u == "/drugs/" else f"{kind}: what pharmacies pay", f"All {len(PAGES):,} drugs with pharmacy costs or Medicare spending, A to Z." if u == "/drugs/" else f"{kind}: {len(v)} drugs with the average price pharmacies pay.",
             h1="Every drug, A to Z" if u == "/drugs/" else kind, lead=lead_, groups=groups, combo=len(combo), brands=False, cur=l, head=h, names=v, week=long(WEEK))
    # brands A to Z: price for 30, how much more than the generic, and a small versus card on top
    bl, gaps = defaultdict(list), []
    for b in BRANDS.values():
        d = DRUGS[b["drug"]]; paired = [r for r in b["rows"] if r["generic_price"]]; r = max(paired or b["rows"], key=lambda r: (r["pill"], len(r["ndcs"]))); o = ob_entry(b["rows"]); g = r["generic_price"]
        say = M("costs ") + moreh(r["price"], g, " than the generic") if g and g < r["price"] else "Generic costs the same or more" if g else "Generic sold, no paired price" if any(x["cls"] == "G" for x in d["rows"]) else "Generic approved, no price yet" if o and o["generics"] else "No generic yet"
        w_ = re.sub(r"^\W+", "", b["name"]); bl[w_[0].lower() if w_[0].isalpha() else "0"].append(dict(name=a(f"/brand/{b['slug']}/", b["name"]), gen=ingr(d["name"], nl(d["name"], b["drug"], False)), price=M(f'<span title="Exactly {unit_price(r["price"])} per {per(r)}">{usd(r["price"] * 30) if r["pill"] else money2(r["price"])}</span>'), unit="for 30 pills" if r["pill"] else "each" if per(r) == "each" else f"per {per(r)}", say=say, none=say == "No generic yet"))
        if r["pill"] and g and g < r["price"]:
            gaps.append((r["price"] / g, b["name"], d, r))
    for v in bl.values():
        v.sort(key=lambda x: re.sub(r"^\W+", "", words(str(x["name"]))).lower())
    gaps.sort(key=lambda x: -x[0]); bz = sorted(bl); bgroups = [(l, "0-9" if l == "0" else l.upper(), bl[l]) for l in bz]
    bslides = [dict(rank=i, name=nl(n, d["slug"], True), gen=nl(d["name"], d["slug"], False), label=rlabel(r), pb=usd(r["price"] * 30), pg=usd(r["generic_price"] * 30), more=more(r["price"], r["generic_price"]), exact=exact_more(r["price"], r["generic_price"])) for i, (_, n, d, r) in enumerate(gaps[:10], 1)]
    for u, l, h, v in [("/brands/", bz[0] if "a" not in bl else "a", "A", bl["a"])] + [(f"/brands/{l}/", l, h, v) for l, h, v in bgroups]:
        kind = f"Brands starting with {h if l != '0' else 'a number'}"
        page(u, "az.html", "Brand-name drugs A to Z" if u == "/brands/" else f"{kind}: price next to the generic", f"All {len(BRANDS):,} brands with a pharmacy cost, next to their generics." if u == "/brands/" else f"{kind}: {len(v)} brands, what pharmacies pay, and how much more than the generic.",
             h1="Every brand, A to Z" if u == "/brands/" else kind, lead=f"{len(BRANDS):,} brands. Prices are what pharmacies pay.", groups=bgroups, combo=0, cur=l, head=h, names=v, week=long(WEEK), brands=True, **(rotate(u, "minivs", bslides) if u == "/brands/" else {}))
    page("/cabinet/", "cabinet.html", "My medicine cabinet", "Add your medicines and see what pharmacies pay for all of them per month. Runs only in your browser.", h1="My medicine cabinet", lead="What pharmacies pay each month for all your medicines, next to the brand versions.")
    page("/privacy/", "privacy.html", "Privacy in plain words", "We count page visits with Google Analytics 4, which sets cookies. What you search, price check or keep in your cabinet is never sent to it.")
    page("/contact/", "prose.html", "Contact", "Who to ask about a medicine, a price, a side effect or a mistake.", h1="Contact", lead="MedicineCosts shows public price data. It cannot answer questions about your own medicines.", body=M((ROOT / "templates/contact.html").read_text()))
    page("/404.html", "prose.html", "Page not found", "That page does not exist.", index=False, h1="That page is not here", lead="Try the drug's generic name.", az=az, cur=None, names=[], body="")

    # home
    def mv(es, brand):
        out = []
        for e in es[:3]:
            r = ROWS.get((e["drug"], e.get("row"))); up = e["pct"] > 0
            o, w = usd(e["old"]), usd(e["new"])
            if o == w:   # too close to show in cents
                o, w = unit_price(e["old"]), unit_price(e["new"])
            nm = (r["brand"] if e["brand"] and r and r["brand"] else dname(e["drug"])) if e["drug"] else e["desc"].title()
            out.append(dict(url=to(nm, e["drug"], bool(e["brand"])), name=nm, brand=brand, dir="up" if up else "down",
                            tag=("Up " if up else "Down ") + pc(e["pct"]), sub=rlabel(r) if r else e["desc"].lower(), old=o, new=w, unit="pill" if r and r["pill"] else ONE.get(e["unit"], "unit")))
        return out
    top = w0["top"]
    moves = [(c, ar, wd, cnt(w0[k]), vb, mv(top["generic"][k], False) + mv(top["brand"][k], True)) for c, ar, wd, k, vb in (("upw", "↑", "Went up", "up", "rose"), ("dn", "↓", "Came down", "down", "fell"))]
    def li(es, val, bigf, side):
        es = es[:5]; mx = val(es[0])
        return [dict(url=to(e["name"], e["drug"], brand_name(e)), name=e["name"], big=bigf(e), sub=nl(e["generic"].lower(), e["drug"], False), side=side(e), w=round(val(e) / mx * 100, 1)) for e in es]
    medicare = [("Most spending", "Total paid in the year", li(sp, lambda e: e["spend"][-1], lambda e: big(e["spend"][-1]), lambda e: f"{cnt(e['people'])} people")),
                ("Most prescriptions", "Fills in the year, and cost of each", li(cl, lambda e: e["claims"], lambda e: tiny(e["claims"], False), lambda e: f"{usd(e['per_claim'])} each")),
                ("Highest cost per person", "Average for each person taking it", li(pp, lambda e: e["per_person"], lambda e: usd(e["per_person"], 0), lambda e: f"{cnt(e['people'])} people"))]
    duos = []
    for t in ("atorvastatin", "sertraline", "clopidogrel", "escitalopram", "losartan", "sildenafil"):
        v = [r for r in DRUGS.get(t, {}).get("rows", []) if r["pairs"] and r["pill"]]
        if v and len(duos) < 4:
            g = max(v, key=lambda r: len(r["ndcs"])); b = max(g["pairs"], key=lambda r: r["price"]); d = versus(g["price"], b["brand"], b["price"])
            if d:
                duos.append(dict(money(d, g, b["price"], g["price"], False), slug=t, row=g["id"], url=f"/drug/{t}/", name=DRUGS[t]["name"], form=rlabel(g), mol=mol(t)))
    # a different well-known brand every hour (hero.js), and three others to guess
    known = []
    for t, bn in FEATURED:
        v = [(g, b) for g in DRUGS.get(t, {}).get("rows", []) if g["pill"] and any(x.startswith("A") for x in g["te"]) for b in g["pairs"] if (b["brand"] or "").lower() == bn.lower()]
        if v:
            g, b = max(v, key=lambda x: (len(x[0]["ndcs"]), x[1]["price"])); d = versus(g["price"], b["brand"], b["price"])
            if d:
                known.append(dict(supply(money(d, g, b["price"], g["price"], False), g, b["price"], g["price"]), slug=t, row=g["id"], url=f"/drug/{t}/", name=DRUGS[t]["name"], form=rlabel(g)))
    write_json(BUILD / "featured.json", [dict(brand=d["brand"], name=d["name"], form=d["form"], pb=d["pb"], pg=d["pg"], more=d["more"], **{k: d[k] for k in ("months", "icons", "span", "bpp", "gpp", "rated", "codes", "sellers")}) for d in known])   # so tests can try every possible hero
    if len(known) < 12:
        sys.exit("home page: too few featured drugs have a brand and generic price")
    doy = TODAY.timetuple().tm_yday
    others = [d for d in known if d["slug"] not in {x["slug"] for x in duos}]; guess = [others[(doy * 3 + k) % len(others)] for k in range(3)]
    # the hourly list leaves out the three guess cards, or the hero would give the answer away; hour number % length, the same sum as in hero.js
    turn = [d for d in known if d not in guess]; hero = turn[int(time.time() // 3600) % len(turn)]; hh = env.get_template("hero.html").module
    write_json(OUT / "data/hero-pairs.json", [dict(slug=d["slug"], brand=d["brand"], long=len(d["name"] + d["form"]) > 26, what=str(hh.what(d)), nums=str(hh.nums(d)), look=str(hh.look(d))) for d in turn])
    def worked(d):   # the math of "costs N% more", from Medicaid's exact rates, one version per hour like the home page
        g = next(r for r in DRUGS[d["slug"]]["rows"] if r["id"] == d["row"]); b = next(b for b in g["pairs"] if b["brand"] == d["brand"] and usd(round(b["price"] * 30, 2)) == d["pb"]); q = b["price"] / g["price"]; k = 4 if q < 10 else 2
        return dict(d, xb=unit_price(b["price"]), xg=unit_price(g["price"]), ratio=f"{q:,.{k}f}", less=f"{q - 1:,.{k}f}")
    ex_ = [worked(d) for d in turn]; hw = env.get_template("example.html").module
    write_json(OUT / "data/heroes/how-it-works.json", [str(hw.example(d)) for d in ex_])
    agencies = [("Medicaid", "https://data.medicaid.gov/", "What pharmacies pay (NADAC), which generic goes with which brand, and the upper limits Medicaid pays", "Prices every week, upper limits every month"),
                ("CMS", "https://data.cms.gov/", "Medicare Part D and Part B spending by drug, spending by state, enrollment, negotiated prices", "Spending once a year, enrollment every month, negotiated prices when CMS announces them"),
                ("FDA", "https://open.fda.gov/", "The list of approved products (NDC Directory), patents and ratings (Orange Book), shortages, recalls", "Shortages and products every day, recalls every week, Orange Book every month"),
                ("Census", "https://www.census.gov/geographies/mapping-files/time-series/geo/cartographic-boundary.html", "The outlines of the states on our maps", "Once a year at most. State borders hardly ever change"),
                ("PubChem", "https://pubchem.ncbi.nlm.nih.gov/", "Structures from PubChem. We draw the molecule pictures from them", "We look for new medicines every month")]
    faq = [("What is NADAC?", "The National Average Drug Acquisition Cost. Medicaid asks retail pharmacies what they paid for one pill, one mL or one gram, and publishes the average. We take the rate exactly as published."),
           ("Are rebates included?", "No. Rebates between drug companies, insurers and pharmacies are not in any of these files."),
           ("Is a generic the same as the brand?", "FDA rates which products are equivalent, and we show its codes as FDA lists them. Ask your doctor or pharmacist if a generic is right for you."),
           ("Why is \"costs 53,000% more\" a round number?", "From 1,000% up we round to two significant figures, so it is easier to read. Point at the number to see the exact one."),
           ("What does \"For 30 pills\" mean?", "The price of one pill times 30. It appears only for tablets and capsules."),
           ("Why does one strength have several rows?", "Products with the same drug, strength, form and price share one row. When Medicaid prices package sizes separately, each size has its own row."),
           ("How far back do prices go?", "To December 2013. The charts use the price in force on the first of each month."),
           ("Which drugs are left out of the percent rankings?", "Products that cost under $0.10 per unit both before and after, because a tiny change would look huge."),
           ("What is \"Medicare paid per pill\"?", f"The {Y} average across all strengths of that drug. It includes dispensing fees and is before manufacturer rebates."),
           ("Why does it sometimes say there is no data?", "When records from two agencies cannot be matched with confidence, we say so instead of guessing."),
           ("Is this a government site?", "No. It is not affiliated with CMS, Medicaid, Medicare or FDA. FDA asks users of its open data not to rely on it for decisions about medical care.")]
    page("/how-it-works/", "how.html", "How it works: what pharmacies pay and why your price differs", "What NADAC is, why your price is different, and where the numbers come from.", hkey="how-it-works", hero=ex_[0], agencies=agencies, faq=faq)
    jumps = [x for _, x in sorted(((e["pct"], mv([e], k == "brand")[0]) for k in ("generic", "brand") for e in top[k]["up"][:3]), key=lambda x: -x[0])[:3]]
    nxt = [n for n in NEG["rows"] if n["year"] == max(2027, min(2028, TODAY.year + (TODAY.month > 1)))]
    nx = sorted((n for n in nxt if n["pct"]), key=lambda n: -n["pct"])[:6]; ny = nx[0]["year"]
    def reason(t):
        """Short form for the notice board only. FDA's own words are on the drug and recall pages."""
        head = re.split(r"[:;.]", t)[0].strip()
        if re.match(r"c?gmp deviation", head, re.I):
            return "Manufacturing rule violations" + ("; nitrosamine impurity" if re.search("nitros", t, re.I) else "")
        return head[:70] + ("..." if len(head) > 70 else "")
    notices = [("In shortage the longest", "r", [dict(url=to(x["name"], x["drug"], False), name=x["name"], big=f"{days(x):,} days", sub=f"since {short(x['since'])} · {len(x['companies'])} compan{'y' if len(x['companies']) == 1 else 'ies'}") for x in cur[:5]], "/shortages/", "All FDA shortages"),
               ("Latest recalls", "r", [dict(url=durl(r["drug"]), name=dname(r["drug"]), big=r["cls"], sub=f"{reason(r['reason'])} · {short(r['date'])}") for r in uniq((r for r in FDA["recalls"] if r["drug"] in PAGES), lambda r: r["drug"], 5)], "/recalls/", "All recalls"),
               ("Patents ending soon", "", [dict(url=to(nice(t), o["drug"], True), name=nice(t), big=short(e), sub=ty("b") + M(" · ") + nl(o["drug_name"].capitalize(), o["drug"], False) + f" · {o['end'][1]}") for e, t, o in soon[:5]], "/going-generic/", "All of them")]
    states = [dict(url=f"/state/{slugify(n)}/", name=n, ab=ab, r=int(rc.split(".")[0]), c=int(rc.split(".")[1])) for ab, rc, n in (x.split("|") for x in STATE_MAP.split(",")) if n in ST["states"]]
    page("/", "home.html", "MedicineCosts: what pharmacies really pay for your medicine", "Look up what pharmacies pay per pill, how much the generic costs them, price history since 2013, Medicare spending, shortages and recalls.",
         n_drugs=f"{len(PAGES):,}", hero=hero, guess=guess, jumps=jumps, fresh=(TODAY - date.fromisoformat(main_w)).days < 7, n_short=str(len(cur)), short_date=long(FDA["shortages_updated"]), duos=duos, upd=dict(up=cnt(w0["up"]), down=cnt(w0["down"])), upd_long=long(main_w), upd_short=short(main_w), moves=moves, medicare=medicare, year=Y, total=big(tot[-1]), notices=notices,
         neg_line=f"{len(nxt)} drugs with a price starting January 1, {ny}, for a 30-day supply, next to the {nx[0]['list_year']} {nx[0]['basis']}. Applies to Medicare drug coverage; your copay depends on your plan.", neg_n=len(nxt),
         neg=[dict(price=usd(n["negotiated"], 0), url=to(n["drug"].split("; ")[0], n["drug_slug"], True), name=n["drug"], was=usd(n["list"], 0), pct=n["pct"]) for n in nx], tcards=[tcards[s] for s in ("price-jumps-this-week", "brand-generic-gap", "medicare-top-spending", "longest-shortages")], n_tiles=len(tiles), states=sorted(states, key=lambda x: x["name"]), usmap=USMAP,
         card=dict(kind="list", name="What pharmacies really pay for your medicine", sub=f"{len(PAGES):,} drugs, brand and generic", week=long(WEEK)))

    # ticker: the 20 biggest moves of the week, up or down, at $0.10 per unit or more
    tk = sorted((e for k in ("generic", "brand") for w in ("up", "down") for e in top[k][w] if e["drug"] and max(e["old"], e["new"]) >= .1), key=lambda e: -abs(e["pct"]))[:20]
    def item(e, tab=""):
        r = ROWS.get((e["drug"], e.get("row"))); up = e["pct"] > 0; n = r["brand"] if e["brand"] and r and r["brand"] else dname(e["drug"])
        return f'<li><a href="{to(n, e["drug"], bool(e["brand"]))}"{tab}>{escape(n)} {escape(r["label"] if r else e["desc"].lower())} <b class="{"u" if up else "d"}"><span aria-hidden="true">{"▲" if up else "▼"}</span><i class="vh">{"up" if up else "down"}</i> {abs(e["pct"]):.1f}%</b></a></li>'
    end = f"<li><span>Weekly pharmacy cost changes, week of {long(main_w)}</span></li>"
    ticker = '<nav class="tick" aria-label="This week\'s price changes"><div class="run"><ul>' + "".join(item(e) for e in tk) + end + '</ul><ul aria-hidden="true">' + "".join(item(e, ' tabindex="-1"') for e in tk) + end + "</ul></div></nav>"
    # footer: price of the week, links, freshness of every source
    wk_ = known[(TODAY.isocalendar()[0] * 53 + TODAY.isocalendar()[1]) % len(known)]; SD = read_json(ROOT / "data/last_checked.json")["sources"]
    def fresh_row(k, name, newest, checked, note=""):
        """On schedule: the source's own file is no older than its usual rhythm allows, and our last good fetch is recent."""
        v = SD[k]; whole = len(v["updated"]) == 10; d = date.fromisoformat(v["updated"] if whole else v["updated"] + "-28")
        ok = (TODAY - d).days <= newest and bool(v["checked"]) and (TODAY - date.fromisoformat(v["checked"])).days <= checked
        return name, ok, long(v["updated"]) if whole else d.strftime("%B %Y"), note
    sources = [fresh_row("nadac", "Pharmacy prices (NADAC)", 14, 9), fresh_row("partd", "Medicare Part D", 400, 35, f", {Y} data"), fresh_row("partb", "Medicare Part B", 400, 35, f", {BY} data"), fresh_row("shortages", "FDA shortages", 5, 3),
               fresh_row("recalls", "FDA recalls", 16, 3), fresh_row("orangebook", "FDA Orange Book", 50, 35), fresh_row("negotiated", "Medicare negotiated prices", 400, 35), fresh_row("ful", "Medicaid upper limits (FUL)", 65, 35)]
    want_ = ["brand-generic-gap", "price-jumps-this-week", "price-drops-this-week", "cheapest-drugs", "most-expensive-per-pill", "medicare-top-spending"]
    cols = [("Popular drugs", [(durl(x), dname(x)) for x in sorted(DRUGS, key=lambda x: -claims.get(x, 0))[:12]]), ("Rankings", [(f"/rankings/{w}/", title[w]) for w in want_]),
            ("Tools", [("/cabinet/", "My cabinet"), ("/insulin/", "Insulin"), ("/inhalers/", "Inhalers"), ("/shortages/", "Shortages"), ("/price-changes/", "Price changes"), ("/going-generic/", "Going generic"), ("/states/", "Medicare by state")]),
            ("About", [("/how-it-works/", "How it works"), ("/how-it-works/#sources", "Data sources"), ("/how-it-works/#freshness", "Data freshness"), ("/drugs/", "Every drug A to Z"), ("/brands/", "Every brand A to Z"), ("/privacy/", "Privacy"), ("/contact/", "Contact")])]
    footer = env.get_template("footer.html").render(w=wk_, fresh=(TODAY - date.fromisoformat(WEEK)).days < 7, cols=cols, sources=sources, year=TODAY.year)
    fill = {"<!--ticker-->": ticker, "<!--footer-->": footer, "<!--fresh-->": str(env.get_template("fresh.html").module.freshness(sources))}
    for f in OUT.rglob("*.html"):
        t = f.read_text()
        for k, v in fill.items():
            t = t.replace(k, v)
        f.write_text(t)

    # data for the search box and cabinet
    idx, seen = [], set()
    def add(n, u, kind, w, slug=0):
        if (n.lower(), u) not in seen:
            seen.add((n.lower(), u)); idx.append([n, u, kind, int(w), slug])
    for s in PAGES:
        add(dname(s), durl(s), ("generic" if any(r["cls"] == "G" for r in DRUGS[s]["rows"]) else "drug") if s in DRUGS else "Medicare data", claims.get(s, 0), s if s in DRUGS else 0)
    for b in BRANDS.values():
        add(b["name"], f"/brand/{b['slug']}/", "brand of " + DRUGS[b["drug"]]["name"].lower()[:40], claims.get(b["drug"], 0), b["drug"])
    for e in pd:
        n = re.sub(r"\s*\(.*?\)", "", e["name"])
        if e["drug"] and not e["is_generic"] and slugify(n) not in BRANDS:
            add(n, to(n, e["drug"], brand_name(e)), ("brand, contains " if brand_name(e) else "generic, contains ") + dname(e["drug"]).lower()[:40], e["claims"] or 0, e["drug"] if e["drug"] in DRUGS else 0)
    write_json(OUT / "data/search.json", idx)
    units = ["pills", "units", "mL", "grams"]
    ui = lambda r: 0 if r["pill"] else {"EA": 1, "ML": 2, "GM": 3}[r["unit"]]
    def cab(r):
        b = max(r["pairs"], key=lambda x: x["price"]) if r["pairs"] else None
        return [r["id"], (r["brand"] + " " if r["cls"] == "B" else "") + rlabel(r), ui(r), r["price"], b["price"] if b else 0, b["brand"] if b else r["brand"] if r["cls"] == "B" else 0, int(r["cls"] == "B"), round(r["medicare"]["per_unit"], 4) if r["medicare"] else 0, r["generic_price"] if r["cls"] == "B" and r["generic_price"] and r["generic_price"] < r["price"] else 0, next((u.split("/")[2] for u in [to(b["brand"] if b else r["brand"], r["slug"], True) if b or r["cls"] == "B" and r["brand"] else None] if u and u.startswith("/brand/")), 0)]
    write_json(OUT / "data/cabinet.json", dict(week=long(WEEK), year=Y, units=units, drugs={s: [d["name"], [cab(r) for r in sorted(d["rows"], key=lambda r, f=feature(d["rows"]): r is not f)]] for s, d in DRUGS.items()}))

    # share images, sitemap, robots, headers
    (OUT / "img/cards").mkdir()
    with ProcessPoolExecutor(min(6, os.cpu_count() or 2)) as ex:
        list(ex.map(cards.make, [(p, c, str(OUT)) for p, c in CARDS], chunksize=40))
    cards.make(("card", dict(kind="list", name="What pharmacies really pay for your medicine", sub="Brand and generic, side by side", week=long(WEEK)), str(OUT)), general=True)
    (OUT / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "\n".join(f"<url><loc>{SITE}{u}</loc><lastmod>{WEEK}</lastmod></url>" for u in URLS) + "\n</urlset>\n")
    (OUT / "robots.txt").write_text(f"User-agent: *\nAllow: /\n\nSitemap: {SITE}/sitemap.xml\n")
    (OUT / "_headers").write_text("/*\n  Referrer-Policy: no-referrer\n  X-Content-Type-Options: nosniff\n  X-Frame-Options: DENY\n  Permissions-Policy: interest-cohort=(), browsing-topics=()\n/data/*\n  X-Robots-Tag: noindex\n/sw.js\n  Cache-Control: no-cache\n/img/bottle-*\n  Cache-Control: public, max-age=2592000\n/img/states/*\n  Cache-Control: public, max-age=2592000\n")
    if os.environ.get("INDEXNOW_KEY"):
        (OUT / f"{os.environ['INDEXNOW_KEY']}.txt").write_text(os.environ["INDEXNOW_KEY"])
    n = sum(1 for f in OUT.rglob("*") if f.is_file())
    print(f"{len(PAGES):,} drugs, {len(BRANDS):,} brands, {len(URLS):,} pages, {len(CARDS):,} cards, {n:,} files, {sum(f.stat().st_size for f in OUT.rglob('*') if f.is_file()) / 1e6:.0f} MB")
    if n >= 19500:
        sys.exit("too many files for Cloudflare Pages")
    old = ROOT / "site.old"
    shutil.rmtree(old, ignore_errors=True)
    if LIVE.exists():
        LIVE.rename(old)
    OUT.rename(LIVE)
    shutil.rmtree(old, ignore_errors=True)


if __name__ == "__main__":
    main()
