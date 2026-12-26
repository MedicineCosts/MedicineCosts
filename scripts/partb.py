"""Medicare Part B Spending by Drug (drugs given in doctors' offices)."""
from common import *
y, url = cms_csvs("Medicare Part B Spending by Drug")[0]
if (read_json(RAW / "partb.json") or {}).get("url") != url or not (RAW / "partb.csv").exists():
    download(url, RAW / "partb.csv")
    write_json(RAW / "partb.json", {"year": y, "url": url})
print("part B latest year:", y); mark_checked("partb")
