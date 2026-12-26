"""ACA Federal Upper Limits: the file holds many months, keep only the newest."""
import csv, io
from common import *
_, _, url = medicaid_datasets()["ACA Federal Upper Limits"]
best, keep = (0, 0), []
with open_url(url) as r:
    rd = csv.DictReader(io.TextIOWrapper(r, "utf-8-sig", errors="replace", newline=""))
    for x in rd:
        m = (int(x["Year"]), int(x["Month"]))
        if m > best:
            best, keep = m, []
        if m == best:
            keep.append(x)
    cols = rd.fieldnames
if len(keep) < 1000:
    raise SystemExit("FUL file looks too small")
with open(RAW / "ful.tmp", "w", newline="") as f:
    w = csv.DictWriter(f, cols); w.writeheader(); w.writerows(keep)
os.replace(RAW / "ful.tmp", RAW / "ful.csv")
print("FUL", best, len(keep)); mark_checked("ful")
