"""Second opinion on the ranking cards: recounts each top 3 from the raw government files, with none of the site's own
parsing code, and compares it with the cards on /rankings/ and the home page. Exit 1 on any difference.
    python scripts/audit_rankings.py [site folder]      python scripts/audit_rankings.py --selftest
"Left out" lines are raw records that would rank on a card but that the site drops for lack of a match. They need a look, but do not fail the run."""
import csv, gzip, html, json, math, re, sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
R = Path(__file__).resolve().parent.parent; RAW = R / "data/raw"
bad, left, n, rules = [], [], defaultdict(int), {}
strip = lambda s: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s))).strip()
def whole_table(m):
    """A table as if nothing in it were shortened: a text ending in an ellipsis gets its full wording back from the row's Details, and the Details column goes."""
    if ">Details</th>" not in m[0]:
        return m[0]
    def row(r):
        full = [html.unescape(re.sub(r"<[^>]+>", "", p.split("</b>", 1)[-1])).strip() for p in re.findall(r"<p>(.*?)</p>", r[0], re.S)] if 'class="dt"' in r[0] else []
        x = re.sub(r'<td class="l"[^>]*>(?:<details class="dt">.*?</details>)?</td></tr>$', "</tr>", r[0], flags=re.S)
        def put(k):
            a = html.unescape(k[1]); f = next((f for f in full if a in f), None)
            return ">" + (html.escape(a + f[f.index(a) + len(a):], False) if f else k[1] + "\u2026") + "<"
        return re.sub(r">([^<>]+)\u2026<", put, x)
    return re.sub(r"<tr><td.*?</tr>", row, re.sub(r"<th[^>]*>Details</th>", "", m[0]), flags=re.S)


def exact(t):
    """A page as if nothing were rounded or shortened: the exact rate from each title, the full wording from each row's Details, no sort values. checks.py makes sure they agree."""
    t = re.sub(r"<table.*?</table>", whole_table, t, flags=re.S)
    t = re.sub(r' data-s="[^"]*"( data-nm)?', "", t)
    t = re.sub(r'<span title="Exactly (\$[\d,.]+)">[^<]*</span>', r"\1", t)
    return re.sub(r"<b>(\$[\d,.]+)</b><small>\1 per ", r"<b>\1</b><small>per ", t)


iso = lambda d: f"{d[6:]}-{d[:2]}-{d[3:5]}"
words = lambda s: [w for w in re.split(r"[^a-z0-9]+", s.lower()) if len(w) >= 3 and w not in ("and", "with", "more", "ingredients", "injection", "tablet", "capsule", "solution", "sodium", "hydrochloride", "sulfate", "citrate")]
rows_of = lambda f, d=",", e="utf-8-sig": list(csv.DictReader(open(RAW / f, encoding=e, errors="replace"), delimiter=d))
said_in = lambda name, text: sum(w[:4] in text.lower() for w in words(name)[:4])   # how many of the name's words the raw row has

# ---------------------------------------------------------------- the cards
CARD = re.compile(r'<div class="card rk (up|down|b|g|n) wm (b|g|navy) lk">'
                  r'<span class="rg"><svg\b[^>]*>(?:(?!</?svg).)*</svg>(Price|Gaps|Medicare|Supply)</span><strong class="rt"><a class="go0" href="/rankings/([a-z0-9-]+)/">([^<]+)</a></strong>'
                  r'<span class="r1"><b class="rn">([^<]+?)(?: <small>([^<]+)</small>)?</b><b class="rv">([^<]+)</b></span>'
                  r'<span class="r2"><span>2\. ([^<]+)</span> <span>3\. ([^<]+)</span></span>'
                  r'<span class="rl">See all ([\d,]+) →</span><small class="rd">([^<]+)</small></div>', re.S)
NAME = re.compile(r'<a class="nl" href="/(?:drug|brand)/[a-z0-9-]+/">([^<]+)</a>')   # names inside a card are links to the drug's own page
MONEY = r"\$(?:\d{1,3}\.\d\d|\d{1,3}(?:,\d{3})+|\d+\.\d[BM])"; DAY = r"[A-Z][a-z]{2,8} \d{1,2}, \d{4}"
SHAPE = {"price-jumps-this-week": (r"Up [\d,]+(?:\.\d)?%", r"\+[\d,]+(?:\.\d)?%"), "price-drops-this-week": (r"Down \d+(?:\.\d)?%", r"−\d+(?:\.\d)?%"),
         "most-expensive-per-pill": (MONEY,), "most-expensive-per-month": (MONEY,), "cheapest-drugs": (r"\$\d+\.\d{2,6}",), "brand-generic-gap": (r"[\d,]+% more",),
         "negotiated-discounts": (r"\d+% below (?:list price|earlier cost)", r"\d+% below"), "medicare-top-spending": (r"\$\d+\.\d[BM]",), "most-prescribed-medicare": (r"\d+\.\d[BM]",),
         "highest-cost-per-person": (MONEY,), "going-generic-soon": (DAY,), "few-makers": (r"1 maker|[2-9] makers",), "longest-shortages": (r"[\d,]+ days",), "most-recalls": (r"[\d,]+ reports",)}
