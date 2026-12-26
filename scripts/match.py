"""Ties Medicare, FDA and negotiated-price records to the drug pages. No match is reported as no match."""
import csv, re
from collections import Counter, defaultdict
from datetime import date
from common import *
from names import *

DR = read_json(BUILD / "drugs.json"); DRUGS = DR["drugs"]
NAMES = read_json(BUILD / "names.json"); TITLES = read_json(BUILD / "titles.json"); ING = read_json(BUILD / "ingredients.json"); N9 = read_json(BUILD / "ndc_drug.json")
fl = lambda s: float(s) if s not in ("", None, "*") else None
SHORT = defaultdict(list)
for n in NAMES:
    SHORT[n.split(" ")[0]].append(n)


def agrees(slug, gnrc):
    """At least one real ingredient word must agree, or the name match is thrown away."""
    g = [w[:8] for w in re.split(r"[^a-z]+", gnrc.lower()) if len(w) >= 4 and w not in SALT]
    i = " ".join(ING.get(slug, []))
    return not g or any(w in i for w in g)


_cache = {}


def find(brand, gnrc):
    k = (brand, gnrc)
    if k not in _cache:
        _cache[k] = _find(brand, gnrc)
    return _cache[k]


def _find(brand, gnrc):
    parts = [plain(x) for x in re.split(r"/", gnrc.replace("*", "")) if x.strip()]
    g_words = [re.split(r"[^a-z]+", p)[0] for p in parts]
    cands = Counter()
    for n in (plain(brand), plain(re.sub(r"\(.*?\)", "", brand)), plain(gnrc.replace("/", " "))):
        for s, c in NAMES.get(n, {}).items():
            if agrees(s, gnrc):
                cands[s] += c
        if cands:
            break
    if not cands:   # combination names: every ingredient word must be present, and nothing extra
        for s, ing in ING.items():
            if len(ing) == len(parts) and all(any(i.startswith(w[:7]) for i in ing) for w in g_words if len(w) >= 4) and all(len(w) >= 4 for w in g_words):
                full = [p for p in parts if any(i == p for i in ing)]
                cands[s] += 1 + 5 * len(full) + (3 if s in DRUGS else 0)
    if not cands:
        return None
    # prefer the drug whose ingredient count equals what Medicare lists, then one with a price page
    return max(cands, key=lambda s: (len(ING[s]) == len(parts), s in DRUGS, cands[s], -len(s)))


def generic_name(brand, gnrc, slug):
    w = [x for x in plain(brand).split() if len(x) > 3]
    i = " ".join(ING.get(slug, [])).replace("-", " ").split()
    return bool(w) and all(any(q.startswith(x) for q in i) for x in w)


# ---- Part D
meta = read_json(RAW / "partd.json"); Y = meta["year"]; YS = list(range(Y - 4, Y + 1))
partd, total = [], 0
for x in csv.DictReader(open(RAW / "partd.csv", encoding="utf-8-sig")):
    if x["Mftr_Name"] != "Overall":
        continue
    e = dict(name=x["Brnd_Name"].rstrip("*"), generic=x["Gnrc_Name"], drug=find(x["Brnd_Name"], x["Gnrc_Name"]),
             spend=[fl(x[f"Tot_Spndng_{y}"]) for y in YS], claims=fl(x[f"Tot_Clms_{Y}"]), people=fl(x[f"Tot_Benes_{Y}"]), units=fl(x[f"Tot_Dsg_Unts_{Y}"]),
             per_unit=fl(x[f"Avg_Spnd_Per_Dsg_Unt_Wghtd_{Y}"]), per_claim=fl(x[f"Avg_Spnd_Per_Clm_{Y}"]), per_person=fl(x[f"Avg_Spnd_Per_Bene_{Y}"]))
    e["is_generic"] = bool(e["drug"]) and generic_name(e["name"], e["generic"], e["drug"])
    total += e["spend"][-1] or 0
    partd.append(e)
hit = sum(e["spend"][-1] or 0 for e in partd if e["drug"])
print(f"Part D {Y}: {len(partd)} names, {sum(bool(e['drug']) for e in partd)} matched = {hit / total:.1%} of spending")
print("  largest unmatched:", [(e["name"], e["generic"]) for e in sorted((e for e in partd if not e["drug"]), key=lambda e: -(e["spend"][-1] or 0))[:12]])
by_drug = defaultdict(list)
for i, e in enumerate(partd):
    if e["drug"]:
        by_drug[e["drug"]].append(i)

