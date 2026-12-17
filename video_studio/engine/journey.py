"""16:9 "सफ़र ट्रैकर" long video (YouTube, 1920×1080) — a train journey told on a live map. A look of its own
(not the countdown or the report-file template).

    python -m engine.journey episodes/<name>.json [--preview] [--stills 12,80] [--silent]

Look: full-screen photo of where the train is (Ken Burns, soft cross-fades), a dark railway-green map panel on the
right with the official India map, the whole route as a faint dashed line, the travelled part glowing yellow and a
train marker gliding from station to station (states it passes light up). A yellow station signboard pops up for
every halt, a route-progress bar runs across the top (डिब्रूगढ़ ──🚆── कन्याकुमारी) and facts are chalk notes on
a small blackboard. Chapters open with a train-ticket card ("पड़ाव 2").

Episode keys: route [[id, lat, lon], ...] in travel order; route_names {start, end}.
Block kinds: hook (big_title, chips [{text, line}]), leg (stations, notes), coaches (coaches [{label, n, color}]),
fare (rows [{cls, price, line}], extra [{text, line}]), tips (items), outro (items [{label, km, line}], ask), end.
Common: shots [{f, fx, fy, line, off}], stations [{id, name, state (map id), sub, board (default true), line, off}],
notes [{text, head, line, off}], chapter_no + chapter_title (ticket card), chapter (YouTube chapter), part, lines.
"""
import argparse
import json
import math
import multiprocessing as mp
import os
import subprocess
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from . import audio, geo, graphics, score
from .longform import _ts, _wrap, build_voice
from .recap import _cover, _fit
from .story import PHOTOS, ROOT, _alpha, _paste, _pop, grade, smooth

G = {}
GREEN = (14, 52, 40)
GREEN2 = (22, 74, 58)
YEL = (255, 204, 0)
BLACK = (18, 18, 18)
WHITE = (255, 255, 255)
CHALK = (236, 240, 232)
BOARD = (34, 44, 40)
RED = (214, 44, 44)
SKY = (110, 190, 255)
MAPBOX = (1250, 120, 1890, 1010)


def F(size, w="ExtraBold"):
    return graphics.font(int(size), weight=w)


def _e(x):
    return smooth(min(1.0, max(0.0, x)))


