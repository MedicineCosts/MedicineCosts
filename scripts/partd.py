"""Medicare Part D Spending by Drug (yearly release, 5 years in each)."""
from common import *
y, url = cms_csvs("Medicare Part D Spending by Drug")[0]
if (read_json(RAW / "partd.json") or {}).get("url") != url or not (RAW / "partd.csv").exists():
    download(url, RAW / "partd.csv")
    write_json(RAW / "partd.json", {"year": y, "url": url})
print("part D latest year:", y); mark_checked("partd")
