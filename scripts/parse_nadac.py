"""Joins Medicaid prices with FDA's directory and Orange Book, groups them into drugs,
works out history and changes, and writes data/build/*.json. Exits 1 if anything looks wrong."""
import csv, gzip, re, sys
from bisect import bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, timedelta
from statistics import median_low
from common import *
from names import *
from fetch_nadac import iso

STATE = ROOT / "data" / "state"
STATE.mkdir(exist_ok=True)


def gz(path):
    with gzip.open(path, "rt", newline="") as f:
        rd = csv.reader(f)
        next(rd)
        yield from rd


def pct(old, new):
    return round((new - old) / old * 100, 2)


def one_year(y):
    """Same product (NDC) at the start and the end of a year, then one line per Medicaid description."""
    first, last = {}, {}
    cut = f"{y}-01-08"
    for ndc, eff, p in gz(HISTORY / f"{y}.csv.gz"):
        if eff <= cut and (ndc not in first or eff > first[ndc][0]):
            first[ndc] = (eff, float(p))
        if eff <= f"{y}-12-31" and (ndc not in last or eff > last[ndc][0]):
            last[ndc] = (eff, float(p))
    names = {r[0]: r[1:] for r in gz(HISTORY / f"{y}.names.csv.gz")}
    prev = HISTORY / f"{y - 1}.names.csv.gz"
    before = {r[0]: r[2] for r in gz(prev)} if prev.exists() else {}
    newest = max(e for e, _ in last.values())
    alive = (date.fromisoformat(newest) - timedelta(days=62)).isoformat()
    g = defaultdict(list)
    for ndc, (_, a) in first.items():
        e, b = last.get(ndc, ("", 0))
        if e >= alive and ndc in names and before.get(ndc, names[ndc][1]) == names[ndc][1] and a > 0 and b > 0:
            g[tuple(names[ndc][:3])].append((ndc, a, b))
    out = []
    for (desc, unit, cls), v in g.items():
        v.sort(key=lambda x: x[2] / x[1])
        _, a, b = v[(len(v) - 1) // 2]   # the middle product's own two prices, never a mix of two products
        out.append(dict(desc=desc, unit=unit, brand=cls.startswith("B"), old=a, new=b, pct=pct(a, b), ndcs=[x[0] for x in v]))
    return y, newest, out


def main():
    D = Directory()
    latest = list(csv.DictReader(open(RAW / "nadac_latest.csv")))
    week = iso(latest[0]["asofdate"])
    bad = [x for x in latest if float(x["nadacperunit"]) <= 0 or re.search(r"\bTEST (DRUG|ROW|NDC)\b", x["ndcdescription"])]
    if bad:
        sys.exit(f"{len(bad)} bad rows, e.g. {bad[0]}")

    # 1. tie each priced product to an FDA product; same Medicaid description = same drug
    by_desc = defaultdict(Counter)
    for x in latest:
        p = D.p.get(x["ndc"][:9])
        x["cls"] = "B" if x["classificationforratesetting"].startswith("B") else "G"
        if p:
            by_desc[x["ndcdescription"], x["cls"]][x["ndc"][:9]] += 1
    brands_in_dir = defaultdict(Counter)
    for k, p in D.p.items():
        brands_in_dir[p["brand"].upper()][k] += 1
    dropped = []

    def rep(desc, cls):
        """Most common (drug, salt, strength, form) among products that carry this description."""
        c = by_desc.get((desc, cls)) or by_desc.get((desc, "G" if cls == "B" else "B"))
        if c:
            v = Counter()
            for k, n in c.items():
                p = D.p[k]
                v[p["mol"], p["salts"], tuple(p["parts"]), p["form"]] += n
            top = v.most_common(1)[0][0]
            k = next(k for k in sorted(c) if (D.p[k]["mol"], D.p[k]["salts"], tuple(D.p[k]["parts"]), D.p[k]["form"]) == top)
            return D.p[k], True
        w = desc.split()
        for n in range(len(w), 0, -1):
            name = " ".join(w[:n])
            if len(name) >= 5 and name in brands_in_dir:
                mols = Counter(D.p[k]["mol"] for k in brands_in_dir[name])
                if len(mols) == 1:
                    return D.p[next(iter(brands_in_dir[name]))], False
        return None, False

    reps, groups = {}, defaultdict(list)
    for x in latest:
        k = (x["ndcdescription"], x["cls"])
        if k not in reps:
            reps[k] = rep(*k)
        p, exact = reps[k]
        if not p:
            dropped.append(x)
            continue
        own = D.p.get(x["ndc"][:9])
        brand = (own or p)["brand"] if x["cls"] == "B" else ""
        strength = tuple(p["parts"]) if exact else (x["ndcdescription"],)
        key = (p["mol"], p["salts"], strength, p["form"], marker(x["ndcdescription"], p["form"]), x["pricingunit"], x["cls"], brand.upper())
        groups[key].append(x)

    # different prices inside one group (often package sizes) stay separate rows, never averaged
    rows = []
    for key, v in groups.items():
        clusters = defaultdict(list)
        for x in v:
            clusters[float(x["nadacperunit"])].append(x)
        for price, xs in clusters.items():
            rows.append(dict(key=key, price=price, xs=xs, split=len(clusters) > 1))
    print(f"{len(latest):,} priced products -> {len(rows):,} rows; {len(dropped)} not matched to FDA and left out")

    # 2. history for the products still sold
    mine = {x["ndc"] for r in rows for x in r["xs"]}
    owner = defaultdict(set)
    for i, r in enumerate(rows):
        for x in r["xs"]:
            owner[x["ndcdescription"], x["cls"], x["pricingunit"]].add(i)
    older = defaultdict(set)   # codes no longer sold that carried exactly the same description
    for f in HISTORY.glob("20??.names.csv.gz"):
        for ndc, desc, unit, cls, _ in gz(f):
            o = owner.get((desc, "B" if cls.startswith("B") else "G", unit))
            if ndc not in mine and o and len(o) == 1:
                older[next(iter(o))].add(ndc)
    for i, r in enumerate(rows):
        r["old"] = older[i]
    mine |= {n for v in older.values() for n in v}
    hist, listed = defaultdict(list), defaultdict(set)   # listed: which yearly file each price appears in
    for f in sorted(HISTORY.glob("20??.csv.gz")):
        for ndc, eff, p in gz(f):
            if ndc in mine:
                hist[ndc].append((eff, float(p)))
                listed[ndc, eff].add(int(f.name[:4]))
    H = {k: ([e for e, _ in v], [p for _, p in v]) for k, v in ((k, sorted(set(v))) for k, v in hist.items())}
    grid = [f"{y}-{m:02}-01" for y in range(2013, int(week[:4]) + 1) for m in range(1, 13)]
    grid = [g for g in grid if "2013-12-01" <= g <= week]

    def at(ndc, day):
        e, p = H.get(ndc, ((), ()))
        i = bisect_right(e, day) - 1
        return p[i] if i >= 0 and e[i] >= f"{int(day[:4]) - 1}{day[4:]}" else None   # ignore prices over a year old

    def held(ndc, day):
        """Like at(), but only if the price did not lapse: one still in force on January 1 is repeated in that year's file."""
        e, _ = H.get(ndc, ((), ()))
        i = bisect_right(e, day) - 1
        if i >= 0:
            nxt = e[i + 1] if i + 1 < len(e) else week
            if any(nxt > f"{y}-01-08" and y not in listed[ndc, e[i]] for y in range(int(e[i][:4]) + 1, int(nxt[:4]) + 1)):
                return None
        return at(ndc, day)

    # 3. Orange Book
    ob, ob_lines = defaultdict(list), defaultdict(list)
    for x in tsv("ob_products.txt", delim="~"):
        x["key"] = (x["Ingredient"], x["DF;Route"], x["Strength"])
        ob[x["Appl_Type"] + x["Appl_No"]].append(x)
        ob_lines[x["key"]].append(x)
    ends = defaultdict(list)
    for f, c in (("ob_patent.txt", "Patent_Expire_Date_Text"), ("ob_exclusivity.txt", "Exclusivity_Date")):
        for x in tsv(f, delim="~"):
            if x[c].strip() and x.get("Delist_Flag", "") != "Y":
                ends[x["Appl_Type"] + x["Appl_No"], x["Product_No"]].append((datetime.strptime(x[c].strip(), "%b %d, %Y").date().isoformat(), "patent" if "patent" in f else "exclusivity"))

    def numbers(s):
        return sorted({round(float(n.replace(",", "")), 5) for n in re.findall(r"\d[\d,]*\.?\d*|\.\d+", s)})

    def ob_for(p):
        m = re.match(r"(NDA|ANDA|BLA)(?:.*?)(\d{5,6})$", p["appl"])
        if not m or m[1] == "BLA":
            return []
        v = ob.get(("A" if m[1] == "ANDA" else "N") + m[2].zfill(6), [])
        if len(v) <= 1:
            return v
        want = numbers(" ".join(re.sub(r"/.*", "", s) for s in p["parts"]))
        return [x for x in v if set(want) and set(want) <= set(numbers(x["Strength"]))]

    ful = defaultdict(set)
    for x in csv.DictReader(open(RAW / "ful.csv")):
        if x["ACA FUL"]:
            ful[ndc11(x["NDC"])].add(float(x["ACA FUL"]))
    ful_month = f"{x['Year']}-{int(x['Month']):02}"

    # 4. finish each row
    drugs, brand_rows, year_ago = {}, defaultdict(list), f"{int(week[:4]) - 1}{week[4:]}"
    salts = defaultdict(set)
    for r in rows:
        salts[r["key"][0]].add(r["key"][1])
    ndc_row = {}
    for r in rows:
        mol, salt, parts, frm, mark, unit, cls, _ = r["key"]
        ndcs = sorted({x["ndc"] for x in r["xs"]})
        prods = {n[:9]: D.p[n[:9]] for n in ndcs if n[:9] in D.p}
        ing = D.ingredients(mol)
        any_p = next(iter(prods.values()), None)
        if any_p and len(any_p["subs"]) == len(parts) and set(any_p["subs"]) == set(ing):
            parts = [parts[any_p["subs"].index(i)] for i in ing]
        desc = Counter(x["ndcdescription"] for x in r["xs"]).most_common(1)[0][0]
        label = " / ".join(parts) if 0 < len(parts) <= 4 else ""
        same = {re.sub(r"^\S+ ", "", p) for p in parts}
        if len(parts) > 1 and len(same) == 1 and label:
            label = "-".join(p.split(" ")[0] for p in parts) + " " + same.pop()
        # when FDA lists a salt weight but Medicaid prices "10 MEQ" or the base weight, use Medicaid's strength
        said = re.findall(r"([\d.,]*\d) ?(MG|MCG|MEQ|GM|G|UNITS?)\b(?!/)", desc)
        if len(parts) == 1 and unit == "EA" and frm.endswith(("tablet", "capsule")) and len(said) == 1 and num(said[0][0].replace(",", "")) != label.split(" ")[0] and "/" not in desc:
            label = num(said[0][0].replace(",", "")) + " " + {"MG": "mg", "MCG": "mcg", "MEQ": "mEq", "GM": "g", "G": "g"}.get(said[0][1], "units")
        exact = label != desc
        label = squash(f"{label} {frm}") if label and exact else desc
        extra = [mark if mark not in frm else ""] + ([salt] if len(salts[mol] - {""}) > 1 and salt else [])
        ob_hits = [(p, x) for p in prods.values() for x in ob_for(p)]
        te = Counter(x["TE_Code"] for _, x in ob_hits if x["TE_Code"])
        lines = {x["key"] for _, x in ob_hits}
        codes = {c.strip() for t in te for c in t.split(",")}
        sizes = sorted({(z[0], z[2]) for z in (pack_size(D.pack.get(n)) for n in ndcs) if z and z[1] in ("mL", "g")})
        size = ", ".join(z for _, z in sizes[:3]) + (" and others" if len(sizes) > 3 else "")
        if r["split"]:
            who = sorted({p["labeler"] for p in prods.values()}, key=str.lower)
            num_codes = sorted(c for c in codes if c[-1].isdigit())
            if num_codes and len(num_codes) < 3:
                extra.append("FDA code " + "/".join(num_codes))
            extra.append(size if size and not (unit == "EA") else "" if num_codes and len(num_codes) < 3 else ("by " + ", ".join(who[:2]) + (f" and {len(who) - 2} more" if len(who) > 2 else "")) if who else desc)
        extra = ", ".join(e for e in extra if e)
        series = []
        for g in grid + [week]:
            v = [p for p in (at(n, g) for n in ndcs) if p] or [p for p in (at(n, g) for n in r["old"]) if p]
            series.append(median_low(v) if v else None)
        series[-1] = r["price"]
        ya = [p for p in (held(n, year_ago) for n in ndcs) if p] or [p for p in (held(n, year_ago) for n in r["old"]) if p]
        corr = sorted({float(x["correspondinggenericdrugnadacperunit"]) for x in r["xs"] if x["correspondinggenericdrugnadacperunit"]})
        equal = [y for k in lines for y in ob_lines[k]]
        if any(c[-1].isdigit() for c in codes):   # AB1, AB2...: only the same number is rated equivalent
            equal = [y for y in equal if codes & {c.strip() for c in y["TE_Code"].split(",")}]
        makers = sorted({y["Applicant_Full_Name"] for y in equal if y["Appl_Type"] == "A" and y["Type"] != "DISCN"})
        rated = [y for y in equal if y["Appl_Type"] == "A" and y["Type"] != "DISCN" and y["TE_Code"].startswith("A")]
        ref = Counter(y["Trade_Name"] for y in equal if y["Appl_Type"] == "N" and y["RLD"] == "Yes" and y["TE_Code"])
        by_maker = {}
        for p in prods.values():
            code = sorted({x["TE_Code"] for q, x in ob_hits if q is p and x["TE_Code"]})
            by_maker.setdefault(p["labeler"], set()).update(code)
        fu = sorted({f for n in ndcs for f in ful.get(n, ())})
        name = (nice(any_p["brand"]) if any_p else nice(re.split(r"\s+[\d.]", desc)[0])) if cls == "B" else ""
        row = dict(id=re.sub(r"[^a-z0-9]+", "-", f"{name} {label} {extra} ".lower()).strip("-"), label=label, extra=extra, desc=desc, unit=unit, size=size, salt=salt if len(salts[mol] - {""}) > 1 else "",
                   price=r["price"], brand=name, cls=cls, pill=unit == "EA" and frm.endswith(("tablet", "capsule")), form=frm, mark=mark,
                   er=any(p["er"] for p in prods.values()), otc=all(x["otc"] == "Y" for x in r["xs"]), ndcs=ndcs,
                   year_ago=median_low(ya) if ya else None, generic_price=corr[0] if len(corr) == 1 else None,
                   series=series, sold_by={k: sorted(v) for k, v in sorted(by_maker.items(), key=lambda t: t[0].lower())},
                   te=[c for c, _ in te.most_common()], ref=ref.most_common(1)[0][0] if ref else "", makers=len(makers),
                   rated=len({y["Appl_No"] for y in rated}), rated_codes=sorted({c.strip() for y in rated for c in y["TE_Code"].split(",")} & codes),
                   ful=fu[0] if len(fu) == 1 else None, names=sorted({p["brand"] for p in prods.values()}),
                   appl=sorted({p["appl"] for p in prods.values() if p["appl"]}))
        d = drugs.setdefault(D.slug(mol), dict(slug=D.slug(mol), name=D.title(mol), ingredients=ing, rows=[]))
        d["rows"].append(row)
        for n in ndcs:
            ndc_row[n] = (d["slug"], row["id"], cls)
    seen_id = Counter()
    for d in drugs.values():
        seen_id.clear()
        d["rows"].sort(key=lambda r: (r["cls"] == "B", not r["pill"], r["brand"], r["form"], r["mark"], numbers(r["label"])[:3] or [0]))
        for r in d["rows"]:
            seen_id[r["id"]] += 1
            if seen_id[r["id"]] > 1:
                r["id"] += f"-{seen_id[r['id']]}"
    ndc_row = {n: (d["slug"], r["id"], r["cls"]) for d in drugs.values() for r in d["rows"] for n in r["ndcs"]}

    # 5. weekly changes, straight from Medicaid's comparison file
    weeks = defaultdict(dict)
    for x in csv.DictReader(open(RAW / "nadac_changes.csv")):
        a, b = float(x["oldnadacperunit"] or 0), float(x["newnadacperunit"] or 0)
        if a <= 0 or b <= 0 or a == b:
            continue
        cls = "B" if x["classificationforratesetting"].startswith("B") else "G"
        e = weeks[iso(x["effectivedate"])].setdefault((x["ndcdescription"], cls, a, b), dict(desc=x["ndcdescription"], brand=cls == "B", old=a, new=b, pct=pct(a, b), ndcs=[]))
        e["ndcs"].append(x["ndc"].zfill(11))

    units = {x["ndc"]: x["pricingunit"] for x in latest}
    n9 = {n[:9]: v for n, v in ndc_row.items()}
    slug_of = {D.slug(m): 1 for m in {k[0] for k in groups}}

    def link(e):
        n = next((n for n in e["ndcs"] if n in ndc_row), None)
        hit = ndc_row.get(n) or next((n9[k[:9]] for k in e["ndcs"] if k[:9] in n9), None)
        if hit:
            e["drug"], e["row"] = hit[0], hit[1] if n else None
        else:
            p = next((D.p[k[:9]] for k in e["ndcs"] if k[:9] in D.p), None)
            e["drug"] = D.slug(p["mol"]) if p and D.slug(p["mol"]) in slug_of else None
        e.setdefault("row", None)
        e["unit"] = e.get("unit") or units.get(n or "", "")
        e["ndc"] = n or e["ndcs"][0]   # one product with exactly these two prices, for its recent price line
        e["n"] = len(e.pop("ndcs"))
        return e

    def top(es, floor=0.10, n=50):
        """floor: at least this price before or after, so penny pills do not crowd the list."""
        best = {}
        for e in es:   # one line per product and direction: its largest change
            k = (e["drug"] and (e["drug"], e["row"] or e["desc"]) or e["desc"], e["brand"], e["new"] > e["old"])
            if max(e["old"], e["new"]) >= floor and (k not in best or abs(e["pct"]) > abs(best[k]["pct"])):
                best[k] = e
        big = list(best.values())
        res = {}
        for who in ("generic", "brand"):
            v = [e for e in big if e["brand"] == (who == "brand")]
            res[who] = dict(up=[e for e in sorted(v, key=lambda e: -e["pct"]) if e["pct"] > 0][:n], down=[e for e in sorted(v, key=lambda e: e["pct"]) if e["pct"] < 0][:n],
                            up_usd=[e for e in sorted(v, key=lambda e: e["old"] - e["new"]) if e["new"] > e["old"]][:n],
                            down_usd=[e for e in sorted(v, key=lambda e: e["new"] - e["old"]) if e["new"] < e["old"]][:n])
        return res

    weekly = {}
    for w, es in weeks.items():
        es = [link(e) for e in es.values()]
        weekly[w] = dict(total=len(es), up=sum(e["pct"] > 0 for e in es), down=sum(e["pct"] < 0 for e in es), top=top(es))
        weekly[w]["es"] = es
    big_w = max((w for w in weekly if weekly[w]["total"] >= 1000), default=None)
    for w in weekly:   # the full lists, only for the newest real update
        es = weekly[w].pop("es")
        if w == big_w:
            weekly[w]["full"] = {who: {k: v[k] for k in ("up", "down")} for who, v in top(es, n=None).items()}
    years = sorted(int(p.name[:4]) for p in HISTORY.glob("20??.csv.gz") if p.name[:4] != "2013")
    yearly = {}
    with ProcessPoolExecutor(4) as ex:
        for y, end, es in ex.map(one_year, years):
            es = [link(e) for e in es]
            yearly[y] = dict(end=end, total=len(es), top=top(es), up=sum(e["pct"] > 0 for e in es), down=sum(e["pct"] < 0 for e in es))
    # 6. Orange Book by brand name: approval, generics, last listed patent or exclusivity
    trade = defaultdict(list)
    for v in ob.values():
        for x in v:
            if x["Appl_Type"] == "N":
                trade[x["Trade_Name"]].append(x)
    obrands = {}
    for t, v in trade.items():
        live = [x for x in v if x["Type"] != "DISCN"]
        gen = {y["Applicant_Full_Name"] for x in live for y in ob_lines[x["key"]] if y["Appl_Type"] == "A" and y["Type"] != "DISCN"}
        dates = [x["Approval_Date"] for x in v]
        old = any("Prior" in d for d in dates)
        end = max((e for x in live for e in ends.get((x["Appl_Type"] + x["Appl_No"], x["Product_No"]), ())), default=None)
        mols = Counter(frozenset(base(i)[0] for i in x["Ingredient"].split("; ")) for x in v)
        mol = mols.most_common(1)[0][0]
        te = Counter(y["TE_Code"] for x in live for y in ob_lines[x["key"]] if y["Appl_Type"] == "A" and y["TE_Code"] and y["Type"] != "DISCN")
        obrands[t] = dict(approved="before 1982" if old else str(min(datetime.strptime(d, "%b %d, %Y").year for d in dates)), generics=len(gen), end=end, live=bool(live),
                          rx=any(x["Type"] == "RX" for x in live), te=[c for c, _ in te.most_common(4)], drug=D.slug(mol), drug_name=D.title(mol), nda=sorted({x["Appl_No"] for x in v}), company=(live or v)[0]["Applicant_Full_Name"])

    # 7. maps other scripts use: product code -> drug
    n9mol = {k: D.slug(p["mol"]) for k, p in D.p.items()}
    write_json(BUILD / "ndc_drug.json", n9mol)
    write_json(BUILD / "titles.json", {D.slug(p["mol"]): D.title(p["mol"]) for p in D.p.values()})
    write_json(BUILD / "pack.json", {x["ndc"]: D.pack[x["ndc"]] for x in latest if x["ndc"] in D.pack})
    names_idx = defaultdict(Counter)
    for p in D.p.values():
        s = D.slug(p["mol"])
        for n in {plain(p["brand"]), plain(p["np"]), plain(" ".join(D.ingredients(p["mol"])))}:
            names_idx[n][s] += 1
    write_json(BUILD / "names.json", {n: dict(c) for n, c in names_idx.items() if n})
    ing_idx = {D.slug(p["mol"]): sorted(p["mol"]) for p in D.p.values()}
    write_json(BUILD / "ingredients.json", ing_idx)
    write_json(BUILD / "obrands.json", obrands)
    write_json(BUILD / "changes.json", dict(weekly=weekly, yearly=yearly))
    write_json(BUILD / "drugs.json", dict(week=week, grid=grid + [week], ful_month=ful_month, dropped=[x["ndcdescription"] for x in dropped], drugs=drugs))

    n = sum(len(d["rows"]) for d in drugs.values())
    old = read_json(STATE / "counts.json", {})
    if old.get("rows") and abs(n - old["rows"]) / old["rows"] > 0.05 and "--accept" not in sys.argv:
        sys.exit(f"row count moved more than 5%: {old['rows']} -> {n}. Old site stays up. Rerun with --accept if this is right.")
    write_json(STATE / "counts.json", dict(rows=n, drugs=len(drugs), week=week))
    print(f"{len(drugs):,} drugs, {n:,} rows, week of {week}, {len(weekly)} change weeks, years {years[0]}-{years[-1]}")


if __name__ == "__main__":
    main()
