"""openFDA shortages and drug recalls (last 2 years). Optional key: OPENFDA_KEY."""
import sys, urllib.parse
from datetime import date, timedelta
from common import *
KEY = os.environ.get("OPENFDA_KEY", "")

def everything(endpoint, search=""):
    out, skip = [], 0
    while True:
        u = f"https://api.fda.gov/drug/{endpoint}.json?limit=1000&skip={skip}" + (f"&search={search}" if search else "") + (f"&api_key={KEY}" if KEY else "")
        d = get_json(u)
        out += d["results"]
        skip += 1000
        if skip >= d["meta"]["results"]["total"]:
            if len(out) != d["meta"]["results"]["total"]:
                raise SystemExit(f"{endpoint}: got {len(out)} of {d['meta']['results']['total']}")
            return d["meta"]["last_updated"], out

t = date.today()
for name, ep, q in (("shortages", "shortages", ""),
                    ("recalls", "enforcement", f"report_date:[{t - timedelta(days=731):%Y%m%d}+TO+{t:%Y%m%d}]")):
    when, res = everything(ep, q)
    for r in res:
        o = r.get("openfda") or {}
        r["openfda"] = {k: o[k] for k in ("generic_name", "brand_name", "product_ndc", "package_ndc", "substance_name") if k in o}
    write_json(RAW / f"{name}.json", {"updated": when, "results": res})
    print(name, when, len(res))
mark_checked("fda")
