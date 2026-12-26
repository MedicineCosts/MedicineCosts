"""Second opinion: reads prices back out of the finished pages and compares them with the raw government files,
using none of the site's own parsing code. Exit 1 on any difference."""
import json, csv, gzip, html, re, sys
from collections import defaultdict
from pathlib import Path
R = Path(__file__).resolve().parent.parent; bad, n = [], defaultdict(int)
usd = lambda s: round(float(s.replace("$", "").replace(",", "")), 6)
strip = lambda s: html.unescape(re.sub(r"<[^>]+>", "", s)).strip()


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


raw, gen = defaultdict(set), defaultdict(set)
for x in csv.DictReader(open(R / "data/raw/nadac_latest.csv")):
    raw[x["ndcdescription"]].add(float(x["nadacperunit"]))
    if x["correspondinggenericdrugnadacperunit"]:
        gen[x["ndcdescription"]].add(float(x["correspondinggenericdrugnadacperunit"]))
shown = defaultdict(set)
val = lambda s: float(s.strip("$\u00a2").replace(",", "")) * (.01 if s.endswith("\u00a2") else 1)
for f in (R / "site/drug").glob("*/index.html"):   # every row: Medicaid's own name from its Details, the exact rate from the title, the rounded one as shown
    for tb in re.findall(r"<table.*?</table>", f.read_text(), re.S):
        heads = [strip(x) for x in re.findall(r"<th\b[^>]*>(.*?)</th>", tb, re.S)]
        col = lambda s: next((i for i, h in enumerate(heads) if h.startswith(s)), None)
        ip, i30, ig, im = col("Pharmacies pay"), col("For 30 pills"), next((i for i, h in enumerate(heads) if "eneric" in h and "pay" not in h.lower() and "more" not in h.lower()), None), next((i for i, h in enumerate(heads) if "more" in h.lower()), None)
        if ip is None:
            continue
        for tr in re.findall(r"<tr>(<td.*?)</tr>", tb, re.S):
            td = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S); nm = re.search(r"<b>Medicaid&#(?:x27|39);s name:</b> (.*?)</p>", tr, re.S)
            if not nm:
                continue
            def cell(i):   # (exact, shown)
                if i is None:
                    return None
                e = re.search(r'title="Exactly (\$[\d,.]+)"', td[i]); s = strip(td[i])
                return (val(e[1]) if e else val(s), s) if re.fullmatch(r"\$[\d,.]+|[\d.]+\u00a2", s) or e else None
            d = html.unescape(nm[1]).strip(); c = cell(ip)
            if not c:
                bad.append(f"{f.parent.name}: {d} has no readable price"); continue
            p, said = c; n["prices"] += 1; shown[d].add(p)
            if p not in raw.get(d, ()):
                bad.append(f"{f.parent.name}: {d} shows {p}, file has {raw.get(d)}")
            if not said.startswith("under") and abs(val(said) - p) > (.00501 if said[0] == "$" else .000501):
                bad.append(f"{f.parent.name}: {d} reads {said}, exact {p}")
            z = cell(i30)
            if z:
                n["30-pill totals"] += 1
                if abs(z[0] - p * 30) > .00501:
                    bad.append(f"{f.parent.name}: {d} 30 pills {z[1]}")
            g = cell(ig)
            if g:
                n["brand-generic pairs"] += 1
                if g[0] not in gen[d]:
                    bad.append(f"{f.parent.name}: {d} generic {g[0]} vs {gen[d]}")
                m = re.search(r'title="Exactly ([\d.,]+)%">([\d,]+|under 1)% more', td[im] if im is not None else "")
                if m:
                    true = (p / g[0] - 1) * 100; s_ = usd(m[2]) if m[2][0] != "u" else 0; n["brand gaps"] += 1
                    if abs(usd(m[1]) - true) > .51 or abs(s_ - true) > (max(.51, true * .0501) if true >= 1000 else 1):
                        bad.append(f"{f.parent.name}: {d} brand costs {m[2]}% more, file gives {true:.1f}%")
missing = [(d, p) for d, ps in raw.items() for p in ps if p not in shown[d]]
hidden = {d for d, _ in missing}
print(f"prices in Medicaid's file: {sum(map(len, raw.values())):,}; not displayed under their own name: {len(missing):,}")

top = {}
for x in csv.DictReader(open(R / "data/raw/partd.csv", encoding="utf-8-sig")):
    y = max(int(k[-4:]) for k in x if k.startswith("Tot_Spndng_"))
    if x["Mftr_Name"] == "Overall" and x[f"Tot_Spndng_{y}"]:
        top[x["Brnd_Name"].rstrip("*"), x["Gnrc_Name"]] = (float(x[f"Tot_Spndng_{y}"]), x[f"Tot_Clms_{y}"], x[f"Tot_Benes_{y}"])
t = (R / "site/medicare-spending/index.html").read_text()
sec = t[t.index('id="t100"'):t.index('id="growth"')]
got = [[strip(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)] for tr in re.findall(r"<tr>(<td.*?)</tr>", sec, re.S)]
def short_(v):
    return next((f"${v / k:.1f}{w}" for k, w in ((1e9, "B"), (1e6, "M")) if v >= k), f"${v:,.0f}" if v >= 1000 else f"${v:,.2f}")
