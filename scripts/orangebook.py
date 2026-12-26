"""FDA Orange Book data files (products, patents, exclusivity)."""
import io, zipfile
from common import *
p = download("https://www.fda.gov/media/76860/download", RAW / "orangebook.zip")
with zipfile.ZipFile(p) as z:
    names = {n.lower().split("/")[-1]: n for n in z.namelist()}
    for n in ("products.txt", "patent.txt", "exclusivity.txt"):
        data = z.read(names[n])
        if len(data) < 10000:
            raise SystemExit(f"{n} looks too small")
        (RAW / f"ob_{n}").write_bytes(data)
    write_json(RAW / "orangebook.json", {"date": "%04d-%02d-%02d" % max(i.date_time for i in z.infolist())[:3]})
p.unlink(); mark_checked("orangebook")