SHAPE["price-jumps-this-year"] = SHAPE["price-jumps-this-week"]; SHAPE["price-drops-this-year"] = SHAPE["price-drops-this-week"]
UP = {"price-drops-this-week", "price-drops-this-year", "cheapest-drugs", "going-generic-soon", "few-makers"}   # smallest value first
TONE = {**{s: ("down",) if "drops" in s else ("up",) for s in SHAPE if s.startswith("price-")}, "brand-generic-gap": ("b", "b"), "negotiated-discounts": ("down", "g"),
        "longest-shortages": ("up",), "most-recalls": ("up",), "few-makers": ("g", "n", "up"), "going-generic-soon": ("n", "b")}
GROUP = {**{s: "Price" for s in SHAPE}, "brand-generic-gap": "Gaps", "negotiated-discounts": "Gaps", "medicare-top-spending": "Medicare", "most-prescribed-medicare": "Medicare",
         "highest-cost-per-person": "Medicare", "going-generic-soon": "Supply", "few-makers": "Supply", "longest-shortages": "Supply", "most-recalls": "Supply"}


def number(s):
    """What a shown value says, and how far a rounded value may be from the exact one."""
    if re.fullmatch(DAY, s):
        for f in ("%b %d, %Y", "%B %d, %Y"):
            try:
                return datetime.strptime(s, f).date().toordinal(), 0
            except ValueError:
                pass
    m = re.search(r"[\d,]*\.?\d+", s); k = {"B": 1e9, "M": 1e6}.get(s[m.end():m.end() + 1], 1); d = len(m[0].partition(".")[2])
    v = float(m[0].replace(",", "")) * k
    return (-v if s.startswith(("Down", "−")) else v), (.5 * 10 ** -d * k + 1e-6 if d or k > 1 or "$" in s or "%" in s else 0)


def fits(slug, shown, exact):
    v, tol = number(shown)
    if slug == "brand-generic-gap" and exact >= 1000:   # shown with two significant figures
        return v == float(f"{exact:.1e}")
    return abs(v - exact) <= tol


def read_cards(t, where):
    out = []; t = NAME.sub(r"\1", t); t = re.sub(r'<span class="mc[2b]">(?:(?!</span>).)*</span>', "", t, flags=re.S); starts = len(re.findall(r'<div class="card rk\b', t))
    for m in CARD.finditer(t):
        tone, mark, group, slug, title, name, detail, value, two, three, count, when = [html.unescape(x) if x else "" for x in m.groups()]
        items = [(name, value)]
        if slug not in SHAPE:
            bad.append(f"{where}: unknown list {slug}"); continue
        if not re.fullmatch(SHAPE[slug][0], value):
            bad.append(f"{where} {slug}: value {value!r} is not in the agreed form")
        for i, x in enumerate((two, three), 2):
            q = re.fullmatch(rf"(.+?) ({SHAPE[slug][-1]})", x)
            if not q:
                bad.append(f"{where} {slug}: item {i} {x!r} is not in the agreed form"); break
            items.append((q[1], q[2]))
        else:
            out.append(dict(where=where, tone=tone, mark=mark, slug=slug, group=group, title=title, detail=detail, items=items, n=int(count.replace(",", "")), when=when, html=m[0]))
    if starts != len(CARD.findall(t)):
        bad.append(f"{where}: {starts} cards, only {len(CARD.findall(t))} follow the contract")
    return out


# ---------------------------------------------------------------- the full list pages
def page_rows(site, slug):
    t = re.sub(r'<span title="(\$[\d,.]+)">[^<]*</span>', r"\1", exact((site / f"rankings/{slug}/index.html").read_text())); out = []   # one list: a section with an id; several: a tab each
    for s in re.findall(r'<(?:section|div)\b(?= class="(?:band|ptp)")[^>]*? id="([^"]+)"[^>]*>(.*?)(?=</section>|<div class="ptp")', t, re.S):
        for tr in re.findall(r"<tr>(<td.*?)</tr>", s[1], re.S):
            td = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)
            a = re.sub(r'<span class="n">\d+</span>', "", td[0]); sm = re.findall(r"<small>(.*?)</small>", a, re.S)
            full = strip(sm[-1]) if sm else ""; heads = [strip(h) for h in re.findall(r"<th\b[^>]*>(.*?)</th>", s[1], re.S)]; kind = re.match(r"(Brand|Generic)\b", full)
            out.append(dict(sec=s[0], name=strip(re.sub(r"<small>.*?</small>", "", a, flags=re.S)), text=re.sub(r"^(Brand|Generic),? ?", "", full), cls=kind[1][0] if kind else "", td=[strip(x) for x in td], col=dict(zip(heads, [strip(x) for x in td]))))
    return out


