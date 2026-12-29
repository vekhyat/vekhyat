# /// script
# requires-python = ">=3.11"
# dependencies = ["fonttools>=4.50", "brotli>=1.1"]
# ///
"""Draw the profile README: the map from vekhyat.com, a card per pinned repository, and the calendar.

    uv run scripts/draw.py            # reads dist/public-data.json

Writes dist/*.svg in a light and a dark version, wide pictures also in a narrow one for phones, and
the generated blocks in README.md. All text is outlined, so nothing depends on the reader's fonts.
Without its animation every file still shows the finished picture, and reduced motion skips straight to it.
"""
import json
import math
import random
import re
import xml.etree.ElementTree as ET
from datetime import date
from functools import cache
from html import escape
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

ROOT = Path(__file__).resolve().parents[1]
DIST, FONTS = ROOT / "dist", ROOT / "assets" / "fonts"
DATA = json.loads((DIST / "public-data.json").read_text(encoding="utf-8"))
COPY = json.loads((ROOT / "scripts" / "pinned_copy.json").read_text(encoding="utf-8"))
HAND = json.loads((ROOT / "assets" / "handwriting.json").read_text(encoding="utf-8"))
USER = DATA["user"]

THEMES = {  # the two palettes of vekhyat.com
    "light": dict(mist="#e3e7e4", ink="#1b2a4a", graphite="#4f5a6c", pin="#6d3fc0", basin="#2f6f6a", haze="#c3ccc8", deep=.30, line=.30, major=.62),
    "dark": dict(mist="#131b29", ink="#d6dee9", graphite="#939fb3", pin="#a283f2", basin="#03100f", haze="#2d394c", deep=.85, line=.24, major=.50),
}

# --- the land: the same bowl and wells as terrain.js on the site ----------------

BASINS = [  # name, x, z, depth, spread
    ("Machine learning,|deep learning", -4, -2, 3.4, 4.2), ("Agents", 7, -7, 2.5, 3.0), ("Automation", 10, 2.5, 1.8, 2.4),
    ("Theory of|computation", -13, 7, 1.1, 1.9), ("Languages", -6, 11, 1.0, 1.7), ("Linux", 3.5, 11, 1.2, 1.9),
    ("Audio", -13, -9, 2.3, 2.5), ("Coffee", 14, -5.5, 1.3, 1.9),
]
# Where each repository stands. Anything newly pinned gets a spot of its own from its name.
PLACES = {"lirel": (-11.4, -12.4), "agent-hub": (9.2, -4.4), "omarchy-glide": (6.2, 10.2), "satquery-ai": (-6.4, -4.2),
          "auralis": (-9.9, -5.6), "git-guide": (-7.6, 9.2), "quota": (11.6, 4.6), "spotilossless": (-10.4, -7.0)}


def height(x, z):
    h = 0.006 * (x * x + z * z) + 0.16 * math.sin(0.45 * x + 0.8) * math.cos(0.38 * z - 0.3)
    h += 0.08 * math.sin(0.9 * x - 1.3 * z + 2.0) + 0.04 * math.sin(1.7 * x + 1.1 * z)
    for _, bx, bz, d, s in BASINS:
        h -= d * math.exp(-((x - bx) ** 2 + (z - bz) ** 2) / (2 * s * s))
    return h * 1.5


def place(name):
    if name.lower() in PLACES:
        return PLACES[name.lower()]
    r = random.Random(name.lower())
    _, x, z, _, s = r.choice(BASINS)
    a = r.uniform(0, math.tau)
    return x + math.cos(a) * s * 1.1, z + math.sin(a) * s * 1.1


def idea(x, z, seed):
    """One idea rolling downhill: gradient descent with momentum and a little fading noise."""
    r, vx, vz, temp, path = random.Random(seed), 0.0, 0.0, 0.012, [(x, z)]
    for _ in range(4000):
        gx = (height(x + .01, z) - height(x - .01, z)) / .02
        gz = (height(x, z + .01) - height(x, z - .01)) / .02
        vx = vx * 0.9 - gx * 0.004 + (r.random() - .5) * temp
        vz = vz * 0.9 - gz * 0.004 + (r.random() - .5) * temp
        temp *= 0.993
        x, z = x + vx, z + vz
        path.append((x, z))
        if len(path) > 60 and math.hypot(vx, vz) < 0.0015:
            break
    return path