for tr in re.findall(r"<tr>(<td data-s.*?)</tr>", t, re.S):   # shortened money: the text, the full number on hover and the number it sorts by must agree
    for s_, h_, x_ in re.findall(r'<td data-s="([^"]+)" title="([^"]+)"[^>]*>(.*?)</td>', tr, re.S):
        n["short money"] += 1
        if short_(float(s_)) != strip(x_).lstrip("+") or abs(float(s_) - usd(h_.lstrip("+"))) > .51:
            bad.append(f"Medicare short money: {s_} {h_} {strip(x_)}")
for g, m_ in zip(got, re.findall(r'title="([^"]+)"[^>]*><b>', sec)):
    g[1] = m_   # the full number behind "$20.8B"
for g, v in zip(got, sorted(top.values(), reverse=True)):
    n["Medicare top 100"] += 1
    if g[1:4] != [f"${v[0]:,.0f}", f"{float(v[1]):,.0f}", f"{float(v[2]):,.0f}" if v[2] else "n/a"]:
        bad.append(f"Medicare: {g} vs {v}")
if len(got) != 100:
    bad.append(f"Medicare top 100 has {len(got)} rows")

geo = defaultdict(float); yr = max(int(f.stem[-4:]) for f in (R / "data/raw").glob("geo_*.csv"))
for x in csv.DictReader(open(R / f"data/raw/geo_{yr}.csv", encoding="utf-8-sig", errors="replace")):
    if x["Prscrbr_Geo_Lvl"] == "State":
        geo[x["Prscrbr_Geo_Desc"]] += float(x["Tot_Drug_Cst"] or 0)
t = exact((R / "site/states/index.html").read_text())
for s, v in re.findall(r'<a href="/state/[^"]+">([^<]+)</a>(?:<small>.*?</small>)?</td><td><b>(?:<span title=")?\$([\d,]+)', t):
    n["states"] += 1
    if abs(float(v.replace(",", "")) - geo[s]) > 1:
        bad.append(f"state {s}: {v} vs {geo[s]}")
# the state map, recounted from the two CMS files
clm = defaultdict(float); drug = defaultdict(lambda: defaultdict(float)); ppl = {x["BENE_STATE_DESC"]: float(x["PRSCRPTN_DRUG_TOT_BENES"]) for x in csv.DictReader(open(R / "data/raw/enrollment.csv")) if x["YEAR"] == str(yr) and x["PRSCRPTN_DRUG_TOT_BENES"][:1].isdigit()}
for x in csv.DictReader(open(R / f"data/raw/geo_{yr}.csv", encoding="utf-8-sig", errors="replace")):
    if x["Prscrbr_Geo_Lvl"] == "State":
        clm[x["Prscrbr_Geo_Desc"]] += float(x["Tot_Clms"] or 0); drug[x["Prscrbr_Geo_Desc"]][x["Brnd_Name"].rstrip("*")] += float(x["Tot_Drug_Cst"] or 0)
got = [html.unescape(x) for x in re.findall(r"<title>([^<]+ per person, [^<]+)</title>", (R / "site/index.html").read_text())]; who = [g.split(":")[0] for g in got]
rk = lambda f: {s: i for i, s in enumerate(sorted(who, key=lambda s: -f(s)), 1)}
rp, rt_, rc_ = rk(lambda s: geo[s] / ppl[s]), rk(lambda s: geo[s]), rk(lambda s: clm[s])
for g, s in zip(got, who):
    n["state map"] += 1; m = max(drug[s], key=drug[s].get); v = geo[s]; tot = f"${v / 1e9:.1f} billion" if v >= 1e9 else f"${v / 1e6:.1f} million"
    if g != f"{s}: ${geo[s] / ppl[s]:,.0f} per person, #{rp[s]}, top drug {m}. Total {tot}, #{rt_[s]}. {clm[s] / 1e6:.1f} million prescriptions, #{rc_[s]}.":
        bad.append(f"state map: {g}")
if len(got) != 51:
    bad.append(f"state map has {len(got)} places")
if n["states"] != 51:
    bad.append(f"{n['states']} states")

cmp_ = defaultdict(set)
for x in csv.DictReader(open(R / "data/raw/nadac_changes.csv")):
    cmp_[float(x["oldnadacperunit"] or 0), float(x["newnadacperunit"] or 0)].add(round(float(x["percentchange"] or 0), 1))