usd = lambda s: float(re.search(r"\$([\d,.]+)", s)[1].replace(",", "")); cnt = lambda s: float(s.replace(",", ""))
change = lambda r: (usd(r["td"][2]) / usd(r["td"][1]) - 1) * 100
COLUMN = {"most-expensive-per-pill": lambda r: usd(r["td"][1]), "most-expensive-per-month": lambda r: usd(r["td"][1]), "cheapest-drugs": lambda r: usd(r["td"][1]), "brand-generic-gap": lambda r: (usd(r["td"][1]) / usd(r["td"][2]) - 1) * 100,
          "negotiated-discounts": lambda r: (1 - usd(r["td"][2]) / usd(r["td"][1])) * 100, "medicare-top-spending": lambda r: usd(r["td"][1]), "most-prescribed-medicare": lambda r: cnt(r["td"][2]), "highest-cost-per-person": lambda r: usd(r["td"][4]),
          "going-generic-soon": lambda r: number(r["td"][1])[0], "few-makers": lambda r: cnt(r["td"][1]), "longest-shortages": lambda r: cnt(r["col"]["Days"]), "most-recalls": lambda r: cnt(r["td"][1])}
main_rows = lambda rows: [r for r in rows if not r["sec"].endswith("usd")]


def against_page(c, rows):
    slug, tag = c["slug"], f"{c['where']} {c['slug']}"; f = COLUMN.get(slug, change); main = main_rows(rows)
    pool = [(f(r), r) for r in main]; sign = 1 if slug in UP else -1; best = sorted(sign * v for v, _ in pool)[:3]; used = []
    for i, (name, shown) in enumerate(c["items"]):
        n["card items against the list page"] += 1
        hit = [(v, r) for v, r in pool if fits(slug, shown, v) and not any(r is u for u in used) and (name == r["name"] or name == f"{r['name']} {r['text']}")]
        if i == 0 and c["detail"]:
            hit = [h for h in hit if c["detail"].lower() in h[1]["text"].lower()]
        if not hit:
            bad.append(f"{tag}: item {i + 1} {name} {c['detail'] if not i else ''} {shown} is not on the list page"); continue
        v, r = min(hit, key=lambda h: sign * h[0]); used.append(r)
        if not fits(slug, shown, sign * best[i]):
            bad.append(f"{tag}: item {i + 1} should be worth {sign * best[i]:,.3f}, card says {shown}")
        if name == r["name"] and any(u["name"] == name for u in used[:-1]):
            bad.append(f"{tag}: {name} appears twice without its strength")
    vals = [number(v)[0] * sign for _, v in c["items"]]
    if vals != sorted(vals):
        bad.append(f"{tag}: the three values are out of order: {[v for _, v in c['items']]}")
    first = used[0] if used else {}
    tone = TONE.get(slug) or (("n",) if c["group"] == "Medicare" else ("n", first.get("cls", "").lower()))
    if c["tone"] not in tone:
        bad.append(f"{tag}: tone {c['tone']}, expected {' or '.join(tone)}")
    mark = "navy" if c["group"] in ("Medicare", "Supply") else first.get("cls", "").lower()
    if c["mark"] != mark:
        bad.append(f"{tag}: bottle {c['mark']}, expected {mark}")
    if c["group"] != GROUP[slug]:
        bad.append(f"{tag}: group {c['group']}, expected {GROUP[slug]}")
    counts = {"rows of the main measure": len(main), "rows of the first section": len([r for r in rows if r["sec"] == rows[0]["sec"]]), "all rows": len(rows)}
    rule = next((k for k, v in counts.items() if v == c["n"]), None); n["See all counts"] += 1; rules[slug] = f"{c['n']} = {rule}"
    if not rule:
        bad.append(f"{tag}: See all {c['n']}, but the page has {counts}")
    return first.get("cls", "")


# ---------------------------------------------------------------- recounted from the raw files
# Every function gives rows (exact value, text to look for the name in, B or G or "", keys). Two rows sharing a key are one drug to a reader.
def raw_nadac():
    lat = {x["ndc"].zfill(11): x for x in rows_of("nadac_latest.csv")}; fda, by_desc = {}, {}
    for x in rows_of("ndc_product.txt", "\t", "latin-1"):
        a, b = x["PRODUCTNDC"].split("-"); fda[a.zfill(5) + b.zfill(4)] = x
    for k, x in lat.items():
        if k[:9] in fda:
            by_desc.setdefault(x["ndcdescription"], fda[k[:9]])
    price, gap = {}, {}
    for k, x in lat.items():
        d, cls, p = x["ndcdescription"], x["classificationforratesetting"][0], float(x["nadacperunit"]); f = fda.get(k[:9]) or by_desc.get(d)
        pill = re.match("TABLET|CAPSULE", f["DOSAGEFORMNAME"]) if f else re.search(r"\b(TAB|TABS|TABLET|CAP|CAPS|CAPSULE|CAPLET)\b", d)
        who = (f["PROPRIETARYNAME"] if cls == "B" else " ".join(sorted(f["SUBSTANCENAME"].split("; ")))).upper() if f else d
        text = d + " " + (f"{f['PROPRIETARYNAME']} {f['NONPROPRIETARYNAME']} {f['SUBSTANCENAME']}" if f else "")
        if x["pricingunit"] == "EA" and pill:
            price[d, cls, p] = (p, text, cls, {(cls, who)}, bool(f))
        g = x["correspondinggenericdrugnadacperunit"]
        if cls == "B" and g and p >= .1 and float(g) < p:
            gap[d, p, g] = ((p / float(g) - 1) * 100, text, "B", {who}, bool(f))
    return lat, list(price.values()), list(gap.values()), fda


