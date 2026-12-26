"""16:9 "बाज़ार की पर्ची" long video (YouTube, 1920×1080), a look of its own
(not the countdown, report-file, सफ़र ट्रैकर, स्नो रिपोर्ट, छुट्टी प्लानर, मेला पासपोर्ट, ब्लूप्रिंट, सूर्योदय ट्रैकर or
गाँव की चिट्ठी templates).

    python -m engine.bazaar episodes/<name>.json [--preview] [--stills 12,80] [--silent]

Look: an Indian market street. Full-screen photo (Ken Burns + push / cross transitions) under a string of festive
bunting that sways along the top, with marigold petals drifting down. Right column: a shop "रेट बोर्ड" chalkboard
with the official India map drawn in chalk, a chalk route that draws itself from market to market while a cloth
shopping bag (झोला) travels along it; below it a receipt printer that prints a "कच्चा बिल" for each market (fact rows
with dotted leaders, a barcode, then the shop's round seal thumps down), next to a swinging price tag made from the
market's photo. Left: a yellow price-tag badge that swings in, kraft-paper notes and a hanging wooden shop board
("कब और कैसे": timing + how to reach). Other blocks: hook (title, chips, the bag touring all markets), tips (kraft
tags that get a ₹ coin), outro (a spiral-notebook "शॉपिंग लिस्ट" ticked off with a pen), end.

place block: {"kind": "place", "pl": {n, name, short, city, lat, lon, tag (photo), badge, specs [{label, text | v unit,
line, off}], board {rows [[emoji, text]], fare}, map_line/off, bill_line/off, seal_line/off, board_line/off}}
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

from . import audio, graphics, score
from .journey import _background, _emoji, _kb  # noqa: F401
from .longform import _ts, _wrap, build_voice
from .postcard import RouteMap, _arc, _card_bg, _ink, _paper
from .recap import _cover, _fit
from .snow import F, _chip, _e
from .story import PHOTOS, ROOT, _alpha, _paste, _pop, grade
from .sunrise import _glow

G = {}
CHALK = (240, 238, 226)
BOARD = (34, 52, 44)
WOOD = (118, 74, 40)
KRAFT = (204, 162, 110)
MARI = (255, 150, 20)        # marigold
PINK = (232, 52, 120)
TEAL = (20, 150, 140)
YEL = (255, 214, 60)
INK = (40, 34, 30)
WHITE = (255, 255, 255)
GOLD = (255, 204, 90)
RED = (226, 56, 56)
SEAL = (40, 70, 160)
NAVY = (26, 30, 56)
MAPC = (1236, 54, 1896, 560)     # chalkboard
CARD = (1236, 588, 1896, 1010)   # printer + receipt + price tag


def _chalk_text(d, xy, txt, f, col=CHALK, a=235, anchor="lm"):
    x, y = xy
    d.text((x + 1, y + 1), txt, font=f, fill=col + (int(a * 0.35),), anchor=anchor)
    d.text((x, y), txt, font=f, fill=col + (a,), anchor=anchor)


def _tag_shape(w, h, col, hole=True, s=1.0):
    """Price-tag silhouette (rectangle with a pointed top and a hole), pointing up."""
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    k = int(w * 0.28)
    d.polygon([(0, k), (w // 2, 0), (w, k), (w, h), (0, h)], fill=col + (255,))
    if hole:
        r = max(4, int(w * 0.06))
        d.ellipse((w // 2 - r, k // 2 + r // 2 - r, w // 2 + r, k // 2 + r // 2 + r), fill=(0, 0, 0, 0))
    return im


def _price_tag(photo, w, h, s, label=None, fx=0.5, fy=0.5):
    """Hanging price tag with the market photo on it (white tag, photo window, label)."""
    tag = _tag_shape(w, h, (252, 248, 236), s=s)
    fp = os.path.join(PHOTOS, photo)
    src = grade(Image.open(fp).convert("RGB")) if os.path.exists(fp) else Image.new("RGB", (w, h), (120, 110, 90))
    k = int(w * 0.28)
    pad = int(w * 0.08)
    lab_h = int(h * 0.17) if label else 0
    ph = _cover(src, w - 2 * pad, h - k - pad * 2 - lab_h, fx, fy).convert("RGBA")
    tag.alpha_composite(ph, (pad, k + pad))
    d = ImageDraw.Draw(tag)
    if label:
        fl = F(max(14, int(lab_h * 0.55)), "ExtraBold")
        while d.textlength(label, font=fl) > w - 2 * pad and fl.size > 10:
            fl = F(int(fl.size * 0.9), "ExtraBold")
        d.text((w // 2, h - pad // 2 - lab_h // 2), label, font=fl, fill=INK, anchor="mm")
    out = Image.new("RGBA", (w + 20, h + 20), (0, 0, 0, 0))
    sh = Image.new("RGBA", out.size, (0, 0, 0, 0))
    sh.paste((0, 0, 0, 110), (8, 12), tag.getchannel("A"))
    out.alpha_composite(sh.filter(ImageFilter.GaussianBlur(5)))
    out.alpha_composite(tag, (4, 4))
    return out


def _badge_tag(text, s):
    """Yellow price-tag badge, lying sideways (hole on the left)."""
    f = F(38 * s, "ExtraBold")
    d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    tw = d0.textlength(text, font=f)
    h = int(76 * s)
    w = int(tw + 110 * s)
    im = Image.new("RGBA", (w + 20, h + 20), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    k = int(34 * s)
    poly = [(10, 10 + h // 2), (10 + k, 10), (10 + w, 10), (10 + w, 10 + h), (10 + k, 10 + h)]
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).polygon([(x + 4, y + 7) for x, y in poly], fill=(0, 0, 0, 120))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(5)))
    d.polygon(poly, fill=YEL + (255,), outline=(150, 110, 10, 255))
    r = int(8 * s)
    cx, cy = 10 + k + int(6 * s), 10 + h // 2
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(0, 0, 0, 0), outline=(150, 110, 10, 255), width=2)
    d.text((10 + k + int(28 * s) + (w - k - int(28 * s)) // 2, 10 + h // 2), text, font=f, fill=INK, anchor="mm")
    return im


def _seal(name, r, s, col=SEAL):
    im = Image.new("RGBA", (int(r * 2.3), int(r * 2.3)), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = r * 1.15
    lw = max(2, int(r * 0.07))
    d.ellipse((c - r, c - r, c + r, c + r), outline=col + (235,), width=lw)
    d.ellipse((c - r * 0.78, c - r * 0.78, c + r * 0.78, c + r * 0.78), outline=col + (235,), width=max(1, lw // 2))
    f1 = F(max(10, int(r * 0.24)), "Bold")
    d.text((c, c - r * 0.42), "बाज़ार", font=f1, fill=col + (235,), anchor="mm")
    fn = F(max(12, int(r * 0.32)), "ExtraBold")
    while d.textlength(name, font=fn) > r * 1.45 and fn.size > 10:
        fn = F(int(fn.size * 0.9), "ExtraBold")
    d.text((c, c + r * 0.02), name, font=fn, fill=col + (240,), anchor="mm")
    d.text((c, c + r * 0.46), "★ ★ ★", font=f1, fill=col + (230,), anchor="mm")
    a = np.asarray(im.getchannel("A")).astype(np.float32)
    rng = np.random.default_rng(len(name) + 3)
    a = a * (rng.random(a.shape) > 0.15)
    im.putalpha(Image.fromarray(a.astype(np.uint8)))
    return im


def _jhola(sz):
    """Cloth shopping bag icon."""
    im = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    w = sz
    d.arc((w * 0.28, w * 0.04, w * 0.72, w * 0.5), 180, 360, fill=(120, 60, 20, 255), width=max(2, sz // 12))
    d.rounded_rectangle((w * 0.14, w * 0.28, w * 0.86, w * 0.96), radius=sz // 10, fill=MARI + (255,), outline=(120, 60, 20, 255),
                        width=max(2, sz // 18))
    d.rectangle((w * 0.14, w * 0.62, w * 0.86, w * 0.72), fill=PINK + (255,))
    return im


def _kraft_note(head, text, s, maxw=560, seed=0):
    f = F(34 * s, "Bold")
    lines = _wrap(text, f, int(maxw * s))
    lh = int(46 * s)
    w = int(maxw * s + 60 * s)
    h = int(84 * s) + len(lines) * lh
    im = _card_bg(w, h, s, seed + 5, col=KRAFT, radius=int(6 * s))
    d = ImageDraw.Draw(im)
    p = 14
    hd = _chip("🛍️ " + head, 0.6 * s, fill=PINK, fg=WHITE, size=40)
    im.alpha_composite(hd, (p + int(22 * s), p + int(14 * s)))
    for k, li in enumerate(lines):
        d.text((p + int(26 * s), p + int(80 * s) + k * lh + lh // 2), li, font=f, fill=INK, anchor="lm")
    # twine
    d.line((p + w - int(60 * s), 0, p + w - int(40 * s), p + int(30 * s)), fill=(240, 230, 210, 255), width=max(2, int(3 * s)))
    return im


def _bunting(W, s, t):
    key = ("bunt", W)
    if key not in G:
        G[key] = []
    im = Image.new("RGBA", (W, int(90 * s)), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    n = 26
    cols = [MARI, PINK, TEAL, YEL, (130, 70, 200)]
    sag = 26 * s

    def y_at(x):
        u = (x % (W / 3)) / (W / 3)
        return int(8 * s + sag * math.sin(math.pi * u))
    pts = [(x, y_at(x)) for x in range(0, W + 8, 8)]
    d.line(pts, fill=(250, 240, 220, 230), width=max(2, int(3 * s)))
    for k in range(n):
        x = (k + 0.5) * W / n
        y = y_at(x)
        sw = math.sin(t * 1.6 + k * 0.9) * 0.18
        fw, fh = 34 * s, 44 * s
        tip = (x + math.sin(sw) * fh, y + math.cos(sw) * fh)
        d.polygon([(x - fw / 2, y), (x + fw / 2, y), tip], fill=cols[k % 5] + (240,))
    return im


# ------------------------------------------------------------------ state
class Bazaar:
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
        self.tag = _chip(ep.get("tag", "🛍️ बाज़ार की पर्ची"), 0.62 * s, fill=PINK, fg=WHITE, size=40)
        self.places = [b["pl"] for b in bl if b["kind"] == "place"]
        mw, mh = int((MAPC[2] - MAPC[0] - 40) * s), int((MAPC[3] - MAPC[1] - 92) * s)
        self.map = RouteMap(mw, mh)
        self.chalkmap = self._chalk_map()
        self.pts = [self.map.xy(p["lat"], p["lon"]) for p in self.places]
        self.captions = []
        f = F(44 * s, "Bold")
        for a, bb, txt in ep.get("captions", []):
            self.captions.append((a, bb, self._cap(txt, f)))
        for b in bl:
            self._prep(b)
        self.board = self._board()
        self.bag = _jhola(int(46 * s))

    def _chalk_map(self):
        base = self.map.base
        a = np.asarray(base.getchannel("A")).astype(np.float32) / 255
        rgb = np.asarray(base.convert("RGB")).astype(np.float32)
        edge = (rgb.mean(2) < 170).astype(np.float32) * a          # the brown border lines
        rng = np.random.default_rng(3)
        grain = 0.75 + 0.25 * rng.random(a.shape)
        alpha = np.clip(a * 40 + edge * 210 * grain, 0, 255)
        out = np.dstack([np.full(a.shape + (3,), CHALK, np.uint8), alpha.astype(np.uint8)])
        return Image.fromarray(out, "RGBA")

    def _cap(self, txt, f):
        s = self.s
        d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
        lines = _wrap(txt, f, int(980 * s))
        lh = int(60 * s)
        w = int(max(d0.textlength(x, font=f) for x in lines) + 60 * s)
        h = len(lines) * lh + int(24 * s)
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=int(h / 2 if len(lines) == 1 else 22 * s), fill=(30, 20, 26, 226))
        d.rounded_rectangle((int(12 * s), h - int(6 * s), w - int(12 * s), h - int(2 * s)), radius=2, fill=MARI + (255,))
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
            if not os.path.exists(fp):
                print("  MISSING PHOTO", f)
                im = Image.new("RGB", (w, h), (120, 100, 80))
            else:
                im = grade(Image.open(fp).convert("RGB"))
            if fit:
                s = self.s
                bg = _cover(im, int(w * 1.15), int(h * 1.15), 0.5, 0.5).filter(ImageFilter.GaussianBlur(28))
                bg = Image.blend(bg, Image.new("RGB", bg.size, (60, 30, 30)), 0.35)
                bw, bh = int(760 * s), int(660 * s)
                k = min(bw / im.width, bh / im.height)
                sm = im.resize((int(im.width * k), int(im.height * k)), Image.LANCZOS)
                pad = int(12 * s)
                fr = Image.new("RGB", (sm.width + 2 * pad, sm.height + 2 * pad), (252, 248, 236))
                fr.paste(sm, (pad, pad))
                bg.paste(fr, (int(680 * s) - fr.width // 2, int(560 * s) - fr.height // 2))
                G[key] = bg
            else:
                G[key] = _cover(im, int(w * 1.15), int(h * 1.15), fx, fy)
        return G[key]

    def _board(self):
        s = self.s
        w, h = int((MAPC[2] - MAPC[0]) * s), int((MAPC[3] - MAPC[1]) * s)
        p = 14
        im = Image.new("RGBA", (w + 2 * p, h + 2 * p), (0, 0, 0, 0))
        sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).rectangle((p + 5, p + 9, p + w + 5, p + h + 9), fill=(0, 0, 0, 140))
        im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(8)))
        wood = _paper(w, h, 13, col=WOOD)
        im.paste(wood, (p, p))
        fr = int(16 * s)
        rng = np.random.default_rng(8)
        bd = np.ones((h - 2 * fr, w - 2 * fr, 3), np.float32) * np.array(BOARD, np.float32)
        smudge = np.asarray(Image.fromarray((rng.random(((h - 2 * fr) // 8 + 1, (w - 2 * fr) // 8 + 1)) * 255).astype(np.uint8))
                            .resize((w - 2 * fr, h - 2 * fr), Image.BICUBIC)).astype(np.float32) / 255
        bd = bd + smudge[..., None] * 14
        im.paste(Image.fromarray(bd.clip(0, 255).astype(np.uint8), "RGB"), (p + fr, p + fr))
        d = ImageDraw.Draw(im)
        _chalk_text(d, (p + int(34 * s), p + int(50 * s)), "बाज़ार का नक्शा", F(32 * s, "ExtraBold"))
        _chalk_text(d, (p + w - int(34 * s), p + int(50 * s)), self.ep.get("route_label", "6 बाज़ार, 1 झोला"),
                    F(26 * s, "Bold"), col=YEL, anchor="rm")
        d.line((p + int(30 * s), p + int(76 * s), p + w - int(30 * s), p + int(76 * s)), fill=CHALK + (120,), width=2)
        im.alpha_composite(self.chalkmap, (p + int(20 * s), p + int(84 * s)))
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
            slot.append([b["t"] + x.get("at", 0), (x, _kraft_note(x.get("head", "जानकारी"), x["text"], s, seed=q))])
        slot.sort(key=lambda z: z[0])
        for q, z in enumerate(slot):
            nxt = slot[q + 1][0] - 0.25 if q + 1 < len(slot) else b["t1"] - 0.3
            z.append(min(nxt, z[0] + z[1][0].get("dur", 9.0)))
        b["_slot"] = slot
        k = b["kind"]
        if k == "place":
            pl = b["pl"]
            if pl.get("board"):
                b["_sign"] = _sign_img(self, pl["board"])
            if pl.get("badge"):
                b["_badge"] = _badge_tag(pl["badge"], s)
            b["_ptag"] = _price_tag(pl["tag"], int(176 * s), int(250 * s), s, label=pl["short"],
                                    fx=pl.get("tag_fx", 0.5), fy=pl.get("tag_fy", 0.5))
            b["_seal"] = _seal(pl["short"], int(54 * s), s)
            b["_bill"] = _bill_img(self, pl)
        if k == "hook":
            b["_minis"] = [_price_tag(p["tag"], int(128 * s), int(176 * s), s, label=None) for p in self.places]
            b["_t"] = [graphics.title_text(x, int(100 * s), fill=[WHITE, YEL][q % 2], stroke=NAVY, stroke_w=int(10 * s))
                       for q, x in enumerate(b.get("big_title", []))]
            b["_chips"] = [(x.get("at", 0), _chip(x["text"], 1.0 * s, fill=(255, 244, 220), fg=INK)) for x in b.get("chips", [])]
        if k in ("rules", "tips"):
            b["_list"] = _tag_rows(self, b.get("items", []))
            b["_ltitle"] = _fit(b.get("title", ""), int(1100 * s), int(66 * s), fill=YEL, stroke=NAVY)
        if k == "outro":
            b["_ltitle"] = _ink(b.get("title", ""), int(900 * s), int(50 * s), col=(30, 40, 110))
            if b.get("sum"):
                b["_sum"] = _fit(b["sum"], int(1400 * s), int(46 * s), fill=YEL, stroke=NAVY)
            b["_thumbs"] = []
            for r in b.get("rows", []):
                fp = os.path.join(PHOTOS, r["tag"])
                src = grade(Image.open(fp).convert("RGB")) if os.path.exists(fp) else Image.new("RGB", (90, 90), (99, 99, 99))
                sz = int(88 * s)
                th = _cover(src, sz, sz, 0.5, 0.5).convert("RGBA")
                m = Image.new("L", (sz, sz), 0)
                ImageDraw.Draw(m).ellipse((0, 0, sz - 1, sz - 1), fill=255)
                th.putalpha(m)
                b["_thumbs"].append(th)
        if k == "end":
            b["_etitle"] = graphics.title_text(b.get("title", "वीडियो पसंद आया?"), int(84 * s))
            b["_btns"] = [graphics.icon_pill("👍", "लाइक", int(44 * s)),
                          graphics.icon_pill("🔔", "सब्सक्राइब", int(44 * s), fill=RED, fg=WHITE, outline=WHITE)]
            b["_eask"] = _fit(b.get("ask", ""), int(self.W * 0.5), int(48 * s), fill=YEL) if b.get("ask") else None
            b["_minis"] = [_price_tag(p["tag"], int(190 * s), int(262 * s), s, label=p["short"]) for p in self.places]

    def block_at(self, t):
        for k, b in enumerate(self.blocks):
            if b["t"] <= t < b["t1"]:
                return k
        return len(self.blocks) - 1

    def sections(self):
        return [(b["t"], b["t1"], b.get("mood", {"hook": "hook", "end": "end"}.get(b["kind"], "travel")))
                for b in self.blocks]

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


# ------------------------------------------------------------------ chalkboard
def _chalkboard(frame, st, b, t, dt, at=0.4, active=None):
    s = st.s
    if dt < at:
        return
    im = st.board.copy()
    d = ImageDraw.Draw(im)
    p = 14
    mx, my = p + int(20 * s), p + int(84 * s)
    pts = [(mx + x, my + y) for x, y in st.pts]
    pos = st.route_pos(b, t)
    hook = b["kind"] == "hook"
    dash = int(11 * s)
    lw = max(2, int(4 * s))
    for k in range(len(pts) - 1):
        if pos <= k:
            break
        u1 = min(1.0, pos - k)
        n = 40
        seg = [_arc(pts[k], pts[k + 1], u1 * j / n, bend=-0.2)[:2] for j in range(n + 1)]
        acc = 0.0
        for j in range(n):
            (x0, y0), (x1, y1) = seg[j], seg[j + 1]
            if int(acc / dash) % 2 == 0:
                d.line((x0, y0, x1, y1), fill=YEL + (230,), width=lw)
            acc += math.hypot(x1 - x0, y1 - y0)
    for q, (x, y) in enumerate(pts):
        visited = pos >= q - 0.02
        is_act = active is not None and st.places[q] is active
        if is_act and visited:
            ph = (t * 0.9) % 1.0
            rr = int(16 * s * (1.2 + 2.2 * ph))
            d.ellipse((x - rr, y - rr, x + rr, y + rr), outline=YEL + (int(220 * (1 - ph)),), width=max(2, int(3 * s)))
        r = int((13 if is_act else 10) * s)
        if visited:
            d.ellipse((x - r, y - r, x + r, y + r), fill=PINK + (255,), outline=CHALK + (255,), width=max(2, int(3 * s)))
            d.text((x, y + 1), str(q + 1), font=F(max(10, int(r * 1.3)), "ExtraBold"), fill=WHITE, anchor="mm")
        else:
            d.ellipse((x - r, y - r, x + r, y + r), outline=CHALK + (220,), width=max(2, int(3 * s)))
        pl = st.places[q]
        if is_act or visited and (hook or active is None):
            side = pl.get("label_side", "r")
            tx = x + int(18 * s) if side == "r" else x - int(18 * s)
            _chalk_text(d, (tx, y + int(pl.get("label_dy", 0) * s)), pl["short"], F((24 if is_act else 20) * s, "ExtraBold"),
                        anchor="lm" if side == "r" else "rm")
    if pos > -0.999 and len(pts) > 1:
        if pos < 0:
            x1, y1 = pts[0]
            x, y, _ = _arc((x1 + 140 * s, y1 - 120 * s), (x1, y1), pos + 1)
        else:
            k = min(int(pos), len(pts) - 2)
            x, y, _ = _arc(pts[k], pts[k + 1], min(1.0, pos - k), bend=-0.2)
        bob = math.sin(t * 3.0) * 3 * s
        bag = st.bag.rotate(math.sin(t * 2.2) * 8, resample=Image.BICUBIC, expand=True)
        im.alpha_composite(bag, (int(x - bag.width * 0.95), int(y - bag.height * 1.05 + bob)))
    u = _e((dt - at) / 0.6)
    x0, y0 = int(MAPC[0] * s) - p, int(MAPC[1] * s) - p
    _paste(frame, _alpha(im, u), int(x0 + (1 - u) * 160 * s), y0)


# ------------------------------------------------------------------ receipt + price tag
def _bill_img(st, pl):
    s = st.s
    w = int(430 * s)
    rows = pl.get("specs", [])
    lh = int(60 * s)
    h = int(150 * s) + lh * len(rows) + int(120 * s)
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    zz = int(10 * s)
    poly = [(0, 0), (w, 0), (w, h - zz)]
    n = 18
    for k in range(n, -1, -1):
        poly.append((w * k / n, h - (zz if k % 2 == 0 else 0)))
    poly.append((0, h - zz))
    d.polygon(poly, fill=(253, 252, 246, 255))
    f0 = F(22 * s, "Bold")
    d.text((w // 2, int(24 * s)), "कच्चा बिल", font=f0, fill=(120, 110, 100), anchor="mm")
    fn = F(36 * s, "ExtraBold")
    nm = pl["name"]
    while d.textlength(nm, font=fn) > w - 40 * s and fn.size > 16:
        fn = F(int(fn.size * 0.9), "ExtraBold")
    d.text((w // 2, int(64 * s)), nm, font=fn, fill=INK, anchor="mm")
    d.text((w // 2, int(102 * s)), pl.get("city", ""), font=F(24 * s, "Bold"), fill=(110, 100, 90), anchor="mm")
    y = int(126 * s)
    for x in range(int(16 * s), w - int(16 * s), int(12 * s)):
        d.line((x, y, x + int(6 * s), y), fill=(150, 140, 130), width=2)
    pl["_bill_rows_y"] = int(140 * s)
    yb = h - int(110 * s)
    for x in range(int(16 * s), w - int(16 * s), int(12 * s)):
        d.line((x, yb, x + int(6 * s), yb), fill=(150, 140, 130), width=2)
    rng = random.Random(len(nm))
    x = int(40 * s)
    while x < w - int(40 * s):
        bw = rng.choice([2, 2, 3, 4, 6]) * s * 0.9
        d.rectangle((x, yb + int(18 * s), x + bw, yb + int(62 * s)), fill=INK)
        x += bw + rng.choice([2, 3, 4]) * s
    d.text((w // 2, yb + int(82 * s)), "धन्यवाद, फिर आइए!", font=F(22 * s, "Bold"), fill=(110, 100, 90), anchor="mm")
    return im


def _receipt(frame, st, b, t, dt):
    s = st.s
    pl = b["pl"]
    at = pl.get("bill_at", 0.8)
    if dt < at:
        return
    W0, H0 = int((CARD[2] - CARD[0]) * s), int((CARD[3] - CARD[1]) * s)
    im = Image.new("RGBA", (W0, H0), (0, 0, 0, 0))
    bill = b["_bill"].copy()
    d = ImageDraw.Draw(bill)
    rows = pl.get("specs", [])
    lh = int(60 * s)
    y = pl["_bill_rows_y"]
    fr = F(27 * s, "Bold")
    fv = F(32 * s, "ExtraBold")
    bw = bill.width
    for r in rows:
        ra = r.get("at", 0)
        if dt >= ra:
            u = _e((dt - ra) / 0.5)
            a = int(255 * u)
            d.text((int(20 * s), y + lh // 2), r["label"], font=fr, fill=(90, 80, 70, a), anchor="lm")
            if "v" in r:
                v = r["v"] * _e((dt - ra) / 1.0)
                txt = (f"{v:.{r.get('dec', 0)}f}" if r.get("dec") else f"{int(round(v)):,}") + " " + r.get("unit", "")
            else:
                txt = r["text"]
            txt = txt.strip()
            tw = d.textlength(txt, font=fv)
            lwid = d.textlength(r["label"], font=fr)
            x0, x1 = int(28 * s + lwid), int(bw - 24 * s - tw)
            for xx in range(x0, x1, int(9 * s)):
                d.ellipse((xx, y + lh // 2 + int(10 * s), xx + 3, y + lh // 2 + int(13 * s)), fill=(150, 140, 130, a))
            d.text((bw - int(20 * s), y + lh // 2), txt, font=fv, fill=INK + (a,), anchor="rm")
        y += lh
    sa = pl.get("seal_at", at + 3)
    if dt >= sa:
        v = (dt - sa) / 0.22
        sc = 1.0 + 0.7 * max(0.0, 1 - v)
        sl = b["_seal"]
        s2 = sl.resize((max(2, int(sl.width * sc)), max(2, int(sl.height * sc))), Image.LANCZOS).rotate(-14, expand=True,
                                                                                                        resample=Image.BICUBIC)
        bill.alpha_composite(_alpha(s2, min(1.0, v * 1.4) * 0.9), (int(bw * 0.70 - s2.width / 2), int(bill.height - 66 * s - s2.height / 2)))
    # printer: the bill feeds out of the slot
    pr_h = int(46 * s)
    feed = _e((dt - at) / 1.8)
    vis = int(bill.height * feed)
    bx = int(14 * s)
    if vis > 2:
        part = bill.crop((0, bill.height - vis, bw, bill.height))
        shd = Image.new("RGBA", (part.width + 16, part.height + 16), (0, 0, 0, 0))
        shd.paste((0, 0, 0, 110), (6, 10), part.getchannel("A"))
        im.alpha_composite(shd.filter(ImageFilter.GaussianBlur(5)), (bx - 6, pr_h - 6))
        im.alpha_composite(part, (bx, pr_h - 4))
    dd = ImageDraw.Draw(im)
    dd.rounded_rectangle((0, 0, bw + 2 * bx, pr_h), radius=int(12 * s), fill=(44, 44, 52, 255))
    dd.rectangle((bx - 4, pr_h - int(12 * s), bx + bw + 4, pr_h - int(6 * s)), fill=(10, 10, 12, 255))
    led = (90, 230, 120) if int(t * 2) % 2 == 0 else (40, 120, 60)
    dd.ellipse((bw + 2 * bx - int(30 * s), int(14 * s), bw + 2 * bx - int(16 * s), int(28 * s)), fill=led + (255,))
    dd.text((int(18 * s), pr_h // 2 - int(3 * s)), "बिल प्रिंटर", font=F(20 * s, "Bold"), fill=(200, 200, 210), anchor="lm")
    # price tag swinging on a string at the right
    tg = b["_ptag"]
    ang = math.sin(t * 1.4) * 6 * math.exp(-max(0.0, dt - at - 1.0) * 0.05) + 2
    hx, hy = int(W0 - tg.width / 2 - 10 * s), int(8 * s)
    tr = tg.rotate(ang, resample=Image.BICUBIC, expand=True, center=(tg.width / 2, int(tg.width * 0.14)))
    dd.line((hx, 0, hx, hy + int(30 * s)), fill=(240, 230, 210, 255), width=max(2, int(3 * s)))
    im.alpha_composite(tr, (int(hx - tr.width / 2), hy))
    u = _e((dt - at) / 0.5)
    _paste(frame, _alpha(im, u), int(CARD[0] * s), int(CARD[1] * s + (1 - u) * 120 * s))


def _hooktags(frame, st, b, t, dt):
    s = st.s
    at = b.get("map_at", 0.8) + 0.6
    if dt < at:
        return
    W0 = int((CARD[2] - CARD[0]) * s)
    ms = b["_minis"]
    d = ImageDraw.Draw(frame)
    y0 = int(CARD[1] * s + 20 * s)
    d.line((int(CARD[0] * s), y0, int(CARD[2] * s), y0), fill=(240, 230, 210, 255), width=max(2, int(3 * s)))
    for q, m in enumerate(ms):
        ra = at + 0.3 + q * 0.4
        if dt < ra:
            continue
        cx = int(CARD[0] * s + W0 * (q % 3 * 2 + 1) / 6)
        row = q // 3
        yy = y0 + row * int(200 * s)
        if row:
            d.line((cx, y0, cx, yy), fill=(240, 230, 210, 200), width=2)
        ang = math.sin(t * 1.5 + q) * 7 * min(1.0, (dt - ra) * 2)
        mm = m.rotate(ang, resample=Image.BICUBIC, expand=True, center=(m.width / 2, int(m.width * 0.14)))
        u = _e((dt - ra) / 0.4)
        _paste(frame, _alpha(mm, u), int(cx - mm.width / 2), int(yy - (1 - u) * 60 * s))


# ------------------------------------------------------------------ shop sign (left)
def _sign_img(st, cd):
    s = st.s
    w = int(610 * s)
    rows = cd.get("rows", [])
    f = F(32 * s, "Bold")
    lines = []
    for e, txt in rows:
        for q, li in enumerate(_wrap(txt, f, int(470 * s))):
            lines.append((e if q == 0 else None, li))
    lh = int(46 * s)
    h = int(90 * s) + len(lines) * lh + (int(82 * s) if cd.get("fare") else int(20 * s))
    p = 14
    chain = int(40 * s)
    im = Image.new("RGBA", (w + 2 * p, h + 2 * p + chain), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for cx in (p + int(70 * s), p + w - int(70 * s)):
        for yy in range(0, chain + int(6 * s), int(10 * s)):
            d.ellipse((cx - int(5 * s), yy, cx + int(5 * s), yy + int(10 * s)), outline=(200, 190, 170, 255), width=2)
    card = _card_bg(w, h, s, 31, col=(150, 96, 52), radius=int(10 * s))
    cd_ = ImageDraw.Draw(card)
    cd_.rounded_rectangle((p + int(10 * s), p + int(10 * s), p + w - int(10 * s), p + h - int(10 * s)), radius=int(8 * s),
                          outline=(250, 220, 160, 200), width=2)
    _chalk_text(cd_, (p + int(28 * s), p + int(44 * s)), cd.get("head", "कब और कैसे"), F(32 * s, "ExtraBold"), col=YEL)
    y = p + int(84 * s)
    for e, li in lines:
        if e:
            em = _emoji(e, int(32 * s))
            if em.width > 44 * s:
                em = em.resize((int(44 * s), max(1, int(em.height * 44 * s / em.width))), Image.LANCZOS)
            card.alpha_composite(em, (p + int(26 * s), y + (lh - em.height) // 2))
        cd_.text((p + int(84 * s), y + lh // 2), li, font=f, fill=(255, 246, 228), anchor="lm")
        y += lh
    if cd.get("fare"):
        c = _chip(cd["fare"], 0.8 * s, fill=YEL, fg=INK, size=40)
        card.alpha_composite(c, (p + int(26 * s), y + int(12 * s)))
    im.alpha_composite(card, (0, chain))
    return im


def _sign(frame, st, b, t, dt):
    s = st.s
    im = b.get("_sign")
    if im is None:
        return
    at = b["pl"].get("board_at", 99)
    if dt < at:
        return
    u = _e((dt - at) / 0.6)
    ang = math.sin((dt - at) * 3.0) * 6 * math.exp(-(dt - at) * 0.9) + math.sin(t * 0.8) * 0.6
    im2 = im.rotate(ang, resample=Image.BICUBIC, expand=True, center=(im.width / 2, 0))
    x = int(36 * s)
    y = int(276 * s + (1 - u) * 340 * s)
    _paste(frame, _alpha(im2, u), x, y)


# ------------------------------------------------------------------ lists
def _tag_rows(st, items):
    s = st.s
    out = []
    f = F(42 * s, "Bold")
    for x in items:
        lines = _wrap(x["text"], f, int(860 * s))
        lh = int(54 * s)
        h = len(lines) * lh + int(34 * s)
        w = int(1100 * s)
        im = _card_bg(w, h, s, len(x["text"]), col=KRAFT, radius=int(10 * s))
        d = ImageDraw.Draw(im)
        p = 14
        r = int(10 * s)
        d.ellipse((p + int(22 * s) - r, p + h // 2 - r, p + int(22 * s) + r, p + h // 2 + r), fill=(0, 0, 0, 0),
                  outline=(120, 80, 40, 255), width=2)
        em = _emoji(x.get("e", "📌"), int(44 * s))
        if em.width > 56 * s:
            em = em.resize((int(56 * s), max(1, int(em.height * 56 * s / em.width))), Image.LANCZOS)
        im.alpha_composite(em, (p + int(110 * s), p + (h - em.height) // 2))
        for q, li in enumerate(lines):
            d.text((p + int(184 * s), p + int(17 * s) + q * lh + lh // 2), li, font=f, fill=INK, anchor="lm")
        out.append((x.get("at", 0), im))
    return out


def _coin(r):
    im = Image.new("RGBA", (2 * r + 4, 2 * r + 4), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((2, 2, 2 * r + 2, 2 * r + 2), fill=(240, 190, 60, 255), outline=(150, 100, 20, 255), width=max(2, r // 6))
    d.ellipse((2 + r * 0.25, 2 + r * 0.25, 2 + r * 1.75, 2 + r * 1.75), outline=(200, 140, 30, 255), width=max(1, r // 10))
    d.text((r + 2, r + 2), "₹", font=F(int(r * 1.1), "ExtraBold"), fill=(120, 70, 10), anchor="mm")
    return im


def _check_list(frame, st, b, t, dt):
    s = st.s
    tl = b["_ltitle"]
    x, y = int(60 * s), int(150 * s)
    _paste(frame, _alpha(tl, _e(dt / 0.4)), x, y)
    y += tl.height + int(10 * s)
    cn = G.setdefault(("coin", st.W), _coin(int(26 * s)))
    for at, im in b["_list"]:
        if dt >= at:
            u = _e((dt - at) / 0.45)
            ux = int(x - (1 - u) * 260 * s)
            _paste(frame, _alpha(im, u), ux, y)
            v = (dt - at - 0.5) / 0.35
            if v > 0:
                cx = ux + int(72 * s)
                cy = y + im.height // 2 - int((1 - min(1.0, v)) ** 2 * 160 * s)
                c2 = cn.rotate(-min(1.0, v) * 360, resample=Image.BICUBIC)
                frame.alpha_composite(c2, (int(cx - c2.width / 2), int(cy - c2.height / 2)))
        y += im.height + int(6 * s)


# ------------------------------------------------------------------ outro: shopping list notebook
def _outro(frame, st, b, t, dt):
    s = st.s
    W = st.W
    w, h = int(1180 * s), int(880 * s)
    x0, y0 = (W - w) // 2, int(110 * s)
    key = ("note", W)
    rows = b.get("rows", [])
    p = 14
    rh = int(116 * s)
    top = int(140 * s)
    if key not in G:
        im = _card_bg(w, h, s, 41, col=(250, 248, 238), radius=int(10 * s))
        d = ImageDraw.Draw(im)
        for k in range(14):
            yy = p + int(120 * s) + k * int(49 * s)
            d.line((p + int(20 * s), yy, p + w - int(20 * s), yy), fill=(170, 190, 225, 160), width=1)
        d.line((p + int(120 * s), p, p + int(120 * s), p + h), fill=(235, 120, 120, 170), width=2)
        for k in range(16):                       # spiral binding
            cx = p + int(60 * s) + k * (w - int(120 * s)) // 15
            d.ellipse((cx - int(9 * s), p - int(16 * s), cx + int(9 * s), p + int(16 * s)), outline=(120, 120, 130, 255), width=max(2, int(4 * s)))
        tl = b["_ltitle"]
        im.alpha_composite(tl, (p + int(150 * s), p + int(40 * s)))
        G[key] = im
    im = G[key].copy()
    d = ImageDraw.Draw(im)
    fn = F(42 * s, "ExtraBold")
    fb = F(33 * s, "Bold")
    for q, r in enumerate(rows):
        ra = r.get("at", 99)
        if dt < ra:
            continue
        u = _e((dt - ra) / 0.5)
        a = int(255 * u)
        yy = p + top + q * rh
        th = b["_thumbs"][q]
        im.alpha_composite(_alpha(th, u), (p + int(150 * s), yy + (rh - th.height) // 2))
        d.text((p + int(256 * s), yy + rh // 2 - int(20 * s)), r["name"], font=fn, fill=(30, 40, 110, a), anchor="lm")
        d.text((p + int(256 * s), yy + rh // 2 + int(26 * s)), r.get("buy", ""), font=fb, fill=(90, 80, 70, a), anchor="lm")
        v = _e((dt - ra - 0.6) / 0.35)
        if v > 0:                                  # pen tick
            cx, cy = p + int(70 * s), yy + rh // 2
            pts = [(cx - 20 * s, cy), (cx - 6 * s, cy + 16 * s), (cx + 26 * s, cy - 22 * s)]
            L1 = math.hypot(pts[1][0] - pts[0][0], pts[1][1] - pts[0][1])
            L2 = math.hypot(pts[2][0] - pts[1][0], pts[2][1] - pts[1][1])
            lv = v * (L1 + L2)
            if lv <= L1:
                e = (pts[0][0] + (pts[1][0] - pts[0][0]) * lv / L1, pts[0][1] + (pts[1][1] - pts[0][1]) * lv / L1)
                d.line([pts[0], e], fill=(200, 30, 50, 255), width=max(3, int(6 * s)))
            else:
                k2 = (lv - L1) / L2
                e = (pts[1][0] + (pts[2][0] - pts[1][0]) * k2, pts[1][1] + (pts[2][1] - pts[1][1]) * k2)
                d.line([pts[0], pts[1], e], fill=(200, 30, 50, 255), width=max(3, int(6 * s)), joint="curve")
    u = _e(dt / 0.7)
    _paste(frame, _alpha(im, u), x0 - p, int(y0 - p + (1 - u) * 60 * s))
    if "_sum" in b:
        sa = b.get("sum_at", 99)
        if dt >= sa:
            _pop(frame, b["_sum"], W / 2, y0 + h - int(30 * s), dt - sa, 0.4)


# ------------------------------------------------------------------ decor
def _decor(frame, st, t):
    W, H, s = st.W, st.H, st.s
    mk = ("petal", W)
    if mk not in G:
        ps = []
        for k, col in enumerate([MARI, (255, 120, 0), YEL, PINK]):
            im = Image.new("RGBA", (int(26 * s), int(16 * s)), (0, 0, 0, 0))
            ImageDraw.Draw(im).ellipse((0, 0, im.width - 1, im.height - 1), fill=col + (220,))
            ps.append(im)
        G[mk] = ps
    rng = random.Random(21)
    for k in range(20):
        x0 = rng.uniform(0, W * 0.64)
        sp = rng.uniform(26, 60) * s
        ph = rng.uniform(0, 1000)
        y = (t * sp + ph * sp) % (H * 1.1) - 40 * s
        x = x0 + math.sin(t * 0.9 + ph) * 40 * s
        pt = G[mk][k % 4].rotate((t * 80 + ph * 10) % 360, expand=True, resample=Image.BICUBIC)
        frame.alpha_composite(_alpha(pt, 0.85), (int(x), int(y)))
    frame.alpha_composite(_bunting(W, s, t), (0, 0))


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
        g = np.clip((0.16 - ys) / 0.16, 0, 1) * 120 + np.clip((ys - 0.74) / 0.26, 0, 1) ** 1.3 * 140
        g = np.maximum(g, np.clip((0.34 - xs) / 0.34, 0, 1) * 80)
        G["shade"] = Image.fromarray(np.dstack([np.full((H, W, 3), (34, 14, 20), np.uint8), g.astype(np.uint8)]), "RGBA")
        G["warm"] = Image.new("RGBA", (W, H), (255, 190, 120, 18))
    frame.alpha_composite(G["warm"])
    frame.alpha_composite(G["shade"])
    if kind == "end":
        frame.alpha_composite(Image.new("RGBA", (W, H), (40, 20, 28, int(226 * _e(dt / 0.5)))))
        _decor(frame, st, t)
        sz = int(280 * s)
        lg = G.setdefault(("logo_big", W), st.logo_src.resize((sz, sz), Image.LANCZOS))
        gl = G.setdefault(("logo_glow", W), _glow(int(220 * s), GOLD, 110))
        frame.alpha_composite(gl, (int(W * 0.27 - gl.width / 2), int(H * 0.29 - gl.height / 2)))
        _pop(frame, lg, W * 0.27, H * 0.29, dt, 0.5)
        _pop(frame, b["_etitle"], W * 0.27, H * 0.52, dt - 0.2)
        bt = b["_btns"]
        x = W * 0.27 - (sum(z.width for z in bt) + 30 * s) / 2
        for q, z in enumerate(bt):
            _pop(frame, z, x + z.width / 2, H * 0.66, dt - 0.4 - 0.15 * q)
            x += z.width + 30 * s
        if b["_eask"] is not None:
            _pop(frame, b["_eask"], W * 0.27, H * 0.80, dt - 0.8)
        d = ImageDraw.Draw(frame)
        for row in range(2):
            yl = int(H * (0.16 + 0.42 * row))
            d.line((int(W * 0.56), yl, int(W * 0.98), yl), fill=(240, 230, 210, 255), width=max(2, int(3 * s)))
        for q, m in enumerate(b["_minis"]):
            ra = 0.5 + q * 0.25
            if dt < ra:
                continue
            cx = int(W * (0.62 + 0.15 * (q % 3)))
            yy = int(H * (0.16 + 0.42 * (q // 3)))
            ang = math.sin(t * 1.4 + q * 1.3) * 6 * min(1.0, (dt - ra) * 2)
            mm = m.rotate(ang, resample=Image.BICUBIC, expand=True, center=(m.width / 2, int(m.width * 0.14)))
            u = _e((dt - ra) / 0.4)
            _paste(frame, _alpha(mm, u), int(cx - mm.width / 2), int(yy - (1 - u) * 80 * s))
        frame.alpha_composite(st.logo, (int(30 * s), int(40 * s)))
        return frame.convert("RGB").tobytes()
    _decor(frame, st, t)
    if kind == "hook":
        y = int(200 * s)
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
        _chalkboard(frame, st, b, t, dt, at=b.get("map_at", 0.8))
        _hooktags(frame, st, b, t, dt)
    elif kind in ("rules", "tips"):
        _check_list(frame, st, b, t, dt)
    elif kind == "outro":
        _outro(frame, st, b, t, dt)
    elif kind == "place":
        pl = b["pl"]
        _chalkboard(frame, st, b, t, dt, at=pl.get("panel_at", 0.3), active=pl)
        _receipt(frame, st, b, t, dt)
        _sign(frame, st, b, t, dt)
        for t0, (x, im), t1 in b["_slot"]:
            t1 = min(t1, b["t"] + pl.get("board_at", 1e9) - 0.1)
            if t0 <= t < t1:
                q = _e((t - t0) / 0.4) * (1 - _e((t - t1 + 0.35) / 0.35))
                _paste(frame, _alpha(im, q), int(50 * s - (1 - q) * 80 * s), int(272 * s))
    frame.alpha_composite(st.logo, (int(30 * s), int(40 * s)))
    frame.alpha_composite(st.tag, (int(30 * s) + st.logo.width + int(14 * s), int(68 * s)))
    if kind == "place" and b.get("_badge") is not None:
        bd = b["_badge"]
        at = b["pl"].get("badge_at", 2.0)
        if dt >= at:
            u = _e((dt - at) / 0.4)
            ang = math.sin((dt - at) * 4) * 10 * math.exp(-(dt - at) * 1.2) - 3
            b2 = bd.rotate(ang, resample=Image.BICUBIC, expand=True, center=(int(30 * s), bd.height / 2))
            _paste(frame, _alpha(b2, u), int(40 * s - (1 - u) * 200 * s), int(156 * s))
    for a, bb, im in st.captions:
        if a <= t < bb:
            cxp = W * 0.33 if kind in ("place", "hook") else W * 0.5
            _paste(frame, im, int(cxp - im.width / 2), int(H * 0.975 - im.height))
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
    im.alpha_composite(Image.fromarray(np.dstack([np.full((H, W, 3), (34, 14, 20), np.uint8),
                                                  np.repeat(g, H, 0).astype(np.uint8)]), "RGBA"))
    im.alpha_composite(_bunting(W, 0.8, 0.3), (0, 0))
    d = ImageDraw.Draw(im)
    for q, sp in enumerate(th.get("tags", [])):
        cx = W - 150 - q * 220
        d.line((cx, 40, cx, 110), fill=(240, 230, 210), width=3)
        tg = _price_tag(sp, 200, 290, 1.0).rotate([5, -6, 3][q % 3], expand=True, resample=Image.BICUBIC)
        im.alpha_composite(tg, (cx - tg.width // 2, 100))
    y = 70
    for q, li in enumerate(th["lines"]):
        z = _fit(li, 700, [84, 140, 62][q % 3], fill=[WHITE, YEL, (255, 240, 220)][q % 3], stroke=NAVY)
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
        for key in ("panel", "map", "bill", "badge", "seal", "board"):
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
    st = Bazaar(ep, W, H, duration)
    G.update(st=st, W=W, H=H, fps=fps)
    print(f"duration {duration:.1f}s; blocks at " + ", ".join(f"{b['id']}={b['t']:.1f}" for b in st.blocks))
    if args.stills:
        for x in args.stills.split(","):
            Image.frombytes("RGB", (W, H), render_frame(int(float(x) * fps))).save(
                os.path.join(outdir, f"still_{float(x):06.1f}.png"))
        thumbnail(ep, st, os.path.join(outdir, "still_thumb.jpg"))
        print("stills ->", outdir)
        return
    music = score.score(duration, st.sections(), [], bpm=ep.get("bpm", 100), seed=ep.get("music_seed", 101))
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
    json.dump({"blocks": [{"id": b["id"], "t": b["t"], "lt": b.get("_lt")} for b in ep["blocks"]],
               "captions": ep.get("captions", [])}, open(os.path.join(outdir, "timing.json"), "w"),
              ensure_ascii=False, indent=0)
    print(f"done in {time.time() - t0:.0f}s -> {out}")


if __name__ == "__main__":
    main()
