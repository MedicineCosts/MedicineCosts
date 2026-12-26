"""Medicare Monthly Enrollment: people with Part D in each state, for "per person" on the state map.
The file is over 200 MB, mostly counties and months, so only its yearly state rows are kept, unchanged."""
import csv
from common import *
x = next(d for d in get_json("https://data.cms.gov/data.json")["dataset"] if d["title"].startswith("Medicare Monthly Enrollment"))
url = next(d["downloadURL"] for d in x["distribution"] if d.get("downloadURL", "").lower().endswith(".csv"))   # newest release first
if (read_json(RAW / "enrollment.json") or {}).get("url") != url or not (RAW / "enrollment.csv").exists():
    big = download(url, RAW / "enrollment.part")
    with open(big, encoding="utf-8-sig") as r:
        rows = csv.DictReader(r); keep = [z for z in rows if z["BENE_GEO_LVL"] == "State" and z["MONTH"] == "Year"]
    big.unlink()
    assert len(keep) > 500, "enrollment file changed its layout"
    with open(RAW / "enrollment.tmp", "w", newline="") as f:
        w = csv.DictWriter(f, rows.fieldnames); w.writeheader(); w.writerows(keep)
    os.replace(RAW / "enrollment.tmp", RAW / "enrollment.csv"); write_json(RAW / "enrollment.json", {"url": url})
print("enrollment file:", url.rsplit("/", 1)[1]); mark_checked("enroll")