for f in (R / "site/price-changes").glob("20??-??-??/index.html"):
    for tr in re.findall(r"<tr>(<td.*?)</tr>", exact(f.read_text()), re.S):
        c = [strip(z) for z in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        n["weekly changes"] += 1
        if (usd(c[1]), usd(c[2])) not in cmp_:
            bad.append(f"{f.parent.name}: {c}")

# the price changes page and its four full lists: exact prices against Medicaid's file, then what is shown against the exact prices
def m2(v):
    return f"${v:,.2f}" if v >= .9995 else f"{v * 100:.1f}¢" if v >= .0005 else "under 0.1¢"
main_ = (R / "site/price-changes/index.html").read_text(); lists = {k: (R / f"site/price-changes/{k}/index.html").read_text() for k in ("generics-up", "generics-down", "brands-up", "brands-down")}
for k, pg in {"main": main_, **lists}.items():
    trs = re.findall(r'<tr><td>.*?</tr>', pg, re.S)
    if k != "main" and f">{len(trs):,} products" not in pg or k == "main" and len(trs) > 100:
        bad.append(f"price changes {k}: {len(trs)} rows, count not as written")
    for tr in trs:
        n["price changes page"] += 1; g = re.search(r'title="Exactly (\S+) → (\S+) per (\w+)"><s>(.*?)</s> → <b>(.*?)</b><small>(.*?)</small>', tr)
        a_, b_ = usd(g[1]), usd(g[2]); pill = g[3] == "pill"; q = [f"${v * 30:,.2f}" for v in (a_, b_)] if pill else [m2(a_), m2(b_)]
        df = re.search(r'class="\w+c">([+−])(.*?)<small>', tr); pct_ = abs(b_ / a_ - 1) * 100; up_ = b_ > a_; shown = re.search(r'class="tag (\w+)">\w+ ([\d,.]+)%', tr)
        if (a_, b_) not in cmp_ or [g[4], g[5]] != q or (pill and g[6] != f"{m2(a_)} → {m2(b_)} a pill") or df[1] != ("+" if up_ else "−") or df[2] != m2(abs(b_ - a_)) or (shown and ((shown[1] == "up") != up_ or abs(float(shown[2].replace(",", "")) - pct_) > .51)):
            bad.append(f"price changes {k}: {g.groups()} {df.groups()} {shown and shown.groups()}")
        ln = re.search(r'data-k="(.*?)" data-c="(.*?)" data-v="(.*?)"', tr)
        if ln:
            n["12-week lines"] += 1; seq = []
            for z in ln[3].split(";"): seq.append(z or seq[-1])
            if len(seq) != 13 or seq[-1] != m2(b_) or (ln[1] == "#c4170f") != up_:
                bad.append(f"price changes {k}: line of {g.groups()}")
hist = defaultdict(set)
for f in sorted((R / "data/history").glob("20??.csv.gz")):
    y = int(f.name[:4])
    nm = {r[0]: r[1] for r in csv.reader(gzip.open(str(f).replace(".csv.gz", ".names.csv.gz"), "rt"))}
    page = R / f"site/price-changes/{y}/index.html"
    if not page.exists():
        continue
    have = {float(r[2]) for r in csv.reader(gzip.open(f, "rt")) if r[0] != "ndc"}
    for tr in re.findall(r"<tr>(<td.*?)</tr>", exact(page.read_text()), re.S):
        c = [strip(z) for z in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        n["yearly changes"] += 1
        if usd(c[1]) not in have or usd(c[2]) not in have:
            bad.append(f"{y}: {c}")
# shortages: one row per name on FDA's list, counted and dated again from the raw file
from datetime import date, datetime
sh = json.load(open(R / "data/raw/shortages.json")); posted = defaultdict(lambda: defaultdict(list)); low = lambda s: " ".join(s.lower().split())
for x in sh["results"]:
    posted[x["status"]][low(x["generic_name"])].append(datetime.strptime(x["initial_posting_date"], "%m/%d/%Y").date())
t = exact((R / "site/shortages/index.html").read_text()); built = set()
for tab, status, words_ in (("cur", "Current", "currently in shortage"), ("disc", "To Be Discontinued", "to be discontinued"), ("res", "Resolved", "resolved")):
    m = re.search(rf'<div class="ptp" id="{tab}"[^>]*>(.*?)(?=<div class="ptp"|</section>)', t, re.S); want = posted[status]; seen = []
    if not m:
        bad.append(f"shortages: no tab {tab}"); continue
    heads = [strip(h) for h in re.findall(r"<th\b[^>]*>(.*?)</th>", m[1], re.S)]
    for tr in re.findall(r"<tr>(<td.*?)</tr>", m[1], re.S):
        c = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S); r_ = dict(zip(heads, map(strip, c))); n["shortage rows"] += 1
        name = low(strip(re.sub(r'<span class="n">\d+</span>|<small>.*?</small>', "", c[0], flags=re.S))); seen.append(name)
        if name not in want:
            bad.append(f"shortages {tab}: {name} is not on FDA's list as {status}"); continue
        d0 = min(want[name]); built.add(date.fromordinal(d0.toordinal() + int(r_["Days"].replace(",", ""))))
        if datetime.strptime(r_["First posted"], "%b %d, %Y").date() != d0:
            bad.append(f"shortages {tab}: {name} first posted {r_['First posted']}, file has {d0}")
    said = re.search(rf"<b>([\d,]+)</b>\s*{words_}", t)
    if len(seen) != len(want) or len(set(seen)) != len(seen) or said and int(said[1].replace(",", "")) != len(want):
        bad.append(f"shortages {tab}: {len(seen)} rows, {len(set(seen))} names, heading says {said and said[1]}, FDA's file has {len(want)} names")
if len(built) != 1 or not date.fromisoformat(sh["updated"][:10]) <= min(built) <= date.today():   # every row counts its days to the same day
    bad.append(f"shortages: days are counted to {sorted(map(str, built))[:5]}, file is of {sh['updated']}")
m = re.search(r'<b class="x upc">([\d,]+)</b><strong>drugs in shortage now', (R / "site/index.html").read_text())
if not m or int(m[1].replace(",", "")) != len(posted["Current"]):
    bad.append(f"home: {m and m[1]} drugs in shortage, FDA's file has {len(posted['Current'])} names")
# ---------------------------------------------------------------- the one-screen heroes and the going-generic timeline
flat = lambda s: re.sub(r"[^a-z0-9]", "", re.sub(r"\(.*?\)", "", s).lower())
page_ = lambda u: exact((R / f"site/{u}/index.html").read_text())
hero_ = lambda t: t[t.index('class="band chero'):t.index("</section>")]
near = lambda a, b, tol=.00501: abs(a - b) <= tol
def differ(ok, what, *said):
    n["hero facts"] += 1
    if not ok:
        bad.append(what + ": " + ", ".join(map(str, said)))
def product_(s):   # "5 SYRINGE in 1 CARTON / 3 mL in 1 SYRINGE" holds 5 x 3 mL
    out = 1.0
    for q in re.findall(r"(?:^|/)\s*([\d.]+) [^/]*? in 1 ", s):
        out *= float(q)
    return round(out, 4)
nadac = list(csv.DictReader(open(R / "data/raw/nadac_latest.csv"))); packs, prod9 = {}, {}
for x in csv.DictReader(open(R / "data/raw/ndc_package.txt", encoding="latin-1"), delimiter="\t"):
    a, b, c = x["NDCPACKAGECODE"].split("-"); packs[a.zfill(5) + b.zfill(4) + c.zfill(2)] = x["PACKAGEDESCRIPTION"]
for x in csv.DictReader(open(R / "data/raw/ndc_product.txt", encoding="latin-1"), delimiter="\t"):
    a, b = x["PRODUCTNDC"].split("-"); prod9[a.zfill(5) + b.zfill(4)] = x
week_ = datetime.strptime(nadac[0]["asofdate"], "%m/%d/%Y").date(); then = week_.replace(year=week_.year - 1).isoformat(); before_ = {}
for y in (week_.year - 1, week_.year):
    for r in csv.reader(gzip.open(R / f"data/history/{y}.csv.gz", "rt")):
        if r[0] != "ndc" and r[1] <= then and r[1] > before_.get(r[0], ("",))[0]:
            before_[r[0]] = (r[1], float(r[2]))
partd = [x for x in csv.DictReader(open(R / "data/raw/partd.csv", encoding="utf-8-sig")) if x["Mftr_Name"] == "Overall"]; Y_ = max(int(k[-4:]) for k in partd[0] if k.startswith("Tot_Spndng_"))
partb = list(csv.DictReader(open(R / "data/raw/partb.csv", encoding="utf-8-sig", errors="replace"))); BY_ = max(int(k[-4:]) for k in partb[0] if k.startswith("Tot_Spndng_"))
bigs = lambda v: f"${v / 1e9:.1f} billion" if v >= 1e9 else f"${v / 1e6:.1f} million"

# insulin: the biggest drop in a year, the cheapest vial and pens of 100 units/mL
h = hero_(page_("insulin")); ins = [x for x in nadac if "INSULIN" in prod9.get(x["ndc"][:9], {}).get("SUBSTANCENAME", "").upper()]
fell = sorted((float(x["nadacperunit"]) / before_[x["ndc"]][1] - 1, before_[x["ndc"]][1], float(x["nadacperunit"]), x["ndcdescription"]) for x in ins if x["ndc"] in before_)
name, said, a_, b_ = re.search(r'class="idrop"><b>(.*?)</b> <b class="\w+">\w+ ([\d.]+)%</b>.*?Exactly \$([\d.,]+) → \$([\d.,]+)', h, re.S).groups(); p0 = fell[0]
differ((usd(a_), usd(b_)) == p0[1:3] and p0[3].startswith(strip(name).upper()) and near(-p0[0] * 100, float(said), .51), "insulin hero", strip(name), said, a_, b_, "the file's biggest drop is", p0)
for kind, pat in (("Cheapest vial", r"\bVL\b|\bVIAL\b"), ("Cheapest pens", r"PEN\b|SOLOSTAR|FLEXTOUCH")):
    m = re.search(kind + r'</p>.*?title="Exactly \$([\d.,]+) per mL">\$([\d.,]+)</b> <small>(.*?)</small>.*?<b>(.*?)</b> <small>\$([\d.,]+) per mL', h, re.S)
    u100 = [x for x in ins if x["pricingunit"] == "ML" and re.search(pat, x["ndcdescription"]) and sum(float(v) for v in prod9[x["ndc"][:9]]["ACTIVE_NUMERATOR_STRENGTH"].split("; ")) == 100]
    x = min(u100, key=lambda x: float(x["nadacperunit"])); amounts = {product_(packs[z["ndc"]]) for z in u100 if z["nadacperunit"] == x["nadacperunit"] and z["ndc"] in packs}; size = 1.0
    for q in re.findall(r"[\d.]+", m[3]): size *= float(q)
    differ(usd(m[1]) == float(x["nadacperunit"]) and size in amounts and near(usd(m[2]), usd(m[1]) * size) and near(usd(m[5]), usd(m[1])) and strip(m[4]).split()[-1].upper() in x["ndcdescription"], "insulin hero " + kind, m.groups(), "the file has", x["ndcdescription"], x["nadacperunit"], amounts)

# inhalers: Medicare's top five, and one inhaler of Anoro next to its generic
t = page_("inhalers"); h = hero_(t); inh = {flat(x["PROPRIETARYNAME"]) for x in prod9.values() if "RESPIRATORY (INHALATION)" in x["ROUTENAME"] and x["PRODUCTTYPENAME"].startswith("HUMAN PRESCRIPTION") and len(flat(x["PROPRIETARYNAME"])) > 3}
own = lambda s: any(flat(s).startswith(z) or z.startswith(flat(s)) for z in inh)
five = sorted(((float(x[f"Tot_Spndng_{Y_}"]), x["Brnd_Name"].rstrip("*"), float(x[f"Tot_Clms_{Y_}"])) for x in partd if x[f"Tot_Spndng_{Y_}"] and own(x["Brnd_Name"])), reverse=True)[:5]
bars = [(strip(a), b, float(w)) for a, b, w in re.findall(r'<li><span>(.*?)</span><b>(.*?)</b><i style="width:([\d.]+)%', h)]
for (nm_, v, w), (v0, n0, _) in zip(bars, five):
    differ(nm_ == n0 and v == bigs(v0) and near(w, v0 / five[0][0] * 100, .051), "inhaler bar", nm_, v, w, "Part D has", n0, f"{v0:,.0f}")
differ(len(bars) == 5 and f"${five[0][0]:,.0f}" in h and f"Medicare spent {bigs(five[0][0])} on one inhaler." in h and f"{five[0][2] / 1e6:.1f}M prescriptions" in h, "inhaler headline", five[0])
# Two foil strips, one blister from each per dose, by section 16 of the FDA labels of Anoro, Trelegy, Breo and the generics of Anoro and Breo. The FDA file counts doses, Medicaid prices a blister
TWO = r"^(ANORO|TRELEGY|BREO)\b|^UMECLIDINIUM.*VILANTEROL|^FLUTICASONE.*VILANTEROL"
m = re.search(r'title="Exactly \$([\d.,]+) per blister, 60 blisters">\$([\d.,]+)<.*?title="Exactly \$([\d.,]+) per blister, 60 blisters">\$([\d.,]+)<.*?The brand costs <b><span title="Exactly ([\d.,]+)%">(\d+)% more', h, re.S); eb, pb_, eg, pg_, ex, sh_ = map(usd, m.groups())
anoro = {(float(x["nadacperunit"]), float(x["correspondinggenericdrugnadacperunit"] or 0)) for x in nadac if x["ndcdescription"].startswith("ANORO")}
differ((eb, eg) in anoro and near(pb_, eb * 60) and near(pg_, eg * 60) and near(ex, (eb / eg - 1) * 100, .06) and near(sh_, ex, .51), "Anoro and its generic", m.groups(), "the file has", anoro)
seen = 0
for tr in re.findall(r"<tr>(<td.*?)</tr>", t[t.index('id="all"'):t.index('id="medicare"')], re.S):
    c = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S); d = strip(c[-1]); m = re.match(r"\$([\d,.]+)<small>1 inhaler, (\d+) doses", c[3])
    if re.search(TWO, d) or m:
        rate = usd(re.search(r"\$([\d,.]+)", c[2])[1]); k = 2 if re.search(TWO, d) else 1; seen += k == 2
        doses = {product_(packs[x["ndc"]]) for x in nadac if x["ndcdescription"] == d and x["ndc"] in packs}
        differ(m and float(m[2]) in doses and near(usd(m[1]), rate * int(m[2]) * k), "inhaler package", d, strip(c[3]), f"{rate} x {doses} x {k}")
