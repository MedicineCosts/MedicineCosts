"""Molecule drawings, made here: PubChem gives the structure of a drug's one ingredient, RDKit draws it in navy on a
transparent background, and the SVG is kept in data/molecules (in git). Only drugs not looked up before are asked for, at
most four requests a second. Nothing is guessed: no single clear match, a protein or a huge molecule means no drawing.
A failed lookup changes nothing and is tried again next time."""
import re, sys, time, urllib.error, urllib.parse, urllib.request
from rdkit import Chem, RDLogger
from rdkit.Chem.Draw import rdMolDraw2D
from common import *

AGENT, GAP, NAVY = "DrugStructureFetcher/1.0 (static site build; python-urllib)", .27, "#0b2a55"
URL = "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/{}/property/Title,SMILES,HeavyAtomCount,InChIKey/JSON"
DIR, INDEX = ROOT / "data/molecules", ROOT / "data/molecules/index.json"
SMALL, BIG = 4, 110   # heavy atoms: below there is nothing to draw, above it is no simple drawing any more
BIOLOGIC = re.compile(r"(mab|cept|ase|kinra|plasmin|leukin|stim|poetin|tropin)(-[a-z]{4})?( |$)|insulin|interferon|globulin|vaccine|toxin|antigen|allergen|pollen|extract|factor|albumin|heparin|collagen|serum|plasma|estrogens", re.I)
DIR.mkdir(parents=True, exist_ok=True); RDLogger.DisableLog("rdApp.*")
last = 0.0


def ask(name):
    """PubChem's compounds with exactly this name, [] when it has none. Waits so that requests never start faster than GAP."""
    global last
    for n in range(5):
        time.sleep(max(0, last + GAP - time.time())); last = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request(URL.format(urllib.parse.quote(name, safe="")), headers={"User-Agent": AGENT}), timeout=40) as r:
                return json.load(r)["PropertyTable"]["Properties"]
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise Refused(f"HTTP {e.code} from PubChem")
            if e.code in (400, 404):
                return []
            time.sleep(int(e.headers.get("Retry-After") or 0) or 5 * (n + 1))
        except (OSError, ValueError):
            time.sleep(4 * (n + 1))
    return None


def choose(name, found):
    """The one compound a name stands for, or None. Several hits count only when one carries the name itself or all share one skeleton."""
    exact = [x for x in found if x.get("Title", "").lower() == name]
    if len(exact) == 1:
        return exact[0]
    return found[0] if len({x["InChIKey"][:14] for x in found}) == 1 else None


def draw(smiles):
    """(svg, width, height): lines joined into two paths, so a file stays small"""
    m = Chem.MolFromSmiles(smiles)
    if m is None:
        return None
    d = rdMolDraw2D.MolDraw2DSVG(-1, -1); o = d.drawOptions()
    o.clearBackground = False; o.setAtomPalette({-1: tuple(int(NAVY[i:i + 2], 16) / 255 for i in (1, 3, 5))}); o.fixedBondLength = 30; o.bondLineWidth = 2; o.padding = .02
    rdMolDraw2D.PrepareAndDrawMolecule(d, m); d.FinishDrawing(); t = d.GetDrawingText()
    w, h = (int(float(x)) for x in re.search(r"viewBox='0 0 ([\d.]+) ([\d.]+)'", t).groups()); line, thin, fill = [], [], []
    for p in re.findall(r"<path [^>]*>", t):
        s = " ".join(f"{float(x):.1f}".removesuffix(".0") if re.match(r"-?[\d.]+$", x) else x for x in re.findall(r"-?\d+\.?\d*|[A-Z]", re.search(r" d='([^']*)'", p)[1]))
        (thin if "stroke-width:1.0px" in p and "fill:none" in p else line if "fill:none" in p else fill).append(s)
    if not line and not fill:
        return None
    part = lambda v, a: f'<path d="{"".join(v)}" {a}/>' if v else ""
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">{part(line, f"""fill="none" stroke="{NAVY}" stroke-width="2.2" stroke-linecap="round\"""")}{part(thin, f"""fill="none" stroke="{NAVY}" stroke-width="1.2\"""")}{part(fill, f"""fill="{NAVY}\"""")}</svg>', w, h


if __name__ == "__main__":
    drugs = read_json(BUILD / "drugs.json")["drugs"]; titles = read_json(BUILD / "titles.json"); med = read_json(BUILD / "medicare.json")
    want = {s: d["ingredients"][0].lower() for s, d in drugs.items() if len(d["ingredients"]) == 1}
    want.update({s: titles[s].lower() for s in list(med["by_drug"]) if s in titles and s not in drugs})
    index = read_json(INDEX, {}); todo = {s: n for s, n in want.items() if s not in index}; new = failed = 0
    if not todo:
        print("  no new drugs"); sys.exit()
    print(f"  {len(todo)} drugs to look up", flush=True)
    for i, (s, n) in enumerate(sorted(todo.items()), 1):
        if BIOLOGIC.search(n) or re.search(r"[/;]| and | with ", n):
            index[s] = dict(no="protein, extract or mixture"); continue
        found = ask(n)
        if found is None:
            failed += 1; continue
        x = choose(n, found)
        if not x:
            index[s] = dict(no="no single match in PubChem"); continue
        if not SMALL <= x["HeavyAtomCount"] <= BIG:
            index[s] = dict(no=f"{x['HeavyAtomCount']} heavy atoms"); continue
        try:
            svg = draw(x["SMILES"])
        except Exception as e:
            svg = None; print(f"  {s}: not drawn ({type(e).__name__})", flush=True)
        if not svg:
            index[s] = dict(no="could not be drawn"); continue
        (DIR / f"{s}.svg").write_text(svg[0]); index[s] = dict(w=svg[1], h=svg[2], cid=x["CID"], title=x.get("Title", ""), smiles=x["SMILES"]); new += 1
        if i % 50 == 0:
            write_json(INDEX, index); print(f"  {i} of {len(todo)}, {new} drawn", flush=True)
    write_json(INDEX, index)
    print(f"  {new} drawings saved, {failed} lookups failed and will be tried again")
