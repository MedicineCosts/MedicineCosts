"""Small charts for the ranking cards: plain inline SVG, drawn at build time. Widths are in percent, so text never shrinks with the card."""
from html import escape

INK, RED, GREEN, GOLD, LINE = "var(--ink)", "var(--up)", "var(--green)", "var(--gold2)", "var(--line)"


def svg(body, label, h=60, cls="", data=""):
    return f'<svg {data} class="mini{cls}" width="100%" height="{h}" role="img" aria-label="{escape(label)}">{body}</svg>'


def text(x, y, t, anchor="start", bold=True, dx=0, fill=INK):
    return f'<text x="{x}" y="{y}"{f" dx={chr(34)}{dx}{chr(34)}" if dx else ""} text-anchor="{anchor}" fill="{fill}"{"" if bold else " font-weight=" + chr(34) + "400" + chr(34)}>{escape(t)}</text>'


def line(pts, total, up, label, h=60, live=None, axis=None):
    """pts: (position 0..total, value). Starts at zero, so the height is true to the price. axis: price and date under the first and last point."""
    foot, W = (48 if axis else 0), 97
    H, mx = h - foot, max(v for _, v in pts)
    x = lambda i: i / total * W; y = lambda v: 8 + (1 - v / mx) * (H - 12)
    c = RED if up else GREEN; path = " ".join(f"{x(i):.2f},{y(v):.1f}" for i, v in pts); i1, v1 = pts[-1]
    o = [f'<line x1="0" x2="100%" y1="{H - 3}" y2="{H - 3}" stroke="{LINE}" stroke-width="1.5"/>',
         f'<svg width="100%" height="{h}" viewBox="0 0 100 {h}" preserveAspectRatio="none"><polygon points="{x(pts[0][0]):.2f},{H - 4} {path} {x(i1):.2f},{H - 4}" fill="{c}" opacity=".1"/><polyline points="{path}" fill="none" stroke="{c}" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/></svg>',
         f'<circle cx="{x(i1):.2f}%" cy="{y(v1):.1f}" r="5.5" fill="{c}" stroke="#fff" stroke-width="2"/>']
    data = live(0, W / 100, (H - 4) / h, 8 / h, mx) if live else ""   # lets chart.js follow the line
    more = data.split('"')[1] if data else ""; data = data.partition('" ')[2]
    if axis:
        o += [text(f"{x(pts[0][0]):.2f}%", h - 27, axis[0][0]), text(f"{x(pts[0][0]):.2f}%", h - 6, axis[0][1], bold=False), text("100%", h - 27, axis[1][0], "end"), text("100%", h - 6, axis[1][1], "end", bold=False)]
    return svg("".join(o), label, h, (" wide" if axis else "") + (" " + more if more else ""), data)


def bars(vals, says, label):
    """#1 to #3, one color, longest first or not: always to scale."""
    mx = max(vals)
    return svg("".join(text("0", 15 + k * 20, str(k + 1)) + f'<rect x="20" y="{4 + k * 20}" width="{max(v / mx * 90, .8):.1f}%" height="12" rx="4" fill="{INK}"><title>{escape(s)}</title></rect>' for k, (v, s) in enumerate(zip(vals, says))), label)


def rows(items, label, color=INK, marker=False, track=False):
    """The large version for a wide card. items: name, value in words, share of the full width."""
    o = []
    for k, (name, value, f) in enumerate(items):
        y = k * 54; w = max(f * 100, .8)
        o.append(text("0", y + 16, f"{k + 1}. {name}") + text("100%", y + 16, value, "end") + (f'<rect x="0" y="{y + 25}" width="100%" height="16" rx="6" fill="{LINE}" opacity=".6"/>' if track else "") + f'<rect x="0" y="{y + 25}" width="{w:.1f}%" height="16" rx="6" fill="{color}"/>'
                 + (f'<circle cx="{w:.1f}%" cy="{y + 33}" r="9" fill="{GOLD}" stroke="#fff" stroke-width="2"/>' if marker else ""))
    return svg("".join(o), label + ". " + "; ".join(f"{k}. {n}: {v}" for k, (n, v, _) in enumerate(items, 1)), 152)


def pair(a, b, ta, tb, ca, cb, label):
    """Two bars to the same scale with the amounts at their ends."""
    mx = max(a, b); o = []
    for k, (v, t, c) in enumerate(((a, ta, ca), (b, tb, cb))):
        w = max(v / mx * 66, 1)
        o.append(f'<rect x="0" y="{4 + k * 30}" width="{w:.1f}%" height="22" rx="5" fill="{c}"/>' + text(f"{w:.1f}%", 21 + k * 30, t, dx=8))
    return svg("".join(o), label)


def timeline(marks, months, label, last):
    """marks: share of the way (0..1) and date. The first one is named."""
    at = lambda f: 2 + f * 95; f0, t0 = marks[0]
    left = f0 < .6
    return svg(f'<line x1="0" x2="100%" y1="30" y2="30" stroke="{LINE}" stroke-width="6" stroke-linecap="round"/><line x1="0" x2="{at(f0):.1f}%" y1="30" y2="30" stroke="{INK}" stroke-width="6"/>'
               + "".join(f'<circle cx="{at(f):.1f}%" cy="30" r="5" fill="#fff" stroke="{INK}" stroke-width="2.5"><title>{escape(t)}</title></circle>' for f, t in marks[1:])
               + f'<circle cx="{at(f0):.1f}%" cy="30" r="8" fill="{GOLD}" stroke="#fff" stroke-width="2"/>' + text(f"{at(f0):.1f}%", 15, t0, "start" if left else "end", dx=-6 if left else 6)
               + text("0", 56, "Today", bold=False) + text("100%", 56, last, "end", bold=False), label)


def years(n, label):
    """One block per year, the last one cut to the part of the year that has passed."""
    k = int(n) + (n % 1 > .02); w = 100 / max(k, 5)
    return svg("".join(f'<rect x="{i * w:.2f}%" y="4" width="{max((min(1, n - i)) * (w - 1), .6):.2f}%" height="24" rx="4" fill="{RED}"/>' for i in range(k)) + text("0", 52, f"{n:.1f} years, one block each", bold=True), label)


def chips(items, label):
    return svg("".join(f'<rect x="{k * 34}%" y="1" width="32%" height="56" rx="12" fill="#fff" stroke="{RED if v else LINE}" stroke-width="1.5"/>' + text(f"{k * 34 + 16}%", 25, f"{v:,}", "middle") + text(f"{k * 34 + 16}%", 47, n, "middle", bold=False) for k, (n, v) in enumerate(items)), label)


def dots(ns, label):
    """How many makers each of #1 to #3 has."""
    return svg("".join(text("0", 16 + k * 20, str(k + 1)) + "".join(f'<circle cx="{28 + i * 20}" cy="{10 + k * 20}" r="7" fill="{GREEN if i < n else "none"}" stroke="{GREEN if i < n else LINE}" stroke-width="2"/>' for i in range(max(2, n))) for k, n in enumerate(ns)), label)
