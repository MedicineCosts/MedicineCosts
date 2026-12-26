"""State outlines from the Census Bureau's cartographic boundary file (1:20 million, public domain).
Writes img/states/<slug>.svg and returns every state's path on one US map, for the home page. Called by build_site.py."""
import math, re, zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

SRC = Path(__file__).resolve().parent.parent / "data/lookup/cb_2024_us_state_20m.kml.zip"
slug = lambda s: re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def albers(p1, p2, lon0, lat0):
    r = math.radians; n = (math.sin(r(p1)) + math.sin(r(p2))) / 2; c = math.cos(r(p1)) ** 2 + 2 * n * math.sin(r(p1))
    rho = lambda lat: math.sqrt(c - 2 * n * math.sin(r(lat))) / n
    return lambda lon, lat: (rho(lat) * math.sin(n * r(lon - lon0)), rho(lat) * math.cos(n * r(lon - lon0)) - rho(lat0))   # y grows downward


def thin(p, tol):
    """Douglas-Peucker: drops points that move the line by less than tol."""
    keep, todo = {0, len(p) - 1}, [(0, len(p) - 1)]
    while todo:
        a, b = todo.pop(); (x1, y1), (x2, y2) = p[a], p[b]; d = math.hypot(x2 - x1, y2 - y1); far, at = 0, 0
        for i in range(a + 1, b):
            x, y = p[i]; h = abs((x2 - x1) * (y1 - y) - (x1 - x) * (y2 - y1)) / d if d else math.hypot(x - x1, y - y1)
            if h > far:
                far, at = h, i
        if far > tol:
            keep.add(at); todo += [(a, at), (at, b)]
    return [p[i] for i in sorted(keep)]


area = lambda p: abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(p, p[1:]))) / 2


def path(rings, tol, small):
    rings = [t for t in (thin(r, tol) for r in sorted(rings, key=area, reverse=True)) if len(t) > 3]
    return "".join("M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in r[:-1]) + "Z" for i, r in enumerate(rings) if not i or area(r) > small)


def load():
    k = "{http://www.opengis.net/kml/2.2}"; out = {}
    with zipfile.ZipFile(SRC) as z:
        root = ET.fromstring(z.read(next(n for n in z.namelist() if n.endswith(".kml"))))
    for pm in root.iter(k + "Placemark"):
        name = next(d.text for d in pm.iter(k + "SimpleData") if d.get("name") == "NAME")
        out[name] = [[(lon - 360 if lon > 0 else lon, lat) for lon, lat in (map(float, c.split(",")[:2]) for c in ring.text.split())] for ring in pm.iter(k + "coordinates")]
    return out


def make(out, names):
    """Draws the named states; returns ({state: size of its own picture}, {state: path on the US map}, {state: where its badge goes})."""
    raw = load(); lost = set(names) - set(raw)
    if lost:
        raise SystemExit(f"no outline for {sorted(lost)}")
    (out / "states").mkdir(parents=True, exist_ok=True)
    main = albers(29.5, 45.5, -96, 37.5); S = 1240
    place = {"Alaska": (albers(55, 65, -154, 50), S * .36, 130, 575), "Hawaii": (albers(8, 18, -157, 20), S, 285, 560)}
    paths, size, spot = {}, {}, {}
    for n in sorted(names):
        f, s, dx, dy = place.get(n, (main, S, 480, 300))
        rings = [[(x * s + dx, y * s + dy) for x, y in (f(*c) for c in r)] for r in raw[n]]; paths[n] = path(rings, .5, 1.5); r = max(rings, key=area)
        cr = [p[0] * q[1] - q[0] * p[1] for p, q in zip(r, r[1:])]; A = sum(cr) * 3   # badge: middle of the largest piece, or out at sea for tiny states
        x, y = sum((p[0] + q[0]) * c for p, q, c in zip(r, r[1:], cr)) / A, sum((p[1] + q[1]) * c for p, q, c in zip(r, r[1:], cr)) / A
        spot[n] = (x, y, area(r) < 1500 and x > 700)
        lon = [c[0] for r in raw[n] for c in r]; lat = [c[1] for r in raw[n] for c in r]; a, b = min(lat), max(lat)
        g = albers(a + (b - a) / 6, b - (b - a) / 6 + .01, (min(lon) + max(lon)) / 2 if n != "Alaska" else -154, (a + b) / 2)
        pts = [[g(*c) for c in r] for r in raw[n]]; xs, ys = [p[0] for r in pts for p in r], [p[1] for r in pts for p in r]
        k = 400 / max(max(xs) - min(xs), max(ys) - min(ys)); w, h = round((max(xs) - min(xs)) * k) + 2, round((max(ys) - min(ys)) * k) + 2; size[n] = (w, h)
        (out / f"states/{slug(n)}.svg").write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}"><path fill="#0b2a55" fill-rule="evenodd" d="{path([[((x - min(xs)) * k + 1, (y - min(ys)) * k + 1) for x, y in r] for r in pts], .5, 3)}"/></svg>')
    return size, paths, spot