# ---- what Medicare paid per pill, row by row (only when the name and release type agree)
EQ = {"xl": "24hr", "la": "24hr", "cd": "24hr"}
n_rate = 0
for slug, d in DRUGS.items():
    es = [partd[i] for i in by_drug.get(slug, [])]
    units = {(r["cls"], r["mark"]): set() for r in d["rows"]}
    for r in d["rows"]:
        units[r["cls"], r["mark"]].add(r["pill"])
    for r in d["rows"]:
        r["medicare"] = None
        if not r["pill"]:
            continue
        # Medicare averages every form sold under a name. If injections, creams or liquids are a real part of it,
        # the average is not a per-pill figure (Ozempic pens vs tablets), so show no figure at all.
        kin = [q for q in d["rows"] if q["cls"] == r["cls"] and (r["cls"] == "G" or plain(q["brand"]) == plain(r["brand"]))]
        other = sum(len(q["ndcs"]) for q in kin if not q["pill"])
        if other and (r["cls"] == "B" or other > 0.15 * sum(len(q["ndcs"]) for q in kin if q["pill"])):
            continue
        er = r["er"] or "extended" in r["form"]
        same_salt = [q for q in d["rows"] if q["pill"] and q["cls"] == "G" and q["salt"] == r["salt"]]
        all_er = all(q["er"] for q in same_salt)   # e.g. metoprolol succinate is only sold as ER, so Medicare does not write ER
        got = []
        for e in es:
            rel = release(e["name"])
            if r["cls"] == "B":
                a, b = plain(e["name"]), plain(r["brand"])
                desc_rel = release(r["desc"]) & release("xr xl sr la cd odt er")
                ok = a == b and (rel & release("xr xl sr la cd odt er")) == desc_rel
            else:
                m = {r["mark"].lower()} - {""}
                ok = e["is_generic"] and (bool(rel & m) if m and any(release(q["name"]) & m for q in es if q["is_generic"]) else
                                          ((bool(rel - {"dr", "odt"}) == er or er and all_er and r["salt"]) and not (rel & {"xl", "sr", "la", "cd", "osmotic", "gastric", "12hr"} and not m)))
                ok = ok and (("odt" in rel) == ("dissolving" in r["form"]))
                if len(d["rows"]) and r["extra"] and ok:   # salts sold separately (succinate / tartrate) must agree
                    words = [w for w in re.split(r"[ ,/]+", r["extra"].lower()) if w in SALT and w not in ("hydrochloride", "sodium")]
                    named = [w for w in re.split(r"[^a-z]+", (e["name"] + " " + e["generic"]).lower()) if w in SALT and w not in ("hcl", "sodium", "hydrochloride")]
                    ok = not (words and named) or bool(set(words) & set(named))
            if ok and e["per_unit"] and e["units"]:
                got.append(e)
        if len(got) == 1:
            r["medicare"] = dict(per_unit=got[0]["per_unit"], name=got[0]["name"]); n_rate += 1
        elif len(got) > 1:
            r["medicare"] = dict(per_unit=round(sum(e["spend"][-1] for e in got) / sum(e["units"] for e in got), 6), name=", ".join(e["name"] for e in got)); n_rate += 1
print(f"Medicare per-pill figure for {n_rate} of {sum(r['pill'] for d in DRUGS.values() for r in d['rows'])} pill rows")

# ---- Part B
BY = read_json(RAW / "partb.json")["year"]; partb = []
for x in csv.DictReader(open(RAW / "partb.csv", encoding="utf-8-sig")):
    g = x["Gnrc_Name"].rstrip("*")
    partb.append(dict(code=x["HCPCS_Cd"], desc=x["HCPCS_Desc"], name=x["Brnd_Name"].rstrip("*"), generic=g, drug=find(x["Brnd_Name"], x["Gnrc_Name"]) if g else None,
                      spend=[fl(x[f"Tot_Spndng_{y}"]) for y in range(BY - 4, BY + 1)], people=fl(x[f"Tot_Benes_{BY}"]), claims=fl(x[f"Tot_Clms_{BY}"]),
                      per_unit=fl(x[f"Avg_Spndng_Per_Dsg_Unt_{BY}"]), per_person=fl(x[f"Avg_Spndng_Per_Bene_{BY}"])))
