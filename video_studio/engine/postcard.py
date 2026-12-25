"""16:9 "गाँव की चिट्ठी" long video (YouTube, 1920×1080), a look of its own
(not the countdown, report-file, सफ़र ट्रैकर, स्नो रिपोर्ट, छुट्टी प्लानर, मेला पासपोर्ट, ब्लूप्रिंट or सूर्योदय ट्रैकर templates).

    python -m engine.postcard episodes/<name>.json [--preview] [--stills 12,80] [--silent]

Look: India Post / airmail. Full-screen photo (Ken Burns + push / cross transitions) with a warm paper tint and an
airmail stripe border that scrolls along the top and bottom edges. Right column: a "डाक रूट" card (the official
India map in sepia, a dashed airmail route that draws itself from village to village while a paper plane flies
along it, visited villages get a red postmark ring) and below it a POSTCARD: a perforated postage stamp made from
the village's own photo, a postmark that thumps down on it, a greeting line and fact rows written in ink on ruled
lines. Left: a red rubber-stamp badge, paper notes with tape, and a "सफ़र टिकट" (bus-ticket style how-to-reach card).
Other blocks: hook (title, chips, the plane flying the whole route), tips (strips that get a postmark tick),
outro (a stamp album: one stamp per village, each cancelled as it is named), end.

place block: {"kind": "place", "pl": {n, name, short, state, lat, lon, greet, stamp (photo), badge, specs [{label,
text | v unit, line, off}], ticket {rows [[emoji, text]], fare}, map_line/off, stamp_line/off, ticket_line/off}}
"""
import argparse
import json
import math
import multiprocessing as mp
import os
import random
import subprocess
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from . import audio, geo, graphics, score
from .journey import _background, _emoji, _kb  # noqa: F401
from .longform import _ts, _wrap, build_voice
from .recap import _cover, _fit
from .snow import F, _chip, _e
from .story import PHOTOS, ROOT, _alpha, _paste, _pop, grade
from .sunrise import _glow, _rounded

G = {}
PAPER = (248, 239, 218)
PAPER2 = (236, 222, 190)
INKB = (30, 52, 120)          # fountain-pen blue
POST = (200, 38, 44)          # India-Post red
MAIL_B = (34, 70, 150)        # airmail blue
SEPIA = (196, 160, 112)
BROWN = (88, 58, 34)
NAVY = (26, 30, 56)
WHITE = (255, 255, 255)
GOLD = (255, 204, 90)
RED = (226, 56, 56)
MAPC = (1236, 54, 1896, 560)     # route-map card
CARD = (1236, 588, 1896, 1010)   # postcard


def _paper(w, h, seed=0, col=PAPER):
    rng = np.random.default_rng(seed)
    base = np.ones((h, w, 3), np.float32) * np.array(col, np.float32)
    n = rng.normal(0, 1, (h // 4 + 1, w // 4 + 1)).astype(np.float32)
    n = np.asarray(Image.fromarray(((n * 20) + 128).clip(0, 255).astype(np.uint8)).resize((w, h), Image.BILINEAR)).astype(np.float32) - 128
    yy, xx = np.mgrid[0:h, 0:w]
    vig = ((xx / w - 0.5) ** 2 + (yy / h - 0.5) ** 2) * 60
    base = base + n[..., None] * 0.35 - vig[..., None]
    return Image.fromarray(base.clip(0, 255).astype(np.uint8), "RGB").convert("RGBA")


def _card_bg(w, h, s, seed=0, col=PAPER, radius=10):
    p = 14
    im = Image.new("RGBA", (w + 2 * p, h + 2 * p), (0, 0, 0, 0))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((p + 5, p + 9, p + w + 5, p + h + 9), radius=radius, fill=(0, 0, 0, 130))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(8)))
    pa = _paper(w, h, seed, col)
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, w - 1, h - 1), radius=radius, fill=255)
    im.paste(pa, (p, p), m)
    return im


