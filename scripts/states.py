"""Medicare Part D Prescribers by Geography and Drug: newest 5 years, state level."""
from concurrent.futures import ThreadPoolExecutor
from common import *
got = cms_csvs("Medicare Part D Prescribers - by Geography and Drug")[:5]
have = read_json(RAW / "states.json", {})
todo = [(y, u) for y, u in got if have.get(str(y)) != u or not (RAW / f"geo_{y}.csv").exists()]
with ThreadPoolExecutor(3) as ex:
    list(ex.map(lambda t: download(t[1], RAW / f"geo_{t[0]}.csv"), todo))
write_json(RAW / "states.json", {str(y): u for y, u in got})
print("state years:", [y for y, _ in got]); mark_checked("states")