def contours(x0, z0, x1, z1, step, every):
    """[(level index, [points])] for the window, by marching squares, joined into lines."""
    nx, nz = round((x1 - x0) / step), round((z1 - z0) / step)
    grid = [[height(x0 + i * step, z0 + j * step) for i in range(nx + 1)] for j in range(nz + 1)]
    lo, hi = min(map(min, grid)), max(map(max, grid))
    out = []
    for level in range(math.ceil(lo / every), math.floor(hi / every) + 1):
        v, segs = level * every + 1e-9, []
        for j in range(nz):
            for i in range(nx):
                a, b, c, d = grid[j][i], grid[j][i + 1], grid[j + 1][i + 1], grid[j + 1][i]
                cuts = []
                if (a > v) != (b > v): cuts.append(("h", i, j, i + (v - a) / (b - a), j))
                if (b > v) != (c > v): cuts.append(("v", i + 1, j, i + 1, j + (v - b) / (c - b)))
                if (d > v) != (c > v): cuts.append(("h", i, j + 1, i + (v - d) / (c - d), j + 1))
                if (a > v) != (d > v): cuts.append(("v", i, j, i, j + (v - a) / (d - a)))
                for k in range(0, len(cuts) - 1, 2):
                    segs.append((cuts[k], cuts[k + 1]))
        links, spot = {}, {}
        for p, q in segs:
            for s, t in ((p, q), (q, p)):
                links.setdefault(s[:3], []).append(t[:3])
                spot[s[:3]] = (x0 + s[3] * step, z0 + s[4] * step)
        while links:
            start = next((k for k, n in links.items() if len(n) == 1), next(iter(links)))
            line, here = [start], start
            while links.get(here):
                there = links[here].pop()
                if not links[here]: del links[here]
                if there in links and here in links[there]:
                    links[there].remove(here)
                    if not links[there]: del links[there]
                line.append(there)
                here = there
            links.pop(start, None) if not links.get(start) else None
            if len(line) > 3:
                out.append((level, [spot[k] for k in line]))
    return out


