"""One update run. Usage: update.py daily|weekly|monthly|all
Each source is fetched on its own. If one fails, its last good files stay and everything else still updates;
the run then ends with an error so GitHub emails the owner."""
import hashlib, os, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from common import *

PY = sys.executable; S = ROOT / "scripts"
NADAC, FDA_, MONTH = ["fetch_nadac.py"], ["fda.py"], ["partd.py", "partb.py", "states.py", "enroll.py", "orangebook.py", "negotiated.py", "ful.py", "ndc.py"]
EXTRA = ["molecules.py"]   # monthly, after matching: it needs the finished drug list. A failure never blocks the prices
NEED = {"fetch_nadac.py": ["nadac_latest.csv", "nadac_changes.csv"], "fda.py": ["shortages.json", "recalls.json"], "partd.py": ["partd.csv"], "partb.py": ["partb.csv"], "states.py": ["states.json"], "enroll.py": ["enrollment.csv"],
        "orangebook.py": ["ob_products.txt"], "negotiated.py": ["negotiated.csv"], "ful.py": ["ful.csv"], "ndc.py": ["ndc_product.txt", "ndc_package.txt"]}
mode = sys.argv[1] if len(sys.argv) > 1 else "all"
jobs = {"daily": FDA_, "weekly": NADAC + ["ndc.py"] + FDA_, "monthly": MONTH, "all": NADAC + FDA_ + MONTH}[mode]
jobs = list(dict.fromkeys(jobs + [j for j, fs in NEED.items() if any(not (RAW / f).exists() for f in fs)]))   # refill an empty cache


def run(j):
    p = subprocess.run([PY, str(S / j)], capture_output=True, text=True)
    print(f"--- {j}: {'ok' if p.returncode == 0 else 'FAILED'}\n{p.stdout}{p.stderr[-800:]}", flush=True)
    return j, p.returncode


def fingerprint():
    h = hashlib.sha256()
    for f in sorted(RAW.glob("*.*")):
        if f.name in ("shortages.json", "recalls.json"):
            h.update(json.dumps(read_json(f)["results"], sort_keys=True).encode())
        elif f.suffix in (".csv", ".txt"):
            with open(f, "rb") as r:
                h.update(hashlib.file_digest(r, "sha256").digest())
    return h.hexdigest()


with ThreadPoolExecutor(3) as ex:
    failed = [j for j, c in ex.map(run, jobs) if c]
for j, fs in NEED.items():
    if any(not (RAW / f).exists() for f in fs):
        sys.exit(f"{j} has never worked here, cannot build")
last = read_json(ROOT / "data/last_checked.json", {}); fp = fingerprint(); changed = fp != last.get("data")
day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
changed = changed or last.get("day") != day   # the home page shows a different drug each day
last["sources"] = source_dates(); write_json(ROOT / "data/last_checked.json", last)   # the build shows these in the footer
ok = True
if mode in ("monthly", "all") and (BUILD / "medicare.json").exists():
    before = (ROOT / "data/molecules/index.json").read_bytes() if (ROOT / "data/molecules/index.json").exists() else b""
    failed += [j for j, c in map(run, EXTRA) if c]
    changed = changed or (ROOT / "data/molecules/index.json").read_bytes() != before
if changed or "--force" in sys.argv:
    for step in ("parse_nadac.py", "match.py", "build_site.py"):
        p = subprocess.run([PY, str(S / step)])
        if p.returncode:
            ok = False; failed.append(step); break
    if ok:   # all three only read the finished site, so they run side by side
        both = {s: subprocess.Popen([PY, str(S / s)]) for s in ("checks.py", "audit.py", "audit_rankings.py")}
        for s, p in both.items():
            if p.wait():
                ok = False; failed.append(s)
now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
write_json(ROOT / "data/last_checked.json", dict(checked=now, mode=mode, changed=changed, failed=failed, data=fp if ok else last.get("data"), day=day if ok else last.get("day"), sources=last["sources"]))
print("changed:", changed, "failed:", failed)
if os.environ.get("GITHUB_OUTPUT"):
    with open(os.environ["GITHUB_OUTPUT"], "a") as f:
        f.write(f"deploy={'true' if ok and (changed or '--force' in sys.argv) else 'false'}\nfailed={' '.join(failed)}\n")
elif failed:
    sys.exit(1)
