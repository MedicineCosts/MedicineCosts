"""The foggy cross and circles, blurred once here (src/art/shapes-*.svg to src/img/fog-*.webp) instead of live in the browser, which flickered.
Same as CSS blur(30px) saturate(1.2). Run by hand, only when the shapes change."""
import re
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
TALL, S, PAD = 3000, 30, 120
SAT = np.array([[.213 + .787 * 1.2, .715 - .715 * 1.2, .072 - .072 * 1.2], [.213 - .213 * 1.2, .715 + .285 * 1.2, .072 - .072 * 1.2], [.213 - .213 * 1.2, .715 - .715 * 1.2, .072 + .928 * 1.2]])


def draw(f):
    """The simple shapes in the file, painted in order. RGBA, colors multiplied by alpha."""
    t = f.read_text(); w = int(re.search(r'width="(\d+)"', t)[1]); k = 4
    im = Image.new("RGBA", (w * k, TALL * k)); d = ImageDraw.Draw(im); fill = None
    for tag, at in re.findall(r"<(/?\w+)([^>]*)>", t):
        a = {n: v for n, v in re.findall(r'([\w-]+)="([^"]*)"', at)}; fill = a.get("fill", fill) if tag == "g" else fill; c = a.get("fill", fill)
        v = lambda *n: [float(a[x]) * k for x in n]
        if tag == "circle":
            x, y, r = v("cx", "cy", "r"); d.ellipse((x - r, y - r, x + r, y + r), fill=c)
        elif tag == "rect":
            x, y, ww, h, r = v("x", "y", "width", "height", "rx"); d.rounded_rectangle((x, y, x + ww, y + h), r, fill=c)
    p = np.asarray(im.resize((w, TALL), Image.BOX), dtype=float) / 255
    return p


def blur(p, left, right):
    """left, right: "reflect" where the picture ends at the edge of the screen (as browsers do), "constant" where it goes on."""
    n = 3 * S; g = np.exp(-np.arange(-n, n + 1) ** 2 / (2 * S * S)); g /= g.sum(); more = [0, 0]
    if left == "constant": more[0] = PAD
    if right == "constant": more[1] = PAD
    p = np.pad(p, ((0, 0), tuple(more), (0, 0)))
    q = np.pad(p, ((n, n), (0, 0), (0, 0)), mode="symmetric"); q = np.pad(q, ((0, 0), (n, 0), (0, 0)), mode="constant" if left == "constant" else "symmetric"); q = np.pad(q, ((0, 0), (0, n), (0, 0)), mode="constant" if right == "constant" else "symmetric")
    q = np.apply_along_axis(lambda v: np.convolve(v, g, "valid"), 0, q); return np.apply_along_axis(lambda v: np.convolve(v, g, "valid"), 1, q)


def save(name, src, left, right):
    p = blur(draw(ROOT / f"src/art/shapes-{src}.svg"), left, right); a = p[..., 3:]
    rgb = np.where(a > 1e-4, p[..., :3] / np.maximum(a, 1e-4), 1) @ SAT.T
    im = Image.fromarray((np.clip(np.concatenate([rgb, a], 2), 0, 1) * 255).round().astype("uint8"), "RGBA")
    im.resize((im.width // 2, im.height // 2), Image.BOX).save(ROOT / f"src/img/fog-{name}.webp", quality=92, alpha_quality=100, method=6); print(name, im.size)


if __name__ == "__main__":
    save("right", "right", "constant", "symmetric"); save("left", "left", "symmetric", "constant")
    save("phone", "phone", "symmetric", "symmetric"); save("phone-wide", "phone", "constant", "constant")