differ(seen >= 5, "inhalers with two strips on the page", seen)

# shortages: the five longest and the three counts
h = hero_(page_("shortages")); day_ = min(built); long5 = sorted((min(v), k) for k, v in posted["Current"].items())[:5]; bars = [(strip(a), b, float(w)) for a, b, w in re.findall(r'<li><span>(.*?)</span><b>(.*?)</b><i style="width:([\d.]+)%', h)]
for (nm_, v, w), (d0, k) in zip(bars, long5):
    tie = [z for z, q in posted["Current"].items() if min(q) == d0]; k_ = (day_ - d0).days
    differ(any(flat(nm_)[:6] in flat(z) for z in tie) and v == f"{k_ / 365.25:.1f} years" and near(w, k_ / (day_ - long5[0][0]).days * 100, .051), "shortage bar", nm_, v, w, "FDA has", k, d0)
m = re.search(r'class="upc">(Almost )?(\d+) years and counting</b>.*?in shortage since (\w+ \d+, \d{4})', h, re.S); d0 = long5[0][0]; yrs = (day_ - d0).days / 365.25
differ(len(bars) == 5 and len({b[0] for b in bars}) == 5 and datetime.strptime(m[3], "%B %d, %Y").date() == d0 and (0 < int(m[2]) - yrs < .1 if m[1] else 0 <= yrs - int(m[2]) < 1), "shortage headline", m.groups(), d0, round(yrs, 2))
differ([int(x) for x in re.findall(r"<span><b>(\d+)</b> ", h)] == [len(posted[s]) for s in ("Current", "To Be Discontinued", "Resolved")], "shortage counts", re.findall(r"<span><b>(\d+)</b> ", h))