def _stripes(w, h, s, off=0):
    """Airmail stripe band (red / white / blue diagonals)."""
    per = int(64 * s)
    im = Image.new("RGBA", (w + per * 2, h), WHITE + (255,))
    d = ImageDraw.Draw(im)
    for k, x in enumerate(range(-per, w + per * 2, per // 2)):
        col = POST if k % 2 == 0 else MAIL_B
        d.polygon([(x, h), (x + per // 4, h), (x + per // 4 + h, 0), (x + h, 0)], fill=col + (255,))
    o = int(off) % per
    return im.crop((o, 0, o + w, h))


def _stamp(photo, w, h, s, n=None, label=None, fx=0.5, fy=0.5):
    """Perforated postage stamp with the photo inside."""
    fp = os.path.join(PHOTOS, photo)
    src = grade(Image.open(fp).convert("RGB")) if os.path.exists(fp) else Image.new("RGB", (w, h), (120, 110, 90))
    pad = max(6, int(w * 0.075))
    lab_h = int(h * 0.16) if label else 0
    ph = _cover(src, w - 2 * pad, h - 2 * pad - lab_h, fx, fy).convert("RGBA")
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, w - 1, h - 1), fill=(252, 250, 244, 255))
    r = max(3, int(w * 0.026))
    step = r * 3
    for x in range(step // 2, w, step):            # perforations: bite holes along the edges
        d.ellipse((x - r, -r, x + r, r), fill=(0, 0, 0, 0))
        d.ellipse((x - r, h - r, x + r, h + r), fill=(0, 0, 0, 0))
    for y in range(step // 2, h, step):
        d.ellipse((-r, y - r, r, y + r), fill=(0, 0, 0, 0))
        d.ellipse((w - r, y - r, w + r, y + r), fill=(0, 0, 0, 0))
    im.alpha_composite(ph, (pad, pad))
    d.rectangle((pad, pad, w - pad - 1, h - pad - lab_h - 1), outline=(60, 40, 30, 120), width=1)
    fb = F(max(12, int(h * 0.075)), "Bold")
    d.text((pad + int(6 * s), pad + int(4 * s)), "भारत", font=fb, fill=WHITE, anchor="lt", stroke_width=2, stroke_fill=(0, 0, 0))
    if n is not None:
        d.text((w - pad - int(6 * s), pad + int(4 * s)), f"#{n}", font=fb, fill=WHITE, anchor="rt", stroke_width=2,
               stroke_fill=(0, 0, 0))
    if label:
        fl = F(max(14, int(lab_h * 0.62)), "ExtraBold")
        lb = label
        while d.textlength(lb, font=fl) > w - 2 * pad and len(lb) > 3:
            fl = F(max(10, int(fl.size * 0.92)), "ExtraBold")
        d.text((w // 2, h - pad - lab_h // 2), lb, font=fl, fill=BROWN, anchor="mm")
    sh = Image.new("RGBA", (w + 16, h + 16), (0, 0, 0, 0))
    a = im.getchannel("A").point(lambda v: int(v * 0.45))
    sh.paste((0, 0, 0, 255), (8, 11), a)
    sh = sh.filter(ImageFilter.GaussianBlur(4))
    sh.alpha_composite(im, (6, 6))
    return sh


def _postmark(name, r, s, col=POST, sub="गाँव डाक"):
    """Round postmark (double ring, name in the middle) with wavy cancel lines to the left."""
    W_ = int(r * 4.6)
    im = Image.new("RGBA", (W_, int(r * 2.3)), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx, cy = W_ - r * 1.15, r * 1.15
    lw = max(2, int(r * 0.06))
    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=col + (230,), width=lw)
    d.ellipse((cx - r * 0.8, cy - r * 0.8, cx + r * 0.8, cy + r * 0.8), outline=col + (230,), width=max(1, lw // 2))
    f1 = F(max(10, int(r * 0.22)), "Bold")
    d.text((cx, cy - r * 0.42), sub, font=f1, fill=col + (230,), anchor="mm")
    fn = F(max(12, int(r * 0.34)), "ExtraBold")
    nm = name
    while d.textlength(nm, font=fn) > r * 1.5 and fn.size > 10:
        fn = F(int(fn.size * 0.9), "ExtraBold")
    d.text((cx, cy + r * 0.02), nm, font=fn, fill=col + (235,), anchor="mm")
    d.text((cx, cy + r * 0.45), "2027", font=f1, fill=col + (230,), anchor="mm")
    for k in range(5):
        y0 = cy - r * 0.62 + k * r * 0.31
        pts = [(x, y0 + math.sin(x / (r * 0.28)) * r * 0.08) for x in np.linspace(r * 0.1, cx - r * 1.05, 40)]
        d.line(pts, fill=col + (210,), width=lw)
    # ink texture: knock out random specks so it looks stamped
    a = np.asarray(im.getchannel("A")).astype(np.float32)
    rng = np.random.default_rng(len(name))
    a = a * (rng.random(a.shape) > 0.16)
    im.putalpha(Image.fromarray(a.astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.6)))
    return im


def _rubber(text, s, col=POST, size=40):
    """Red rubber-stamp badge (double rectangle, rough ink)."""
    f = F(size * s, "ExtraBold")
    d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    tw = d0.textlength(text, font=f)
    w, h = int(tw + 60 * s), int(size * 1.9 * s)
    im = Image.new("RGBA", (w + 20, h + 20), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    lw = max(3, int(5 * s))
    d.rounded_rectangle((10, 10, 10 + w, 10 + h), radius=int(10 * s), outline=col + (240,), width=lw, fill=(255, 248, 236, 120))
    d.rounded_rectangle((10 + lw * 2, 10 + lw * 2, 10 + w - lw * 2, 10 + h - lw * 2), radius=int(6 * s), outline=col + (240,),
                        width=max(1, lw // 2))
    d.text((10 + w // 2, 10 + h // 2), text, font=f, fill=col + (250,), anchor="mm")
    a = np.asarray(im.getchannel("A")).astype(np.float32)
    rng = np.random.default_rng(len(text))
    a = a * (0.75 + 0.25 * (rng.random(a.shape) > 0.12))
    im.putalpha(Image.fromarray(a.astype(np.uint8)))
    return im.rotate(-5, resample=Image.BICUBIC, expand=True)


def _plane(sz, col=WHITE):
    """Paper plane icon pointing right (+x)."""
    im = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = sz / 2
    nose = (sz * 0.95, c)
    d.polygon([nose, (sz * 0.08, c - sz * 0.34), (sz * 0.30, c), (sz * 0.08, c + sz * 0.34)], fill=col + (255,),
              outline=NAVY + (255,))
    d.polygon([nose, (sz * 0.30, c), (sz * 0.22, c + sz * 0.16)], fill=(200, 210, 230, 255), outline=NAVY + (255,))
    return im


def _note(head, text, s, maxw=560, seed=0):
    f = F(34 * s, "Bold")
    lines = _wrap(text, f, int(maxw * s))
    lh = int(46 * s)
    w = int(maxw * s + 64 * s)
    h = int(86 * s) + len(lines) * lh
    im = _card_bg(w, h, s, seed + 3, col=(255, 246, 214))
    d = ImageDraw.Draw(im)
    p = 14
    for k in range(len(lines) + 1):
        y = p + int(80 * s) + k * lh
        d.line((p + int(20 * s), y + lh - int(6 * s), p + w - int(20 * s), y + lh - int(6 * s)), fill=(170, 190, 220, 160), width=1)
    d.line((p + int(52 * s), p, p + int(52 * s), p + h), fill=(230, 120, 120, 140), width=2)
    hd = _chip("✉️ " + head, 0.6 * s, fill=POST, fg=WHITE, size=40)
    im.alpha_composite(hd, (p + int(64 * s), p + int(16 * s)))
    for k, li in enumerate(lines):
        d.text((p + int(66 * s), p + int(80 * s) + k * lh + lh // 2), li, font=f, fill=INKB, anchor="lm")
    # tape
    tp = Image.new("RGBA", (int(120 * s), int(34 * s)), (240, 226, 170, 170))
    tp = tp.rotate(8, expand=True, resample=Image.BICUBIC)
    im.alpha_composite(tp, (p + w // 2 - tp.width // 2, 0))
    return im


def _ink(text, maxw, size, col=INKB):
    d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    f = F(size, "ExtraBold")
    while d0.textlength(text, font=f) > maxw and f.size > 16:
        f = F(int(f.size * 0.92), "ExtraBold")
    w, h = int(d0.textlength(text, font=f) + 8), int(f.size * 1.5)
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((4, h // 2), text, font=f, fill=col + (255,), anchor="lm")
    return im


def _hookcard(frame, st, b, t, dt):
    s = st.s
    at = b.get("map_at", 0.8) + 0.6
    if dt < at:
        return
    im = st.card_base.copy()
    d = ImageDraw.Draw(im)
    p = 14
    w = im.width - 2 * p
    d.text((p + int(24 * s), p + int(32 * s)), "पोस्टकार्ड", font=F(26 * s, "ExtraBold"), fill=POST, anchor="lm")
    d.text((p + int(170 * s), p + int(32 * s)), "· 6 गाँव, 6 डाक टिकट", font=F(24 * s, "Bold"), fill=BROWN, anchor="lm")
    ms = b["_minis"]
    for q, m in enumerate(ms):
        ra = at + 0.35 + q * 0.45
        cx = p + w * (q % 3 * 2 + 1) / 6
        cy = p + int(70 * s) + (q // 3) * int(160 * s) + m.height / 2 + int(10 * s)
        mm = m.rotate(((q * 53) % 9) - 4 + math.sin(t + q) * 1.2, resample=Image.BICUBIC, expand=True)
        _pop(im, mm, cx, cy, dt - ra, 0.35)
    sway = math.sin(t * 0.7) * 0.6
    im2 = im.rotate(sway - 1.2, resample=Image.BICUBIC, expand=True)
    u = _e((dt - at) / 0.6)
    x0 = int(CARD[0] * s) - p - (im2.width - im.width) // 2
    y0 = int(CARD[1] * s) - p - (im2.height - im.height) // 2
    _paste(frame, _alpha(im2, u), x0, int(y0 + (1 - u) * 240 * s))


SANS = ["नमो नमः", "सुप्रभातम्", "भवतः नाम किम्?", "धन्यवादः", "कथम् अस्ति?", "पुनः मिलामः", "स्वागतम्", "शुभरात्रिः"]


def _sanskrit_scene(w, h, seed=0):
    """Our own graphic: warm parchment with everyday Sanskrit phrases (no photo of Mattur needed)."""
    im = _paper(w, h, 40 + seed, col=(242, 222, 178)).convert("RGB")
    yy, xx = np.mgrid[0:h, 0:w]
    vig = np.clip(((xx / w - 0.5) ** 2 + (yy / h - 0.5) ** 2) * 1.6, 0, 1)[..., None]
    arr = np.asarray(im).astype(np.float32) * (1 - 0.55 * vig) + np.array((90, 50, 20.)) * 0.55 * vig
    im = Image.fromarray(arr.clip(0, 255).astype(np.uint8), "RGB")
    d = ImageDraw.Draw(im)
    rng = random.Random(seed)
    s = w / 1920 / 1.15
    rows = [(0.44, 0.06), (0.55, 0.30), (0.66, 0.05), (0.77, 0.28)]
    for k, (fy, fx) in enumerate(rows):
        txt = SANS[(k + seed * 3) % len(SANS)]
        f = F(int((80 + rng.randint(-8, 12)) * s * 1.15), "ExtraBold")
        while d.textlength(txt, font=f) > w * (0.56 - fx) and f.size > 20:
            f = F(int(f.size * 0.92), "ExtraBold")
        col = [(150, 70, 30), (120, 60, 30), (170, 90, 40)][k % 3]
        d.text((w * fx, h * fy), txt, font=f, fill=col, anchor="lm")
    # small diya-like lamps along the bottom
    for k in range(7):
        cx, cy = w * (0.08 + k * 0.14), h * 0.97
        d.ellipse((cx - 26 * s, cy - 10 * s, cx + 26 * s, cy + 14 * s), fill=(140, 70, 30))
        d.ellipse((cx - 7 * s, cy - 40 * s, cx + 7 * s, cy - 10 * s), fill=(255, 190, 80))
    return im


def _snow_scene(w, h, seed=0):
    """Our own illustration: a winter Himalayan valley under snow (for 'in winter the village is snowed in')."""
    ys = np.linspace(0, 1, h)[:, None, None]
    top, hor = np.array((120, 150, 190.)), np.array((222, 232, 242.))
    sky = np.repeat(top + (hor - top) * ys.clip(0, 0.7) / 0.7, w, 1)
    im = Image.fromarray(sky.clip(0, 255).astype(np.uint8), "RGB")
    d = ImageDraw.Draw(im)
    rng = np.random.default_rng(seed + 7)
    cols = [(104, 120, 156), (140, 156, 190), (214, 224, 238), (248, 250, 255)]
    for k, col in enumerate(cols):
        base = h * (0.48 + 0.13 * k)
        amp = h * (0.26 - 0.05 * k)
        ph = rng.uniform(0, 6.28, 3)
        pts = [(0, h)]
        for x in range(0, w + 8, 8):
            u = x / w
            y = base - amp * (1.0 * (1 - abs(math.sin(u * 3.1 + ph[0]))) ** 1.8 + 0.35 * (1 - abs(math.sin(u * 9 + ph[1]))) ** 2 - 0.4)
            pts.append((x, y))
        pts.append((w, h))
        d.polygon(pts, fill=col)
    for k in range(9):                              # small stone-and-wood houses, roofs under snow
        cx = w * (0.08 + 0.07 * k + 0.02 * math.sin(k * 3))
        cy = h * (0.80 + 0.03 * math.sin(k * 1.7))
        bw, bh = w * 0.045, h * 0.05
        d.rectangle((cx - bw / 2, cy - bh, cx + bw / 2, cy), fill=(110, 80, 60))
        d.rectangle((cx - bw * 0.12, cy - bh * 0.55, cx + bw * 0.12, cy), fill=(60, 40, 30))
        d.polygon([(cx - bw * 0.68, cy - bh), (cx, cy - bh * 1.9), (cx + bw * 0.68, cy - bh)], fill=(248, 250, 255))
    fl = (rng.random((h, w)) > 0.9975)
    arr = np.asarray(im).astype(np.float32)
    arr[fl] = 255
    im = Image.fromarray(arr.astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.8))
    return im


# ------------------------------------------------------------------ map card
class RouteMap:
    def __init__(self, w, h):
        st = geo.india_states()
        xs = [p[0] for v in st.values() for r in v["rings"] for p in r]
        ys = [p[1] for v in st.values() for r in v["rings"] for p in r]
        bx0, bx1, by0, by1 = min(xs), max(xs), min(ys), max(ys)
        k = min((w - 16) / (bx1 - bx0), (h - 16) / (by1 - by0))
        ox = (w - (bx1 - bx0) * k) / 2 - bx0 * k
        oy = (h - (by1 - by0) * k) / 2 - by0 * k
        self.k, self.ox, self.oy, self.w, self.h = k, ox, oy, w, h
        ss = 3
        im = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        pal = [(226, 200, 150), (214, 186, 136), (232, 210, 166), (220, 192, 144)]
        for q, v in enumerate(st.values()):
            for r in v["rings"]:
                if len(r) > 2:
                    d.polygon([((x * k + ox) * ss, (y * k + oy) * ss) for x, y in r], fill=pal[q % 4] + (255,))
        for v in st.values():
            for r in v["rings"]:
                if len(r) > 2:
                    pts = [((x * k + ox) * ss, (y * k + oy) * ss) for x, y in r]
                    d.line(pts + [pts[0]], fill=(130, 92, 56, 200), width=ss)
        self.base = im.resize((w, h), Image.LANCZOS)

    def xy(self, lat, lon):
        x, y = geo.project(lon, lat)
        return x * self.k + self.ox, y * self.k + self.oy


def _arc(p0, p1, u, bend=0.22):
    """Point on a quadratic arc from p0 to p1 (u in 0..1) plus its heading angle."""
    (x0, y0), (x1, y1) = p0, p1
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    dx, dy = x1 - x0, y1 - y0
    cx, cy = mx - dy * bend, my + dx * bend
    x = (1 - u) ** 2 * x0 + 2 * (1 - u) * u * cx + u ** 2 * x1
    y = (1 - u) ** 2 * y0 + 2 * (1 - u) * u * cy + u ** 2 * y1
    tx = 2 * (1 - u) * (cx - x0) + 2 * u * (x1 - cx)
    ty = 2 * (1 - u) * (cy - y0) + 2 * u * (y1 - cy)
    return x, y, math.atan2(ty, tx)


# ------------------------------------------------------------------ state
class Postcard:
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
        self.tag = _chip(ep.get("tag", "✉️ गाँव की चिट्ठी"), 0.62 * s, fill=POST, fg=WHITE, size=40)
        self.places = [b["pl"] for b in bl if b["kind"] == "place"]
        mw, mh = int((MAPC[2] - MAPC[0] - 40) * s), int((MAPC[3] - MAPC[1] - 92) * s)
        self.map = RouteMap(mw, mh)
        self.pts = [self.map.xy(p["lat"], p["lon"]) for p in self.places]
        self.captions = []
        f = F(44 * s, "Bold")
        for a, bb, txt in ep.get("captions", []):
            self.captions.append((a, bb, self._cap(txt, f)))
        for b in bl:
            self._prep(b)
        self.map_base = self._map_base()
        self.card_base = _card_bg(int((CARD[2] - CARD[0]) * s), int((CARD[3] - CARD[1]) * s), s, 7)
        self.plane = _plane(int(46 * s))
        self.stripe_h = int(12 * s)

    def _cap(self, txt, f):
        s = self.s
        d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
        lines = _wrap(txt, f, int(980 * s))
        lh = int(60 * s)
        w = int(max(d0.textlength(x, font=f) for x in lines) + 60 * s)
        h = len(lines) * lh + int(24 * s)
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=int(h / 2 if len(lines) == 1 else 22 * s), fill=(24, 22, 40, 226))
        d.rounded_rectangle((int(12 * s), h - int(6 * s), w - int(12 * s), h - int(2 * s)), radius=2, fill=POST + (255,))
        for k, x in enumerate(lines):
            d.text((w // 2, int(12 * s) + k * lh + lh // 2), x, font=f, fill=WHITE, anchor="mm")
        return im

    def _img(self, f, fx, fy, w, h, fit=False):
        key = ("img", f, fx, fy, w, h, fit)
        if key not in G:
            imgs = [k for k in G if isinstance(k, tuple) and k[0] == "img"]
            if len(imgs) >= 8:
                del G[imgs[0]]
            fp = os.path.join(PHOTOS, f)
            if f.startswith("@snow"):
                G[key] = _snow_scene(int(w * 1.15), int(h * 1.15), int(f[5:] or 0))
                return G[key]
            if f.startswith("@sanskrit"):
                G[key] = _sanskrit_scene(int(w * 1.15), int(h * 1.15), int(f[9:] or 0))
                return G[key]
            if not os.path.exists(fp):
                print("  MISSING PHOTO", f)
                im = Image.new("RGB", (w, h), (120, 100, 80))
            else:
                im = grade(Image.open(fp).convert("RGB"))
            if fit:
                s = self.s
                bg = _cover(im, int(w * 1.15), int(h * 1.15), 0.5, 0.5).filter(ImageFilter.GaussianBlur(28))
                bg = Image.blend(bg, Image.new("RGB", bg.size, BROWN), 0.35)
                bw, bh = int(760 * s), int(660 * s)
                k = min(bw / im.width, bh / im.height)
                sm = im.resize((int(im.width * k), int(im.height * k)), Image.LANCZOS)
                pad = int(12 * s)
                fr = Image.new("RGB", (sm.width + 2 * pad, sm.height + 2 * pad + int(40 * s)), PAPER)
                fr.paste(sm, (pad, pad))
                bg.paste(fr, (int(680 * s) - fr.width // 2, int(560 * s) - fr.height // 2))
                G[key] = bg
            else:
                G[key] = _cover(im, int(w * 1.15), int(h * 1.15), fx, fy)
        return G[key]

    def _map_base(self):
        s = self.s
        w, h = int((MAPC[2] - MAPC[0]) * s), int((MAPC[3] - MAPC[1]) * s)
        im = _card_bg(w, h, s, 11, col=PAPER2)
        d = ImageDraw.Draw(im)
        p = 14
        st = _stripes(w, int(10 * s), s)
        im.paste(st, (p, p))
        d.text((p + int(24 * s), p + int(46 * s)), "डाक रूट", font=F(32 * s, "ExtraBold"), fill=BROWN, anchor="lm")
        d.text((p + w - int(24 * s), p + int(46 * s)), self.ep.get("route_label", "6 गाँव, 1 चिट्ठी"),
               font=F(26 * s, "Bold"), fill=POST, anchor="rm")
        d.line((p + int(20 * s), p + int(74 * s), p + w - int(20 * s), p + int(74 * s)), fill=BROWN + (120,), width=2)
        im.alpha_composite(self.map.base, (p + int(20 * s), p + int(84 * s)))
        return im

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
        slot = []
        for q, x in enumerate(b.get("notes", [])):
            slot.append([b["t"] + x.get("at", 0), (x, _note(x.get("head", "जानकारी"), x["text"], s, seed=q))])
        slot.sort(key=lambda z: z[0])
        for q, z in enumerate(slot):
            nxt = slot[q + 1][0] - 0.25 if q + 1 < len(slot) else b["t1"] - 0.3
            z.append(min(nxt, z[0] + z[1][0].get("dur", 9.0)))
        b["_slot"] = slot
        k = b["kind"]
        if k == "place":
            pl = b["pl"]
            if pl.get("ticket"):
                b["_ticket"] = _ticket_img(self, pl["ticket"])
            if pl.get("badge"):
                b["_badge"] = _rubber(pl["badge"], s, size=38)
            sw, shh = int(150 * s), int(184 * s)
            b["_stamp"] = _stamp(pl["stamp"], sw, shh, s, n=pl["n"], fx=pl.get("stamp_fx", 0.5), fy=pl.get("stamp_fy", 0.5))
            b["_pm"] = _postmark(pl["short"], int(62 * s), s)
            b["_greet"] = _ink(pl.get("greet", f"नमस्ते, {pl['name']} से!"), int(420 * s), int(44 * s))
        if k == "hook":
            b["_minis"] = [_stamp(p["stamp"], int(150 * s), int(118 * s), s, n=p["n"]) for p in self.places]
            b["_t"] = [graphics.title_text(x, int(100 * s), fill=[WHITE, GOLD][q % 2], stroke=NAVY, stroke_w=int(10 * s))
                       for q, x in enumerate(b.get("big_title", []))]
            b["_chips"] = [(x.get("at", 0), _chip(x["text"], 1.0 * s, fill=PAPER, fg=BROWN)) for x in b.get("chips", [])]
        if k in ("rules", "tips"):
            b["_list"] = _check_rows(self, b.get("items", []))
            b["_ltitle"] = _fit(b.get("title", ""), int(1100 * s), int(66 * s), fill=GOLD, stroke=NAVY)
        if k == "outro":
            b["_ltitle"] = _ink(b.get("title", ""), int(1300 * s), int(54 * s), col=BROWN)
            if b.get("sum"):
                b["_sum"] = _fit(b["sum"], int(1400 * s), int(46 * s), fill=POST)
            b["_album"] = [(_stamp(r["stamp"], int(250 * s), int(250 * s), s, n=q + 1, label=r["name"],
                                   fx=r.get("fx", 0.5), fy=r.get("fy", 0.5)),
                            _postmark(r["short"], int(48 * s), s), r) for q, r in enumerate(b.get("rows", []))]
        if k == "end":
            b["_etitle"] = graphics.title_text(b.get("title", "वीडियो पसंद आया?"), int(84 * s))
            b["_btns"] = [graphics.icon_pill("👍", "लाइक", int(44 * s)),
                          graphics.icon_pill("🔔", "सब्सक्राइब", int(44 * s), fill=RED, fg=WHITE, outline=WHITE)]
            b["_eask"] = _fit(b.get("ask", ""), int(self.W * 0.5), int(48 * s), fill=GOLD) if b.get("ask") else None

    def block_at(self, t):
        for k, b in enumerate(self.blocks):
            if b["t"] <= t < b["t1"]:
                return k
        return len(self.blocks) - 1

    def sections(self):
        return [(b["t"], b["t1"], b.get("mood", {"hook": "hook", "end": "end"}.get(b["kind"], "travel")))
                for b in self.blocks]

    # plane progress along the route: float index (2.4 = 40 % of the way from village 2 to 3), 0-based
    def route_pos(self, b, t):
        dt = t - b["t"]
        n = len(self.places)
        if b["kind"] == "hook":
            per = b.get("loop", 12.0)
            u = ((dt - b.get("map_at", 0.8)) % per) / per
            return max(0.0, (n - 1) * _e(min(1.0, u / 0.85)))
        if b["kind"] == "place":
            i = self.places.index(b["pl"])
            if i == 0:
                return -1 + _e((dt - b["pl"].get("map_at", 0.6)) / 2.6)
            return i - 1 + _e((dt - b["pl"].get("map_at", 0.6)) / 3.0)
        return n - 1


# ------------------------------------------------------------------ map card
def _mapcard(frame, st, b, t, dt, at=0.4, active=None):
    s = st.s
    if dt < at:
        return
    im = st.map_base.copy()
    d = ImageDraw.Draw(im)
    p = 14
    mx, my = p + int(20 * s), p + int(84 * s)
    pts = [(mx + x, my + y) for x, y in st.pts]
    pos = st.route_pos(b, t)
    hook = b["kind"] == "hook"
    # dashed route
    dash = int(10 * s)
    lw = max(2, int(4 * s))
    for k in range(len(pts) - 1):
        if pos <= k:
            break
        u1 = min(1.0, pos - k)
        n = 40
        seg = [_arc(pts[k], pts[k + 1], u1 * j / n)[:2] for j in range(n + 1)]
        acc = 0.0
        for j in range(n):
            (x0, y0), (x1, y1) = seg[j], seg[j + 1]
            L = math.hypot(x1 - x0, y1 - y0)
            if int(acc / dash) % 2 == 0:
                d.line((x0, y0, x1, y1), fill=POST + (235,), width=lw)
            acc += L
    # pins
    fl = F(24 * s, "ExtraBold")
    for q, (x, y) in enumerate(pts):
        visited = pos >= q - 0.02
        is_act = active is not None and st.places[q] is active
        if is_act and visited:
            ph = (t * 0.9) % 1.0
            rr = int(16 * s * (1.2 + 2.2 * ph))
            d.ellipse((x - rr, y - rr, x + rr, y + rr), outline=POST + (int(220 * (1 - ph)),), width=max(2, int(3 * s)))
        r = int((12 if is_act else 9) * s)
        if visited:
            d.ellipse((x - r, y - r, x + r, y + r), fill=POST + (255,), outline=WHITE + (255,), width=max(2, int(3 * s)))
            d.text((x, y + 1), str(q + 1), font=F(max(10, int(r * 1.3)), "ExtraBold"), fill=WHITE, anchor="mm")
        else:
            d.ellipse((x - r, y - r, x + r, y + r), fill=PAPER + (255,), outline=BROWN + (255,), width=max(2, int(3 * s)))
        pl = st.places[q]
        if is_act or (not hook and active is None and visited) or (hook and visited):
            side = pl.get("label_side", "r")
            tx = x + int(18 * s) if side == "r" else x - int(18 * s)
            d.text((tx, y + int(pl.get("label_dy", 0) * s)), pl["short"], font=fl if is_act else F(20 * s, "Bold"),
                   fill=BROWN, anchor="lm" if side == "r" else "rm", stroke_width=max(2, int(3 * s)), stroke_fill=PAPER)
    # plane
    if pos > -0.999 and len(pts) > 1:
        if pos < 0:
            x1, y1 = pts[0]
            u = pos + 1
            x0, y0 = x1 + 140 * s, y1 - 120 * s
            x, y, ang = _arc((x0, y0), (x1, y1), u)
        else:
            k = min(int(pos), len(pts) - 2)
            u = min(1.0, pos - k)
            x, y, ang = _arc(pts[k], pts[k + 1], u)
            if pos >= len(pts) - 1:
                ang = ang + math.sin(t * 2) * 0.1
        bob = math.sin(t * 3.0) * 3 * s
        pl_ = st.plane.rotate(-math.degrees(ang), resample=Image.BICUBIC, expand=True)
        sh = Image.new("RGBA", pl_.size, (0, 0, 0, 0))
        sh.paste((0, 0, 0, 90), (0, 0), pl_.getchannel("A"))
        im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(3)), (int(x - pl_.width / 2 + 6 * s), int(y - pl_.height / 2 + 10 * s)))
        im.alpha_composite(pl_, (int(x - pl_.width / 2), int(y - pl_.height / 2 + bob)))
    u = _e((dt - at) / 0.6)
    x0, y0 = int(MAPC[0] * s) - p, int(MAPC[1] * s) - p
    _paste(frame, _alpha(im, u), int(x0 + (1 - u) * 160 * s), y0)


# ------------------------------------------------------------------ postcard
def _postcard(frame, st, b, t, dt):
    s = st.s
    pl = b["pl"]
    at = pl.get("card_at", 0.8)
    if dt < at:
        return
    im = st.card_base.copy()
    d = ImageDraw.Draw(im)
    p = 14
    w, h = im.width - 2 * p, im.height - 2 * p
    d.text((p + int(24 * s), p + int(32 * s)), "पोस्टकार्ड", font=F(26 * s, "ExtraBold"), fill=POST, anchor="lm")
    d.text((p + int(170 * s), p + int(32 * s)), "· " + pl.get("state", ""), font=F(24 * s, "Bold"), fill=BROWN, anchor="lm")
    # stamp (top-right) + postmark thump
    stp = b["_stamp"]
    sx, sy = p + w - stp.width - int(10 * s), p + int(8 * s)
    im.alpha_composite(stp, (sx, sy))
    sa = pl.get("stamp_at", at + 1.5)
    if dt >= sa:
        v = (dt - sa) / 0.22
        sc = 1.0 + 0.7 * max(0.0, 1 - v)
        a = min(1.0, v * 1.4)
        pm = b["_pm"]
        pm2 = pm.resize((max(2, int(pm.width * sc)), max(2, int(pm.height * sc))), Image.LANCZOS).rotate(-12, expand=True,
                                                                                                            resample=Image.BICUBIC)
        cx, cy = sx + int(8 * s), sy + stp.height * 0.62
        im.alpha_composite(_alpha(pm2, a * 0.92), (int(cx - pm2.width * 0.62), int(cy - pm2.height / 2)))
    # greeting (written on)
    gr = b["_greet"]
    gy = p + int(78 * s)
    rv = _e((dt - at - 0.3) / 1.0)
    if rv > 0:
        im.alpha_composite(gr.crop((0, 0, max(1, int(gr.width * rv)), gr.height)), (p + int(24 * s), gy))
    # ruled lines + rows
    rows = pl.get("specs", [])
    y = p + int(196 * s)
    rh = int(66 * s)
    fr = F(28 * s, "Bold")
    fv = F(36 * s, "ExtraBold")
    for q in range(3):
        yy = y + rh * (q + 1) - int(8 * s)
        d.line((p + int(22 * s), yy, p + w - int(22 * s), yy), fill=(150, 170, 205, 170), width=2)
    for r in rows:
        ra = r.get("at", 0)
        if dt < ra:
            y += rh
            continue
        u = _e((dt - ra) / 0.5)
        a = int(255 * u)
        d.text((p + int(28 * s), y + rh // 2), r["label"], font=fr, fill=BROWN + (a,), anchor="lm")
        if "v" in r:
            v = r["v"] * _e((dt - ra) / 1.0)
            txt = (f"{v:.{r.get('dec', 0)}f}" if r.get("dec") else f"{int(round(v)):,}") + " " + r.get("unit", "")
        else:
            txt = r["text"]
        tx = txt.strip()
        tw = d.textlength(tx, font=fv)
        full = p + w - int(28 * s)
        d.text((full - tw * (1 - u) * 0.0, y + rh // 2), tx, font=fv, fill=INKB + (a,), anchor="rm")
        y += rh
    sway = math.sin(t * 0.7) * 0.6
    im2 = im.rotate(sway - 1.2, resample=Image.BICUBIC, expand=True)
    u = _e((dt - at) / 0.6)
    x0 = int(CARD[0] * s) - p - (im2.width - im.width) // 2
    y0 = int(CARD[1] * s) - p - (im2.height - im.height) // 2
    _paste(frame, _alpha(im2, u), x0, int(y0 + (1 - u) * 240 * s))


# ------------------------------------------------------------------ ticket (left)
def _ticket_img(st, cd):
    s = st.s
    w = int(610 * s)
    rows = cd.get("rows", [])
    f = F(32 * s, "Bold")
    lines = []
    for e, txt in rows:
        for q, li in enumerate(_wrap(txt, f, int(450 * s))):
            lines.append((e if q == 0 else None, li))
    lh = int(46 * s)
    h = int(88 * s) + len(lines) * lh + (int(82 * s) if cd.get("fare") else int(20 * s))
    im = _card_bg(w, h, s, 21, col=(250, 232, 196), radius=int(8 * s))
    d = ImageDraw.Draw(im)
    p = 14
    hb = int(64 * s)
    d.rectangle((p, p, p + w, p + hb), fill=MAIL_B + (255,))
    d.text((p + int(56 * s), p + hb // 2), cd.get("head", "सफ़र टिकट: कैसे पहुँचें"), font=F(32 * s), fill=WHITE, anchor="lm")
    # perforated stub on the left
    xs = p + int(40 * s)
    for yy in range(p + int(8 * s), p + h, int(18 * s)):
        d.ellipse((xs - int(4 * s), yy - int(4 * s), xs + int(4 * s), yy + int(4 * s)), fill=(0, 0, 0, 0))
    em = _emoji("🎫", int(26 * s))
    im.alpha_composite(em, (p + int(6 * s), p + (hb - em.height) // 2))
    y = p + int(80 * s)
    for e, li in lines:
        if e:
            em = _emoji(e, int(32 * s))
            if em.width > 44 * s:
                em = em.resize((int(44 * s), max(1, int(em.height * 44 * s / em.width))), Image.LANCZOS)
            im.alpha_composite(em, (p + int(58 * s), y + (lh - em.height) // 2))
        d.text((p + int(114 * s), y + lh // 2), li, font=f, fill=BROWN, anchor="lm")
        y += lh
    if cd.get("fare"):
        c = _chip(cd["fare"], 0.8 * s, fill=POST, fg=WHITE, size=40)
        im.alpha_composite(c, (p + int(58 * s), y + int(12 * s)))
    return im


def _ticket(frame, st, b, dt):
    s = st.s
    im = b.get("_ticket")
    if im is None:
        return
    at = b["pl"].get("ticket_at", 99)
    if dt < at:
        return
    u = _e((dt - at) / 0.6)
    rot = (1 - u) * 8 - 1.5
    im2 = im.rotate(rot, resample=Image.BICUBIC, expand=True)
    x = int(36 * s)
    y = int(st.H - im2.height - 160 * s + (1 - u) * 320 * s)
    _paste(frame, _alpha(im2, u), x, y)


# ------------------------------------------------------------------ lists
def _check_rows(st, items):
    s = st.s
    out = []
    f = F(42 * s, "Bold")
    for x in items:
        lines = _wrap(x["text"], f, int(860 * s))
        lh = int(54 * s)
        h = len(lines) * lh + int(34 * s)
        w = int(1100 * s)
        im = _card_bg(w, h, s, len(x["text"]), col=(252, 244, 222), radius=int(12 * s))
        d = ImageDraw.Draw(im)
        p = 14
        d.rectangle((p, p, p + int(12 * s), p + h), fill=POST + (255,))
        em = _emoji(x.get("e", "📌"), int(44 * s))
        if em.width > 56 * s:
            em = em.resize((int(56 * s), max(1, int(em.height * 56 * s / em.width))), Image.LANCZOS)
        im.alpha_composite(em, (p + int(110 * s), p + (h - em.height) // 2))
        for q, li in enumerate(lines):
            d.text((p + int(184 * s), p + int(17 * s) + q * lh + lh // 2), li, font=f, fill=INKB, anchor="lm")
        out.append((x.get("at", 0), im))
    return out


def _check_list(frame, st, b, t, dt):
    s = st.s
    tl = b["_ltitle"]
    x, y = int(60 * s), int(150 * s)
    _paste(frame, _alpha(tl, _e(dt / 0.4)), x, y)
    y += tl.height + int(10 * s)
    pm = G.setdefault(("tick", st.W), _postmark("ठीक", int(30 * s), s, sub="✓"))
    for at, im in b["_list"]:
        if dt >= at:
            u = _e((dt - at) / 0.45)
            ux = int(x - (1 - u) * 260 * s)
            _paste(frame, _alpha(im, u), ux, y)
            v = (dt - at - 0.55) / 0.2
            if v > 0:
                sc = 1.0 + 0.6 * max(0.0, 1 - v)
                p2 = pm.resize((int(pm.width * sc), int(pm.height * sc)), Image.LANCZOS)
                cx, cy = ux + int(62 * s), y + im.height // 2
                frame.alpha_composite(_alpha(p2, min(1.0, v)), (int(cx - p2.width * 0.75), int(cy - p2.height / 2)))
        y += im.height + int(6 * s)


# ------------------------------------------------------------------ outro: stamp album
def _outro(frame, st, b, t, dt):
    s = st.s
    W = st.W
    w, h = int(1500 * s), int(860 * s)
    x0, y0 = (W - w) // 2, int(120 * s)
    key = ("album", W)
    if key not in G:
        im = _card_bg(w, h, s, 31, col=(58, 44, 34), radius=int(18 * s))
        d = ImageDraw.Draw(im)
        p = 14
        d.rounded_rectangle((p + int(16 * s), p + int(16 * s), p + w - int(16 * s), p + h - int(16 * s)), radius=int(12 * s),
                            outline=GOLD + (140,), width=2)
        tl = b["_ltitle"]
        bg = _card_bg(tl.width + int(60 * s), tl.height + int(20 * s), s, 3)
        im.alpha_composite(bg, ((w - bg.width) // 2 + p, int(10 * s)))
        im.alpha_composite(tl, ((w - tl.width) // 2 + p, int(34 * s)))
        G[key] = im
    im = G[key].copy()
    p = 14
    cols = 3
    sw = int(250 * s)
    gx = (w - cols * sw) // (cols + 1)
    for q, (stp, pm, r) in enumerate(b["_album"]):
        ra = r.get("at", 99)
        if dt < ra:
            continue
        cx = p + gx + (q % cols) * (sw + gx) + sw // 2
        cy = p + int(130 * s) + (q // cols) * int(330 * s) + sw // 2
        _pop(im, stp.rotate(((q * 37) % 7) - 3, resample=Image.BICUBIC, expand=True), cx, cy, dt - ra, 0.4)
        f = F(26 * s, "Bold")
        if r.get("fact") and dt >= ra + 0.3:
            ImageDraw.Draw(im).text((cx, cy + sw // 2 + int(30 * s)), r["fact"], font=f, fill=PAPER, anchor="mm")
        v = (dt - ra - 0.6) / 0.22
        if v > 0:
            sc = 1.0 + 0.6 * max(0.0, 1 - v)
            p2 = pm.resize((int(pm.width * sc), int(pm.height * sc)), Image.LANCZOS).rotate(-14, expand=True, resample=Image.BICUBIC)
            im.alpha_composite(_alpha(p2, min(1.0, v) * 0.9), (int(cx + sw * 0.5 - p2.width * 0.78), int(cy + sw * 0.18 - p2.height / 2)))
    if "_sum" in b:
        sa = b.get("sum_at", 99)
        if dt >= sa:
            _pop(im, b["_sum"], w / 2 + p, h - int(36 * s), dt - sa, 0.4)
    u = _e(dt / 0.7)
    _paste(frame, _alpha(im, u), x0 - p, int(y0 - p + (1 - u) * 60 * s))


# ------------------------------------------------------------------ tint, border, motes
def _decor(frame, st, t):
    W, H, s = st.W, st.H, st.s
    # drifting warm dust motes
    mk = ("mote", W)
    if mk not in G:
        G[mk] = [_glow(int(r * s), (255, 226, 170), 110) for r in (5, 8, 12)]
    rng = random.Random(9)
    for k in range(22):
        y0 = rng.uniform(H * 0.1, H * 0.9)
        sp = rng.uniform(14, 36) * s
        ph = rng.uniform(0, 1000)
        x = (t * sp + ph * sp) % (W * 0.66)
        y = y0 + math.sin(t * 0.5 + ph) * 26 * s
        g = G[mk][k % 3]
        a = 0.3 + 0.3 * math.sin(t * 1.3 + ph)
        frame.alpha_composite(_alpha(g, max(0.05, a)), (int(x), int(y)))
    # airmail stripes scrolling along the top and bottom edges
    hh = st.stripe_h
    off = t * 40 * s
    frame.alpha_composite(_stripes(W, hh, s, off), (0, 0))
    frame.alpha_composite(_stripes(W, hh, s, -off), (0, H - hh))


# ------------------------------------------------------------------ frame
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
        g = np.clip((0.14 - ys) / 0.14, 0, 1) * 130 + np.clip((ys - 0.74) / 0.26, 0, 1) ** 1.3 * 140
        g = np.maximum(g, np.clip((0.34 - xs) / 0.34, 0, 1) * 80)
        G["shade"] = Image.fromarray(np.dstack([np.full((H, W, 3), (30, 18, 10), np.uint8), g.astype(np.uint8)]), "RGBA")
        G["warm"] = Image.new("RGBA", (W, H), (255, 214, 150, 22))
    frame.alpha_composite(G["warm"])
    frame.alpha_composite(G["shade"])
    if kind == "end":
        frame.alpha_composite(Image.new("RGBA", (W, H), (40, 28, 22, int(226 * _e(dt / 0.5)))))
        _decor(frame, st, t)
        sz = int(280 * s)
        lg = G.setdefault(("logo_big", W), st.logo_src.resize((sz, sz), Image.LANCZOS))
        gl = G.setdefault(("logo_glow", W), _glow(int(220 * s), GOLD, 110))
        frame.alpha_composite(gl, (int(W * 0.27 - gl.width / 2), int(H * 0.27 - gl.height / 2)))
        _pop(frame, lg, W * 0.27, H * 0.27, dt, 0.5)
        _pop(frame, b["_etitle"], W * 0.27, H * 0.50, dt - 0.2)
        bt = b["_btns"]
        x = W * 0.27 - (sum(z.width for z in bt) + 30 * s) / 2
        for q, z in enumerate(bt):
            _pop(frame, z, x + z.width / 2, H * 0.64, dt - 0.4 - 0.15 * q)
            x += z.width + 30 * s
        if b["_eask"] is not None:
            _pop(frame, b["_eask"], W * 0.27, H * 0.78, dt - 0.8)
        frame.alpha_composite(st.logo, (int(30 * s), int(24 * s)))
        return frame.convert("RGB").tobytes()
    _decor(frame, st, t)
    if kind == "hook":
        y = int(190 * s)
        for q, ti in enumerate(b["_t"]):
            ta = b.get("title_at", [0, 0, 0])
            at = ta[q] if q < len(ta) else 0
            if dt >= at:
                u = _e((dt - at) / 0.35) if at > 0 else 1.0
                _paste(frame, _alpha(ti, u), int(60 * s - (1 - u) * 120 * s), y)
            y += ti.height - int(8 * s)
        cy, cx = int(H * 0.62), int(60 * s)
        for q, (at, im) in enumerate(b["_chips"]):
            if dt >= at:
                _pop(frame, im, cx + im.width / 2, cy + (q // 2) * int(104 * s) + im.height / 2, dt - at, 0.3)
            cx += im.width + int(18 * s)
            if q % 2 == 1:
                cx = int(60 * s)
        _mapcard(frame, st, b, t, dt, at=b.get("map_at", 0.8))
        _hookcard(frame, st, b, t, dt)
    elif kind in ("rules", "tips"):
        _check_list(frame, st, b, t, dt)
    elif kind == "outro":
        _outro(frame, st, b, t, dt)
    elif kind == "place":
        pl = b["pl"]
        _mapcard(frame, st, b, t, dt, at=pl.get("panel_at", 0.3), active=pl)
        _postcard(frame, st, b, t, dt)
        _ticket(frame, st, b, dt)
        for t0, (x, im), t1 in b["_slot"]:
            if t0 <= t < t1:
                q = _e((t - t0) / 0.4) * (1 - _e((t - t1 + 0.35) / 0.35))
                _paste(frame, _alpha(im, q), int(50 * s - (1 - q) * 80 * s), int(262 * s))
    frame.alpha_composite(st.logo, (int(30 * s), int(24 * s)))
    frame.alpha_composite(st.tag, (int(30 * s) + st.logo.width + int(14 * s), int(52 * s)))
    if kind == "place" and b.get("_badge") is not None:
        bd = b["_badge"]
        at = b["pl"].get("badge_at", 2.0)
        if dt >= at:
            v = (dt - at) / 0.25
            sc = 1.0 + 0.6 * max(0.0, 1 - v)
            b2 = bd.resize((int(bd.width * sc), int(bd.height * sc)), Image.LANCZOS)
            cx, cy = int(50 * s) + bd.width / 2, int(140 * s) + bd.height / 2
            frame.alpha_composite(_alpha(b2, min(1.0, v * 1.5)), (int(cx - b2.width / 2), int(cy - b2.height / 2)))
    for a, bb, im in st.captions:
        if a <= t < bb:
            cxp = W * 0.33 if kind in ("place", "hook") else W * 0.5
            _paste(frame, im, int(cxp - im.width / 2), int(H * 0.97 - im.height))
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
    g = np.clip((0.66 - xs) / 0.66, 0, 1) * 220
    im.alpha_composite(Image.fromarray(np.dstack([np.full((H, W, 3), (30, 18, 12), np.uint8),
                                                  np.repeat(g, H, 0).astype(np.uint8)]), "RGBA"))
    im.alpha_composite(_stripes(W, 14, 1.0), (0, 0))
    im.alpha_composite(_stripes(W, 14, 1.0, 20), (0, H - 14))
    x = W - 40
    for q, sp in enumerate(th.get("stamps", [])):
        stp = _stamp(sp, 210, 250, 1.0, n=None).rotate([6, -5, 3][q % 3], expand=True, resample=Image.BICUBIC)
        im.alpha_composite(stp, (x - stp.width, 60 + q * 200))
        if q == 0:
            pm = _postmark(th.get("pm", "गाँव"), 60, 1.0).rotate(-12, expand=True, resample=Image.BICUBIC)
            im.alpha_composite(pm, (x - stp.width - pm.width // 2, 140))
    y = 40
    for q, li in enumerate(th["lines"]):
        z = _fit(li, 760, [84, 140, 66][q % 3], fill=[WHITE, GOLD, PAPER][q % 3], stroke=NAVY)
        im.alpha_composite(z, (40, y))
        y += z.height - 4
    c = None
    if th.get("chip"):
        c = _chip(th["chip"], 1.0, fill=RED, fg=WHITE, size=44)
        im.alpha_composite(c, (40, H - c.height - 34))
    lg = st.logo_src.resize((110, 110), Image.LANCZOS)
    im.alpha_composite(lg, (40 + (c.width + 20 if c is not None else 0), H - 146))
    im.convert("RGB").save(out, quality=92)


# ------------------------------------------------------------------ timing
def resolve(ep):
    for b in ep["blocks"]:
        lt = b.get("_lt")
        if not lt:
            continue

        def at(x):
            return lt[min(x["line"], len(lt) - 1)] - b["t"] + x.get("off", 0)
        for key in ("shots", "notes", "chips", "items", "rows", "specs"):
            for x in b.get(key, []):
                if isinstance(x, dict) and "line" in x:
                    x["at"] = at(x)
        if "title_lines" in b:
            b["title_at"] = [at({"line": l_, "off": o_}) for l_, o_ in b["title_lines"]]
        for key in ("sum", "map"):
            if f"{key}_line" in b:
                b[f"{key}_at"] = at({"line": b[f"{key}_line"], "off": b.get(f"{key}_off", 0)})
        pl = b.get("pl")
        if not pl:
            continue
        for x in pl.get("specs", []):
            if "line" in x:
                x["at"] = at(x)
        for key in ("panel", "map", "card", "badge", "stamp", "ticket"):
            if f"{key}_line" in pl:
                pl[f"{key}_at"] = at({"line": pl[f"{key}_line"], "off": pl.get(f"{key}_off", 0)})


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
        ep["captions"] = [(b["_lt"][k], (b["_lt"][k + 1] if k + 1 < len(b["_lt"]) else b["_lt"][k] + 3), x)
                          for b in ep["blocks"] for k, x in enumerate(b["lines"])]
    resolve(ep)
    duration = tend + ep.get("tail", 10)
    st = Postcard(ep, W, H, duration)
    G.update(st=st, W=W, H=H, fps=fps)
    print(f"duration {duration:.1f}s; blocks at " + ", ".join(f"{b['id']}={b['t']:.1f}" for b in st.blocks))
    if args.stills:
        for x in args.stills.split(","):
            Image.frombytes("RGB", (W, H), render_frame(int(float(x) * fps))).save(
                os.path.join(outdir, f"still_{float(x):06.1f}.png"))
        thumbnail(ep, st, os.path.join(outdir, "still_thumb.jpg"))
        print("stills ->", outdir)
        return
    music = score.score(duration, st.sections(), [], bpm=ep.get("bpm", 96), seed=ep.get("music_seed", 91))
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
    if ch and not ch[0].startswith("0:00"):
        ch.insert(0, "0:00 " + ep.get("chapter0", "शुरुआत"))
    open(os.path.join(outdir, "chapters.txt"), "w", encoding="utf-8").write("\n".join(ch))
    creds = json.load(open(os.path.join(PHOTOS, "credits.json"), encoding="utf-8"))
    used = {p["f"] for b in st.blocks for p in b["_shots"]}
    used |= {b["pl"]["stamp"] for b in st.blocks if b["kind"] == "place"}
    used |= {r["stamp"] for b in st.blocks if b["kind"] == "outro" for r in b.get("rows", [])}
    used.add(ep["thumbnail"]["photo"])
    used |= set(ep["thumbnail"].get("stamps", []))
    lines = ["फ़ोटो क्रेडिट (Wikimedia Commons):"]
    seen = set()
    for f_, c in creds.items():
        if f_ in used and c["page"] not in seen:
            seen.add(c["page"])
            lines.append(f"- {c['title'][5:]} — {c['artist']} — {c['license']} — {c['page']}")
    lines += ["", "आवाज़: AI (Google Gemini TTS). संगीत: चैनल का अपना (सिंथेसाइज़्ड).",
              "नक्शा: © OpenStreetMap contributors (ODbL)."]
    open(os.path.join(outdir, "credits.txt"), "w", encoding="utf-8").write("\n".join(lines))
    json.dump({"blocks": [{"id": b["id"], "t": b["t"], "lt": b.get("_lt")} for b in ep["blocks"]],
               "captions": ep.get("captions", [])}, open(os.path.join(outdir, "timing.json"), "w"),
              ensure_ascii=False, indent=0)
    print(f"done in {time.time() - t0:.0f}s -> {out}")


if __name__ == "__main__":
    main()
