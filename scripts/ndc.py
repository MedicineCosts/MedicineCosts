"""FDA NDC Directory (free download): names, forms, companies, package sizes."""
import zipfile
from common import *
p = download("https://www.accessdata.fda.gov/cder/ndctext.zip", RAW / "ndctext.zip")
with zipfile.ZipFile(p) as z:
    names = {n.lower().split("/")[-1]: n for n in z.namelist()}
    for n in ("product.txt", "package.txt"):
        data = z.read(names[n])
        if len(data) < 1000000:
            raise SystemExit(f"{n} looks too small")
        (RAW / f"ndc_{n}").write_bytes(data)
p.unlink(); mark_checked("ndc")
