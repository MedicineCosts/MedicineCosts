"""Turns FDA and Medicaid product text into plain drug names, strengths and forms."""
import csv, re
from collections import Counter, defaultdict
from functools import lru_cache
from common import RAW

SALT = set("""hydrochloride hcl sodium potassium calcium magnesium maleate fumarate tartrate bitartrate succinate mesylate
mesilate besylate besilate sulfate phosphate citrate acetate trihydrate monohydrate dihydrate anhydrous hemihydrate hydrate
hydrobromide bromide chloride nitrate tosylate pamoate lactate gluconate sesquihydrate dihydrochloride disodium
monosodium trometamol tromethamine epolamine diethylamine carbonate edisylate malate xinafoate hyclate strontium
arginine lysine meglumine olamine hemifumarate dimesylate medoxomil cilexetil etexilate propanediol pentahydrate tetrahydrate heptahydrate hexahydrate
camsylate esylate napsylate orotate bisulfate hemisulfate oxalate ditosylate monohydrochloride hydrogen marboxil saccharate aspartate
hemitartrate isethionate proxetil axetil dipotassium zinc sulphate choline benzoate salicylate trifenatate diphosphate""".split()) - {"medoxomil", "cilexetil", "etexilate", "marboxil", "proxetil", "axetil"}
IONS = set("""potassium sodium calcium magnesium lithium ferrous ferric iron zinc ammonium silver barium selenium selenious aluminum
bismuth cupric copper choline carbon hydrogen water benzalkonium cetylpyridinium stannous arsenic acetic edetate
methyl phenyl gold strontium manganese chromic fluoride chloride phosphate dextrose lanthanum trolamine glycerin""".split())
KEEP = {"dimethyl fumarate", "diroximel fumarate", "monomethyl fumarate", "norethindrone acetate", "calcium acetate", "diclofenac epolamine", "bismuth subsalicylate", "choline fenofibrate"}


def squash(s):
    return re.sub(r"\s+", " ", s).strip()


@lru_cache(None)
def base(ing):
    """'ATORVASTATIN CALCIUM TRIHYDRATE' -> ('atorvastatin', 'calcium')"""
    s = squash(re.sub(r"[^a-z0-9.\- ]", " ", ing.lower().replace(", unspecified form", "").replace(", human", " human")))
    s = re.sub(r"-[a-z]{4}$", "", s) if not s.endswith(("-acid", "-zinc")) else s
    w = s.split()
    if s in KEEP or not w or w[0] in IONS and not (len(w) == 2 and w[1] in ("clavulanate",)):
        return s, ""
    cut = []
    while len(w) > 1 and w[-1] in SALT and not (len(w) == 2 and w[0] in IONS):
        if " ".join(w) in KEEP:
            break
        cut.insert(0, w.pop())
    hyd = {"trihydrate", "monohydrate", "dihydrate", "anhydrous", "hemihydrate", "hydrate", "sesquihydrate", "pentahydrate",
           "tetrahydrate", "heptahydrate", "hexahydrate"}
    return " ".join(w), " ".join(c for c in cut if c not in hyd)


def split_np(np):
    """FDA's non-proprietary name -> list of base ingredient names, in the order written."""
    np = re.sub(r"\([^)]*\)", " ", np.lower())
    np = re.sub(r"\b\d[\d.,]*\s*(%|mg|mcg|g|ml|units?)?(/\w+)?", " ", np)
    np = re.sub(r"\b(tablets?|capsules?|usp|extended|delayed|release|oral|solution|suspension|cream|ointment|gel|injection|for|film|coated|er|dr|xr|nasal|spray|ophthalmic|transdermal|system|chewable|topical|lotion|hfa|inhalation|aerosol)\b", " ", np)
    return [base(p)[0] for p in re.split(r",| and |/|;| with |\+|&", np) if p.strip(" -.")]


UNIT = {"ug": "mcg", "[iu]": "units", "u": "units", "[usp'u]": "USP units", "[arb'u]": "units", "[hp_x]": "X", "meq": "mEq", "ml": "mL", "l": "L", "[ccid_50]": "units"}


def num(s):
    s = s.strip()
    s = "0" + s if s.startswith(".") else s
    try:
        f = float(s)
        return f"{f:,.0f}" if f == int(f) else s.rstrip("0").rstrip(".") if "." in s else s
    except ValueError:
        return s


def strength_parts(n, u):
    out = []
    for a, b in zip([x for x in n.split(";")], [x for x in u.split(";")]):
        top, _, per = b.strip().partition("/")
        unit = UNIT.get(top.lower(), top)
        m = re.match(r"([\d.]*)\s*(.*)", per)
        den = "" if per in ("1", "") else ("/" + (num(m[1]) + " " if m[1] else "") + UNIT.get(m[2].lower(), m[2]))
        out.append(f"{num(a)} {unit}{den}")
    return out