def simplify(pts, tol):
    """Drop points that sit within `tol` of the line through their neighbours (Douglas-Peucker)."""
    if len(pts) < 3:
        return pts
    keep, stack = {0, len(pts) - 1}, [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        (ax, ay), (bx, by) = pts[a], pts[b]
        n = math.hypot(bx - ax, by - ay)
        best, at = tol, None
        for i in range(a + 1, b):
            px, py = pts[i]
            d = abs((bx - ax) * (ay - py) - (ax - px) * (by - ay)) / n if n > 1e-6 else math.hypot(px - ax, py - ay)
            if d > best: best, at = d, i
        if at:
            keep.add(at)
            stack += [(a, at), (at, b)]
    return [pts[i] for i in sorted(keep)]


def smooth_path(pts):
    """A soft curve through the points (Catmull-Rom as cubics), in relative steps to keep files small."""
    closed = len(pts) > 3 and math.dist(pts[0], pts[-1]) < .8
    r = lambda v: round(v * 10)

    def out(nums):
        text = ""
        for n in nums:
            v = f"{n / 10:g}".replace("0.", ".", 1) if abs(n) < 10 else f"{n / 10:g}"
            text += v if v.startswith("-") or not text else " " + v
        return text
    at = (r(pts[0][0]), r(pts[0][1]))
    d = [f"M{at[0] / 10:g} {at[1] / 10:g}c"]
    for i in range(len(pts) - 1):
        p0 = pts[i - 1] if i else (pts[-2] if closed else pts[0])
        p1, p2 = pts[i], pts[i + 1]
        p3 = pts[i + 2] if i + 2 < len(pts) else (pts[1] if closed else p2)
        nums = []
        for q in ((p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6), (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6), p2):
            nums += [r(q[0]) - at[0], r(q[1]) - at[1]]
        step = out(nums)
        d.append(step if step.startswith("-") or not i else " " + step)
        at = (r(p2[0]), r(p2[1]))
    return "".join(d)


class Sheet:
    """A window onto the land, drawn into a picture: world units to pixels, contours, cairns."""
    def __init__(self, t, w, h, cx, cz, scale, at):
        self.t, self.w, self.h, self.s = t, w, h, scale
        self.ox, self.oz = at[0] - cx * scale, at[1] - cz * scale

    def px(self, x, z):
        return self.ox + x * self.s, self.oz + z * self.s

    def land(self, every=.3, fade=None):
        t, s = self.t, self.s
        wells = "".join(
            f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{sp * 2 * s:.0f}" fill="url(#well)" opacity="{min(1, d / 3.4) * t["deep"]:.2f}"/>'
            for _, bx, bz, d, sp in BASINS for x, y in [self.px(bx, bz)])
        minor, major = [], []
        step = 5 / s
        for level, pts in land_lines(-self.ox / s - step, -self.oz / s - step, (self.w - self.ox) / s + step, (self.h - self.oz) / s + step, step, every):
            line = simplify([self.px(*p) for p in pts], .4)
            (major if level % 5 == 0 else minor).append(smooth_path(line))
        return (f'<defs><radialGradient id="well"><stop offset="0" stop-color="{t["basin"]}"/><stop offset=".45" stop-color="{t["basin"]}" stop-opacity=".6"/>'
                f'<stop offset="1" stop-color="{t["basin"]}" stop-opacity="0"/></radialGradient>{fade or ""}</defs>'
                f'<g{" mask=" + chr(34) + "url(#fade)" + chr(34) if fade else ""}>{wells}'
                f'<g fill="none" stroke="{t["ink"]}" stroke-linecap="round"><path class="lines" stroke-width=".8" opacity="{t["line"]}" d="{"".join(minor)}"/>'
                f'<path class="lines" stroke-width="1.3" opacity="{t["major"]}" d="{"".join(major)}"/></g></g>')

    def cairn(self, x, z, size=1.0, cls=""):
        """The site's little pile of stones. Each stone is its own piece, so they can drop in turn."""
        X, Y = self.px(x, z)
        stones = [(0, 0, 10, 3.6), (0, -7.5, 7, 3), (0, -14, 4.6, 2.6)]
        body = "".join(f'<ellipse class="stone s{i}" cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="{self.t["ink"]}"/>' for i, (cx, cy, rx, ry) in enumerate(stones))
        body += f'<circle class="stone s3" cy="-19.4" r="2.4" fill="{self.t["pin"]}"/>'
        return f'<g class="{cls}" transform="translate({X:.1f} {Y:.1f}) scale({size})">{body}</g>'


@cache
def land_lines(*window):
    return contours(*window)


# --- type ------------------------------------------------------------------------

@cache
def face(name, wdth=None, wght=None):
    f = TTFont(FONTS / name)
    if "fvar" in f:
        f = instantiateVariableFont(f, {"wdth": wdth, "wght": wght})
    kern = {}
    for table in (f["kern"].kernTables if "kern" in f else []):
        kern.update(table.kernTable)
    return f, f.getGlyphSet(), f.getBestCmap(), f["hmtx"], f["head"].unitsPerEm, kern


TITLE, LABEL = ("Anybody-Variable.woff2", 68, 720), ("Anybody-Variable.woff2", 92, 600)
TEXT, ITALIC = ("Newsreader-Text.woff2",), ("Newsreader-TextItalic.woff2",)


def width(s, style, size):
    _, _, cmap, hmtx, upm, kern = face(*style)
    names = [cmap.get(ord(c), ".notdef") for c in s]
    return (sum(hmtx[n][0] for n in names) + sum(kern.get(p, 0) for p in zip(names, names[1:]))) * size / upm


def write(x, y, s, style, size, fill, anchor="start", extra=""):
    _, glyphs, cmap, hmtx, upm, kern = face(*style)
    k = size / upm
    x -= {"start": 0, "middle": .5, "end": 1}[anchor] * width(s, style, size)
    d, names = [], [cmap.get(ord(c), ".notdef") for c in s]
    for i, n in enumerate(names):
        pen = SVGPathPen(glyphs, ntos=lambda v: f"{v:.1f}".rstrip("0").rstrip("."))
        glyphs[n].draw(TransformPen(pen, (k, 0, 0, -k, x, y)))
        d.append(pen.getCommands())
        x += (hmtx[n][0] + (kern.get((n, names[i + 1]), 0) if i + 1 < len(names) else 0)) * k
    return f'<path fill="{fill}" {extra} d="{"".join(d)}"/>'


def wrap(s, style, size, room):
    lines = [""]
    for word in s.split():
        trial = f"{lines[-1]} {word}".strip()
        if lines[-1] and width(trial, style, size) > room:
            lines.append(word)
        else:
            lines[-1] = trial
    return lines


# --- pictures --------------------------------------------------------------------

EASE = "cubic-bezier(.2,.7,.2,1)"
STACK = ("@keyframes drop{0%{transform:translateY(-46px);opacity:0}15%{opacity:1}70%{transform:none}82%{transform:translateY(-3px)}100%{transform:none}}"
         ".stone{animation:drop .6s .5s ease-in both}.s1{animation-delay:.63s}.s2{animation-delay:.76s}.s3{animation-delay:.89s}")


def picture(name, t, w, h, title, body, css="", below=0, sheet=True):
    """`below` is empty space under the sheet, for cards that stack: a README cannot set margins."""
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h + below}" viewBox="0 0 {w} {h + below}" role="img" aria-labelledby="t"><title id="t">{escape(title)}</title>'
           f'<style>{css}@media(prefers-reduced-motion:reduce){{*{{animation:none!important}}}}</style>'
           + (f'<clipPath id="sheet"><rect width="{w}" height="{h}" rx="14"/></clipPath><g clip-path="url(#sheet)"><rect width="{w}" height="{h}" fill="{t["mist"]}"/>{body}</g></svg>' if sheet else f'{body}</svg>'))
    ET.fromstring(svg)
    if len(svg.encode()) > 260_000:
        raise ValueError(f"{name} came out at {len(svg.encode())} bytes")
    (DIST / name).write_text(svg, encoding="utf-8")