def raw_changes(lat, fda):
    seen = defaultdict(set)
    for x in rows_of("nadac_changes.csv"):
        a, b = float(x["oldnadacperunit"] or 0), float(x["newnadacperunit"] or 0)
        if a > 0 and b > 0 and a != b:
            seen[iso(x["effectivedate"])].add((x["ndcdescription"], x["classificationforratesetting"][:1], a, b, x["ndc"].zfill(11)[:9]))
    size = {w: len({z[:4] for z in v}) for w, v in seen.items()}; week = max(w for w in size if size[w] >= 1000)
    alias = lambda k: " ".join(fda[k][c] for c in ("PROPRIETARYNAME", "NONPROPRIETARYNAME")) if k in fda else ""
    wk = [((b / a - 1) * 100, f"{d} {alias(k)}", c, {(a, b), (d, c)}, True) for d, c, a, b, k in seen[week] if max(a, b) >= .1]
    # the year: same product code with a rate in force in the first week of January and a rate today
    y = max(lat.values(), key=lambda x: iso(x["asofdate"]))["asofdate"][6:]; start = {}
    for k, eff, p in csv.reader(gzip.open(R / f"data/history/{y}.csv.gz", "rt")):
        k = k.zfill(11)
        if eff <= f"{y}-01-08" and eff > start.get(k, ("",))[0]:
            start[k] = (eff, float(p))
    group = defaultdict(list)
    for k, x in lat.items():
        if k in start and start[k][1] > 0:
            group[x["ndcdescription"], x["classificationforratesetting"][0]].append((float(x["nadacperunit"]) / start[k][1], start[k][1], float(x["nadacperunit"]), k[:9]))
    yr = []
    for (d, c), v in group.items():
        v.sort(); q, a, b, k = v[(len(v) - 1) // 2]
        if max(a, b) >= .1:
            yr.append(((q - 1) * 100, f"{d} {alias(k)}", c, {(a, b), (d, c)}, True))
    return week, wk, yr


def raw_medicare():
    rows = [x for x in rows_of("partd.csv") if x["Mftr_Name"] == "Overall"]; y = max(int(k[-4:]) for k in rows[0] if k.startswith("Tot_Spndng_"))
    get = lambda c: [(float(x[f"{c}_{y}"]), x["Brnd_Name"], "", {(x["Brnd_Name"], x["Gnrc_Name"])}, True) for x in rows if x[f"{c}_{y}"] and x[f"Tot_Spndng_{y}"]]
    return y, get("Tot_Spndng"), get("Tot_Clms"), get("Avg_Spnd_Per_Bene")


def raw_negotiated():
    """Negotiated price from CMS's file; the earlier price is only in the typed fact-sheet table."""
    mfp = defaultdict(set)
    for x in rows_of("negotiated.csv"):
        if x["Single MFP per 30 DES"]:
            mfp[x["IPAY"], x["MFP Effective Date"][6:]].add((x["Selected Drug Name"].upper(), float(x["Single MFP per 30 DES"])))
    out = []
    for x in csv.DictReader(open(R / "data/lookup/negotiated_fact_sheets.csv")):
        if not x["negotiated"] or not x["list"]:
            continue
        first = x["drug"].split(";")[0].strip().upper(); p = {v for d, v in mfp[x["year"], x["year"]] if first in d}
        if p:
            n["negotiated prices against the CMS file"] += 1
            if float(x["negotiated"]) not in p:
                bad.append(f"negotiated: {x['drug']} {x['year']} typed {x['negotiated']}, CMS file {sorted(p)}")
        out.append(((1 - (min(p) if p else float(x["negotiated"])) / float(x["list"])) * 100, x["drug"], "B", {(x["drug"], x["year"])}, True))
    return out


def raw_orange(today):
    prod = rows_of("ob_products.txt", "~", "latin-1"); end, trade, rx, ing = defaultdict(list), defaultdict(list), set(), {}
    for f, col in (("ob_patent.txt", "Patent_Expire_Date_Text"), ("ob_exclusivity.txt", "Exclusivity_Date")):
        for x in rows_of(f, "~", "latin-1"):
            if x[col].strip():
                end[x["Appl_Type"] + x["Appl_No"], x["Product_No"]].append(datetime.strptime(x[col].strip(), "%b %d, %Y").date().toordinal())
    for x in prod:
        if x["Appl_Type"] == "N" and x["Type"] != "DISCN":
            t = x["Trade_Name"]; trade[t] += end["N" + x["Appl_No"], x["Product_No"]]; ing[t] = x["Ingredient"]
            if x["Type"] == "RX":
                rx.add(t)
    soon = [(max(v), t, "", {t}, ing[t]) for t, v in trade.items() if v and t in rx and today <= max(v) <= today + 730]
    maker = defaultdict(set)
    for x in prod:
        if x["Appl_Type"] == "A" and x["Type"] != "DISCN":
            maker[x["Ingredient"].lower(), x["DF;Route"], x["Strength"]].add(x["Applicant_Full_Name"])
    return soon, maker


def against_raw(c, rows, why_out=None):
    """Each card item must be a raw row, and no raw row may beat the third item unless it is the same drug again."""
    slug, tag = c["slug"], f"{c['where']} {c['slug']}"; sign = 1 if slug in UP else -1; seen, keys = [], set()
    for i, (name, shown) in enumerate(c["items"]):
        n["card items recounted from raw files"] += 1
        hit = [r for r in rows if fits(slug, shown, r[0]) and said_in(name, r[1]) and not (r[3] & keys and slug.startswith("price-"))]
        if not hit:
            bad.append(f"{tag}: item {i + 1} {name} {shown} is not in the raw file"); continue
        r = min(hit, key=lambda r: (-said_in(name, r[1]), sign * r[0])); seen.append(r); keys |= r[3]
        if not i and r[2] and c["mark"] != "navy" and c["mark"] != r[2].lower():
            bad.append(f"{tag}: bottle {c['mark']}, but the raw file classes item 1 as {r[2]}")
    if len(seen) < 3:
        return
    last, tol = number(c["items"][2][1]); told = set()
    for r in sorted(rows, key=lambda r: sign * r[0]):
        if sign * r[0] >= sign * last - max(tol, abs(seen[2][0] - last)) - 1e-9:
            break
        if r[3] & keys or r[1] in told:
            continue
        told.add(r[1]); line = f"{tag}: raw file has {r[1][:70].strip()} at {r[0]:,.5g}, ahead of item 3 ({c['items'][2][0]} {c['items'][2][1]})"
        reason = why_out(r) if why_out else None if r[4] else "its code is not in FDA's product list"
        if reason != "expected":
            (left if reason else bad).append(line + (f"; {reason}" if reason else ""))


def recall_check(c):
    """The site ties reports to drugs its own way, so this checks bounds: at least the reports whose product text starts with this
    drug alone, at most the reports that mention it anywhere."""
    text = [r["product_description"].lower() for r in json.load(open(RAW / "recalls.json"))["results"]]; low = defaultdict(int)
    for p in text:
        m = re.match(r"[a-z][a-z-]{4,}", p)
        if m and m[0] != "sterile" and not re.match(r"[^,(\d]*?(?:/| and | with |\+)", p):
            low[m[0], "pellet" in p] += 1
    names = []
    for name, shown in c["items"]:
        n["recall counts within raw bounds"] += 1; w = re.match(r"[a-z-]+", name.lower())[0]; names.append(w); most = sum(w in p for p in text); v = int(number(shown)[0])
        if not low[w, False] <= v <= most:
            bad.append(f"{c['where']} most-recalls: {name} {shown}, but {low[w, False]} raw reports start with it alone and {most} mention it")
    third = number(c["items"][2][1])[0]
    for (w, pellet), k in sorted(low.items(), key=lambda t: -t[1]):
        if k > third and w not in names:
            left.append(f"{c['where']} most-recalls: {k} raw reports start with {w}{' (pellets)' if pellet else ''}, more than item 3")


def maker_check(c, maker):
    """Which Orange Book line belongs to a price row is the site's own matching, so only: does FDA list a line of this drug with that many companies?"""
    for name, shown in c["items"]:
        n["maker counts found in the Orange Book"] += 1; w = [x[:6] for x in words(name) if not x.isdigit()][:3]
        # "Peg-, sodium chloride..." is POLYETHYLENE GLYCOL in FDA's file, so names must share all words but the first may be spelled out
        lines = [len(v) for (i, *_), v in maker.items() if all(x in i for x in (w[1:] if w[0] == "peg" else w))]
        if number(shown)[0] not in lines:
            bad.append(f"{c['where']} few-makers: {name} {shown}, Orange Book lines have {sorted(set(lines))} companies")


def run(site):
    hub, home = (site / "rankings/index.html").read_text(), (site / "index.html").read_text()
    # the small charts: every amount a chart names must stand on that list's own page (Part D billions are rounded, so they are left to the card check)
    for m in re.finditer(r'<a class="go0" href="/rankings/([a-z0-9-]+)/">.*?aria-label="([^"]+)"', hub, re.S):
        full = exact((site / f"rankings/{m[1]}/index.html").read_text()); said = ""
        whole = {f"${round(usd(v)):,}" for v in re.findall(r"\$[\d,]+\.\d\d\b", full)} if m[1] == "highest-cost-per-person" else set(); said = html.unescape(m[2])
        said = said.split(" to ")[-1] if m[1].startswith("price-") else said   # a line starts 12 months back, only its end is on the list
        for v in re.findall(r"\$\d+(?:,\d{3})*(?:\.\d+)?(?![\d.]*\d? (?:billion|million))|(?<=: )[\d,]{7,}", said):
            n["chart amounts"] += 1
            if v not in full and v not in whole and v not in {f"${round(usd(z) + 1e-9, 2):,.2f}" for z in re.findall(r"\$[\d,]+\.\d{3,}", full)}:   # the exact price, rounded to cents
                bad.append(f"hub {m[1]}: the chart says {v}, the list page does not")
    cards, front = read_cards(hub, "hub"), read_cards(home, "home"); slugs = [c["slug"] for c in cards]
    if sorted(slugs) != sorted(SHAPE):
        bad.append(f"hub: {len(slugs)} readable cards; missing {sorted(set(SHAPE) - set(slugs))}, repeated {sorted({s for s in slugs if slugs.count(s) > 1})}")
    if sorted(c["group"] for c in front) != ["Gaps", "Medicare", "Price", "Supply"]:
        bad.append(f"home: groups are {[c['group'] for c in front]}, expected one of each")
    for g in ("Price", "Gaps", "Medicare", "Supply"):   # each card sits under its own heading
        m = re.search(rf"<h2[^>]*>(?:<svg.*?</svg>)?\s*{g}\s*</h2>(.*?)(?=<h2|</section>)", hub, re.S)
        got = {x["slug"] for x in read_cards(m[1], "hub section " + g)} if m else None
        if got != {c["slug"] for c in cards if c["group"] == g}:
            bad.append(f"hub: heading {g} holds {sorted(got) if got is not None else 'nothing, no such heading'}")
    pages = {}
    for s in SHAPE:
        if (site / f"rankings/{s}/index.html").exists():
            pages[s] = page_rows(site, s)
        else:
            bad.append(f"no page for /rankings/{s}/")
    same = {c["slug"]: c["html"] for c in cards}
    for c in front:
        n["home cards same as hub"] += 1
        if strip(c["html"]) != strip(same.get(c["slug"], "")):
            bad.append(f"home {c['slug']}: differs from the card on /rankings/")

    lat, pills, gap, fda = raw_nadac(); week, wk, yr = raw_changes(lat, fda); y, spend, claims, person = raw_medicare(); neg = raw_negotiated()
    gap_hero(site, gap); jump_hero(site, wk, week)
    sh = json.load(open(RAW / "shortages.json")); rc = json.load(open(RAW / "recalls.json")); since = {}
    for r in sh["results"]:
        if r["status"] == "Current":
            d = iso(r["initial_posting_date"]); since[r["generic_name"]] = min(since.get(r["generic_name"], d), d)
    day0 = {k: date.fromisoformat(v).toordinal() for k, v in since.items()}
    first = pages["longest-shortages"][0]; today = day0.get(first["name"], 0) + int(COLUMN["longest-shortages"](first))   # the day the site was built
    if not date.fromisoformat(sh["updated"][:10]).toordinal() <= today <= date.today().toordinal():
        bad.append(f"longest-shortages: days are counted to {date.fromordinal(max(today, 1))}, file is of {sh['updated']}")
    short = [(today - d, k, "", {k}, True) for k, d in day0.items()]; soon, maker = raw_orange(today)
    sold = " | ".join({x["ndcdescription"] + " " + fda.get(k[:9], {}).get("SUBSTANCENAME", "") for k, x in lat.items() if x["classificationforratesetting"][0] == "G"}).upper()
    generic_sold = lambda r: "expected" if all(i.split()[0] in sold for i in r[4].split("; ")) else None   # a generic in the price file: not "soon"
    raw = {"price-jumps-this-week": wk, "price-drops-this-week": wk, "price-jumps-this-year": yr, "price-drops-this-year": yr, "most-expensive-per-pill": pills, "cheapest-drugs": pills,
           "most-expensive-per-month": [(r[0] * 30, *r[1:]) for r in pills], "brand-generic-gap": gap, "negotiated-discounts": neg, "medicare-top-spending": spend, "most-prescribed-medicare": claims,
           "highest-cost-per-person": person, "longest-shortages": short, "going-generic-soon": soon}
    w = date.fromisoformat(week); asof = {date.fromisoformat(iso(x["asofdate"])) for x in list(lat.values())[:1]}
    ob, nf = (date.fromisoformat(json.load(open(RAW / f))[k][:10]) for f, k in (("orangebook.json", "date"), ("negotiated.json", "file_date")))
    dates = {"longest-shortages": {date.fromisoformat(sh["updated"][:10])}, "most-recalls": {date.fromisoformat(rc["updated"][:10])}, "going-generic-soon": {ob}, "few-makers": {ob} | asof, "negotiated-discounts": {nf}}
    for c in cards + front:
        n["cards"] += 1; s = c["slug"]
        if s not in pages:
            continue
        against_page(c, pages[s])
        if s in raw:
            against_raw(c, raw[s], generic_sold if s == "going-generic-soon" else None)
        elif s == "most-recalls":
            recall_check(c)
        else:
            maker_check(c, maker)
        d = re.search(DAY, c["when"])
        ok = str(y) in c["when"] if c["group"] == "Medicare" else d and date.fromordinal(number(d[0])[0]) in dates.get(s, asof | ({w} if "week" in s else set()))
        if not ok:
            bad.append(f"{c['where']} {s}: date line {c['when']!r} does not match the source file")


def gap_hero(site, gap):
    """Hero, next five, 30-pill columns and seals of the brand vs generic page."""
    t = exact((site / "rankings/brand-generic-gap/index.html").read_text()); two = lambda p: f"{float(f'{p:.1e}'):,.0f}% more" if p >= 1000 else f"{p:,.0f}% more"
    raw = sorted({(-r[0], r[1], min(r[3])) for r in gap}); m30 = re.compile(r"\$([\d,.]+)"); out = []
    for x in rows_of("nadac_latest.csv"):
        p, g = float(x["nadacperunit"]), float(x["correspondinggenericdrugnadacperunit"] or 0)
        if x["classificationforratesetting"][0] == "B" and g and p >= .1 and x["pricingunit"] == "EA" and re.search(r"\b(TAB|TABS|TABLET|CAP|CAPS|CAPSULE|CAPLET)\b", x["ndcdescription"]):
            out.append((p / g, p, g, x["ndcdescription"]))
    best = []
    for r in sorted(out, reverse=True):   # one line per brand
        if r[3].split()[0] not in [b[3].split()[0] for b in best]:
            best.append(r)
    h = t[t.index('class="band chero'):t.index('class="band ctabs')]; f = re.findall(r'<p class="fn">(.*?)</p><p class="fp">\$([\d,.]+)</p>.*?<i style="width:([\d.]+)%', h, re.S); seal = re.search(r'aria-label="The brand costs ([\d,.]+)% more', h)
    shown = [(strip(f[0][0]), float(f[0][1].replace(",", "")), float(f[1][1].replace(",", "")), seal[1])]
    for c in h.split('<div class="card nx">')[1:]:
        s = re.search(r'title="Exactly ([\d,.]+)%">(.*?)</span>', c); a, b = re.findall(r'<b class="(?:gold|grn)">\$([\d,.]+)</b>', c); shown.append((strip(re.search(r'class="tn"><b>(.*?)</b>', c)[1]), float(a.replace(",", "")), float(b.replace(",", "")), s[1]))
        if s[2] != two(cnt(s[1])):
            bad.append(f"gap card: seal {s[2]}, exact {s[1]}%")
    if len(shown) != 6 or abs(float(f[1][2]) / float(f[0][2]) - shown[0][2] / shown[0][1]) > 1e-4 or two(cnt(seal[1])).split()[0] not in h:
        bad.append(f"gap hero: {len(shown)} fighters, bars {f[0][2]} and {f[1][2]}, seal {seal[1]}")
    for (nm, a, b, p), (q, x, y, d) in zip(shown, best):
        n["gap hero and next five"] += 1
        if nm.split()[0].upper() != d.split()[0] or abs(a - x * 30) > 1e-6 or abs(b - y * 30) > 1e-6 or abs(cnt(p) - (q - 1) * 100) > .51:
            bad.append(f"gap hero: {nm} {a} {b} {p}%, the file has {d} {x * 30:.4f} {y * 30:.4f} {(q - 1) * 100:,.0f}%")
    if strip(f[1][0]).split()[0].upper() not in " ".join(x["ndcdescription"] for x in rows_of("nadac_latest.csv") if float(x["nadacperunit"]) == best[0][2] and x["classificationforratesetting"][0] == "G"):
        bad.append(f"gap hero: generic {strip(f[1][0])}")
    for tr in re.findall(r"<tr>(<td.*?)</tr>", t, re.S):
        n["gap rows"] += 1; c = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S); a, b = (float(m30.search(c[i])[1].replace(",", "")) for i in (4, 5)); s = re.search(r'title="Exactly ([\d,.]+)%">(.*?)</span>', c[3]); pill = re.search(r"\b(tablet|capsule)\b", strip(c[0]))
        ok = all(abs(usd(c[i]) - v * 30) < .00501 for i, v in ((1, a), (2, b))) if "$" in c[1] else not pill and "$" not in c[2]
        if not ok or abs(cnt(s[1]) - (a / b - 1) * 100) > .51 or s[2] != two((a / b - 1) * 100) or abs(usd(c[6]) - (a - b)) > .00501 or not any(abs(-r[0] - (a / b - 1) * 100) < 1e-6 for r in raw) and a >= .1:
            bad.append(f"gap row: {[strip(x) for x in c]}")


