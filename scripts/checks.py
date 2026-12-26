"""Checks every built page. Exit 1 on any problem, so nothing broken is published."""
import html, json, os, re, sys
from concurrent.futures import ProcessPoolExecutor
from html.parser import HTMLParser
from pathlib import Path
OUT = Path(__file__).resolve().parent.parent / "site"
BANNED = re.compile(r"\b(goug\w+|scams?|rip-?offs?|greedy|switch to|take this instead|safe to switch|just as good|same effect|stop taking|unsafe|side effects?|dosing)\b", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[a-z]{2,}", re.I)
OK_SRC = ("/app.js", "/chart.js", "/hero.js", "/style.css", "/img/")
# FDA's and companies' own words (recall reasons, product names) are quoted, so they are not checked for tone
QUOTED = re.compile(r'<div class="dx">.*?</div>|<p class="rcw".*?</p>|<td class="l wr"[^>]*>.*?</td>|<h3>\d+ recall report.*?</div>|<section class="band"><h2>FDA recalls.*?</section>', re.S)


class Nest(HTMLParser):
    """The owner's rule: never a card inside a card. Finds a card or table box inside a card."""
    VOID = {"area", "base", "br", "col", "hr", "img", "input", "link", "meta", "source", "wbr"}

    def __init__(self):
        super().__init__(); self.up = []; self.bad = set()

    def handle_starttag(self, tag, at):
        c = (dict(at).get("class") or "").split(); box = "card" in c or "t" in c
        if box and any(self.up):
            self.bad.add(" ".join(c))
        if tag not in self.VOID:
            self.up.append(box)

    def handle_startendtag(self, tag, at):
        pass

    def handle_endtag(self, tag):
        if tag not in self.VOID and self.up:
            self.up.pop()


def cents(v):
    """The site's rule for a rounded rate: two decimals from $1, cents with one decimal below."""
    return f"${v:,.2f}" if v >= .9995 else f"{v * 100:.1f}\u00a2" if v >= .0005 else "under 0.1\u00a2"


def month(v):
    """30 pills in the heroes: whole cents below $1, whole dollars from $100."""
    return f"{v * 100:.0f}\u00a2" if v < .995 else f"${v:,.0f}" if v >= 100 else f"${v:,.2f}"


def tables(t, p):
    """Rounded rates against their exact ones, the value each cell sorts by, and the row counts the paging relies on."""
    bad = []; num = lambda s: float(s.strip("$\u00a2").replace(",", "")) * (.01 if s.endswith("\u00a2") else 1); n = 0
    for big, x, shown in re.findall(r'(<p class="fp">|<p class="pnv[^"]*"><b>|<b class="(?:gold|grn)">)?<span title="Exactly (\$[\d,.]+)">([^<]*)</span>', t):
        n += 1
        if shown != (month if big else cents)(num(x)):
            bad.append(f"{p}: shows {shown}, exact rate {x}")
    for x, y in re.findall(r'<b><span title="Exactly (\$[\d,.]+)">[^<]*</span></b><small>(\$[\d,.]+) per ', t):
        if x != y:
            bad.append(f"{p}: exact rate {x} on hover, {y} below it")
    for cell, s, x in re.findall(r'(<td\b[^>]* data-s="([^"]*)"[^>]*>(?:<b>)?(?:<span title="Exactly )?)(\$[\d,]+\.\d+|[\d.]+\u00a2)(?=["<])', t):
        if not s or abs(float(s) - num(x)) > (.0005 if x.endswith("\u00a2") else .005 if len(x.split(".")[1]) == 2 and "Exactly" not in cell else 0) + 1e-9 * max(1, num(x)):   # a total shown to the cent may sort by its unrounded value
            bad.append(f"{p}: {x} sorts as {s or 'no data'}")
    for s, x in re.findall(r'<td\b[^>]* data-s="([^"]*)"[^>]*>(?:<b>)?<span title="\$([\d,.]+)">', t):   # short big money sorts by the full amount
        try:
            same = abs(float(s) - num(x)) <= 1e-6 * num(x) + .5
        except ValueError:
            same = False
        if not same:
            bad.append(f"{p}: ${x} sorts as {s or 'no data'}")
    for tb in re.findall(r"<table[^>]*>.*?</table>", t, re.S):
        if "data-s=" in tb:
            h = len(re.findall(r"<th\b", tb))
            bad += [f"{p}: a row with {r.count(' data-s=')} values under {h} headers" for r in re.findall(r"<tr>(<td.*?)</tr>", tb, re.S) if not r.count(' data-s="') == len(re.findall(r"<td\b", r)) == h]
    for r in re.findall(r"<tr><td(?:(?!</tr>).)*\u2026<.*?</tr>", t, re.S):   # a shortened text must stand in full in the row's Details
        full = html.unescape(re.sub(r"<[^>]+>", "", r.partition('<details class="dt">')[2]))
        bad += [f"{p}: '{x[:60]}\u2026' is not in the row's Details" for x in re.findall(r">([^<>]+)\u2026<", r.partition('<details class="dt">')[0]) if html.unescape(x).strip(" ,") not in full]
    for url, k, box in re.findall(r'data-list="([^"]*)" data-n="(\d+)"[^>]*>(.*?)(?=data-list="|</section>|</main>)', t, re.S):
        have = len(re.findall(r"<tr><td\b", box)); want = int(k)
        if have != want and not (url not in ("", p) and have == 25):   # a list with its own page may show only its first 25 elsewhere
            bad.append(f"{p}: a table says {k} rows and holds {have}, expected {want}")
    return bad, n


def check(f):
    t = f.read_text(); p = "/" + str(f.relative_to(OUT)).replace("index.html", ""); bad = []
    body = QUOTED.sub("", t)
    text = re.sub(r"<[^>]+>", " ", re.sub(r"<(script|style).*?</\1>", " ", body, flags=re.S))
    for m in BANNED.finditer(text):
        bad.append(f"{p}: banned wording '{m[0]}'")
    if re.search(r"&(amp;)*lt;/?(a|b|span|small|img|svg|i|s)\b", t):
        bad.append(f"{p}: page code shown as text")
    if re.search(r"<a\b[^>]*>(?:(?!</a>).)*<a\b", t, re.S):
        bad.append(f"{p}: a link inside a link")
    if "/price-changes/2" not in p and (not p.startswith(("/drug/", "/brand/")) or sum(map(ord, p)) % 25 == 0):   # every kind of page, a sample of the drug pages
        z = Nest(); z.feed(t[t.index("<main"):t.index("</main>")]); bad += [f"{p}: a card inside a card ({x})" for x in z.bad]
    if EMAIL.search(t.replace("hello@medicinecosts.com", "") if p == "/contact/" else t):   # the only address the owner allows, on the contact page only
        bad.append(f"{p}: email address")
    if re.search(r">\s*(None|nan|undefined|\{\{)|\bNone\b(?! in this)", text):
        bad.append(f"{p}: empty value shown")
    for s in re.findall(r'<(?:script|link rel="stylesheet"|img|iframe)[^>]*?(?:src|href)="([^"]+)"', t):
        if not s.startswith(OK_SRC):
            bad.append(f"{p}: outside file {s}")
    need = ["Not affiliated with CMS", "Prices are average pharmacy costs (Medicaid NADAC), not the price you will pay", "1-800-222-1222"]
    if p.startswith(("/drug/", "/brand/")):
        need += ["Average pharmacy cost, not the price you will pay", "Ask your doctor or pharmacist"]
        if "Medicare Part D spent" in t:
            need.append("before rebates")
        if "recall report" in t[t.index("<main"):t.index("</main>")]:
            need.append("Check with your pharmacist whether your medicine is affected")
    bad += [f"{p}: missing '{n}'" for n in need if n not in t]
    more, rates = tables(t, p); bad += more
    if t.count("<h1") != 1:
        bad.append(f"{p}: {t.count('<h1')} main headings")
    ids = set(re.findall(r'\bid="([^"]+)"', t))
    return bad, p, set(re.findall(r'(?:href|src)="(/[^"#?]*)', t)), [h for h in re.findall(r'href="#([^"]+)"', t) if h not in ids], rates


if __name__ == "__main__":
    files = sorted(OUT.rglob("*.html")); bad = []; rates = 0
    have = {"/" + str(f.relative_to(OUT)) for f in OUT.rglob("*") if f.is_file()}
    with ProcessPoolExecutor(4) as ex:
        for b, p, links, anchors, k in ex.map(check, files, chunksize=60):
            rates += k
            bad += b + [f"{p}: missing anchor #{x}" for x in anchors]
            bad += [f"{p}: dead link {l}" for l in links if (l + "index.html" if l.endswith("/") else l) not in have]
    idx = json.loads((OUT / "data/search.json").read_text())
    bad += [f"search: dead link {r[1]}" for r in idx if r[1] + "index.html" not in have]
    home, pairs = (OUT / "index.html").read_text(), json.loads((OUT / "data/hero-pairs.json").read_text())
    bad += [f"home page: hourly hero, {x} is missing" for x in ('id="hcount"', 'src="/hero.js?v=', 'id="hwhat"', 'id="hnums"', 'id="hlook"') if x not in home]
    if len(pairs) < 9 or not all(p[k] for p in pairs for k in ("slug", "what", "nums", "look")):
        bad.append(f"hero-pairs.json: {len(pairs)} drugs, or an empty part")
    bad += [f"hero-pairs.json: dead link {l}" for p in pairs for l in re.findall(r'href="(/[^"#]*)', p["what"] + p["nums"] + p["look"]) if l + "index.html" not in have]
    css = (OUT / "style.css").read_text()
    if "backdrop-filter" in css or any(re.search(r"animation|transition|opacity|filter|transform", b) for b in re.findall(r"[^{}]*(?:\.shapes|\.fog)[^{}]*\{([^}]*)\}", css)):
        bad.append("style.css: the background cross must stand still, without a live blur")
    if rates < 5000:
        bad.append(f"only {rates} rounded rates found: the table check no longer reads the pages")
    if len(have) >= 19500:
        bad.append(f"{len(have)} files is too many")
    print(f"{len(files):,} pages, {len(have):,} files, {rates:,} rounded rates, {len(bad)} problems")
    print("\n".join(bad[:40]))
    sys.exit(bool(bad))