FORMS = [("TABLET", "tablet"), ("CAPSULE", "capsule"), ("KIT", "kit"), ("PATCH", "patch"), ("CREAM", "cream"), ("OINTMENT", "ointment"),
         ("SHAMPOO", "shampoo"), ("LOTION", "lotion"), ("GUM", "gum"), ("LOZENGE", "lozenge"), ("SUPPOSITORY", "suppository"), ("ENEMA", "enema"),
         ("FOAM", "foam"), ("GEL", "gel"), ("INJECTION", "injection"), ("INHAL", "inhaler"), ("SPRAY", "spray"), ("AEROSOL", "aerosol"),
         ("DROPS", "drops"), ("GRANULE", "granules"), ("FOR SUSPENSION", "powder for suspension"), ("FOR SOLUTION", "powder for solution"),
         ("SUSPENSION", "suspension"), ("SYRUP", "syrup"), ("ELIXIR", "elixir"), ("SOLUTION", "solution"), ("LIQUID", "liquid"),
         ("FILM", "film"), ("POWDER", "powder"), ("RING", "ring"), ("SWAB", "swab"), ("EMULSION", "emulsion"), ("PASTE", "paste")]


def form(f, route):
    f = f.upper()
    name = next((n for k, n in FORMS if k in f), f.split(",")[0].lower() or "product")
    if name in ("aerosol", "powder", "spray", "solution", "suspension") and "RESPIRATORY" in route.upper():
        name = "inhalation solution" if name in ("solution", "suspension") else "inhaler"
    if name == "spray" and "NASAL" in route.upper():
        name = "nasal spray"
    if name in ("solution", "suspension", "drops"):
        r = route.upper()
        name = ("eye " if "OPHTHALMIC" in r else "ear " if "OTIC" in r else "oral " if "ORAL" in r and name != "drops" else "topical " if "TOPICAL" in r else "") + name
    if name in ("tablet", "capsule", "granules"):
        pre = "extended-release " if "EXTENDED" in f else "delayed-release " if "DELAYED" in f else ""
        pre += "dissolving " if "DISINTEGRATING" in f else "chewable " if "CHEWABLE" in f else "effervescent " if "EFFERVESCENT" in f else ""
        name = pre + name
    return name


def marker(desc, frm):
    """Release type or container that Medicaid prices separately (XL vs SR, pen vs vial)."""
    d = desc.upper()
    if frm.endswith(("tablet", "capsule")):
        m = re.search(r"\b(XL|XR|SR|LA|CD|XT|24HR|24H|24 HR|12HR|12H|12 HR|OSMOTIC|OSM|GASTR|ODT|DR|EC)\b", d)
        t = m[1].replace(" ", "") if m else ""
        return {"24H": "24HR", "12H": "12HR", "OSM": "OSMOTIC", "GASTR": "GASTRIC", "DR": "", "EC": "", "ODT": ""}.get(t, t) if m else ""
    if frm == "injection":
        for k, n in ((r"PEN(FILL|\b)|PEN\b|KWIKPEN|FLEXPEN|FLEXTOUCH|SOLOSTAR|TEMPO|CLICK|AUTO-?INJ|PENFIL|TOUCH|INJECTOR", "pen"),
                     (r"SYRINGE|\bSYR\b|\bSYRN?G\b", "syringe"), (r"VIAL|\bVL\b", "vial"), (r"CARTRIDGE|CRTG|CART\b", "cartridge")):
            if re.search(k, d):
                return "cartridge" if "PENFIL" in d else n
    return ""


def ndc11(s):
    p = s.split("-")
    return p[0].zfill(5) + p[1].zfill(4) + (p[2].zfill(2) if len(p) > 2 else "")


def tsv(name, enc="cp1252", delim="\t"):
    with open(RAW / name, encoding=enc, errors="replace", newline="") as f:
        yield from csv.DictReader(f, delimiter=delim, quoting=csv.QUOTE_NONE)


def cased(name):
    return name[:1].upper() + name[1:]