def handwriting(t, x, y, w):
    """"I build what interests me", written in from the left behind a soft pen edge, a line at a time."""
    vx, vy, vw, vh = HAND["viewBox"]
    k = w / vw
    bands = [(0, 235, .2, 1.15), (255, 235, 1.1, .95)]
    css = f"@keyframes pen{{from{{transform:translateX(-{vw + 160:.0f}px)}}to{{transform:none}}}}"
    masks = lines = ""
    for i, ((top, tall, delay, dur), d) in enumerate(zip(bands, HAND["lines"])):
        css += f".pen{i}{{animation:pen {dur}s {delay}s cubic-bezier(.45,.05,.35,1) both}}"
        masks += (f'<mask id="w{i}" maskUnits="userSpaceOnUse" x="{vx - 20}" y="{vy - 20}" width="{vw + 60}" height="{vh + 60}">'
                  f'<rect class="pen{i}" x="{vx - 10}" y="{vy + top - 10}" width="{vw + 150}" height="{tall + 20}" fill="url(#edge)"/></mask>')
        d = re.sub(r"\d+\.\d+", lambda m: f"{float(m[0]):.1f}".rstrip("0").rstrip("."), d)
        lines += f'<path mask="url(#w{i})" fill-rule="evenodd" d="{d}"/>'
    return (f'<defs><linearGradient id="edge"><stop offset=".9" stop-color="#fff"/><stop offset="1" stop-color="#000"/></linearGradient>{masks}</defs>'
            f'<g transform="translate({x - vx * k:.2f} {y - vy * k:.2f}) scale({k:.4f})" fill="{t["ink"]}">{lines}</g>'), css, vh * k