print("Part B", BY, len(partb), "rows,", sum(bool(e["drug"]) for e in partb), "matched")

# ---- states
SY = sorted(int(y) for y in read_json(RAW / "states.json"))
SKIP = {"National", "Unknown", "", "Foreign Country", "Puerto Rico", "Guam", "Virgin Islands", "Northern Mariana Islands", "American Samoa"}
st = defaultdict(lambda: dict(total={}, claims={}, drugs=defaultdict(lambda: dict(cost={}, claims=0, people=None, prescribers=0))))
drug_state = defaultdict(lambda: defaultdict(lambda: [0, 0]))
for y in SY:
    for x in csv.DictReader(open(RAW / f"geo_{y}.csv", encoding="utf-8-sig", errors="replace")):
        s = x["Prscrbr_Geo_Desc"]
        if x["Prscrbr_Geo_Lvl"] != "State" or s in SKIP or s.startswith("Armed"):
            continue
        c, n = fl(x["Tot_Drug_Cst"]) or 0, fl(x["Tot_Clms"]) or 0
        t = st[s]
        t["total"][y] = t["total"].get(y, 0) + c
        t["claims"][y] = t["claims"].get(y, 0) + n
        e = t["drugs"][x["Brnd_Name"].rstrip("*"), x["Gnrc_Name"]]
        e["cost"][y] = e["cost"].get(y, 0) + c
        if y == SY[-1]:
            e["claims"] += n; e["people"] = fl(x["Tot_Benes"]); e["prescribers"] = fl(x["Tot_Prscrbrs"])
            slug = find(x["Brnd_Name"], x["Gnrc_Name"])
            if slug:
                drug_state[slug][s][0] += c; drug_state[slug][s][1] += n
enrolled = {x["BENE_STATE_DESC"]: round(float(x["PRSCRPTN_DRUG_TOT_BENES"])) for x in csv.DictReader(open(RAW / "enrollment.csv")) if x["YEAR"] == str(SY[-1]) and re.fullmatch(r"[\d.]+", x["PRSCRPTN_DRUG_TOT_BENES"])}   # yearly average
assert not set(st) - set(enrolled), f"no {SY[-1]} enrollment for {sorted(set(st) - set(enrolled))}"
states = {}
for s, t in st.items():
    es = [dict(name=k[0], generic=k[1], drug=find(*k), cost=[v["cost"].get(y) for y in SY], claims=v["claims"], people=v["people"], prescribers=v["prescribers"]) for k, v in t["drugs"].items() if SY[-1] in v["cost"]]
    es_c = sorted(es, key=lambda e: -e["cost"][-1])[:100]; es_n = sorted(es, key=lambda e: -e["claims"])[:50]
    es_p = sorted((e for e in es if e["people"]), key=lambda e: -e["cost"][-1] / e["people"])[:25]
    states[s] = dict(total=[t["total"][y] for y in SY], claims=[t["claims"][y] for y in SY], names=len(es), enrolled=enrolled[s], top=es_c, most=es_n, per_person=es_p)
assert len(states) == 51, sorted(states)
print("states", len(states), SY)

# ---- FDA shortages and recalls
sh = read_json(RAW / "shortages.json"); rc = read_json(RAW / "recalls.json")
dt = lambda s: f"{s[6:]}-{s[:2]}-{s[3:5]}" if s and "/" in s else (f"{s[:4]}-{s[4:6]}-{s[6:]}" if s else "")
short = defaultdict(list)
for r in sh["results"]:
    o = r["openfda"]
    slug = None
    for n in [r.get("package_ndc", "")] + o.get("product_ndc", []):
        if n.count("-") >= 1 and ndc11(n)[:9] in N9:
            slug = N9[ndc11(n)[:9]]; break
    gn = re.sub(r"\s+(Injection|Tablet|Capsule|Solution|Cream|Ointment|Suspension|Powder|Gel|Patch|Kit|Aerosol|Spray|Liquid|Syrup|Film|Implant|Inhalant|Emulsion|Granule|Lotion)\b.*$", "", r["generic_name"])
    slug = slug or find(gn, gn)
    short[slug or "", r["generic_name"], r["status"]].append(r)