# going generic: every card against the Orange Book, NADAC, Part D and Part B
t = page_("going-generic"); ends = defaultdict(list); kind = defaultdict(lambda: defaultdict(set)); OBP = [x for x in csv.DictReader(open(R / "data/raw/ob_products.txt", encoding="latin-1"), delimiter="~")]
for f_, col_, w_ in (("ob_patent.txt", "Patent_Expire_Date_Text", "patent"), ("ob_exclusivity.txt", "Exclusivity_Date", "exclusivity")):
    for x in csv.DictReader(open(R / f"data/raw/{f_}", encoding="latin-1"), delimiter="~"):
        if x[col_].strip() and x.get("Delist_Flag", "") != "Y":   # patents the company asked FDA to take off the list do not count
            ends[x["Appl_Type"] + x["Appl_No"], x["Product_No"]].append((datetime.strptime(x[col_].strip(), "%b %d, %Y").date(), w_))
last, rx_ = {}, defaultdict(set)
for x in OBP:
    if x["Appl_Type"] == "N" and x["Type"] != "DISCN":
        k = flat(x["Trade_Name"]); rx_[k].add(x["Type"])
        for z in ends["N" + x["Appl_No"], x["Product_No"]]:
            last[k] = max(last.get(k, z), z)
rates, spend_ = defaultdict(lambda: defaultdict(set)), defaultdict(dict)
for x in nadac:
    q = prod9.get(x["ndc"][:9])
    if x["classificationforratesetting"][0] == "B" and q:
        rates[flat(q["PROPRIETARYNAME"])][float(x["nadacperunit"])].add(product_(packs.get(x["ndc"], "")))
        rates[flat(q["PROPRIETARYNAME"] + q["PROPRIETARYNAMESUFFIX"])][float(x["nadacperunit"])].add(product_(packs.get(x["ndc"], "")))
