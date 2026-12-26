"""NADAC: what pharmacies pay. Usage: fetch_nadac.py [current] [comparison] [YEAR ...]
data/history/YEAR.csv.gz : one row per NDC per effective date, price only.
data/history/YEAR.names.csv.gz : NDC, Medicaid's description, unit, brand/generic class (so discontinued drugs keep a name).
data/raw/nadac_latest.csv: the newest week, all columns.
data/raw/nadac_changes.csv: the comparison file, recent weeks only."""
import csv, gzip, io, os, re, sys
from datetime import date, timedelta
from common import *


def iso(s):
    s = s.strip()[:10]
    m = re.match(r"(\d\d?)/(\d\d?)/(\d{4})", s)
    return f"{m[3]}-{int(m[1]):02}-{int(m[2]):02}" if m else s


def key(h):
    return re.sub(r"[^a-z]", "", h.lower())


def rows(url):
    with open_url(url) as r:
        want = int(r.headers.get("Content-Length") or 0)
        rd = csv.reader(io.TextIOWrapper(r, "utf-8-sig", errors="replace", newline=""))
        head = [key(h) for h in next(rd)]
        yield head
        yield from rd
        # urllib raises IncompleteRead on short bodies when Content-Length is known


def save(path, lines):
    """Same content always gives the same bytes, so git only sees real changes."""
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(lines)
    tmp = path.with_suffix(".tmp" + str(os.getpid()))
    with open(tmp, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, filename="") as z:
        z.write(buf.getvalue().encode())
    os.replace(tmp, path)


def year(y, url, keep_latest=False):
    it = rows(url)
    h = next(it)
    i = {k: h.index(k) for k in ("ndc", "nadacperunit", "effectivedate", "asofdate",
                                   "ndcdescription", "pricingunit", "classificationforratesetting", "otc")}
    names = {}
    seen, latest, latest_rows, n = {}, "", [], 0
    for r in it:
        if len(r) < len(h):
            continue
        n += 1
        ndc, eff, asof = r[i["ndc"]].zfill(11), iso(r[i["effectivedate"]]), iso(r[i["asofdate"]])
        k = (ndc, eff)
        # a price can be corrected later for the same effective date: the newest listing wins
        if k not in seen or asof >= seen[k][1]:
            seen[k] = (r[i["nadacperunit"]], asof)
        if ndc not in names or asof >= names[ndc][0]:
            names[ndc] = (asof, r[i["ndcdescription"]], r[i["pricingunit"]], r[i["classificationforratesetting"]], r[i["otc"]])
        if keep_latest:
            if asof > latest:
                latest, latest_rows = asof, []
            if asof == latest:
                latest_rows.append(r)
    if n < 100000 and y != 2013:
        raise SystemExit(f"{y}: only {n} rows, keeping the old file")
    save(HISTORY / f"{y}.csv.gz", [("ndc", "effective", "price")] + [(n_, e_, p) for (n_, e_), (p, _) in sorted(seen.items())])
    save(HISTORY / f"{y}.names.csv.gz", [("ndc", "description", "unit", "class", "otc")] + [(k, *v[1:]) for k, v in sorted(names.items())])
    if keep_latest:
        tmp = RAW / "nadac_latest.tmp"
        with open(tmp, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(h)
            w.writerows(latest_rows)
        os.replace(tmp, RAW / "nadac_latest.csv")
    print(f"{y}: {n:,} rows -> {len(seen):,} kept" + (f"; newest week {latest}, {len(latest_rows):,} drugs" if keep_latest else ""), flush=True)


def comparison(url, days=430):
    it = rows(url)
    h = next(it)
    e, since, n = h.index("effectivedate"), (date.today() - timedelta(days=days)).isoformat(), 0
    tmp = RAW / "nadac_changes.tmp"
    with open(tmp, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(h)
        for r in it:
            if len(r) >= len(h) and iso(r[e]) >= since:
                w.writerow(r)
                n += 1
    if n < 1000:
        raise SystemExit("comparison file has too few recent rows, keeping the old one")
    os.replace(tmp, RAW / "nadac_changes.csv")
    print(f"comparison: {n:,} recent changes", flush=True)


if __name__ == "__main__":
    ds = medicaid_datasets()
    years = {int(t[-4:]): v for t, v in ds.items() if re.match(r"NADAC \(National.*\d{4}$", t)}
    newest = max(years)
    try:
        for a in sys.argv[1:] or ["current", "comparison"]:
            if a == "current":
                year(newest, years[newest][2], True)
            elif a == "comparison":
                comparison(ds["NADAC Comparison"][2])
            else:
                year(int(a), years[int(a)][2])
        mark_checked("nadac")
    except Refused as e:
        mark_checked("nadac", False, str(e))
        sys.exit(f"REFUSED: {e}. Stop and tell the owner.")