# ------------------------------------------------------------------ static pieces
def _signboard(name, sub, s):
    """Yellow Indian-railway-style station board with two posts."""
    f, fs = F(82 * s), F(30 * s, "Bold")
    d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    tw = max(d0.textlength(name, font=f), d0.textlength(sub or "", font=fs))
    w, h = int(tw + 110 * s), int((150 if sub else 120) * s)
    post = int(46 * s)
    im = Image.new("RGBA", (w + 30, h + post + 30), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((15, 25, w + 15, h + 25), radius=int(10 * s), fill=(0, 0, 0, 130))
    im = im.filter(ImageFilter.GaussianBlur(9))
    d = ImageDraw.Draw(im)
    for px in (15 + int(w * 0.18), 15 + int(w * 0.82) - int(16 * s)):
        d.rectangle((px, 15 + h, px + int(16 * s), 15 + h + post), fill=(60, 60, 60, 255))
    d.rounded_rectangle((15, 15, w + 15, h + 15), radius=int(10 * s), fill=YEL + (255,), outline=BLACK + (255,),
                        width=int(7 * s))
    d.text((15 + w // 2, 15 + int(64 * s)), name, font=f, fill=BLACK, anchor="mm")
    if sub:
        d.text((15 + w // 2, 15 + h - int(30 * s)), sub, font=fs, fill=(60, 50, 0), anchor="mm")
    return im


def _chalk_note(head, text, s, maxw=720):
    fb, fh = F(44 * s, "Bold"), F(30 * s)
    lines = _wrap(text, fb, int(maxw * s))
    d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    tw = max([d0.textlength(z, font=fb) for z in lines] + [d0.textlength(head, font=fh) + 60 * s])
    pad, lh, hh = int(30 * s), int(62 * s), int(52 * s)
    w = int(tw + 2 * pad)
    h = hh + len(lines) * lh + 2 * pad - int(6 * s)
    fr = int(14 * s)
    im = Image.new("RGBA", (w + 2 * fr + 24, h + 2 * fr + 28), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle((12, 22, w + 2 * fr + 12, h + 2 * fr + 22), fill=(0, 0, 0, 130))
    im = im.filter(ImageFilter.GaussianBlur(8))
    d = ImageDraw.Draw(im)
    d.rectangle((12, 10, w + 2 * fr + 12, h + 2 * fr + 10), fill=(122, 84, 46, 255))          # wooden frame
    d.rectangle((12 + fr, 10 + fr, w + fr + 12, h + fr + 10), fill=BOARD + (255,))
    rng = np.random.default_rng(len(text))
    for _ in range(60):                                                                     # chalk dust
        x, y = rng.integers(12 + fr, w + fr + 12), rng.integers(10 + fr, h + fr + 10)
        d.point((int(x), int(y)), fill=(200, 205, 200, 60))
    x0, y0 = 12 + fr + pad, 10 + fr + pad // 2
    d.text((x0, y0 + hh // 2), head, font=fh, fill=YEL, anchor="lm")
    d.line((x0, y0 + hh - int(4 * s), x0 + int(120 * s), y0 + hh - int(4 * s)), fill=YEL + (200,), width=int(3 * s))
    blank = im.copy()
    for k, z in enumerate(lines):
        d.text((x0, y0 + hh + k * lh + lh // 2), z, font=fb, fill=CHALK, anchor="lm")
    im._blank = blank
    return im


def _ticket(no, title, n_ch, s):
    w, h = int(1000 * s), int(360 * s)
    im = Image.new("RGBA", (w + 30, h + 30), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((15, 25, w + 15, h + 25), radius=int(20 * s), fill=(0, 0, 0, 140))
    im = im.filter(ImageFilter.GaussianBlur(10))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((15, 15, w + 15, h + 15), radius=int(20 * s), fill=(250, 236, 200, 255))
    stub = int(230 * s)
    d.rounded_rectangle((15, 15, 15 + stub, h + 15), radius=int(20 * s), fill=GREEN2 + (255,))
    d.rectangle((15 + stub - 20, 15, 15 + stub, h + 15), fill=GREEN2 + (255,))
    for y in range(15 + 12, h + 15 - 6, int(26 * s)):
        d.ellipse((15 + stub - 6, y, 15 + stub + 6, y + 12), fill=(250, 236, 200, 255))
    d.text((15 + stub // 2, 15 + int(110 * s)), "पड़ाव", font=F(46 * s), fill=YEL, anchor="mm")
    d.text((15 + stub // 2, 15 + int(215 * s)), str(no), font=F(130 * s), fill=WHITE, anchor="mm")
    d.text((15 + stub + int(50 * s), 15 + int(70 * s)), f"सफ़र टिकट  •  {no} / {n_ch}", font=F(32 * s, "Bold"),
           fill=(120, 90, 40), anchor="lm")
    tl = _wrap(title, F(76 * s), int(680 * s))
    for k, z in enumerate(tl):
        d.text((15 + stub + int(50 * s), 15 + int(170 * s) + k * int(92 * s)), z, font=F(76 * s), fill=GREEN, anchor="lm")
    return im


def _chip(text, s, fill=YEL, fg=BLACK):
    f = F(48 * s)
    d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    w, h = int(d0.textlength(text, font=f) + 60 * s), int(86 * s)
    im = Image.new("RGBA", (w + 20, h + 24), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((10, 18, w + 10, h + 18), radius=int(16 * s), fill=(0, 0, 0, 140))
    im = im.filter(ImageFilter.GaussianBlur(6))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((10, 10, w + 10, h + 10), radius=int(16 * s), fill=fill + (255,), outline=BLACK + (255,),
                        width=int(4 * s))
    d.text((10 + w // 2, 10 + h // 2), text, font=f, fill=fg, anchor="mm")
    return im


# ------------------------------------------------------------------ state
class Journey:
    def __init__(self, ep, W, H, duration):
        self.ep, self.W, self.H = ep, W, H
        s = self.s = W / 1920
        self.duration = duration
        bl = self.blocks = [dict(b) for b in ep["blocks"]]
        for k, b in enumerate(bl):
            b["t1"] = bl[k + 1]["t"] if k + 1 < len(bl) else duration
        lg = Image.open(os.path.join(ROOT, ep["logo"])).convert("RGBA")
        self.logo_src = lg
        self.logo = lg.resize((int(104 * s),) * 2, Image.LANCZOS)
        self.tag = _chip(ep.get("tag", "सफ़र ट्रैकर"), 0.62 * s, fill=GREEN2, fg=YEL)
        self.chapters = [b for b in bl if b.get("chapter_no")]
        self.n_ch = max([b["chapter_no"] for b in self.chapters] or [1])
        self._route()
        self.cuts = []
        self.events = []          # (t, route index, state)
        self.named = []           # (t, station name) for the map label
        for b in bl:
            self._prep(b)
        self.events.sort()
        self.named.sort()
        self.captions = []
        f = F(44 * s, "Bold")
        for a, bb, txt in ep.get("captions", []):
            self.captions.append((a, bb, self._cap(txt, f)))

    def _route(self):
        s = self.s
        states = geo.india_states()
        xs = [x for v in states.values() for r in v["rings"] for x, _ in r]
        ys = [y for v in states.values() for r in v["rings"] for _, y in r]
        x0, y0, x1, y1 = [int(v * s) for v in MAPBOX]
        pad = int(36 * s)
        k = min((x1 - x0 - 2 * pad) / (max(xs) - min(xs)), (y1 - y0 - 2 * pad - int(40 * s)) / (max(ys) - min(ys)))
        mw, mh = (max(xs) - min(xs)) * k, (max(ys) - min(ys)) * k
        ox = x0 + (x1 - x0 - mw) / 2
        oy = y0 + pad + int(40 * s)
        mx, my = min(xs), min(ys)
        self.P = lambda x, y: (ox + (x - mx) * k, oy + (y - my) * k)
        self.states = states
        pts = []
        self.rid = {}
        for q, (rid, lat, lon) in enumerate(self.ep["route"]):
            self.rid[rid] = q
            pts.append(self.P(*geo.project(lon, lat)))
        self.rpts = pts
        cum = [0.0]
        for a, b in zip(pts, pts[1:]):
            cum.append(cum[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
        self.rcum = cum
        # static map layer
        base = Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))
        d = ImageDraw.Draw(base)
        d.rounded_rectangle((x0, y0, x1, y1), radius=int(26 * s), fill=GREEN + (228,), outline=YEL + (160,), width=int(3 * s))
        for sid, v in states.items():
            for r in v["rings"]:
                if len(r) > 2:
                    d.polygon([self.P(x, y) for x, y in r], fill=(46, 92, 76, 255), outline=(90, 140, 120, 255))
        # faint dashed full route
        for q in range(len(pts) - 1):
            a, b = pts[q], pts[q + 1]
            n = max(1, int(math.hypot(b[0] - a[0], b[1] - a[1]) / (10 * s)))
            for j in range(0, n, 2):
                u0, u1 = j / n, min(1, (j + 1) / n)
                d.line((a[0] + (b[0] - a[0]) * u0, a[1] + (b[1] - a[1]) * u0, a[0] + (b[0] - a[0]) * u1,
                        a[1] + (b[1] - a[1]) * u1), fill=(230, 230, 210, 150), width=int(3 * s))
        self.mapbase = base
        rn = self.ep.get("route_names", {})
        self.map_title = _fit(self.ep.get("map_title", "ट्रेन कहाँ है?"), int((x1 - x0) * 0.8), int(40 * s), fill=YEL)
        self.route_names = (rn.get("start", ""), rn.get("end", ""))

    def _cap(self, txt, f):
        s = self.s
        d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
        lines = _wrap(txt, f, int(1080 * s))
        lh = int(60 * s)
        w = int(max(d0.textlength(x, font=f) for x in lines) + 56 * s)
        h = len(lines) * lh + int(24 * s)
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=int(14 * s), fill=(8, 22, 16, 220))
        d.rounded_rectangle((0, h - int(8 * s), w - 1, h - 1), radius=int(4 * s), fill=YEL + (255,))
        for k, x in enumerate(lines):
            d.text((w // 2, int(10 * s) + k * lh + lh // 2), x, font=f, fill=WHITE, anchor="mm")
        return im

    def _img(self, f, fx, fy, w, h, fit=False):
        key = ("img", f, fx, fy, w, h, fit)
        if key not in G:
            imgs = [k for k in G if isinstance(k, tuple) and k[0] == "img"]
            if len(imgs) >= 8:
                del G[imgs[0]]
            fp = os.path.join(PHOTOS, f)
            if not os.path.exists(fp):
                print("  MISSING PHOTO", f)
                im = Image.new("RGB", (w, h), (90, 90, 90))
            else:
                im = grade(Image.open(fp).convert("RGB"))
            if fit:
                # small/odd photos: blurred fill + the WHOLE photo framed left of the map
                from PIL import ImageFilter
                W2, H2 = w, h
                bg = _cover(im, W2, H2, 0.5, 0.5).filter(ImageFilter.GaussianBlur(28))
                bg = Image.blend(bg, Image.new("RGB", bg.size, (10, 20, 16)), 0.35)
                s = self.s
                bw, bh = int(1060 * s), int(640 * s)
                k = min(bw / im.width, bh / im.height)
                sm = im.resize((int(im.width * k), int(im.height * k)), Image.LANCZOS)
                pad = int(12 * s)
                fr = Image.new("RGB", (sm.width + 2 * pad, sm.height + 2 * pad), (250, 246, 236))
                fr.paste(sm, (pad, pad))
                cx, cy = int(640 * s), int(590 * s)
                bg.paste(fr, (cx - fr.width // 2, cy - fr.height // 2))
                G[key] = bg
            else:
                G[key] = _cover(im, int(w * 1.15), int(h * 1.15), fx, fy)
        return G[key]

    def _prep(self, b):
        s = self.s
        dur = b["t1"] - b["t"]
        sh = [p if isinstance(p, dict) else {"f": p} for p in b.get("shots") or []]
        for q, p in enumerate(sh):
            p["t0"] = b["t"] + p.get("at", dur * q / max(1, len(sh)))
            p["dir"] = (hash(p["f"]) + q) % 4
        for q, p in enumerate(sh):
            p["t1"] = sh[q + 1]["t0"] if q + 1 < len(sh) else b["t1"]
        b["_shots"] = sh
        b["_boards"] = []
        for x in b.get("stations", []):
            t = b["t"] + x.get("at", 0)
            self.events.append((t, self.rid[x["id"]], x.get("state")))
            if x.get("name"):
                self.named.append((t, x["name"]))
            if x.get("board", True):
                b["_boards"].append((t, _signboard(x["name"], x.get("sub", ""), s)))
        for q, (t, im) in enumerate(b["_boards"]):
            t1 = b["_boards"][q + 1][0] if q + 1 < len(b["_boards"]) else b["t1"]
            b["_boards"][q] = (t, min(t1, t + 7.0), im)
        b["_notes"] = []
        ns = b.get("notes", [])
        for q, x in enumerate(ns):
            t = b["t"] + x.get("at", 0)
            t1 = b["t"] + ns[q + 1].get("at", 0) - 0.2 if q + 1 < len(ns) else b["t1"]
            t1 = min(t1, t + x.get("dur", 10.0))
            b["_notes"].append((t, t1, _chalk_note(x.get("head", "सफ़र का फ़ैक्ट"), x["text"], s)))
        if b.get("chapter_no"):
            b["_ticket"] = _ticket(b["chapter_no"], b["chapter_title"], self.n_ch, s)
        k = b["kind"]
        if k == "hook":
            b["_t"] = [graphics.title_text(x, int(96 * s), stroke_w=int(9 * s)) for x in b.get("big_title", [])]
            b["_chips"] = [(x.get("at", 0), _chip(x["text"], 1.25 * s)) for x in b.get("chips", [])]
        if k == "end":
            b["_etitle"] = graphics.title_text(b.get("title", "वीडियो पसंद आया?"), int(84 * s))
            b["_btns"] = [graphics.icon_pill("👍", "लाइक", int(44 * s)),
                          graphics.icon_pill("🔔", "सब्सक्राइब", int(44 * s), fill=RED, fg=WHITE, outline=WHITE)]
            b["_eask"] = _fit(b.get("ask", ""), int(self.W * 0.5), int(48 * s), fill=YEL) if b.get("ask") else None

    def train_at(self, t):
        """(route arc position in px, set of lit states)."""
        ev = [e for e in self.events if e[0] <= t]
        lit = {e[2] for e in ev if e[2]}
        if not ev:
            return 0.0, lit
        cur = ev[-1]
        prev = ev[-2] if len(ev) > 1 else (0, 0, None)
        a, b = self.rcum[prev[1]], self.rcum[cur[1]]
        u = _e((t - cur[0] + 0.2) / 2.2)
        return a + (b - a) * u, lit

    def block_at(self, t):
        for k, b in enumerate(self.blocks):
            if b["t"] <= t < b["t1"]:
                return k
        return len(self.blocks) - 1

    def chapter_at(self, t):
        cur = 0
        for b in self.chapters:
            if b["t"] <= t:
                cur = b["chapter_no"]
        return cur

    def sections(self):
        return [(b["t"], b["t1"], b.get("mood", {"hook": "hook", "end": "end"}.get(b["kind"], "travel")))
                for b in self.blocks]


# ------------------------------------------------------------------ drawing
def _kb(st, p, t, w, h):
    im = st._img(p["f"], p.get("fx", 0.5), p.get("fy", 0.5), w, h, p.get("fit", False))
    u = min(1.0, max(0.0, (t - p["t0"]) / max(1.0, p["t1"] - p["t0"])))
    if p.get("fit"):
        z = 1.0 + 0.03 * u
        cw, ch = int(w / z), int(h / z)
        x0, y0 = (w - cw) // 2, (h - ch) // 2
        return im.crop((x0, y0, x0 + cw, y0 + ch)).resize((w, h), Image.BILINEAR).convert("RGBA")
    z = 1.0 + 0.11 * (u if p["dir"] % 2 else 1 - u)
    cw, ch = min(int(w * 1.15 / z), im.width), min(int(h * 1.15 / z), im.height)
    dx = [(-1, 0), (1, 0), (0, -1), (0, 1)][p["dir"]]
    cx = im.width / 2 + dx[0] * (im.width - cw) / 2 * (u - 0.5) * 1.6
    cy = im.height / 2 + dx[1] * (im.height - ch) / 2 * (u - 0.5) * 1.6
    x0 = int(min(max(cx - cw / 2, 0), im.width - cw))
    y0 = int(min(max(cy - ch / 2, 0), im.height - ch))
    return im.crop((x0, y0, x0 + cw, y0 + ch)).resize((w, h), Image.BILINEAR).convert("RGBA")


def _background(st, b, t):
    W, H = st.W, st.H
    sh = b["_shots"]
    if not sh:
        return Image.new("RGBA", (W, H), GREEN + (255,))
    act = [q for q, p in enumerate(sh) if p["t0"] <= t] or [0]
    q = act[-1]
    im = _kb(st, sh[q], t, W, H)
    if q > 0 and t - sh[q]["t0"] < 0.6:
        u = (t - sh[q]["t0"]) / 0.6
        old = _kb(st, sh[q - 1], t, W, H)
        if q % 2:                       # push: new photo slides in from the right, old one drifts left
            e = _e(u)
            out = Image.new("RGBA", (W, H))
            out.paste(old, (int(-0.35 * W * e), 0))
            out.paste(im, (int(W * (1 - e)), 0))
            dark = Image.new("RGBA", (W, H), (0, 0, 0, int(90 * math.sin(math.pi * u))))
            out.alpha_composite(dark)
            im = out
        else:
            im = Image.blend(old, im, smooth(u))
    return im


ZHI = 2.4   # resolution of the zoomable map layer (relative to the on-screen panel)


def _zoom_target(b):
    if "map_zoom" in b:
        return b["map_zoom"]
    if b["kind"] == "leg" and any(x.get("name") for x in b.get("stations", [])):
        return 2.1
    return 1.0


def _zoom_at(st, t):
    k = st.block_at(t)
    b = st.blocks[k]
    z1 = _zoom_target(b)
    z0 = _zoom_target(st.blocks[k - 1]) if k > 0 else z1
    u = _e((t - b["t"] - 0.3) / 1.6)
    return z0 + (z1 - z0) * u


def _hi_layer(st, lit):
    """Map content (states, lit states, dashed route) drawn at ZHI x panel resolution; cached per lit-set."""
    key = ("maphi", frozenset(lit))
    if key in G:
        return G[key]
    olds = [k for k in G if isinstance(k, tuple) and k[0] == "maphi"]
    if len(olds) >= 4:
        del G[olds[0]]
    s = st.s
    x0, y0, x1, y1 = [int(v * s) for v in MAPBOX]
    Z = ZHI
    im = Image.new("RGBA", (int((x1 - x0) * Z), int((y1 - y0) * Z)), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    H = lambda x, y: ((st.P(x, y)[0] - x0) * Z, (st.P(x, y)[1] - y0) * Z)
    for sid, v in st.states.items():
        on = sid in lit
        for r in v["rings"]:
            if len(r) > 2:
                d.polygon([H(x, y) for x, y in r], fill=(120, 150, 60, 255) if on else (46, 92, 76, 255),
                          outline=(170, 200, 110, 255) if on else (90, 140, 120, 255), width=max(1, int(1.5 * s * Z / 2)))
    pts = [((a - x0) * Z, (b - y0) * Z) for a, b in st.rpts]
    for q in range(len(pts) - 1):
        a, b = pts[q], pts[q + 1]
        n = max(1, int(math.hypot(b[0] - a[0], b[1] - a[1]) / (10 * s * Z / 1.6)))
        for j in range(0, n, 2):
            u0, u1 = j / n, min(1, (j + 1) / n)
            d.line((a[0] + (b[0] - a[0]) * u0, a[1] + (b[1] - a[1]) * u0, a[0] + (b[0] - a[0]) * u1,
                    a[1] + (b[1] - a[1]) * u1), fill=(230, 230, 210, 150), width=int(3 * s * Z / 1.6))
    G[key] = im
    return im


def _map(frame, st, t, full=False):
    s = st.s
    x0, y0, x1, y1 = [int(v * s) for v in MAPBOX]
    pw, ph = x1 - x0, y1 - y0
    Z = ZHI
    if "panel_bg" not in G:
        bg = Image.new("RGBA", (st.W, st.H), (0, 0, 0, 0))
        ImageDraw.Draw(bg).rounded_rectangle((x0, y0, x1, y1), radius=int(26 * s), fill=GREEN + (228,),
                                             outline=YEL + (160,), width=int(3 * s))
        G["panel_bg"] = bg
        m = Image.new("L", (pw, ph), 0)
        ImageDraw.Draw(m).rounded_rectangle((int(4 * s), int(4 * s), pw - int(4 * s), ph - int(4 * s)),
                                            radius=int(22 * s), fill=255)
        G["panel_mask"] = m
    frame.alpha_composite(G["panel_bg"])
    pos, lit = st.train_at(t)
    if full:
        pos, lit = st.rcum[-1], {e[2] for e in st.events if e[2]}
    z = 1.0 if full else _zoom_at(st, t)
    layer = _hi_layer(st, lit).copy()
    d = ImageDraw.Draw(layer)
    pts = [((a - x0) * Z, (b - y0) * Z) for a, b in st.rpts]
    path = [pts[0]]
    for q in range(len(pts) - 1):
        if st.rcum[q + 1] <= pos:
            path.append(pts[q + 1])
        else:
            seg = st.rcum[q + 1] - st.rcum[q]
            u = (pos - st.rcum[q]) / seg if seg else 0
            path.append((pts[q][0] + (pts[q + 1][0] - pts[q][0]) * u, pts[q][1] + (pts[q + 1][1] - pts[q][1]) * u))
            break
    lw = s * Z / max(1.0, z * 0.8)          # keep strokes a sensible on-screen size at every zoom
    if len(path) > 1:
        d.line(path, fill=(255, 150, 0, 140), width=int(14 * lw), joint="curve")
        d.line(path, fill=YEL + (255,), width=int(6 * lw), joint="curve")
    for q in range(1, len(path) - 1):       # stations already passed
        x, y = path[q]
        d.ellipse((x - 5 * lw, y - 5 * lw, x + 5 * lw, y + 5 * lw), fill=WHITE + (255,), outline=BLACK + (255,), width=max(1, int(1.5 * lw)))
    for q in (0, len(pts) - 1):
        x, y = pts[q]
        d.ellipse((x - 9 * lw, y - 9 * lw, x + 9 * lw, y + 9 * lw), fill=WHITE + (255,), outline=BLACK + (255,), width=int(3 * lw))
    x, y = path[-1]
    r = (16 + 4 * math.sin(t * 5)) * lw
    for k in range(3):                       # radar rings around the train
        ph_ = ((t * 0.9 + k / 3) % 1.0)
        rr = r + ph_ * 46 * lw
        d.ellipse((x - rr, y - rr, x + rr, y + rr), outline=(255, 80, 80, int(200 * (1 - ph_))), width=max(1, int(3 * lw)))
    d.ellipse((x - r, y - r, x + r, y + r), fill=RED + (255,), outline=WHITE + (255,), width=int(4 * lw))
    # camera: follow the train, zoom z (1 = whole India)
    ww, wh = layer.width / z, layer.height / z
    cx = min(max(x, ww / 2), layer.width - ww / 2)
    cy = min(max(y, wh / 2), layer.height - wh / 2)
    view = layer.crop((int(cx - ww / 2), int(cy - wh / 2), int(cx + ww / 2), int(cy + wh / 2))).resize((pw, ph), Image.BILINEAR)
    frame.paste(view, (x0, y0), Image.fromarray(np.minimum(np.array(view.split()[3]), np.array(G["panel_mask"]))))
    if z > 1.3 and not full:                 # name of the last station next to the train
        nm = [n for tt, n in st.named if tt <= t]
        if nm:
            tag = G.setdefault(("mtag", nm[-1], st.W), _chip(nm[-1], 0.6 * s, fill=WHITE, fg=BLACK))
            sx = x0 + (x - (cx - ww / 2)) * pw / ww
            sy = y0 + (y - (cy - wh / 2)) * ph / wh
            a = min(1.0, (z - 1.3) / 0.5)
            tx = int(sx - tag.width - 22 * s) if sx > x0 + pw * 0.55 else int(sx + 22 * s)
            tx = min(max(tx, x0 + int(8 * s)), x1 - tag.width - int(8 * s))
            ty = min(max(int(sy - tag.height / 2), y0 + int(60 * s)), y1 - tag.height - int(8 * s))
            _paste(frame, _alpha(tag, a), tx, ty)
    frame.alpha_composite(st.map_title, (x0 + int(28 * s), y0 + int(14 * s)))
    return pos


def _progress(frame, st, pos):
    s = st.s
    x0, x1, y = int(720 * s), int(1180 * s), int(50 * s)
    d = ImageDraw.Draw(frame)
    f = F(28 * s)
    a, b = st.route_names
    d.text((x0 - int(34 * s), y), a, font=f, fill=WHITE, anchor="rm")
    d.text((x1 + int(34 * s), y), b, font=f, fill=WHITE, anchor="lm")
    d.rounded_rectangle((x0, y - int(7 * s), x1, y + int(7 * s)), radius=int(7 * s), fill=(255, 255, 255, 90))
    u = pos / st.rcum[-1]
    xm = x0 + (x1 - x0) * u
    d.rounded_rectangle((x0, y - int(7 * s), xm, y + int(7 * s)), radius=int(7 * s), fill=YEL + (255,))
    tr = G.setdefault(("trainemoji", st.W), _emoji("🚆", int(52 * s)))
    frame.alpha_composite(tr, (int(xm - tr.width / 2), int(y - tr.height / 2)))


def _emoji(e, size):
    from PIL import ImageFont
    f = ImageFont.truetype(graphics.EMOJI_FONT, 109)
    im = Image.new("RGBA", (160, 160), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((80, 80), e, font=f, embedded_color=True, anchor="mm")
    im = im.crop(im.getbbox() or (0, 0, 160, 160))
    return im.resize((int(im.width * size / im.height), size), Image.LANCZOS)


def _board(frame, st, b, t):
    s = st.s
    for t0, t1, im in b["_boards"]:
        if t0 <= t < t1:
            q = _e((t - t0) / 0.3) * (1 - _e((t - t1 + 0.3) / 0.3))
            y = int(150 * s - (1 - q) * 220 * s)
            _paste(frame, _alpha(im, q), int(40 * s), y)


def _notes(frame, st, b, t):
    s = st.s
    for t0, t1, im in b["_notes"]:
        if t0 <= t < t1:
            q = _e((t - t0) / 0.35) * (1 - _e((t - t1 + 0.35) / 0.35))
            rv = _e((t - t0 - 0.15) / 0.8)
            if rv < 1 and hasattr(im, "_blank"):   # chalk text is written in, left to right
                cut = int(im.width * (0.08 + 0.92 * rv))
                im2 = im._blank.copy()
                im2.paste(im.crop((0, 0, cut, im.height)), (0, 0))
                im = im2
            _paste(frame, _alpha(im, q), int(40 * s - (1 - q) * 120 * s), int(st.H * 0.84 - im.height))


def _blackboard(frame, st, b, dt, head):
    """Big blackboard over the left side for fare / coaches / tips / outro."""
    s = st.s
    x0, y0, x1, y1 = int(50 * s), int(140 * s), int(1200 * s), int(880 * s)
    key = ("bb", x1 - x0, y1 - y0, head)
    if key not in G:
        w, h = x1 - x0, y1 - y0
        im = Image.new("RGBA", (w + 40, h + 40), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rectangle((20, 30, w + 20, h + 30), fill=(0, 0, 0, 150))
        im = im.filter(ImageFilter.GaussianBlur(10))
        d = ImageDraw.Draw(im)
        fr = int(18 * s)
        d.rectangle((20, 20, w + 20, h + 20), fill=(122, 84, 46, 255))
        d.rectangle((20 + fr, 20 + fr, w + 20 - fr, h + 20 - fr), fill=BOARD + (255,))
        rng = np.random.default_rng(5)
        for _ in range(500):
            x, y = rng.integers(20 + fr, w + 20 - fr), rng.integers(20 + fr, h + 20 - fr)
            d.point((int(x), int(y)), fill=(200, 205, 200, 50))
        d.text((20 + int(70 * s), 20 + int(80 * s)), head, font=F(60 * s), fill=YEL, anchor="lm")
        d.line((20 + int(70 * s), 20 + int(122 * s), 20 + int(330 * s), 20 + int(122 * s)), fill=YEL + (220,), width=int(5 * s))
        G[key] = im
    q = _e(dt / 0.4)
    _paste(frame, _alpha(G[key], q) if q < 1 else G[key], x0 - 20, int(y0 - 20 + (1 - q) * 50 * s))
    return x0 + int(70 * s), y0 + int(170 * s), x1, y1


def _tick(d, x, y, r, a):
    d.ellipse((x - r, y - r, x + r, y + r), outline=YEL + (a,), width=max(3, int(r * 0.18)))
    d.line((x - r * 0.45, y + r * 0.02, x - r * 0.1, y + r * 0.38, x + r * 0.5, y - r * 0.38), fill=CHALK + (a,),
           width=max(3, int(r * 0.22)), joint="curve")


def _kind_board(frame, st, b, dt):
    s = st.s
    k = b["kind"]
    bx, by, bx1, by1 = _blackboard(frame, st, b, dt, b.get("title", ""))
    d = ImageDraw.Draw(frame)
    if k == "coaches":
        cs = b["coaches"]
        total = sum(c["n"] for c in cs)
        cw = (bx1 - bx - int(60 * s)) / total
        y = by + int(40 * s)
        x = bx
        live = [c for c in cs if c.get("at", 0) <= dt]
        for c in cs:
            col = tuple(c["color"])
            for j in range(c["n"]):
                if c.get("at", 0) > dt:
                    continue
                u = _e((dt - c["at"]) / 0.4 - j * 0.15)
                if u <= 0:
                    continue
                yy = y + (1 - u) * 40 * s
                d.rounded_rectangle((x + 2 * s, yy, x + cw - 4 * s, yy + int(80 * s)), radius=int(10 * s),
                                    fill=col + (int(255 * u),), outline=CHALK + (int(200 * u),), width=int(2 * s))
                d.ellipse((x + cw * 0.2, yy + 80 * s, x + cw * 0.2 + 14 * s, yy + 94 * s), fill=CHALK + (int(255 * u),))
                d.ellipse((x + cw * 0.65, yy + 80 * s, x + cw * 0.65 + 14 * s, yy + 94 * s), fill=CHALK + (int(255 * u),))
                x += cw
            if c.get("at", 0) > dt:
                x += cw * c["n"]
        ly = y + int(160 * s)
        for q, c in enumerate(cs):
            if c.get("at", 0) > dt:
                continue
            a = int(255 * _e((dt - c["at"]) / 0.3))
            cx = bx + (q % 2) * int(540 * s)
            cy = ly + (q // 2) * int(80 * s)
            d.rounded_rectangle((cx, cy - int(20 * s), cx + int(40 * s), cy + int(20 * s)), radius=int(6 * s),
                                fill=tuple(c["color"]) + (a,))
            d.text((cx + int(60 * s), cy), f"{c['n']}  {c['label']}", font=F(44 * s, "Bold"), fill=CHALK + (a,), anchor="lm")
    elif k == "fare":
        y = by + int(20 * s)
        for r in b["rows"]:
            if r.get("at", 0) > dt:
                continue
            a = int(255 * _e((dt - r["at"]) / 0.35))
            d.text((bx, y + int(40 * s)), r["cls"], font=F(56 * s), fill=CHALK + (a,), anchor="lm")
            d.text((bx1 - int(90 * s), y + int(40 * s)), r["price"], font=F(64 * s), fill=YEL + (a,), anchor="rm")
            d.line((bx, y + int(92 * s), bx1 - int(90 * s), y + int(92 * s)), fill=(200, 205, 200, a // 3), width=2)
            y += int(112 * s)
        for r in b.get("extra", []):
            if r.get("at", 0) > dt:
                continue
            a = int(255 * _e((dt - r["at"]) / 0.35))
            d.text((bx, y + int(40 * s)), r["text"], font=F(44 * s, "Bold"), fill=(170, 230, 170, a), anchor="lm")
            y += int(70 * s)
    elif k in ("tips", "outro"):
        y = by + int(10 * s)
        f = F(44 * s, "Bold")
        for it in b["items"]:
            if it.get("at", 0) > dt:
                continue
            a = int(255 * _e((dt - it["at"]) / 0.35))
            if k == "outro":
                d.text((bx, y + int(30 * s)), it["label"], font=F(46 * s), fill=CHALK + (a,), anchor="lm")
                u = _e((dt - it["at"]) / 0.9)
                bw = (bx1 - bx - int(330 * s)) * it["km"] / 4154.1 * u
                d.rounded_rectangle((bx, y + int(66 * s), bx + bw, y + int(98 * s)), radius=int(8 * s),
                                    fill=(YEL if it.get("hi") else (170, 200, 170)) + (a,))
                d.text((bx + bw + int(16 * s), y + int(82 * s)), it.get("text", ""), font=F(36 * s, "Bold"),
                       fill=CHALK + (a,), anchor="lm")
                y += int(140 * s)
                continue
            lines = _wrap(it["text"], f, bx1 - bx - int(140 * s))
            _tick(d, bx + int(26 * s), y + int(30 * s), int(24 * s), a)
            for j, z in enumerate(lines):
                d.text((bx + int(76 * s), y + int(30 * s) + j * int(56 * s)), z, font=f, fill=CHALK + (a,), anchor="lm")
            y += len(lines) * int(56 * s) + int(36 * s)
        if b.get("_ask") is None and b.get("ask"):
            b["_ask"] = _fit(b["ask"], bx1 - bx - int(60 * s), int(46 * s), fill=YEL)
        if b.get("_ask") is not None and dt >= b.get("ask_at", 1e9):
            _pop(frame, b["_ask"], (bx + bx1) / 2 - int(30 * s), by1 - int(70 * s), dt - b["ask_at"], 0.35)


def _gauge(frame, st, b, t):
    """Speedometer: needle swings up to the value, digits count up (block key "gauge")."""
    g = b.get("gauge")
    if not g or "at" not in g:
        return
    dt = t - b["t"] - g["at"]
    end = g.get("until", 1e9)
    if dt < 0 or t - b["t"] > end:
        return
    s = st.s
    R = int(200 * s)
    key = ("gauge_dial", st.W)
    if key not in G:
        sz = 2 * R + int(60 * s)
        im = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        c = sz // 2
        d.ellipse((c - R - int(16 * s), c - R - int(16 * s), c + R + int(16 * s), c + R + int(16 * s)), fill=(122, 84, 46, 255))
        d.ellipse((c - R, c - R, c + R, c + R), fill=BOARD + (255,))
        f = F(26 * s, "Bold")
        mx = g.get("max", 140)
        for v in range(0, mx + 1, 10):
            a = math.radians(225 - 270 * v / mx)
            r0 = R - int((30 if v % 20 == 0 else 18) * s)
            d.line((c + r0 * math.cos(a), c - r0 * math.sin(a), c + (R - 8 * s) * math.cos(a), c - (R - 8 * s) * math.sin(a)),
                   fill=CHALK, width=int((4 if v % 20 == 0 else 2) * s))
            if v % 20 == 0:
                rt = R - int(58 * s)
                d.text((c + rt * math.cos(a), c - rt * math.sin(a)), str(v), font=f, fill=CHALK, anchor="mm")
        # red zone
        d.arc((c - R + 8 * s, c - R + 8 * s, c + R - 8 * s, c + R - 8 * s), start=-45 - 270 * 20 / mx, end=-45,
              fill=(220, 60, 50, 255), width=int(8 * s))
        d.text((c, c + int(R * 0.78)), g.get("unit", "किमी/घंटा"), font=F(28 * s, "Bold"), fill=YEL, anchor="mm")
        G[key] = im
        G[("gauge_label", st.W)] = _chip(g.get("label", "औसत रफ़्तार"), 0.8 * s)
    dial = G[key]
    q = _e(dt / 0.4) * (1 - _e((t - b["t"] - end + 0.4) / 0.4))
    cx, cy = int(st.W * 0.31), int(st.H * 0.45)
    layer = dial.copy()
    d = ImageDraw.Draw(layer)
    c = layer.width // 2
    mx = g.get("max", 140)
    u = min(1.0, dt / 1.2)
    over = 1 + 0.12 * math.sin(min(1.0, max(0.0, (dt - 1.2) / 0.8)) * math.pi) if dt > 1.2 else _e(u)
    v = g["value"] * (over if dt > 1.2 else _e(u))
    v += 0.8 * math.sin(t * 9) * min(1.0, max(0.0, dt - 2.0))     # needle shiver like a real train
    a = math.radians(225 - 270 * v / mx)
    L = R - int(36 * s)
    d.line((c, c, c + L * math.cos(a), c - L * math.sin(a)), fill=(235, 70, 60, 255), width=int(9 * s))
    d.ellipse((c - 20 * s, c - 20 * s, c + 20 * s, c + 20 * s), fill=YEL + (255,))
    shown = int(round(g["value"] * _e(min(1.0, dt / 1.4))))
    d.text((c, c + int(R * 0.47)), str(shown), font=F(78 * s, "ExtraBold"), fill=WHITE, anchor="mm")
    _paste(frame, _alpha(layer, q), cx - c, cy - c)
    lb = G[("gauge_label", st.W)]
    _paste(frame, _alpha(lb, q), cx - lb.width // 2, cy - c - lb.height + int(10 * s))


def render_frame(i):
    st, W, H, fps = G["st"], G["W"], G["H"], G["fps"]
    s = st.s
    t = i / fps
    b = st.blocks[st.block_at(t)]
    dt = t - b["t"]
    kind = b["kind"]
    frame = _background(st, b, t)
    if "shade" not in G:
        ys = np.linspace(0, 1, H)[:, None]
        xs = np.linspace(0, 1, W)[None, :]
        g = np.clip((0.15 - ys) / 0.15, 0, 1) * 170 + np.clip((ys - 0.70) / 0.30, 0, 1) ** 1.3 * 150
        g = np.maximum(g, np.clip((xs - 0.55) / 0.45, 0, 1) * 120)
        G["shade"] = Image.fromarray(np.dstack([np.full((H, W, 3), (4, 14, 10), np.uint8), g.astype(np.uint8)]), "RGBA")
    frame.alpha_composite(G["shade"])
    if kind == "end":
        frame.alpha_composite(Image.new("RGBA", (W, H), GREEN + (int(225 * _e(dt / 0.5)),)))
        sz = int(280 * s)
        lg = G.setdefault(("logo_big", W), st.logo_src.resize((sz, sz), Image.LANCZOS))
        _pop(frame, lg, W * 0.27, H * 0.27, dt, 0.5)
        _pop(frame, b["_etitle"], W * 0.27, H * 0.50, dt - 0.2)
        bt = b["_btns"]
        x = W * 0.27 - (sum(z.width for z in bt) + 30 * s) / 2
        for q, z in enumerate(bt):
            _pop(frame, z, x + z.width / 2, H * 0.64, dt - 0.4 - 0.15 * q)
            x += z.width + 30 * s
        if b["_eask"] is not None:
            _pop(frame, b["_eask"], W * 0.27, H * 0.78, dt - 0.8)
        frame.alpha_composite(st.logo, (int(30 * s), int(18 * s)))
        return frame.convert("RGB").tobytes()
    pos = _map(frame, st, t, full=kind == "outro")
    T = b.get("ticket_dur", 2.4) if b.get("_ticket") is not None else 0
    if kind == "hook":
        y = int(150 * s)
        for ti in b["_t"]:
            _paste(frame, ti, int(60 * s), y)
            y += ti.height - int(8 * s)
        cy = int(H * 0.52)
        cx = int(60 * s)
        for q, (at, im) in enumerate(b["_chips"]):
            if dt >= at:
                _pop(frame, im, cx + im.width / 2, cy + (q // 2) * int(120 * s) + im.height / 2, dt - at, 0.3)
            cx += im.width + int(18 * s)
            if q % 2 == 1:
                cx = int(60 * s)
    elif kind in ("coaches", "fare", "tips", "outro"):
        if dt > T - 0.3:
            _kind_board(frame, st, b, dt - max(0.0, T - 0.3))
    if kind not in ("coaches", "fare", "tips", "outro"):
        _gauge(frame, st, b, t)
        _board(frame, st, b, t)
        _notes(frame, st, b, t)
    if T and dt < T:
        q = _e(dt / 0.35) * (1 - _e((dt - T + 0.35) / 0.35))
        frame.alpha_composite(Image.new("RGBA", (W, H), (4, 14, 10, int(140 * q))))
        im = b["_ticket"]
        _paste(frame, _alpha(im, q), int((W * 0.33 - im.width / 2)), int((H - im.height) / 2 + (1 - q) * 80 * s))
    frame.alpha_composite(st.logo, (int(30 * s), int(18 * s)))
    frame.alpha_composite(st.tag, (int(30 * s) + st.logo.width + int(14 * s), int(18 * s) + (st.logo.height - st.tag.height) // 2))
    _progress(frame, st, pos)
    for a, bb, im in st.captions:
        if a <= t < bb:
            _paste(frame, im, int(W * 0.33 - im.width / 2), int(H * 0.975 - im.height))
            break
    return frame.convert("RGB").tobytes()


# ------------------------------------------------------------------ thumbnail
def thumbnail(ep, st, out):
    th = ep["thumbnail"]
    W, H = 1280, 720
    fp = os.path.join(PHOTOS, th["photo"])
    src = grade(Image.open(fp).convert("RGB")) if os.path.exists(fp) else Image.new("RGB", (W, H), (90, 90, 90))
    im = _cover(src, W, H, th.get("fx", 0.5), th.get("fy", 0.5)).convert("RGBA")
    xs = np.linspace(0, 1, W)[None, :]
    g = np.clip((0.70 - xs) / 0.70, 0, 1) * 210
    im.alpha_composite(Image.fromarray(np.dstack([np.full((H, W, 3), (4, 14, 10), np.uint8),
                                                  np.repeat(g, H, 0).astype(np.uint8)]), "RGBA"))
    y = 40
    for k, li in enumerate(th["lines"]):
        x = _fit(li, 760, [96, 150, 96][k % 3], fill=[WHITE, YEL, WHITE][k % 3], stroke=(0, 0, 0))
        im.alpha_composite(x, (40, y))
        y += x.height - 10
    if th.get("chip"):
        c = _chip(th["chip"], 1.05, fill=RED, fg=WHITE)
        im.alpha_composite(c, (40, H - c.height - 30))
    lg = st.logo_src.resize((140, 140), Image.LANCZOS)
    im.alpha_composite(lg, (W - 160, 20))
    im.convert("RGB").save(out, quality=92)


# ------------------------------------------------------------------ timing
def resolve(ep):
    for b in ep["blocks"]:
        lt = b.get("_lt")
        if not lt:
            continue

        def at(x):
            return lt[min(x["line"], len(lt) - 1)] - b["t"] + x.get("off", 0)
        for key in ("shots", "stations", "notes", "chips", "coaches", "rows", "extra", "items"):
            for x in b.get(key, []):
                if isinstance(x, dict) and "line" in x:
                    x["at"] = at(x)
        g = b.get("gauge")
        if g:
            g["at"] = at(g)
            if "until_line" in g:
                g["until"] = at({"line": g["until_line"], "off": 0}) - 0.2
        if "ask_line" in b:
            b["ask_at"] = at({"line": b["ask_line"], "off": b.get("ask_off", 0)})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("episode")
    ap.add_argument("--preview", action="store_true")
    ap.add_argument("--stills", type=str, default=None)
    ap.add_argument("--silent", action="store_true")
    ap.add_argument("--workers", type=int, default=max(1, os.cpu_count() or 1))
    args = ap.parse_args()
    ep = json.load(open(args.episode, encoding="utf-8"))
    name = os.path.splitext(os.path.basename(args.episode))[0]
    W, H = ep.get("size", [1920, 1080])
    fps = ep.get("fps", 30)
    if args.preview:
        W, H, fps = W // 2, H // 2, 15
    outdir = os.path.join(ROOT, "output", name)
    os.makedirs(outdir, exist_ok=True)
    t0 = time.time()
    clips = []
    if not args.silent:
        clips, tend = build_voice(ep, gap_line=0.0, gap_block=0.0, lead=0.1, gap_part=0.8)
        if ep["tts"].get("max_pause"):
            from .longform import compress_pauses
            clips, tend = compress_pauses(ep, clips, tend, maxp=ep["tts"]["max_pause"])
    else:
        t = 0.15
        for b in ep["blocks"]:
            b["t"], b["_lt"] = max(0.0, t - 0.1) if b is not ep["blocks"][0] else 0.0, []
            for x in b["lines"]:
                b["_lt"].append(t)
                t += 0.40 * len(x.split()) + 0.30
        tend = t
    resolve(ep)
    duration = tend + ep.get("tail", 10)
    st = Journey(ep, W, H, duration)
    G.update(st=st, W=W, H=H, fps=fps)
    print(f"duration {duration:.1f}s; blocks at " + ", ".join(f"{b['id']}={b['t']:.1f}" for b in st.blocks))
    if args.stills:
        for x in args.stills.split(","):
            Image.frombytes("RGB", (W, H), render_frame(int(float(x) * fps))).save(
                os.path.join(outdir, f"still_{float(x):06.1f}.png"))
        thumbnail(ep, st, os.path.join(outdir, "still_thumb.jpg"))
        print("stills ->", outdir)
        return
    music = score.score(duration, st.sections(), [], bpm=ep.get("bpm", 92), seed=ep.get("music_seed", 33))
    wav = audio.mix(duration, clips, [], music, ep.get("music_gain_db", -24), os.path.join(outdir, "mix.wav"),
                    voice_fx=ep.get("voice_fx", audio.VOICE_FX))
    n = int(duration * fps)
    out = os.path.join(outdir, f"{name}{'_preview' if args.preview else ''}.mp4")
    ff = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                           "-r", str(fps), "-i", "-", "-i", wav, "-c:v", "libx264", "-preset",
                           "veryfast" if args.preview else "medium", "-crf", "26" if args.preview else "19",
                           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-shortest",
                           "-movflags", "+faststart", out], stdin=subprocess.PIPE)
    with mp.get_context("fork").Pool(args.workers) as pool:
        step = fps * 10
        for a in range(0, n, step):
            for buf in pool.map(render_frame, range(a, min(n, a + step)), chunksize=8):
                ff.stdin.write(buf)
            if a % (fps * 30) == 0:
                print(f"  {a}/{n} frames ({time.time() - t0:.0f}s)", flush=True)
    ff.stdin.close()
    ff.wait()
    if not args.preview:
        thumbnail(ep, st, os.path.join(outdir, f"{name}_thumbnail.jpg"))
    with open(os.path.join(outdir, "captions.srt"), "w", encoding="utf-8") as f:
        for k, (a, b, txt) in enumerate(ep.get("captions", []), 1):
            f.write(f"{k}\n{_ts(a)} --> {_ts(b)}\n{txt}\n\n")
    ch = []
    for b in st.blocks:
        if b.get("chapter"):
            m, s_ = divmod(int(b["t"]), 60)
            ch.append(f"{m}:{s_:02d} {b['chapter']}")
    open(os.path.join(outdir, "chapters.txt"), "w", encoding="utf-8").write("\n".join(ch))
    creds = json.load(open(os.path.join(PHOTOS, "credits.json"), encoding="utf-8"))
    used = {p["f"] for b in st.blocks for p in b["_shots"]}
    used.add(ep["thumbnail"]["photo"])
    lines = ["फ़ोटो क्रेडिट (Wikimedia Commons):"]
    seen = set()
    for f_, c in creds.items():
        if f_ in used and c["page"] not in seen:
            seen.add(c["page"])
            lines.append(f"- {c['title'][5:]} — {c['artist']} — {c['license']} — {c['page']}")
    lines += ["", "नक़्शा: © OpenStreetMap contributors (ODbL), भारत सरकार की आधिकारिक सीमा के अनुसार. रूट की रेखा अनुमानित है.",
              "आवाज़: AI (Google Gemini TTS). संगीत: चैनल का अपना (सिंथेसाइज़्ड)."]
    open(os.path.join(outdir, "credits.txt"), "w", encoding="utf-8").write("\n".join(lines))
    json.dump({"blocks": [{"id": b["id"], "t": b["t"], "lt": b.get("_lt")} for b in ep["blocks"]],
               "captions": ep.get("captions", [])}, open(os.path.join(outdir, "timing.json"), "w"),
              ensure_ascii=False, indent=0)
    print(f"done in {time.time() - t0:.0f}s -> {out}")


if __name__ == "__main__":
    main()
