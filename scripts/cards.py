"""Share images, 1200x630. Unchanged cards are copied from a cache, so rebuilds stay quick."""
import hashlib, json, shutil
from functools import lru_cache
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data" / "build" / "cards"
INK, SOFT, WHITE, GEN, BRAND, RED, LINE = "#0b2a55", "#3a557f", "#ffffff", "#006238", "#7f520f", "#e5231b", "#c9dbf0"


def name(path):
    return path.strip("/").replace("/", "-") or "home"


@lru_cache(None)
def font(size, weight):
    return ImageFont.truetype(str(ROOT / f"src/fonts/AtkinsonHyperlegible-{'Bold' if weight >= 600 else 'Regular'}.ttf"), size)


def fit(d, text, size, weight, width, least=30):
    while size > least and d.textlength(text, font=font(size, weight)) > width:
        size -= 4
    f = font(size, weight)
    if d.textlength(text, font=f) > width:
        while d.textlength(text + "...", font=f) > width:
            text = text[:-1]
        text += "..."
    return text, f


def wrap(d, text, f, width):
    lines, cur = [], ""
    for w in text.split():
        if cur and d.textlength(f"{cur} {w}", font=f) > width:
            lines.append(cur); cur = w
        else:
            cur = f"{cur} {w}".strip()
    return lines + [cur]


@lru_cache(None)
def backdrop():
    """Fogged glass with the big cross behind it, like the site."""
    im = Image.linear_gradient("L").resize((1200, 630))
    im = Image.composite(Image.new("RGB", im.size, "#bfd9ef"), Image.new("RGB", im.size, "#dcebf8"), im)
    d = ImageDraw.Draw(im)
    d.ellipse((-160, 250, 300, 710), fill="#8fb4f0")
    d.rounded_rectangle((846, -120, 1024, 440), 46, fill="#ee8f8c"); d.rounded_rectangle((655, 71, 1215, 249), 46, fill="#ee8f8c")
    im = im.filter(ImageFilter.GaussianBlur(9))
    glass = Image.new("L", im.size, 0); ImageDraw.Draw(glass).rounded_rectangle((28, 26, 1172, 524), 34, fill=158)
    im = Image.composite(Image.new("RGB", im.size, "white"), im, glass)
    d = ImageDraw.Draw(im); d.rounded_rectangle((28, 26, 1172, 524), 34, outline="white", width=3)
    d.rectangle((0, 548, 1200, 630), fill=INK); d.rounded_rectangle((60, 556, 126, 622), 16, fill="white")
    logo = Image.open(ROOT / "src/logo/logo-tight.png").resize((58, 58), Image.Resampling.LANCZOS); im.paste(logo, (64, 560), logo)
    return im


def draw(c):
    im = backdrop().copy(); d = ImageDraw.Draw(im)
    d.text((144, 589), "MedicineCosts.com", font=font(32, 800), fill=WHITE, anchor="lm")
    d.text((1140, 589), "Average pharmacy cost, not your price", font=font(25, 500), fill=LINE, anchor="rm")
    if c["kind"] == "drug":
        t, f = fit(d, c["name"], 84, 850, 1080)
        d.text((60, 100), t, font=f, fill=INK, anchor="lm")
        d.rounded_rectangle((52, 160, 1148, 504), 28, fill="#f8fbff")
        t, f = fit(d, f"Pharmacies pay about {c['gen']} {c['unit']}", 46, 750, 1010)
        d.text((95, 222), t, font=f, fill=INK, anchor="lm")
        d.text((95, 266), fit(d, c["label"], 28, 500, 1000, 22)[0], font=font(28, 500), fill=SOFT, anchor="lm")
        cols = [(c["who"], c["gen"], GEN if c["who"] == "Generic" else BRAND)] + ([(c["brand"][0], c["brand"][1], BRAND)] if c["brand"] else [])
        for i, (who, v, colr) in enumerate(cols):
            x = 95 + i * 520
            d.ellipse((x, 318, x + 24, 342), fill=colr)
            d.text((x + 36, 330), fit(d, who, 30, 700, 420)[0], font=font(30, 700), fill=INK, anchor="lm")
            t, f = fit(d, v, 96, 880, 480)
            d.text((x, 404), t, font=f, fill=colr, anchor="lm")
        d.text((95, 474), f"Week of {c['week']}", font=font(24, 500), fill=SOFT, anchor="lm")
    else:
        f = font(92, 850); lines = wrap(d, c["name"], f, 1080)
        if len(lines) > 3:
            f = font(72, 850); lines = wrap(d, c["name"], f, 1080)
        y = 118
        for l in lines[:4]:
            d.text((60, y), l, font=f, fill=INK, anchor="lm"); y += f.size * 1.08
        d.text((60, 418), fit(d, c["sub"], 38, 650, 1080)[0], font=fit(d, c["sub"], 38, 650, 1080)[1], fill=INK, anchor="lm")
        d.text((60, 470), f"Data week of {c['week']}", font=font(26, 500), fill=INK, anchor="lm")
    return im


def make(job, general=False):
    path, c, out = job
    CACHE.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256((Path(__file__).read_text() + json.dumps(c, sort_keys=True)).encode()).hexdigest()[:24]
    f = CACHE / f"{key}.jpg"
    if not f.exists():
        draw(c).save(f, quality=80, subsampling=0, optimize=True, progressive=True)   # a small palette turned the brand red brown
    shutil.copy(f, Path(out) / "img" / ("card.jpg" if general else f"cards/{name(path)}.jpg"))
