"""CMS negotiated prices data file, found on CMS's own page (its name changes with each update)."""
import io, zipfile
from common import *
PAGE = "https://www.cms.gov/priorities/medicare-prescription-drug-affordability/overview/medicare-drug-price-negotiation-program/selected-drugs-negotiated-prices"
html = open_url(PAGE).read().decode("utf-8", "replace")
links = re.findall(r'href="([^"]*selected-drug-list-maximum-fair-price-data-file-(\d{8})\.zip)"', html)
if not links:
    raise SystemExit("negotiated price file not found on the CMS page")
href, stamp = max(links, key=lambda t: t[1])
z = zipfile.ZipFile(io.BytesIO(open_url("https://www.cms.gov" + href if href.startswith("/") else href).read()))
name = next(n for n in z.namelist() if n.lower().endswith(".csv") and "MACOSX" not in n)
(RAW / "negotiated.csv").write_bytes(z.read(name))
write_json(RAW / "negotiated.json", {"file_date": f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}"})
print("negotiated prices file", stamp); mark_checked("negotiated")