for part, rs, y in (("Part B", partb, BY_), ("Part D", partd, Y_)):
    for x in rs:
        if x[f"Tot_Spndng_{y}"]:
            k = flat(x["Brnd_Name"].rstrip("*")); spend_[k].setdefault(part, []).append(float(x[f"Tot_Spndng_{y}"]))
def med_name(who):
    """Medicare writes some names shorter or longer than FDA: "Clinolipid" for "Clinolipid 20%", "Signifor Lar" for "Signifor Lar Kit", "Venlafaxine Besylate ER"."""
    k = flat(who); k2 = flat(re.sub(r"\s+(\d+%|Kit)$", "", who)); return next((x for x in (k, k2, k + "er") if x in spend_), k)
def money_card(who, price_, med_):
    k = flat(who); m = re.match(r'<b title="Exactly \$([\d,.]+) per [^"]*">(\S+)</b> <small>(.*?)</small>', price_)
    if m:
        r_, shown_, size = usd(m[1]), m[2], m[3]; v = usd(shown_) if shown_[0] == "$" else float(shown_[:-1]) / 100; q = 30.0 if size == "30 pills" else 1.0
        if size[0].isdigit() and size != "30 pills":
            two = re.search(TWO, who.upper())
            for z in re.findall(r"[\d.]+", size): q *= float(z)
            if q * 1.0 not in rates[k][r_] or two:
                q = q * (2 if two else 1)
        ok = r_ in rates[k] and near(v, r_ * q, .00501 if shown_[0] == "$" else .000501); whole = {max(z) for z in rates[k].values()}
        differ(ok, "going generic price", who, m.groups(), "NADAC has", dict(rates[k]))
        if size[0].isdigit() and size != "30 pills" and q < max(whole):
            differ(False, "going generic price is for a small pack", who, m.groups(), "FDA also lists", sorted(whole))
    else:
        differ(k not in rates, "going generic, no price shown", who, "NADAC has", dict(rates.get(k, {})))
    m = re.match(r'<b title="(\$[\d,]+), Medicare (Part [BD]), (\d{4}), before rebates">(.*?)</b>', med_); have = spend_.get(med_name(who), {})
    if m:
        top_ = max((max(v), p_) for p_, v in have.items()) if have else (0, ""); differ(near(usd(m[1]), top_[0], .51) and m[2] == top_[1] and int(m[3]) == (Y_ if m[2] == "Part D" else BY_) and m[4] == (short_(top_[0]) if top_[0] >= 1e6 else m[1]), "going generic Medicare", who, m.groups(), have)
    else:
        like = {z: v for z, v in spend_.items() if len(min(z, k, key=len)) >= 8 and (z.startswith(k) or k.startswith(z))}   # "Signifor Lar Kit" is "Signifor Lar" at CMS
        differ(not like, "going generic, no Medicare amount shown", who, "CMS has", like)