def jump_hero(site, wk, week):
    """The big card and the board of numbers 2 to 5 against Medicaid's own list of changes."""
    t = exact((site / "rankings/price-jumps-this-week/index.html").read_text()); h = t[t.index('class="band chero'):t.index("</section>")]; got = []
    for c in [h[:h.index('class="card board')]] + h[h.index("<ol start"):h.index("</ol>")].split("<li>")[1:]:
        nm = strip(re.search(r'class="(?:idrop|gn1)"><b>(.*?)</b>', c)[1]); pct = re.search(r"([\d.,]+)%</b>", c)[1]
        a, b, unit = re.search(r'title="Exactly \$([\d,.]+) → \$([\d,.]+) per (\w+)"', c).groups(); s = re.search(r'title="Exactly[^>]*>(?:<s>)?(.*?)(?:</s>)? → (?:<b>)?([^<]*)', c).groups(); got.append((nm, cnt(pct), cnt(a), cnt(b), unit, s))
    seen, rank = set(), []
    for r in sorted(wk, key=lambda r: -r[0]):   # the same product under several codes is one line
        k = min((x for x in r[3] if isinstance(x[0], float)))
        if k not in seen:
            seen.add(k); rank.append((r[0], k, r[1]))
    say = lambda v: f"${v:,.2f}" if v >= .9995 else f"{v * 100:.1f}\u00a2"
    for i, ((nm, pct, a, b, unit, s), (p, k, d)) in enumerate(zip(got, rank), 1):
        n["jump hero and board"] += 1; x = 30 if unit == "pill" else 1
        if (a, b) != k or not said_in(nm, d) or abs(pct - p) > (.51 if p >= 10 else .051) or s != (say(a * x), say(b * x)):
            bad.append(f"jump board {i}: {nm} {pct}% {a} to {b}, shown {s}; Medicaid's file has {d[:60]} {k} {p:.2f}%")
    if len(got) != 5 or not re.search(rf"{date.fromisoformat(week):%B} {date.fromisoformat(week).day}, {week[:4]}", h):
        bad.append(f"jump board: {len(got)} lines, week {week}")