class Directory:
    """FDA NDC Directory keyed by 9-digit product code, each tied to a drug (set of base ingredients)."""

    def __init__(self):
        self.p, self.pack, order = {}, {}, defaultdict(Counter)
        for x in tsv("ndc_product.txt"):
            k = ndc11(x["PRODUCTNDC"])
            subs = [s.strip() for s in x["SUBSTANCENAME"].split(";") if s.strip()]
            np = split_np(x["NONPROPRIETARYNAME"])
            bases = [base(s) for s in subs] or [(b, "") for b in np]
            mol = frozenset(b for b, _ in bases if b)
            if not mol:
                continue
            if set(np) == mol:
                order[mol][tuple(dict.fromkeys(np))] += 1
            self.p[k] = dict(mol=mol, salts=" / ".join(dict.fromkeys(s for _, s in bases if s)), subs=[b for b, _ in bases],
                             parts=strength_parts(x["ACTIVE_NUMERATOR_STRENGTH"], x["ACTIVE_INGRED_UNIT"]) if subs else [],
                             form=form(x["DOSAGEFORMNAME"], x["ROUTENAME"]), brand=squash(x["PROPRIETARYNAME"]), np=squash(x["NONPROPRIETARYNAME"]),
                             suffix=squash(x["PROPRIETARYNAMESUFFIX"]), labeler=squash(x["LABELERNAME"]), appl=x["APPLICATIONNUMBER"].strip(),
                             cat=x["MARKETINGCATEGORYNAME"], ptype=x["PRODUCTTYPENAME"], er="EXTENDED" in x["DOSAGEFORMNAME"])
        for x in tsv("ndc_package.txt"):
            self.pack[ndc11(x["NDCPACKAGECODE"])] = squash(x["PACKAGEDESCRIPTION"])
        self.order = {m: c.most_common(1)[0][0] for m, c in order.items()}

    def ingredients(self, mol):
        return list(self.order.get(mol) or sorted(mol))

    def title(self, mol):
        i = self.ingredients(mol)
        if len(i) > 4:
            i = i[:3] + [f"{len(i) - 3} more ingredients"]
        return cased(i[0] if len(i) == 1 else ", ".join(i[:-1]) + " and " + i[-1])

    def slug(self, mol):
        i = self.ingredients(mol)
        s = "-".join(i[:4]) + (f"-plus-{len(i) - 4}" if len(i) > 4 else "")
        return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:90].strip("-")


DEVICE = r"\b(pen|pens|kwikpen|flexpen|flextouch|solostar|sureclick|syringe|autoinjector|clickject|sensoready|unoready|handihaler|aerosphere|penfill|pushtronex|pushtouch|respiclick|diskus|respimat|junior|tempo|mini|max|on-body|vial|cartridge|pack|pak|bcise|eua|cf|u-?\d+|\d+ pack|\d+-pak|2 pens|novofine|prot|gen \d)\b"
REL = {"er", "xr", "xl", "sr", "la", "cd", "xt", "dr", "ec", "odt", "24hr", "12hr", "hfa", "osmotic", "gastric"}


@lru_cache(None)
def plain(s):
    """Compare names across agencies: drops salts, devices, release letters and punctuation."""
    s = re.sub(r"\bpotass\b", "potassium", s.lower().replace("*", " "))
    s = re.sub(r"[()]", " ", s)
    s = re.sub(DEVICE, " ", s)
    w = [x for x in re.split(r"[^a-z0-9.%]+", s) if x]
    k = [x for x in w if x not in REL and x not in ("and", "human", "usp") and (x not in SALT or w[0] in IONS)]
    return " ".join(k or w)


def release(s):
    w = set(re.split(r"[^a-z0-9]+", s.lower()))
    r = w & {"xr", "xl", "sr", "la", "cd", "xt", "dr", "odt", "12hr", "24hr", "osmotic", "gastric", "er"}
    return frozenset(r)


KEEP_CAPS = {"XL", "XR", "SR", "ER", "HFA", "LA", "CD", "HD", "DR", "ODT", "HCT", "EC", "IB", "PM", "DM", "II", "III", "IV", "CR", "FE", "D", "HC", "TTS", "PE", "SL", "CQ", "LQ", "PF"}


def nice(brand):
    """LIPITOR -> Lipitor; keeps XR, HFA and mixed-case names as the maker writes them."""
    return " ".join("-".join(q if q in KEEP_CAPS or not q.isupper() or len(q) < 3 else q.capitalize() for q in w.split("-")) for w in brand.split())


MEASURE = {"ML": "mL", "G": "g", "L": "L", "MG": "mg"}


def pack_size(desc):
    """'5 SYRINGE in 1 CARTON (..) / 3 mL in 1 SYRINGE' -> (15.0, 'mL', '5 x 3 mL'). None for kits or unclear text."""
    if not desc or "*" in desc or "KIT" in desc:
        return None
    total, last, counts = 1.0, None, []
    for part in desc.split(" / "):
        m = re.match(r"\s*([\d.]+)\s+(.+?) in 1 ", part)
        if not m:
            return None
        n = float(m[1])
        total *= n
        last = m[2].strip().upper()
        counts.append(n)
    unit = MEASURE.get(last, last.split(",")[0].lower())
    g = lambda v: f"{v:g}"
    outer = 1
    for c in counts[:-1]:
        outer *= c
    return round(total, 4), unit, (f"{g(outer)} x " if outer != 1 else "") + f"{g(counts[-1])} {unit}"