cards_ = [(strip(re.search(r'class="tn"><b>(.*?)</b>', c, re.S)[1]), *re.search(r"<p><b>(\w+ \d+, \d{4})</b><br>(.*?) ends</p>", c).groups(), *re.findall(r"<dd[^>]*>(.*?)</dd>", c, re.S)) for c in re.findall(r'<div class="card tmc">(.*?)</dl>', t, re.S)]
dt = lambda s: datetime.strptime(s, "%B %d, %Y").date()
for who, when, what, price_, med_ in cards_:
    n["going generic cards"] += 1; z = last.get(flat(who)); differ(z and z[0] == dt(when) and any(w_ == what for d_, w_ in [z]) and "RX" in rx_[flat(who)], "going generic date", who, when, what, "Orange Book has", z); money_card(who, price_, med_)
differ([dt(c[1]) for c in cards_] == sorted(dt(c[1]) for c in cards_) and all(re.search(rf"<h3>{dt(c[1]):%B %Y}</h3>", t) for c in cards_), "going generic order or month headings")
tab_ = [(strip(re.sub(r"<small>.*?</small>", "", c[0], flags=re.S)), strip(c[1]), strip(c[2])) for c in (re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S) for tr in re.findall(r"<tr>(<td.*?)</tr>", t[t.index('id="all"'):], re.S))]
differ(tab_ == [c[:3] for c in cards_], "going generic: table and timeline differ", len(tab_), len(cards_))
sold_ = " | ".join({x["ndcdescription"] + " " + prod9.get(x["ndc"][:9], {}).get("SUBSTANCENAME", "") for x in nadac if x["classificationforratesetting"][0] == "G"}).upper(); lim_ = date.fromordinal(day_.toordinal() + 730); ing_ = defaultdict(set)
for x in OBP:
    if x["Appl_Type"] == "N":
        ing_[flat(x["Trade_Name"])].add(x["Ingredient"])
for k, z in last.items():   # nothing left out, unless a generic of all its ingredients is in the price file
    if "RX" in rx_[k] and day_ <= z[0] <= lim_ and k not in {flat(c[0]) for c in cards_} and not any(all(i.split()[0] in sold_ for i in g.split("; ")) for g in ing_[k]):
        differ(False, "going generic leaves out", k, z, ing_[k])
h = hero_(t); m = re.search(r'class="idrop"><b>(.*?)</b></p><p class="days"><b data-until="([\d-]+)">(\d+)</b> days</p><p class="isub">until its last listed (\w+) ends, <b>(.*?)</b>', h, re.S); first_ = next(c for c in cards_ if "<b title" in c[3])
differ((strip(m[1]), m[5], m[4]) == first_[:3] and m[2] == dt(first_[1]).isoformat() and int(m[3]) == (dt(first_[1]) - day_).days, "going generic hero", m.groups(), first_[:3])
differ(re.search(r'title="(.*?)">(.*?)</b> <small>(.*?)</small>', h).groups() == re.search(r'title="(.*?)">(.*?)</b> <small>(.*?)</small>', first_[3]).groups() and ("<b title" not in first_[4] or re.search(r'title="(.*?)"', first_[4])[1] in h), "going generic hero price")
sooner = re.search(r"Sooner, but with no pharmacy price: (.*?)</small>", h); want_ = [c[0] for c in cards_[:cards_.index(first_)]]
differ([re.sub(r" \(.*", "", z).strip() for z in strip(sooner[1]).split("), ")] == want_ if sooner else not want_, "going generic hero, sooner brands", want_)
# home page, ticker and price of the week
home = (R / "site/index.html").read_text(); rows = list(csv.DictReader(open(R / "data/raw/nadac_latest.csv")))
home = re.sub(r'<a class="(?:nl|go0)" href="[^"]*">([^<]*)</a>', r"\1", home)   # names are links
def pair(brand, pb, pg, k=30, c=2):
    n["home prices"] += 1
    near = lambda raw, shown: abs(float(raw) * k - usd(shown)) < .5 * 10 ** -c + 1e-6
    if not any(x["ndcdescription"].startswith(brand.upper()) and x["correspondinggenericdrugnadacperunit"] and near(x["nadacperunit"], pb) and near(x["correspondinggenericdrugnadacperunit"], pg) for x in rows):
        bad.append(f"home: {brand} {pb} / {pg}")