def header(t, name, narrow):
    w, h = (420, 590) if narrow else (840, 400)
    sheet = Sheet(t, w, h, 0, 0, 12.6, (212, 390)) if narrow else Sheet(t, w, h, 0, 0, 14.6, (592, 208))
    fade = ('<linearGradient id="f" x2="0" y2="1"><stop offset=".22" stop-color="#000"/><stop offset=".42" stop-color="#fff"/></linearGradient>' if narrow
            else '<linearGradient id="f"><stop offset=".26" stop-color="#000"/><stop offset=".52" stop-color="#fff"/></linearGradient>')
    fade += f'<mask id="fade"><rect width="{w}" height="{h}" fill="url(#f)"/></mask>'
    hand, css, tall = handwriting(t, 30 if narrow else 36, 34 if narrow else 96, 330 if narrow else 330)
    body = sheet.land(fade=fade)
    small = 13 if narrow else 14
    for label, bx, bz, depth, _ in BASINS:
        x, y = sheet.px(bx, bz)
        size = small + 3 if depth > 3 else small
        if depth > 3:
            y += 34  # clear of the idea, which comes to rest in the middle
        for i, part in enumerate(label.split("|")):
            body += write(x, y + 4 + (i - label.count("|") / 2) * size * 1.1, part, ITALIC, size, t["ink"], "middle", f'stroke="{t["mist"]}" stroke-width="3" stroke-opacity=".75" paint-order="stroke" stroke-linejoin="round" class="late"')
    for r in DATA["pinned"]:
        body += sheet.cairn(*place(r["name"]), .62 if narrow else .7)

    # An idea is dropped on the rim and rolls to wherever the land takes it.
    rolled = idea(-1.2, -13.2, 11)
    if math.dist(rolled[-1], BASINS[0][1:3]) > 3:
        raise ValueError(f"the idea came to rest at {rolled[-1]}, not in machine learning as the README says")
    path = [sheet.px(*p) for p in rolled]
    trail = simplify(path, .3)
    d = smooth_path(trail)
    ex, ey = path[-1]
    # The dot and its trail share one clock: quick on the slope, slow where the ground levels out.
    gone = [0.0]
    for a, b in zip(path, path[1:]):
        gone.append(gone[-1] + math.dist(a, b))
    stops = [round((len(path) - 1) * (i / 20) ** .8) for i in range(21)]
    frames = "".join(f"{i * 5}%{{transform:translate({path[k][0] - ex:.1f}px,{path[k][1] - ey:.1f}px)}}" for i, k in enumerate(stops))
    draws = "".join(f"{i * 5}%{{stroke-dashoffset:{1 - gone[k] / gone[-1]:.3f}}}" for i, k in enumerate(stops))
    css += (f"@keyframes roll{{{frames}}}@keyframes draw{{{draws}}}@keyframes show{{from{{opacity:0}}}}"
            "@keyframes ring{0%{opacity:0;transform:scale(.3)}20%{opacity:.9}100%{opacity:0;transform:scale(3.4)}}"
            ".idea{animation:roll 3s 2.1s linear both,show .2s 2.1s both}.trail{animation:draw 3s 2.1s linear both}"
            f".ring{{transform-origin:{ex:.1f}px {ey:.1f}px;opacity:0;animation:ring 1.3s 5s ease-out both}}.late{{animation:show .8s .9s both}}" + STACK)
    body += (f'<path class="trail" d="{d}" fill="none" stroke="{t["pin"]}" stroke-width="1.6" opacity=".85" pathLength="1" stroke-dasharray="1"/>'
             f'<circle class="ring" cx="{ex:.1f}" cy="{ey:.1f}" r="7" fill="none" stroke="{t["pin"]}" stroke-width="1.6"/>'
             f'<circle class="idea" cx="{ex:.1f}" cy="{ey:.1f}" r="4.6" fill="{t["pin"]}"/>')
    x = 30 if narrow else 38
    body += hand + write(x, (34 if narrow else 96) + tall + (30 if narrow else 40), "Vekhyat Jain", LABEL, 18, t["ink"], extra='class="late"')
    picture(name, t, w, h, "I build what interests me. Vekhyat Jain. A contour map of his interests, with an idea rolling into machine learning.", body, css)


def pretty(name):
    return COPY.get(name.lower(), {}).get("title", name)


def blurb(r):
    return COPY.get(r["name"].lower(), {}).get("text") or r["description"] or "No description yet. I will get to it."


def meta(r):
    stars = f'{r["stars"]:,} star{"" if r["stars"] == 1 else "s"}'
    return ", ".join(p for p in (r["language"], stars, f'version {r["version"]}' if r.get("version") else None) if p)


