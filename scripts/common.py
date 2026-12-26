"""Shared helpers: polite downloads, dataset lookup, last-checked record."""
import json, os, re, shutil, tempfile, time, urllib.error, urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW, BUILD, HISTORY, LOOKUP = (ROOT / "data" / d for d in ("raw", "build", "history", "lookup"))
UA = "MedicineCosts.com data build (+https://medicinecosts.com)"
for d in (RAW, BUILD, HISTORY):
    d.mkdir(parents=True, exist_ok=True)


class Refused(Exception):
    """The source said no (401/403). Never work around it."""


def open_url(url, tries=4):
    for n in range(tries):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=120)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise Refused(f"HTTP {e.code} from {url.split('?')[0]}")
            if e.code == 404 or n == tries - 1:
                raise
        except OSError:
            if n == tries - 1:
                raise
        time.sleep(3 * (n + 1))


def get_json(url):
    with open_url(url) as r:
        return json.load(r)


def download(url, dest):
    """Download to a temporary file first, so a failure keeps the last good copy."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dest.parent)
    try:
        with open_url(url) as r, os.fdopen(fd, "wb") as f:
            want = r.headers.get("Content-Length")
            shutil.copyfileobj(r, f, 1 << 20)
        size = os.path.getsize(tmp)
        if size == 0 or (want and int(want) != size):
            raise OSError(f"incomplete download: {size} of {want} bytes from {url}")
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    print(f"  saved {dest.name} ({dest.stat().st_size:,} bytes)")
    return dest


def write_json(path, obj):
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, separators=(",", ":"), ensure_ascii=False))
    os.replace(tmp, path)


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except FileNotFoundError:
        return default


def medicaid_datasets():
    """title -> (identifier, modified, csv url), from data.medicaid.gov's own catalog."""
    out = {}
    for x in get_json("https://data.medicaid.gov/api/1/metastore/schemas/dataset/items?show-reference-ids=false"):
        for d in x.get("distribution", []):
            url = d.get("downloadURL") or d.get("data", {}).get("downloadURL")
            if url:
                out[x["title"]] = (x["identifier"], x.get("modified", ""), url)
    return out


def cms_csvs(title_start):
    """[(data year, csv url)] newest first, from data.cms.gov's own catalog."""
    out = {}
    for x in get_json("https://data.cms.gov/data.json")["dataset"]:
        if x["title"].startswith(title_start):
            for d in x.get("distribution", []):
                if d.get("downloadURL", "").lower().endswith(".csv"):
                    m = re.search(r": (\d{4})-\d\d", d["title"])
                    if m:
                        out.setdefault(int(m[1]), d["downloadURL"])
    return sorted(out.items(), reverse=True)


def mark_checked(source, ok=True, note=""):
    d = RAW / "status"
    d.mkdir(exist_ok=True)
    old = read_json(d / f"{source}.json", {})
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    write_json(d / f"{source}.json", {"last_try": now, "last_good": now if ok else old.get("last_good"), "ok": ok, "note": note})


def source_dates():
    """For the footer: the date of each source's newest file, and when we last fetched it without an error."""
    import csv
    day = lambda f, k: read_json(RAW / f)[k]
    stamp = lambda f: "-".join(re.search(r"(20\d\d)-(\d\d)/", read_json(RAW / f)["url"]).groups())   # CMS puts the release month in the address
    with open(RAW / "ful.csv") as r:
        x = next(csv.DictReader(r)); ful = f"{x['Year']}-{int(x['Month']):02d}"
    with open(RAW / "nadac_changes.csv") as r:
        m = max(z["effectivedate"][6:] + "-" + z["effectivedate"][:2] + "-" + z["effectivedate"][3:5] for z in csv.DictReader(r) if z["effectivedate"])
    up = dict(nadac=m, partd=stamp("partd.json"), partb=stamp("partb.json"), shortages=day("shortages.json", "updated"), recalls=day("recalls.json", "updated"),
              orangebook=day("orangebook.json", "date"), negotiated=day("negotiated.json", "file_date"), ful=ful)
    good = lambda k: (read_json(RAW / "status" / f"{'fda' if k in ('shortages', 'recalls') else k}.json", {}).get("last_good") or "")[:10]
    return {k: dict(updated=v, checked=good(k)) for k, v in up.items()}