OB = list(csv.DictReader(open(R / "data/raw/ob_products.txt", encoding="latin-1"), delimiter="~"))
def hero(top_, sec):
    m = re.search(r'class="nm"><span>([^,<]+), the.*?big">(\$[\d,.]+).*?big">(\$[\d,.]+)', top_, re.S); pair(*m.groups())
    # "One month of the brand = N years of the generic", its bottles and its FDA count
    brand, form = re.search(r"One month of (.+?) <span>", sec)[1], re.search(r"and generic (.+?), ([\d.]+) (\w+) ([\w -]+)\. ", sec).groups()
    pb, pg = re.findall(r"<b class=\"\w+\">(\$[\d,.]+)</b>[,.]", sec)[:2]; pair(brand, pb, pg)
    want = {int(float(x["nadacperunit"]) / float(x["correspondinggenericdrugnadacperunit"]) + 1e-9) for x in rows if x["ndcdescription"].startswith(brand.upper()) and x["correspondinggenericdrugnadacperunit"] and abs(float(x["nadacperunit"]) * 30 - usd(pb)) < .0051 and abs(float(x["correspondinggenericdrugnadacperunit"]) * 30 - usd(pg)) < .0051}
    months = int(re.search(r"beside (\d+) bottle", sec)[1]); span = strip(re.search(r"<span>= (.+?)</span>", sec)[1]); num = float(span.split()[0])
    if months not in want or sec.count("<i></i>") != min(months, 240) or (abs(num - months / 12) > .0501 if "year" in span else num != months):
        bad.append(f"home: {brand} months {months}, {span}, file gives {want}")
    rated = re.search(r'FDA rates <b class="grn">(\d+)</b>.*?\(code ([^)]+)\)', sec)
    if rated:
        *how, base = form[3].upper().replace("-", " ").split(); df = base + (", " + " ".join(how) if how else "") + ";ORAL"   # "tablet" is not "tablet, extended release"
        mg = f"{float(form[1]) / 1000:g}MG" if form[2] == "mcg" else form[1] + form[2].upper()   # FDA writes 112 mcg as 0.112MG
        ob = {x["Appl_No"] for x in OB if x["Ingredient"].startswith(form[0].upper()) and ";" not in x["Ingredient"] and re.match(rf"(EQ )?{re.escape(mg)}(?![\w.])", x["Strength"]) and x["DF;Route"] == df and x["Appl_Type"] == "A" and x["Type"] != "DISCN" and {c.strip() for c in x["TE_Code"].split(",")} & set(rated[2].split(", "))}
        if len(ob) != int(rated[1]):
            bad.append(f"home: {form}: FDA rates {rated[1]} generics, Orange Book has {len(ob)}")
    n["month picture"] += 1
sec = home[home.index('class="band look"'):]; hero(home, sec[:sec.index("</section>")])
plain = lambda s: re.sub(r'<a class="(?:nl|go0)" href="[^"]*">([^<]*)</a>', r"\1", s)
for d in json.loads((R / "site/data/hero-pairs.json").read_text()):   # the drug of every hour
    hero(plain(d["nums"]), plain(d["look"])); n["hourly heroes"] += 1
for g in re.findall(r'class="ans"><span class="x">(\$[\d,.]+)</span>.*?<small>([^:]+): (\$[\d,.]+)\.', home, re.S):
    pair(g[1], g[2], g[0])
m = re.search(r'class="fact">.*?<b class="x">([^<]+)</b>.*?The brand \(([^)]+)\): <b class="x">([^<]+)</b>', home, re.S)
money = lambda s: "$" + str(float(s[:-1]) / 100) if s.endswith("¢") else s
if "under" not in m[1]:
    pair(m[2], money(m[3]), money(m[1]), 1)
pcs = {(x["effectivedate"], round(abs(float(x["percentchange"] or 0)), 1), float(x["percentchange"] or 0) > 0) for x in csv.DictReader(open(R / "data/raw/nadac_changes.csv"))}
new = max((d for d, *_ in pcs), key=lambda d: d[6:] + d[:5]); pcs = {z for z in pcs if z[0] == new}
tick = re.findall(r'class="([ud])"><span aria-hidden="true">.</span><i class="vh">\w+</i> ([\d.]+)%', home[:home.index("</ul>")])
for u, p in tick:
    n["ticker"] += 1
    if not any(abs(q - float(p)) < .11 and w == (u == "u") for _, q, w in pcs):
        bad.append(f"ticker {u} {p}")
if len(tick) != 20:
    bad.append(f"ticker has {len(tick)} items")
print("compared:", dict(n)); print(len(bad), "differences"); print("\n".join(bad[:25]))
# far fewer than usual means this script no longer reads the pages, not that all is well
few = [k for k, least in {"prices": 4000, "30-pill totals": 2000, "brand-generic pairs": 400, "weekly changes": 1000, "yearly changes": 2000, "price changes page": 200, "hourly heroes": 9, "shortage rows": 50, "hero facts": 40, "going generic cards": 20}.items() if n[k] < least]
if few:
    print("too few compared:", few)
sys.exit(bool(bad or few))