def selftest():
    """Made-up cards, kept in memory: a right one must pass, and each broken one must be caught."""
    good = ('<div class="card rk up wm g lk"><span class="rg"><svg viewBox="0 0 1 1"><path d="M0 0"/></svg>Price</span><strong class="rt"><a class="go0" href="/rankings/price-jumps-this-week/">Jumps</a></strong><span class="r1"><b class="rn">Aaa <small>5 mg tablet</small></b>'
            '<b class="rv">Up 37%</b></span><span class="r2"><span>2. Bbb +35%</span> <span>3. Aaa 9 mg tablet +32%</span></span><span class="rl">See all 3 →</span><small class="rd">Dec 23, 2026</small></div>')
    row = lambda nm, tx, cls, a, b: dict(sec="generic-up", name=nm, text=tx, cls=cls, td=["", f"${a}", f"${b}"])
    page = [row("Aaa", "5 mg tablet", "G", 1, 1.37), row("Bbb", "1 mg", "B", 1, 1.35), row("Aaa", "9 mg tablet", "G", 1, 1.32)]
    raw = [(37.0, "AAA 5 MG TABLET", "G", {1}, True), (35.0, "BBB 1 MG", "B", {2}, True), (32.0, "AAA 9 MG TABLET", "G", {3}, True)]
    def faults(t, page=page, raw=raw):
        bad.clear()
        for c in read_cards(t, "test"):
            against_page(c, page); against_raw(c, raw)
        return len(bad)
    tests = {"good card": not faults(good), "no small": not faults(good.replace(" <small>5 mg tablet</small>", ""))}
    for what, a, b in (("tone", "rk up", "rk down"), ("bottle", "wm g", "wm b"), ("value", "Up 37%", "Up 39%"), ("order", "Bbb +35%", "Bbb +31%"), ("form", "+35%", "Up 35%"), ("count", "all 3", "all 4"),
                       ("strength", "Aaa 9 mg tablet", "Aaa"), ("name", "Bbb", "Ccc"), ("contract", '<strong class="rt">', "<strong>"), ("group", "Price<", "Supply<")):
        tests[what] = faults(good.replace(a, b)) > 0
    tests["missing from card"] = faults(good, raw=raw + [(36.0, "DDD 1 MG", "G", {4}, True)]) == 1
    tests["same drug again"] = not faults(good, raw=raw + [(36.0, "AAA 5 MG TAB", "G", {1}, True)])
    print("self-test:", tests); return all(tests.values())


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(not selftest())
    run(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else R / "site")
    print("compared:", dict(n)); print("See all:", "; ".join(f"{k} {v}" for k, v in rules.items()))
    left = list(dict.fromkeys(left)); print(len(left), "left out by the site"); print("\n".join(left[:25]))
    print(len(bad), "differences"); print("\n".join(bad[:40]))
    sys.exit(bool(bad) or n["cards"] < 20)