def card(t, name, r, big):
    """One repository on its own patch of the map."""
    w, h = (840, 250) if big else (420, 224)
    cx, cz = place(r["name"])
    sheet = Sheet(t, w, h, cx, cz, 24 if big else 20, (650, 150) if big else (366, 182))
    stops = (.34, .62) if big else (.3, 1)
    fade = (f'<linearGradient id="f"><stop offset="{stops[0]}" stop-color="#000"/><stop offset="{stops[1]}" stop-color="#fff"/></linearGradient>'
            f'<mask id="fade"><rect width="{w}" height="{h}" fill="url(#f)"/></mask>')
    body = sheet.land(every=.24, fade=fade) + sheet.cairn(cx, cz, 1.9 if big else 1.25)
    x, size, room = (40, 20, 400) if big else (26, 17, 330)
    y = 78 if big else 58
    body += write(x, y, pretty(r["name"]), TITLE, 54 if big else 34, t["ink"])
    y += 38 if big else 32
    lines = wrap(blurb(r), TEXT, size, room)
    if len(lines) > 4:
        raise ValueError(f'{r["name"]}: the text needs {len(lines)} lines, 4 fit. Shorten it in pinned_copy.json')
    for line in lines:
        body += write(x, y, line, TEXT, size, t["ink"])
        y += size * 1.38
    body += write(x, h - (30 if big else 22), meta(r), ITALIC, 16 if big else 15, t["graphite"])
    picture(name, t, w, h, f'{pretty(r["name"])}. {blurb(r)} {meta(r)}.', body, STACK, 0 if big else 6)


SQUARES = {  # GitHub's empty square, then four steps up to the site's violet
    "light": ("#ebedf0", "#d9cbf5", "#b195e6", "#8a5fd6", "#5b2fae"),
    "dark": ("#151b23", "#33265c", "#5a429c", "#8465d6", "#b79cff"),
}


def calendar(theme, name, narrow):
    """The contribution calendar as everyone knows it. The squares fill in week by week, and after
    that a wave runs through them every few seconds. No sheet behind it: it sits on GitHub's page."""
    t, shades, days = THEMES[theme], SQUARES[theme], DATA["days"]
    grey = {"light": "#59636e", "dark": "#9198a1"}[theme]
    first = date.fromisoformat(days[0]["date"])
    offset = first.isoweekday() % 7  # weeks run Sunday to Saturday, as on GitHub
    weeks = math.ceil((offset + len(days)) / 7)
    shown = min(weeks, 26 if narrow else 53)
    left, top, cell, pitch = 32, 26, 12, 15
    w, h = left + shown * pitch + 2, top + 7 * pitch + 34
    empty, full, months = "", "", []
    for i, d in enumerate(days):
        week, row = divmod(i + offset, 7)
        week -= weeks - shown
        if week < 0:
            continue
        x, y, day = left + week * pitch, top + row * pitch, date.fromisoformat(d["date"])
        empty += f'M{x + 2} {y}h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-8a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2z'
        if d["level"]:
            label = f'{d["count"]:,} contribution{"" if d["count"] == 1 else "s"} on {day.day} {day:%B %Y}'
            # One group pops in, the inner one waves, so the two movements never fight.
            full += (f'<g class="in" style="animation-delay:{.2 + week * .032 + row * .02:.2f}s"><rect class="wave" style="animation-delay:{2.6 + week * .045 + row * .03:.2f}s" '
                     f'x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2" fill="{shades[min(4, d["level"])]}"><title>{label}</title></rect></g>')
        if (not months or months[-1][1] != day.month) and row == 0:
            months.append((week, day.month, f"{day:%b}"))
    if len(months) > 1 and months[1][0] - months[0][0] < 3:
        months.pop(0)  # a sliver of a month has no room for its name
    body = f'<path d="{empty}" fill="{shades[0]}"/>{full}'
    body += "".join(write(left + week * pitch, 15, label, TEXT, 13, grey) for week, _, label in months if week < shown - 1)
    body += "".join(write(left - 7, top + row * pitch + 10, label, TEXT, 12.5, grey, "end") for row, label in ((1, "Mon"), (3, "Wed"), (5, "Fri")))
    s, y = DATA["streaks"], h - 9
    said = f'{s["total"]:,} contributions in the last year' + (", six months shown" if narrow else "")
    body += write(left, y, said, TEXT, 14, grey)
    x = w - 5 * pitch - 2 - width("More", TEXT, 12.5) - 7
    if not narrow:
        body += write(x - 6, y, "Less", TEXT, 12.5, grey, "end") + write(w - 2, y, "More", TEXT, 12.5, grey, "end")
        body += "".join(f'<rect x="{x + i * pitch:.1f}" y="{y - 10.5}" width="{cell}" height="{cell}" rx="2" fill="{g}"/>' for i, g in enumerate(shades))
    css = ("@keyframes in{from{opacity:0;transform:scale(.2)}60%{transform:scale(1.18)}to{opacity:1;transform:none}}"
           "@keyframes wave{0%,7%,100%{transform:none;filter:none}3%{transform:translateY(-4px) scale(1.12);filter:brightness(1.25)}}"
           ".in,.wave{transform-box:fill-box;transform-origin:center}.in{animation:in .45s ease-out both}.wave{animation:wave 9s ease-in-out infinite}")
    busiest = date.fromisoformat(s["busiest_day"])
    picture(name, t, w, h, f'GitHub contribution calendar: {s["total"]:,} contributions in the last year, {s["busiest_count"]} of them on {busiest.day} {busiest:%B %Y}.', body, css, sheet=False)