shortages = []
for (slug, name, status), v in short.items():
    shortages.append(dict(drug=slug or None, name=name, status=status, since=min(dt(r["initial_posting_date"]) for r in v), updated=max(dt(r.get("update_date", "")) for r in v),
                          reason="; ".join(sorted({r["shortage_reason"] for r in v if r.get("shortage_reason")}))[:300], packages=len(v), form=v[0].get("dosage_form", ""),
                          companies=sorted({r["company_name"] for r in v}), available=sum("available" == (r.get("availability") or "").lower() for r in v)))
recalls = []
for r in rc["results"]:
    o = r["openfda"]; slug = None
    nd = o.get("product_ndc", []) + re.findall(r"\b\d{4,5}-\d{3,4}(?:-\d{1,2})?\b", r["product_description"])
    for n in nd:
        s = N9.get(ndc11(n)[:9])
        if s and (o or any(w[:7] in r["product_description"].lower() for i in ING[s] for w in i.split() if len(w) > 3)):
            slug = s; break
    if not slug and "pellet" not in r["product_description"].lower():
        head = re.split(r"\b\d|,|\(|\bUSP\b|\b(?:Delayed|Extended)[- ]Release\b|\bTablets?\b|\bCapsules?\b|\bInjection\b|\bInjectable\b|\bfor\b|\bOral\b", r["product_description"], flags=re.I)[0]
        slug = next(iter(NAMES.get(plain(head), {})), None) if len(head) > 4 else None
    recalls.append(dict(drug=slug, cls=r["classification"], status=r["status"], date=dt(r["report_date"]), started=dt(r.get("recall_initiation_date", "")), firm=r["recalling_firm"],
                        reason=r["reason_for_recall"], product=r["product_description"], number=r["recall_number"], event=r["event_id"]))
recalls.sort(key=lambda r: r["date"], reverse=True)
print(f"shortages {len(shortages)} lines, {sum(bool(s['drug']) for s in shortages)} matched; recalls {len(recalls)}, {sum(bool(r['drug']) for r in recalls)} matched")

# ---- negotiated prices
us = lambda s: f"{s[6:]}-{s[:2]}-{s[3:5]}" if s else ""
prices = defaultdict(dict)
for x in csv.DictReader(open(RAW / "negotiated.csv", encoding="utf-8-sig", errors="replace")):
    a, b = us(x["MFP Effective Date"]), us(x["MFP End Date"])
    if a and x["Single MFP per 30 DES"] and not (b and b < a):
        k = (int(x["IPAY"]), x["Selected Drug Name"].split(";")[0].strip().upper())
        prices[k].setdefault(a[:4], float(x["Single MFP per 30 DES"]))
neg = []
for x in csv.DictReader(open(LOOKUP / "negotiated_fact_sheets.csv")):
    y = int(x["year"]); first = x["drug"].split(";")[0].strip().upper()
    p = prices.get((y, first)) or prices.get((y, next((k[1] for k in prices if k[0] == y and first in k[1]), ""))) or {}
    official = float(x["negotiated"]) if x["negotiated"] else None
    if official and p.get(x["year"]) not in (official, None):
        raise SystemExit(f"negotiated price disagrees between CMS file and fact sheet: {x['drug']} {p} vs {official}")
    slug = find(x["drug"].split(";")[0], x["ingredient"])
    neg.append(dict(x, year=y, negotiated=official, list=float(x["list"]) if x["list"] else None, by_year=p, drug_slug=slug,
                    pct=round((1 - official / float(x["list"])) * 100) if official else None))
print("negotiated:", len(neg), "unmatched:", [n["drug"] for n in neg if not n["drug_slug"]])

write_json(BUILD / "drugs.json", DR)
write_json(BUILD / "medicare.json", dict(year=Y, years=YS, partd=partd, total=total, by_drug=by_drug, partb=partb, partb_year=BY))
write_json(BUILD / "states.json", dict(years=SY, states=states, by_drug={k: {s: [round(v[0], 2), v[1]] for s, v in d.items()} for k, d in drug_state.items()}))
write_json(BUILD / "fda.json", dict(shortages=shortages, shortages_updated=sh["updated"], recalls=recalls, recalls_updated=rc["updated"]))
write_json(BUILD / "negotiated.json", dict(rows=neg, file_date=read_json(RAW / "negotiated.json")["file_date"]))