# --- README ----------------------------------------------------------------------

def tag(stem, alt, size, link=None, narrow=False):
    """A picture that follows the reader's theme, and on a phone swaps to the narrow drawing."""
    src = []
    if narrow:
        src += [("(max-width: 600px) and (prefers-color-scheme: dark)", f"{stem}-narrow-dark"), ("(max-width: 600px)", f"{stem}-narrow-light")]
    src += [("(prefers-color-scheme: dark)", f"{stem}-dark")]
    pic = "<picture>" + "".join(f'<source media="{m}" srcset="./dist/{f}.svg">' for m, f in src) + f'<img src="./dist/{stem}-light.svg" {size} alt="{escape(alt, quote=True)}"></picture>'
    return f'<a href="{escape(link, quote=True)}">{pic}</a>' if link else pic


def fill(readme, mark, content):
    start, end = f"<!-- {mark}:start -->", f"<!-- {mark}:end -->"
    a, b = readme.index(start) + len(start), readme.index(end)
    return f"{readme[:a]}\n{content}\n{readme[b:]}"


def main():
    for old in DIST.glob("*.svg"):
        old.unlink()
    pinned = DATA["pinned"]
    lead = max(pinned, key=lambda r: r["stars"])
    rest = [r for r in pinned if r is not lead]
    for theme, t in THEMES.items():
        for narrow in (False, True):
            n = "-narrow" if narrow else ""
            header(t, f"header{n}-{theme}.svg", narrow)
            calendar(theme, f"calendar{n}-{theme}.svg", narrow)
        card(t, f"lead-{theme}.svg", lead, True)
        card(t, f"lead-narrow-{theme}.svg", lead, False)
        for i, r in enumerate(rest, 1):
            card(t, f"card-{i}-{theme}.svg", r, False)

    alt = lambda r: f'{pretty(r["name"])}. {blurb(r)} {meta(r)}.'
    cards = [tag("lead", alt(lead), 'width="100%"', lead["url"], True)]
    # A fixed width, so two sit side by side on a desktop and wrap to one per row on a phone.
    cards.append("\n".join(tag(f"card-{i}", alt(r), 'width="420"', r["url"]) for i, r in enumerate(rest, 1)))
    s = DATA["streaks"]
    c = DATA.get("latest_commit")
    note = []
    if c:
        when = date.fromisoformat(c["date"])
        note.append(f'Last seen in [{pretty(c["repo"])}]({c["url"]}) on {when.day} {when:%B}.')
    if s["current"] > 2:
        note.append(f'Currently {s["current"]} days into a streak, which means nothing, and I check it daily.')
    path = ROOT / "README.md"
    readme = path.read_text(encoding="utf-8")
    readme = fill(readme, "pinned", '<p align="center">\n' + "\n</p>\n<p align=\"center\">\n".join(cards) + "\n</p>")
    readme = fill(readme, "lately", " ".join(note) or "Quiet lately. Probably tuning an EQ.")
    path.write_text(readme, encoding="utf-8")
    print(f"Drew {len(list(DIST.glob('*.svg')))} pictures, {sum(f.stat().st_size for f in DIST.glob('*.svg')) // 1024} KB; lead is {lead['name']}")


if __name__ == "__main__":
    main()
