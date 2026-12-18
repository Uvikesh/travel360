"""16:9 "स्नो रिपोर्ट" long video (YouTube, 1920×1080) — a winter weather-studio look of its own
(not the countdown, report-file or सफ़र ट्रैकर templates).

    python -m engine.snow episodes/<name>.json [--preview] [--stills 12,80] [--silent]

Look: full-screen snowy photo (Ken Burns + push / cross transitions) with snow falling ALL the time (three
parallax layers), a frosted-glass "स्नो रिपोर्ट कार्ड" on the right (India map that zooms onto a pulsing pin,
altitude meter with a mountain silhouette and a rising marker, five snowflakes that fill for the snow chance, and
a wallet that counts the cost up as each bill line appears), a paper bill on the left that types itself out and
gets an "अनुमान" stamp, a "कैसे पहुँचें" route strip where a bus / train / jeep drives from stop to stop, frosty
fact cards, and countdown dots 7 → 1 at the top. Each place opens with a big rank card (#7 … #1).

Block kinds: hook (big_title, chips, tag {text, line}), rules (title, items [{e, text, line}]),
place (place {...}, notes, shots), tips (title, items), outro (leaderboard of all places), end.
place = {rank, name, state, sid (map state id), lat, lon, alt, alt_line, alt2 {v, label, line}, snow (0-5), snow_line,
         route [{name, mode (bus|train|jeep|taxi|walk|gondola), line, off}], bill [{item, price, line, off}],
         total, total_line}
Common: shots [{f, fx, fy, fit, line, off}], notes [{head, text, line, off, dur}], chapter, part, lines.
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
from .journey import _background, _emoji, _kb  # noqa: F401  (shared camera moves / transitions)
from .longform import _ts, _wrap, build_voice
from .recap import _cover, _fit
from .story import PHOTOS, ROOT, _alpha, _paste, _pop, ease_out_back, grade, smooth

G = {}
NAVY = (8, 22, 44)
ICE = (150, 215, 255)
ICE2 = (205, 236, 255)
YEL = (255, 206, 40)
WHITE = (255, 255, 255)
BLACK = (16, 18, 24)
RED = (222, 46, 52)
PAPER = (252, 249, 240)
INK = (30, 34, 44)
PANEL = (1290, 110, 1890, 1010)
MODE_E = {"bus": "🚌", "train": "🚆", "jeep": "🚙", "taxi": "🚕", "walk": "🥾", "gondola": "🚡"}


def F(size, w="ExtraBold"):
    return graphics.font(int(size), weight=w)


def _fitH(text, maxw, size, minsize=24, fill=WHITE, stroke=NAVY):
    """_fit, but always with the Hindi font (it has ₹)."""
    while True:
        im = graphics.title_text(text, size, fill=fill, stroke=stroke, hindi=True)
        if im.width <= maxw or size <= minsize:
            return im
        size -= 4


def _e(x):
    return smooth(min(1.0, max(0.0, x)))


def _rs(n):
    """Indian digit grouping: 12500 -> '12,500'."""
    n = int(round(n))
    s = str(abs(n))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts + [tail])
    return s


def _chip(text, s, fill=ICE, fg=NAVY, size=40):
    """Pill; a leading emoji (before the first space) is drawn with the emoji font, ❄ as a drawn flake."""
    f = F(size * s, "Bold")
    em = None
    head, _, rest = text.partition(" ")
    if rest and head and not any("\u0900" <= ch <= "\u097f" or ch.isalnum() or ch in "₹#" for ch in head):
        em = _flake_icon(int(size * 0.42 * s), fg) if head.startswith("❄") else _emoji(head, int(size * 1.0 * s))
        text = rest
    d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    ew = em.width + int(10 * s) if em is not None else 0
    w = int(d0.textlength(text, font=f) + 44 * s + ew)
    h = int(size * 1.55 * s)
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, w - 1, h - 1), radius=h // 2, fill=fill + (255,))
    if em is not None:
        im.alpha_composite(em, (int(22 * s), (h - em.height) // 2))
    d.text((int(22 * s) + ew + (w - int(44 * s) - ew) // 2, h // 2 + int(2 * s)), text, font=f, fill=fg, anchor="mm")
    return im


def _flake_icon(r, col=WHITE, a=255, lw=None):
    """A drawn six-arm snowflake (no emoji font needed), radius r."""
    lw = lw or max(2, int(r / 6))
    im = Image.new("RGBA", (2 * r + 8, 2 * r + 8), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = r + 4
    for k in range(6):
        ang = math.pi / 3 * k + math.pi / 2
        x, y = c + r * math.cos(ang), c - r * math.sin(ang)
        d.line((c, c, x, y), fill=col + (a,), width=lw)
        for u in (0.55,):
            bx, by = c + r * u * math.cos(ang), c - r * u * math.sin(ang)
            for sgn in (-1, 1):
                a2 = ang + sgn * math.pi / 4
                d.line((bx, by, bx + r * 0.32 * math.cos(a2), by - r * 0.32 * math.sin(a2)), fill=col + (a,), width=lw)
    d.ellipse((c - lw, c - lw, c + lw, c + lw), fill=col + (a,))
    return im


# ------------------------------------------------------------------ snow particles
def _snow_sprites(s):
    out = []
    for rad, blur in ((2.0, 0.6), (3.2, 1.0), (5.0, 1.8), (8.0, 3.2)):
        r = max(1, int(rad * s))
        pad = int(blur * 3 * s) + 2
        im = Image.new("RGBA", (2 * (r + pad),) * 2, (255, 255, 255, 0))
        ImageDraw.Draw(im).ellipse((pad, pad, pad + 2 * r, pad + 2 * r), fill=(255, 255, 255, 235))
        out.append(im.filter(ImageFilter.GaussianBlur(blur * s)))
    return out


def _snow(frame, st, t, amount):
    W, H = st.W, st.H
    n = int(len(st.flakes) * amount)
    sp = st.sprites
    for k in range(n):
        x0, y0, v, layer, ph, amp = st.flakes[k]
        y = (y0 + v * t) % (H + 60) - 30
        x = (x0 + amp * math.sin(t * (0.6 + layer * 0.15) + ph) + 18 * t * (1 + layer)) % (W + 40) - 20
        im = sp[layer]
        frame.alpha_composite(im, (int(x) % W, int(y) % H)) if 0 <= x < W - im.width and 0 <= y < H - im.height else None


# ------------------------------------------------------------------ static pieces
def _frost(w, h, s, a=150):
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, w - 1, h - 1), radius=int(22 * s), fill=NAVY + (a,), outline=ICE + (200,),
                        width=max(2, int(3 * s)))
    return im


def _note_card(head, text, s, maxw=760):
    fb, fh = F(42 * s, "Bold"), F(28 * s)
    lines = _wrap(text, fb, int(maxw * s))
    d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    tw = max(d0.textlength(x, font=fb) for x in lines)
    lh = int(56 * s)
    w = int(max(tw, d0.textlength(head, font=fh) + 80 * s) + 70 * s)
    h = int(len(lines) * lh + 92 * s)
    im = Image.new("RGBA", (w + 20, h + 20), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((10, 18, w + 10, h + 18), radius=int(20 * s), fill=(0, 0, 0, 110))
    im = im.filter(ImageFilter.GaussianBlur(8))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((10, 10, w + 10, h + 10), radius=int(20 * s), fill=(10, 30, 58, 236), outline=ICE + (255,),
                        width=max(2, int(3 * s)))
    hw = int(d0.textlength(head, font=fh) + 70 * s)
    d.rounded_rectangle((10 + int(24 * s), 10 + int(16 * s), 10 + int(24 * s) + hw, 10 + int(58 * s)),
                        radius=int(20 * s), fill=ICE + (255,))
    im.alpha_composite(_flake_icon(int(13 * s), NAVY), (10 + int(30 * s), 10 + int(19 * s)))
    d.text((10 + int(62 * s), 10 + int(37 * s)), head, font=fh, fill=NAVY, anchor="lm")
    blank = im.copy()
    for k, x in enumerate(lines):
        d.text((10 + int(34 * s), 10 + int(78 * s) + k * lh + lh // 2), x, font=fb, fill=WHITE, anchor="lm")
    im._blank = blank
    im._txt_x = (10 + int(34 * s), 10 + int(34 * s) + int(tw))
    return im


def _reveal(full, blank, x0, x1, u):
    """write-on: full image left of the sweep, blank card right of it."""
    if u >= 1:
        return full
    xc = int(x0 + (x1 - x0) * u)
    out = blank.copy()
    out.paste(full.crop((0, 0, xc, full.height)), (0, 0))
    return out


def _rank_card(rank, name, state, s):
    W, H = int(900 * s), int(620 * s)
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    num = graphics.title_text(f"#{rank}", int(300 * s), fill=YEL, stroke=NAVY, stroke_w=int(14 * s))
    im.alpha_composite(num, ((W - num.width) // 2, 0))
    nm = _fit(name, int(860 * s), int(120 * s), fill=WHITE, stroke=NAVY)
    im.alpha_composite(nm, ((W - nm.width) // 2, int(300 * s)))
    c = _chip(state, s, fill=ICE, fg=NAVY, size=38)
    im.alpha_composite(c, ((W - c.width) // 2, int(300 * s) + nm.height - int(6 * s)))
    return im


def _bill_img(bill, total, s, upto, typed, stamp_u, show_total):
    """Paper bill. upto = rows fully shown, typed = fraction of row `upto` typed."""
    w = int(520 * s)
    fh, fr, ft = F(40 * s), F(31 * s, "Bold"), F(44 * s)
    rh = int(54 * s)
    top = int(120 * s)
    h = top + (min(upto, len(bill) - 1) + 1) * rh + (int(150 * s) if show_total else int(30 * s))
    im = Image.new("RGBA", (w + 24, h + 24), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    # shadow + paper with a torn (zig-zag) bottom edge
    zz = [(12, 12), (w + 12, 12)]
    n = 18
    for k in range(n, -1, -1):
        zz.append((12 + w * k / n, 12 + h - (0 if k % 2 else int(14 * s))))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).polygon([(x + 6, y + 10) for x, y in zz], fill=(0, 0, 0, 120))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(8)))
    d = ImageDraw.Draw(im)
    d.polygon(zz, fill=PAPER + (255,))
    d.text((12 + w // 2, 12 + int(46 * s)), "ख़र्च का हिसाब", font=fh, fill=INK, anchor="mm")
    d.text((12 + w // 2, 12 + int(92 * s)), "1 व्यक्ति · दिल्ली से आना-जाना · 3 दिन", font=F(25 * s, "Bold"),
           fill=(110, 110, 120), anchor="mm")
    y = 12 + top
    for x in range(12 + int(24 * s), 12 + w - int(24 * s), int(14 * s)):
        d.line((x, y - int(6 * s), x + int(7 * s), y - int(6 * s)), fill=(170, 170, 170), width=max(1, int(2 * s)))
    for k, row in enumerate(bill):
        if k > upto or (k == upto and typed <= 0):
            break
        yy = y + k * rh + rh // 2
        txt = row["item"]
        pr = "₹" + _rs(row["price"])
        if k == upto and typed < 1:
            n_ch = max(1, int(len(txt) * typed))
            txt = txt[:n_ch]
            pr = "" if typed < 0.7 else pr
        d.text((12 + int(28 * s), yy), txt, font=fr, fill=INK, anchor="lm")
        if pr:
            d.text((12 + w - int(28 * s), yy), pr, font=fr, fill=INK, anchor="rm")
    if show_total:
        yy = y + len(bill) * rh + int(14 * s)
        d.line((12 + int(24 * s), yy, 12 + w - int(24 * s), yy), fill=INK, width=max(2, int(3 * s)))
        d.line((12 + int(24 * s), yy + int(8 * s), 12 + w - int(24 * s), yy + int(8 * s)), fill=INK, width=max(1, int(2 * s)))
        d.text((12 + int(28 * s), yy + int(56 * s)), "कुल", font=ft, fill=INK, anchor="lm")
        d.text((12 + w - int(28 * s), yy + int(56 * s)), "₹" + _rs(total), font=ft, fill=RED, anchor="rm")
        if stamp_u > 0:
            st_im = G.get(("stamp", s))
            if st_im is None:
                fs = F(36 * s)
                sw, shh = int(190 * s), int(66 * s)
                st_im = Image.new("RGBA", (sw, shh), (0, 0, 0, 0))
                sd = ImageDraw.Draw(st_im)
                sd.rounded_rectangle((3, 3, sw - 4, shh - 4), radius=int(12 * s), outline=RED + (230,), width=int(6 * s))
                sd.text((sw // 2, shh // 2 + int(3 * s)), "अनुमान", font=fs, fill=RED + (230,), anchor="mm")
                st_im = st_im.rotate(-12, expand=True, resample=Image.BICUBIC)
                G[("stamp", s)] = st_im
            z = 1.0 + 0.7 * (1 - _e(stamp_u / 0.25))
            sti = st_im.resize((int(st_im.width * z), int(st_im.height * z)), Image.BILINEAR)
            sti = _alpha(sti, min(1.0, stamp_u / 0.12))
            _paste(im, sti, int(12 + w * 0.43 - sti.width / 2), int(yy + int(58 * s) - sti.height / 2))
    return im


def _mountain(w, h, s, seed=4):
    rng = random.Random(seed)
    pts = [(0, h)]
    xs = np.linspace(0, w, 28)
    for k, x in enumerate(xs):
        u = x / w
        base = 0.20 + 0.75 * math.exp(-((u - 0.62) / 0.22) ** 2) + 0.35 * math.exp(-((u - 0.22) / 0.14) ** 2)
        pts.append((x, h - h * min(0.97, base) + rng.uniform(-6, 6) * s))
    pts.append((w, h))
    return pts


# ------------------------------------------------------------------ main class
class Snow:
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
        self.tag = _chip(ep.get("tag", "❄ स्नो रिपोर्ट"), 0.62 * s, fill=NAVY, fg=ICE, size=40)
        rng = random.Random(7)
        self.flakes = []
        for k in range(260):
            layer = rng.choices([0, 1, 2, 3], [0.42, 0.33, 0.18, 0.07])[0]
            v = (40 + 30 * layer + rng.uniform(-10, 14)) * s * (1.6 if layer == 3 else 1.0)
            self.flakes.append((rng.uniform(0, W), rng.uniform(0, H), v, layer, rng.uniform(0, 6.28),
                                rng.uniform(8, 30) * s))
        self.sprites = _snow_sprites(s)
        self.places = [b for b in bl if b["kind"] == "place"]
        self.n_rank = max([b["place"]["rank"] for b in self.places] or [1])
        self._mapsetup()
        self.captions = []
        f = F(44 * s, "Bold")
        for a, bb, txt in ep.get("captions", []):
            self.captions.append((a, bb, self._cap(txt, f)))
        for b in bl:
            self._prep(b)

    # --- map
    def _mapsetup(self):
        s = self.s
        self.states = geo.india_states()
        xs = [x for v in self.states.values() for r in v["rings"] for x, _ in r]
        ys = [y for v in self.states.values() for r in v["rings"] for _, y in r]
        self.mw, self.mh = int(560 * s), int(240 * s)
        Z = self.MZ = 3.0
        pad = 10 * s
        k = min((self.mw - 2 * pad) / (max(xs) - min(xs)), (self.mh - 2 * pad) / (max(ys) - min(ys)))
        ox = (self.mw - (max(xs) - min(xs)) * k) / 2
        oy = (self.mh - (max(ys) - min(ys)) * k) / 2
        mx, my = min(xs), min(ys)
        self.MP = lambda x, y: ((ox + (x - mx) * k) * Z, (oy + (y - my) * k) * Z)

    def _maplayer(self, sid):
        key = ("map", sid)
        if key not in G:
            s, Z = self.s, self.MZ
            im = Image.new("RGBA", (int(self.mw * Z), int(self.mh * Z)), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            for k, v in self.states.items():
                on = k == sid
                for r in v["rings"]:
                    if len(r) > 2:
                        d.polygon([self.MP(x, y) for x, y in r], fill=(120, 190, 240, 255) if on else (40, 78, 118, 255),
                                  outline=(220, 240, 255, 255) if on else (90, 130, 170, 255), width=max(1, int(1.4 * s * Z / 2)))
            G[key] = im
        return G[key]

    def _cap(self, txt, f):
        s = self.s
        d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
        lines = _wrap(txt, f, int(640 * s))
        lh = int(60 * s)
        w = int(max(d0.textlength(x, font=f) for x in lines) + 56 * s)
        h = len(lines) * lh + int(24 * s)
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=int(14 * s), fill=(6, 18, 36, 222))
        d.rounded_rectangle((0, h - int(8 * s), w - 1, h - 1), radius=int(4 * s), fill=ICE + (255,))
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
                im = Image.new("RGB", (w, h), (90, 100, 120))
            else:
                im = grade(Image.open(fp).convert("RGB"))
                im = Image.blend(im, Image.new("RGB", im.size, (170, 205, 255)), 0.07)   # cool winter tint
            if fit:
                s = self.s
                bg = _cover(im, w, h, 0.5, 0.5).filter(ImageFilter.GaussianBlur(28))
                bg = Image.blend(bg, Image.new("RGB", bg.size, NAVY), 0.35)
                bw, bh = int(1060 * s), int(640 * s)
                k = min(bw / im.width, bh / im.height)
                sm = im.resize((int(im.width * k), int(im.height * k)), Image.LANCZOS)
                pad = int(12 * s)
                fr = Image.new("RGB", (sm.width + 2 * pad, sm.height + 2 * pad), (246, 250, 255))
                fr.paste(sm, (pad, pad))
                bg.paste(fr, (int(640 * s) - fr.width // 2, int(590 * s) - fr.height // 2))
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
        # top slot: route strip + fact cards, each until the next one starts
        slot = []
        pl = b.get("place")
        if pl and pl.get("route"):
            r0 = pl["route"][0]
            slot.append([b["t"] + r0.get("at", 0) - 0.3, "route", None])
        for x in b.get("notes", []):
            slot.append([b["t"] + x.get("at", 0), "note", (x, _note_card(x.get("head", "जानकारी"), x["text"], s))])
        slot.sort(key=lambda z: z[0])
        for q, z in enumerate(slot):
            nxt = slot[q + 1][0] - 0.25 if q + 1 < len(slot) else b["t1"] - 0.3
            lim = (z[2][0].get("dur", 10.0) if z[1] == "note" else 30.0)
            z.append(min(nxt, z[0] + lim))
        b["_slot"] = slot
        k = b["kind"]
        if k == "place":
            b["_rank"] = _rank_card(pl["rank"], pl["name"], pl["state"], s)
            b["_route"] = self._route_strip(pl["route"]) if pl.get("route") else None
        if k == "hook":
            b["_t"] = [graphics.title_text(x, int(104 * s), fill=[WHITE, YEL][q % 2], stroke=NAVY, stroke_w=int(10 * s))
                       for q, x in enumerate(b.get("big_title", []))]
            b["_chips"] = [(x.get("at", 0), _chip(x["text"], 1.15 * s, fill=WHITE, fg=NAVY)) for x in b.get("chips", [])]
            if b.get("tag"):
                b["_tag"] = self._price_tag(b["tag"]["text"])
        if k in ("rules", "tips"):
            b["_list"] = self._list_rows(b.get("items", []))
            b["_ltitle"] = _fit(b.get("title", ""), int(900 * s), int(66 * s), fill=YEL, stroke=NAVY)
        if k == "outro":
            b["_lb"] = self._leaderboard()
        if k == "end":
            b["_etitle"] = graphics.title_text(b.get("title", "वीडियो पसंद आया?"), int(84 * s))
            b["_btns"] = [graphics.icon_pill("👍", "लाइक", int(44 * s)),
                          graphics.icon_pill("🔔", "सब्सक्राइब", int(44 * s), fill=RED, fg=WHITE, outline=WHITE)]
            b["_eask"] = _fit(b.get("ask", ""), int(self.W * 0.5), int(48 * s), fill=ICE) if b.get("ask") else None

    def _price_tag(self, text):
        s = self.s
        f = F(120 * s)
        d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
        tw = int(d0.textlength(text, font=f))
        w, h = tw + int(150 * s), int(210 * s)
        im = Image.new("RGBA", (w + 40, h + int(160 * s)), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        cx = (w + 40) // 2
        d.line((cx, 0, cx, int(150 * s)), fill=(230, 230, 230, 255), width=int(5 * s))
        y0 = int(140 * s)
        d.polygon([(20 + int(60 * s), y0), (20 + w, y0), (20 + w, y0 + h), (20 + int(60 * s), y0 + h), (20, y0 + h // 2)],
                  fill=YEL + (255,), outline=NAVY + (255,))
        d.ellipse((20 + int(38 * s), y0 + h // 2 - int(14 * s), 20 + int(66 * s), y0 + h // 2 + int(14 * s)), fill=NAVY + (255,))
        d.text((20 + int(60 * s) + (w - int(60 * s)) // 2, y0 + h // 2 + int(6 * s)), text, font=f, fill=NAVY, anchor="mm")
        return im

    def _list_rows(self, items):
        s = self.s
        out = []
        f = F(44 * s, "Bold")
        for x in items:
            lines = _wrap(x["text"], f, int(860 * s))
            lh = int(56 * s)
            h = len(lines) * lh + int(30 * s)
            im = Image.new("RGBA", (int(1060 * s), h), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            d.rounded_rectangle((0, 0, im.width - 1, h - 1), radius=int(18 * s), fill=(10, 30, 58, 225), outline=ICE + (170,),
                                width=max(2, int(2 * s)))
            em = _emoji(x.get("e", "❄️"), int(60 * s))
            im.alpha_composite(em, (int(24 * s), (h - em.height) // 2))
            for k, li in enumerate(lines):
                d.text((int(110 * s), int(15 * s) + k * lh + lh // 2), li, font=f, fill=WHITE, anchor="lm")
            out.append((x.get("at", 0), im))
        return out

    def _route_strip(self, route):
        s = self.s
        fn = F(34 * s, "Bold")
        d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
        gap = int(120 * s)
        xs, x = [], int(30 * s)
        for r in route:
            tw = int(d0.textlength(r["name"], font=fn) + 40 * s)
            xs.append((x, tw))
            x += tw + gap
        w, h = x - gap + int(30 * s), int(150 * s)
        base = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(base)
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=int(22 * s), fill=(10, 30, 58, 225), outline=ICE + (170,), width=max(2, int(2 * s)))
        d.text((int(26 * s), int(26 * s)), "कैसे पहुँचें", font=F(28 * s), fill=ICE, anchor="lm")
        cy = int(96 * s)
        pills = []
        for (px, tw), r in zip(xs, route):
            pills.append((px + tw / 2, px, tw))
        return {"w": w, "h": h, "cy": cy, "pills": pills, "base": base, "fn": fn}

    def _leaderboard(self):
        s = self.s
        rows = sorted([b["place"] for b in self.places], key=lambda p: p["rank"])
        mx = max(p["total"] for p in rows)
        return {"rows": rows, "max": mx}

    def block_at(self, t):
        for k, b in enumerate(self.blocks):
            if b["t"] <= t < b["t1"]:
                return k
        return len(self.blocks) - 1

    def sections(self):
        return [(b["t"], b["t1"], b.get("mood", {"hook": "hook", "end": "end"}.get(b["kind"], "travel")))
                for b in self.blocks]


# ------------------------------------------------------------------ drawing helpers
def _panel(frame, st, b, t, pl, dt, alpha):
    """Right frosted 'स्नो रिपोर्ट' card for a place."""
    s = st.s
    x0, y0, x1, y1 = [int(v * s) for v in PANEL]
    pw, ph = x1 - x0, y1 - y0
    slide = int((1 - _e(alpha)) * 380 * s)
    x0 += slide
    # frosted glass: blur what is behind the panel
    crop = frame.crop((x0, y0, min(st.W, x0 + pw), y1)).convert("RGB")
    sm = crop.resize((max(1, crop.width // 6), max(1, crop.height // 6)), Image.BILINEAR).filter(ImageFilter.GaussianBlur(3))
    crop = sm.resize(crop.size, Image.BILINEAR).convert("RGBA")
    crop.alpha_composite(Image.new("RGBA", crop.size, NAVY + (175,)))
    if "pmask" not in G:
        m = Image.new("L", (pw, ph), 0)
        ImageDraw.Draw(m).rounded_rectangle((0, 0, pw - 1, ph - 1), radius=int(26 * s), fill=255)
        G["pmask"] = m
    frame.paste(crop, (x0, y0), G["pmask"].crop((0, 0, crop.width, crop.height)))
    ImageDraw.Draw(frame).rounded_rectangle((x0, y0, x0 + pw - 1, y1 - 1), radius=int(26 * s), outline=ICE + (220,), width=max(2, int(3 * s)))
    # header
    hd = G.setdefault(("phead", st.W), _fit("स्नो रिपोर्ट कार्ड", int(420 * s), int(44 * s), fill=ICE, stroke=NAVY))
    rot = t * 0.6
    fl = G.setdefault(("pfl", st.W), _flake_icon(int(20 * s), ICE))
    frame.alpha_composite(fl.rotate(math.degrees(rot), resample=Image.BICUBIC), (x0 + int(22 * s), y0 + int(18 * s)))
    frame.alpha_composite(hd, (x0 + int(74 * s), y0 + int(14 * s)))
    # --- map with zoom onto the pin
    mx0, my0 = x0 + int(20 * s), y0 + int(76 * s)
    mw, mh = st.mw, st.mh
    lay = st._maplayer(pl.get("sid"))
    Z = st.MZ
    px, py = st.MP(*geo.project(pl["lon"], pl["lat"]))
    z = 1.0 + 2.0 * _e((dt - 2.6) / 1.8)
    z = max(1.0, z * (1.0 + 0.03 * math.sin(t * 0.5)))
    ww, wh = lay.width / (z), lay.height / (z)
    cx = min(max(px, ww / 2), lay.width - ww / 2)
    cy = min(max(py, wh / 2), lay.height - wh / 2)
    box = (cx - ww / 2, cy - wh / 2, cx + ww / 2, cy + wh / 2)
    view = lay.resize((mw, mh), Image.BILINEAR, box=box)
    bgm = Image.new("RGBA", (mw, mh), (6, 16, 32, 200))
    bgm.alpha_composite(view)
    if "mmask" not in G:
        m = Image.new("L", (mw, mh), 0)
        ImageDraw.Draw(m).rounded_rectangle((0, 0, mw - 1, mh - 1), radius=int(16 * s), fill=255)
        G["mmask"] = m
    frame.paste(bgm, (mx0, my0), G["mmask"])
    sx = mx0 + (px - box[0]) / ww * mw
    sy = my0 + (py - box[1]) / wh * mh
    d = ImageDraw.Draw(frame)
    for k in range(3):
        ph_ = (t * 0.8 + k / 3) % 1.0
        rr = (10 + ph_ * 46) * s
        d.ellipse((sx - rr, sy - rr, sx + rr, sy + rr), outline=(255, 90, 90, int(220 * (1 - ph_))), width=max(2, int(3 * s)))
    r = (11 + 2 * math.sin(t * 5)) * s
    d.polygon([(sx, sy), (sx - r * 0.9, sy - r * 1.6), (sx + r * 0.9, sy - r * 1.6)], fill=RED)
    d.ellipse((sx - r, sy - r * 2.6, sx + r, sy - r * 0.6), fill=RED, outline=WHITE, width=max(2, int(3 * s)))
    if z > 1.6:
        tag = G.setdefault(("mtag", pl["name"], st.W), _chip(pl["name"], 0.62 * s, fill=WHITE, fg=NAVY))
        a = min(1.0, (z - 1.6) / 0.5)
        tx = int(min(max(sx + 20 * s, mx0 + 6 * s), mx0 + mw - tag.width - 6 * s))
        ty = int(min(max(sy - tag.height - 30 * s, my0 + 6 * s), my0 + mh - tag.height - 6 * s))
        _paste(frame, _alpha(tag, a), tx, ty)
    # --- name
    ny = my0 + mh + int(14 * s)
    nm = G.setdefault(("pname", pl["name"], st.W), _fit(pl["name"], int(330 * s), int(64 * s), fill=WHITE, stroke=NAVY))
    frame.alpha_composite(nm, (x0 + int(22 * s), ny))
    stc = G.setdefault(("pstate", pl["state"], st.W), _chip(pl["state"], 0.6 * s, fill=ICE, fg=NAVY, size=40))
    frame.alpha_composite(stc, (x0 + pw - stc.width - int(22 * s), ny + (nm.height - stc.height) // 2))
    # --- altitude meter
    ay = ny + nm.height + int(6 * s)
    aw, ah = pw - int(44 * s), int(112 * s)
    ax = x0 + int(22 * s)
    if ("mtn", st.W) not in G:
        im = Image.new("RGBA", (aw, ah), (0, 0, 0, 0))
        dd = ImageDraw.Draw(im)
        dd.rounded_rectangle((0, 0, aw - 1, ah - 1), radius=int(14 * s), fill=(6, 16, 32, 150))
        pts = _mountain(aw, ah - int(6 * s), s)
        dd.polygon(pts, fill=(54, 84, 120, 255))
        snowpts = [(x, y) for x, y in pts]
        G[("mtn", st.W)] = (im, pts)
    im, pts = G[("mtn", st.W)]
    frame.alpha_composite(im, (ax, ay))
    TOP = 4500.0
    alt_at = b["t"] + pl.get("alt_at", 3.0)
    ua = _e((t - alt_at) / 1.4)
    if t >= alt_at:
        val = pl["alt"] * ua
        yy = ay + ah - int(6 * s) - (ah - int(16 * s)) * val / TOP
        # snow cap above the marker
        cap = Image.new("RGBA", (aw, ah), (0, 0, 0, 0))
        ImageDraw.Draw(cap).polygon(pts, fill=(235, 245, 255, 255))
        m = Image.new("L", (aw, ah), 0)
        ImageDraw.Draw(m).rectangle((0, 0, aw, int(yy - ay)), fill=255)
        cap.putalpha(Image.fromarray(np.minimum(np.array(cap.getchannel("A")), np.array(m))))
        frame.alpha_composite(cap, (ax, ay))
        d.line((ax + int(8 * s), yy, ax + aw - int(8 * s), yy), fill=YEL, width=max(2, int(3 * s)))
        lab = _fit(f"{_rs(val)} मी", int(260 * s), int(44 * s), fill=YEL, stroke=NAVY)
        frame.alpha_composite(lab, (ax + int(12 * s), int(max(ay + 2 * s, yy - lab.height - 2 * s))))
        a2 = pl.get("alt2")
        if a2 and t >= b["t"] + a2.get("at", 9e9):
            u2 = _e((t - b["t"] - a2["at"]) / 1.2)
            v2 = pl["alt"] + (a2["v"] - pl["alt"]) * u2
            y2 = ay + ah - int(6 * s) - (ah - int(16 * s)) * v2 / TOP
            for xx in range(ax + int(8 * s), ax + aw - int(8 * s), int(18 * s)):
                d.line((xx, y2, xx + int(10 * s), y2), fill=WHITE, width=max(2, int(3 * s)))
            l2 = _fit(f"{a2['label']} {_rs(v2)} मी", int(330 * s), int(30 * s), fill=WHITE, stroke=NAVY)
            frame.alpha_composite(l2, (ax + aw - l2.width - int(10 * s), int(max(ay + 2 * s, y2 - l2.height - 2 * s))))
    al = G.setdefault(("altlab", st.W), _fit("ऊँचाई", int(160 * s), int(28 * s), fill=ICE, stroke=NAVY))
    frame.alpha_composite(al, (ax + aw - al.width - int(10 * s), ay + ah - al.height - int(4 * s)))
    # --- snow chance
    sy0 = ay + ah + int(14 * s)
    sl = G.setdefault(("snowlab", st.W), _fit("बर्फ़ का चांस (दिसं.-जन.)", int(520 * s), int(32 * s), fill=ICE, stroke=NAVY))
    frame.alpha_composite(sl, (ax, sy0))
    snow_at = b["t"] + pl.get("snow_at", 5.0)
    fr_ = int(34 * s)
    on = G.setdefault(("flon", st.W), _flake_icon(fr_, WHITE))
    off = G.setdefault(("floff", st.W), _flake_icon(fr_, (80, 110, 150)))
    for k in range(5):
        cxk = ax + int(50 * s) + k * int(104 * s)
        cyk = sy0 + sl.height + int(40 * s)
        tk = snow_at + 0.28 * k
        if k < pl["snow"] and t >= tk:
            p = ease_out_back((t - tk) / 0.35)
            im2 = on.rotate(math.degrees(t * 0.4 + k), resample=Image.BICUBIC)
            im2 = im2.resize((max(2, int(im2.width * p)), max(2, int(im2.height * p))), Image.BILINEAR)
            _paste(frame, im2, int(cxk - im2.width / 2), int(cyk - im2.height / 2))
        else:
            frame.alpha_composite(off, (int(cxk - off.width / 2), int(cyk - off.height / 2)))
    # --- wallet
    wy = sy0 + sl.height + int(80 * s)
    wl = G.setdefault(("wlab", st.W), _fit("कुल ख़र्च (अनुमान)", int(520 * s), int(32 * s), fill=ICE, stroke=NAVY))
    frame.alpha_composite(wl, (ax, wy))
    bill = pl.get("bill", [])
    shown = 0.0
    for row in bill:
        ra = b["t"] + row.get("at", 9e9)
        if t >= ra:
            shown += row["price"] * _e((t - ra - 0.3) / 0.8)
    ta = b["t"] + pl.get("total_at", 9e9)
    if t >= ta:
        shown = shown + (pl["total"] - shown) * _e((t - ta) / 0.6)
    flash = 0.0
    if t >= ta:
        flash = max(0.0, 1 - (t - ta) / 0.8)
    txt = "₹ —" if shown < 1 else "₹" + _rs(round(shown / 10) * 10)
    col = YEL if t >= ta else WHITE
    wv = _fitH(txt, int(520 * s), int(66 * s), fill=col, stroke=NAVY)
    if flash > 0:
        z = 1 + 0.18 * flash
        wv = wv.resize((int(wv.width * z), int(wv.height * z)), Image.BILINEAR)
    frame.alpha_composite(wv, (ax, wy + wl.height - int(4 * s)))


def _route(frame, st, b, t, x, y, a):
    pl = b["place"]
    R = b["_route"]
    s = st.s
    im = R["base"].copy()
    d = ImageDraw.Draw(im)
    pills = R["pills"]
    ats = [b["t"] + r.get("at", 0) for r in pl["route"]]
    cy = R["cy"]
    for q, ((cx, px, tw), r) in enumerate(zip(pills, pl["route"])):
        lit = t >= ats[q]
        if q > 0:
            pcx, ppx, ptw = pills[q - 1]
            xa, xb = ppx + ptw, px
            if t >= ats[q - 1]:
                u = _e((t - ats[q - 1] - 0.2) / max(0.6, min(2.2, ats[q] - ats[q - 1] - 0.2)))
                for xx in range(int(xa + 6 * s), int(xb - 6 * s), int(16 * s)):
                    d.line((xx, cy, xx + int(8 * s), cy), fill=(100, 140, 180, 255), width=max(2, int(4 * s)))
                xe = xa + (xb - xa) * u
                d.line((xa + 4 * s, cy, xe, cy), fill=YEL + (255,), width=max(3, int(6 * s)))
                em = G.setdefault(("mode", r.get("mode", "bus"), st.W), _emoji(MODE_E.get(r.get("mode", "bus"), "🚌"), int(46 * s)))
                if u < 1:
                    bob = math.sin(t * 14) * 2 * s
                    im.alpha_composite(em, (int(min(xb - em.width, max(xa, xe - em.width / 2))), int(cy - em.height - 4 * s + bob)))
                else:
                    im.alpha_composite(em, (int((xa + xb) / 2 - em.width / 2), int(cy - em.height - 4 * s)))
        fill = YEL if lit else (40, 70, 104)
        fg = NAVY if lit else (160, 190, 220)
        hh = int(54 * s)
        p = ease_out_back((t - ats[q]) / 0.35) if lit else 1.0
        bw = tw * (p if lit else 1.0)
        d.rounded_rectangle((cx - bw / 2, cy - hh / 2, cx + bw / 2, cy + hh / 2), radius=hh // 2, fill=fill + (255,))
        if (not lit) or p > 0.6:
            d.text((cx, cy + 2 * s), r["name"], font=R["fn"], fill=fg, anchor="mm")
    _paste(frame, _alpha(im, a), int(x), int(y))


def _bill(frame, st, b, t, x, y):
    pl = b["place"]
    bill = pl.get("bill", [])
    if not bill:
        return
    ats = [b["t"] + r.get("at", 9e9) for r in bill]
    if t < ats[0] - 0.1:
        return
    upto, typed = 0, 0.0
    for q, a in enumerate(ats):
        if t >= a:
            upto, typed = q, min(1.0, (t - a) / 0.55)
    ta = b["t"] + pl.get("total_at", 9e9)
    show_total = t >= ta
    key = ("bill", b["id"], upto, round(typed, 1) if typed < 1 else 1, show_total,
           round(min(1.0, (t - ta)) / 0.04) if show_total and t - ta < 0.4 else (99 if show_total else 0))
    im = G.get(key)
    if im is None:
        im = _bill_img(bill, pl["total"], st.s, upto, typed, max(0.0, t - ta) if show_total else 0, show_total)
        old = [k for k in G if isinstance(k, tuple) and k[0] == "bill"]
        if len(old) > 40:
            for k in old[:20]:
                del G[k]
        G[key] = im
    q = _e((t - ats[0] + 0.1) / 0.45) * (1 - _e((t - b["t1"] + 0.45) / 0.4))
    rot = im.rotate(2.0 * math.sin(t * 0.7) * 0.5 - 1.0, resample=Image.BICUBIC, expand=True)
    _paste(frame, _alpha(rot, q), int(x), int(y + (1 - q) * 300 * st.s))


def _countdown(frame, st, cur):
    s = st.s
    n = st.n_rank
    x0, x1 = int(PANEL[0] * s), int(PANEL[2] * s)
    gap = (x1 - x0) / n
    y = int(62 * s)
    d = ImageDraw.Draw(frame)
    f = F(30 * s)
    for k in range(n):
        rank = n - k
        cx = x0 + gap * (k + 0.5)
        done = cur is not None and rank > cur
        now = cur == rank
        r = (30 if now else 22) * s
        if now:
            d.ellipse((cx - r - 8 * s, y - r - 8 * s, cx + r + 8 * s, y + r + 8 * s), fill=(255, 206, 40, 90))
        d.ellipse((cx - r, y - r, cx + r, y + r), fill=YEL if now else ((70, 110, 150) if done else (14, 34, 62)),
                  outline=ICE, width=max(2, int(2 * s)))
        if done and not now:
            d.line([(cx - 9 * s, y), (cx - 2 * s, y + 8 * s), (cx + 10 * s, y - 8 * s)], fill=WHITE, width=max(2, int(4 * s)), joint="curve")
        else:
            d.text((cx, y + 2 * s), str(rank), font=f, fill=NAVY if now else WHITE, anchor="mm")
        if k < n - 1:
            d.line((cx + r + 4 * s, y, cx + gap - 26 * s, y), fill=(120, 160, 200, 200), width=max(1, int(2 * s)))


def _list_card(frame, st, b, dt, T=0.0):
    s = st.s
    tl = b["_ltitle"]
    x = int(70 * s)
    y = int(170 * s)
    _paste(frame, _alpha(tl, _e(dt / 0.4)), x, y)
    y += tl.height + int(10 * s)
    for at, im in b["_list"]:
        if dt >= at:
            u = _e((dt - at) / 0.45)
            _paste(frame, _alpha(im, u), int(x - (1 - u) * 160 * s), y)
            if dt - at > 0.6:     # tick
                tk = min(1.0, (dt - at - 0.6) / 0.3)
                d = ImageDraw.Draw(frame)
                cx, cy = x + im.width - int(50 * s), y + im.height // 2
                d.ellipse((cx - 24 * s, cy - 24 * s, cx + 24 * s, cy + 24 * s), fill=(60, 200, 120))
                pts = [(cx - 12 * s, cy), (cx - 3 * s, cy + 10 * s), (cx + 14 * s, cy - 10 * s)]
                if tk < 0.5:
                    e = tk / 0.5
                    d.line([pts[0], (pts[0][0] + (pts[1][0] - pts[0][0]) * e, pts[0][1] + (pts[1][1] - pts[0][1]) * e)], fill=WHITE, width=int(5 * s))
                else:
                    e = (tk - 0.5) / 0.5
                    d.line([pts[0], pts[1], (pts[1][0] + (pts[2][0] - pts[1][0]) * e, pts[1][1] + (pts[2][1] - pts[1][1]) * e)], fill=WHITE, width=int(5 * s), joint="curve")
        y += im.height + int(14 * s)


def _leader(frame, st, b, dt):
    s = st.s
    L = b["_lb"]
    x0, y0 = int(90 * s), int(150 * s)
    w = int(1740 * s)
    card = G.get(("lbcard", st.W))
    if card is None:
        card = _frost(w, int(820 * s), s, a=200)
        tl = _fit("बर्फ़ की सबसे सस्ती जगहें: पूरा हिसाब", int(1500 * s), int(60 * s), fill=YEL, stroke=NAVY)
        card.alpha_composite(tl, ((w - tl.width) // 2, int(18 * s)))
        G[("lbcard", st.W)] = card
    _paste(frame, _alpha(card, _e(dt / 0.4)), x0, y0)
    d = ImageDraw.Draw(frame)
    f, fb = F(40 * s, "Bold"), F(42 * s)
    rh = int(92 * s)
    for k, p in enumerate(L["rows"]):
        a = 0.5 + 0.42 * k
        if dt < a:
            continue
        u = _e((dt - a) / 0.8)
        y = y0 + int(120 * s) + k * rh
        d.text((x0 + int(40 * s), y + rh // 2), f"#{p['rank']}", font=fb, fill=YEL, anchor="lm")
        d.text((x0 + int(140 * s), y + rh // 2), p["name"], font=f, fill=WHITE, anchor="lm")
        bx0, bx1 = x0 + int(560 * s), x0 + w - int(260 * s)
        bw = (bx1 - bx0) * p["total"] / L["max"] * u
        d.rounded_rectangle((bx0, y + int(22 * s), bx0 + max(int(20 * s), bw), y + rh - int(22 * s)), radius=int(16 * s),
                            fill=(120, 200, 255) if k else YEL)
        for q in range(p["snow"]):
            fl = G.setdefault(("fl_s", st.W), _flake_icon(int(13 * s), NAVY))
            if bw > (q + 1) * 40 * s:
                frame.alpha_composite(fl, (int(bx0 + 10 * s + q * 38 * s), y + rh // 2 - fl.height // 2))
        d.text((x0 + w - int(40 * s), y + rh // 2), "₹" + _rs(p["total"] * u), font=fb, fill=WHITE, anchor="rm")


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
        g = np.clip((0.16 - ys) / 0.16, 0, 1) * 160 + np.clip((ys - 0.72) / 0.28, 0, 1) ** 1.3 * 150
        g = np.maximum(g, np.clip((0.35 - xs) / 0.35, 0, 1) * 70)
        G["shade"] = Image.fromarray(np.dstack([np.full((H, W, 3), (4, 12, 26), np.uint8), g.astype(np.uint8)]), "RGBA")
    frame.alpha_composite(G["shade"])
    if kind == "end":
        frame.alpha_composite(Image.new("RGBA", (W, H), NAVY + (int(225 * _e(dt / 0.5)),)))
        _snow(frame, st, t, 0.8)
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
    amount = {"hook": 1.0, "place": 0.55}.get(kind, 0.6)
    _snow(frame, st, t, amount * (0.7 if kind == "place" and dt > 3 else 1.0))
    cur = None
    if kind == "place":
        cur = b["place"]["rank"]
    elif kind in ("tips", "outro"):
        cur = 0
    if kind == "hook":
        y = int(150 * s)
        for q, ti in enumerate(b["_t"]):
            at = b.get("title_at", [0, 0.5, 1.0])[q] if q < len(b.get("title_at", [0, 0.5, 1.0])) else 0
            if dt >= at:
                u = _e((dt - at) / 0.35)
                _paste(frame, _alpha(ti, u), int(60 * s - (1 - u) * 120 * s), y)
            y += ti.height - int(8 * s)
        cy = int(H * 0.60)
        cx = int(60 * s)
        for q, (at, im) in enumerate(b["_chips"]):
            if dt >= at:
                _pop(frame, im, cx + im.width / 2, cy + (q // 2) * int(110 * s) + im.height / 2, dt - at, 0.3)
            cx += im.width + int(18 * s)
            if q % 2 == 1:
                cx = int(60 * s)
        if b.get("_tag") is not None:
            at = b["tag"].get("at", 0)
            if dt >= at:
                tg = b["_tag"]
                sw = math.sin((dt - at) * 2.4) * 9 * math.exp(-(dt - at) * 0.25) + math.sin(t * 1.3) * 2
                im = tg.rotate(sw, resample=Image.BICUBIC, center=(tg.width // 2, 0))
                u = _e((dt - at) / 0.5)
                _paste(frame, _alpha(im, u), int(W * 0.78 - im.width / 2), int(-(1 - u) * 300 * s))
    elif kind in ("rules", "tips"):
        _list_card(frame, st, b, dt)
    elif kind == "outro":
        _leader(frame, st, b, dt)
    elif kind == "place":
        pl = b["place"]
        RC = 2.3
        _panel(frame, st, b, t, pl, dt, _e((dt - RC + 0.25) / 0.6))
        for t0, typ, data, t1 in b["_slot"]:
            if t0 <= t < t1:
                q = _e((t - t0) / 0.35) * (1 - _e((t - t1 + 0.35) / 0.35))
                if typ == "route":
                    _route(frame, st, b, t, 60 * s - (1 - q) * 120 * s, 150 * s, q)
                else:
                    x, im = data
                    u = min(1.0, (t - t0 - 0.15) / 0.8)
                    im2 = _reveal(im, im._blank, im._txt_x[0], im._txt_x[1], max(0.0, u))
                    _paste(frame, _alpha(im2, q), int(50 * s - (1 - q) * 120 * s), int(140 * s))
        _bill(frame, st, b, t, 60 * s, 390 * s)
        if dt < RC:
            q = _e(dt / 0.3) * (1 - _e((dt - RC + 0.4) / 0.4))
            frame.alpha_composite(Image.new("RGBA", (W, H), (4, 12, 26, int(150 * q))))
            _snow(frame, st, t + 50, 0.8 * q)
            im = b["_rank"]
            p = ease_out_back(dt / 0.5)
            z = 0.6 + 0.4 * p
            im2 = im.resize((max(2, int(im.width * z)), max(2, int(im.height * z))), Image.BILINEAR)
            _paste(frame, _alpha(im2, q), int(W * 0.5 - im2.width / 2), int(H * 0.47 - im2.height / 2))
    if cur is not None or kind == "rules":
        _countdown(frame, st, cur)
    frame.alpha_composite(st.logo, (int(30 * s), int(18 * s)))
    frame.alpha_composite(st.tag, (int(30 * s) + st.logo.width + int(14 * s), int(18 * s) + (st.logo.height - st.tag.height) // 2))
    for a, bb, im in st.captions:
        if a <= t < bb:
            cxp = W * 0.493 if kind == "place" else W * 0.5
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
    g = np.clip((0.72 - xs) / 0.72, 0, 1) * 215
    im.alpha_composite(Image.fromarray(np.dstack([np.full((H, W, 3), (4, 12, 30), np.uint8),
                                                  np.repeat(g, H, 0).astype(np.uint8)]), "RGBA"))
    rng = random.Random(3)
    sp = _snow_sprites(1.0)
    for k in range(140):
        L = rng.choices([0, 1, 2, 3], [0.4, 0.3, 0.2, 0.1])[0]
        im.alpha_composite(sp[L], (rng.randrange(0, W - 40), rng.randrange(0, H - 40)))
    y = 34
    for k, li in enumerate(th["lines"]):
        x = _fit(li, 780, [92, 150, 92][k % 3], fill=[WHITE, YEL, ICE2][k % 3], stroke=NAVY)
        im.alpha_composite(x, (40, y))
        y += x.height - 10
    if th.get("chip"):
        c = _chip(th["chip"], 1.0, fill=RED, fg=WHITE, size=44)
        im.alpha_composite(c, (40, H - c.height - 30))
    fl = _flake_icon(70, WHITE)
    im.alpha_composite(fl, (W - 190, H - 190))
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
        for key in ("shots", "notes", "chips", "items"):
            for x in b.get(key, []):
                if isinstance(x, dict) and "line" in x:
                    x["at"] = at(x)
        if b.get("tag") and "line" in b["tag"]:
            b["tag"]["at"] = at(b["tag"])
        if "title_lines" in b:
            b["title_at"] = [at({"line": l_, "off": o_}) for l_, o_ in b["title_lines"]]
        pl = b.get("place")
        if pl:
            for key in ("route", "bill"):
                for x in pl.get(key, []):
                    if "line" in x:
                        x["at"] = at(x)
            for key in ("alt", "snow", "total"):
                if f"{key}_line" in pl:
                    pl[f"{key}_at"] = at({"line": pl[f"{key}_line"], "off": pl.get(f"{key}_off", 0)})
            nb = ep["blocks"][ep["blocks"].index(b) + 1] if b is not ep["blocks"][-1] else None
            dur = (nb["t"] - b["t"]) if nb else 99.0
            for key in ("bill", "route"):         # offsets written for a slower read: squeeze them into the block
                xs = [x for x in pl.get(key, []) if "at" in x]
                lim = dur - (2.2 if key == "bill" else 3.0)
                if xs and max(x["at"] for x in xs) > lim:
                    a0 = min(x["at"] for x in xs if x["at"] > lim - 6) if key == "bill" else xs[0]["at"]
                    a0 = min(a0, lim - 1.0)
                    mx = max(x["at"] for x in xs)
                    for x in xs:
                        if x["at"] > a0:
                            x["at"] = a0 + (x["at"] - a0) * (lim - a0) / max(0.01, mx - a0)
            if pl.get("bill") and "total_at" in pl:     # the total never comes before the last bill line
                pl["total_at"] = max(pl["total_at"], max(x.get("at", 0) for x in pl["bill"]) + 0.9)
                pl["total_at"] = min(pl["total_at"], dur - 1.0)
            if pl.get("alt2") and "line" in pl["alt2"]:
                pl["alt2"]["at"] = at(pl["alt2"])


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
    st = Snow(ep, W, H, duration)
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
    if ch and not ch[0].startswith("0:00"):
        ch.insert(0, "0:00 " + ep.get("chapter0", "शुरुआत"))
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
    lines += ["", "नक़्शा: © OpenStreetMap contributors (ODbL), भारत सरकार की आधिकारिक सीमा के अनुसार.",
              "आवाज़: AI (Google Gemini TTS). संगीत: चैनल का अपना (सिंथेसाइज़्ड)."]
    open(os.path.join(outdir, "credits.txt"), "w", encoding="utf-8").write("\n".join(lines))
    json.dump({"blocks": [{"id": b["id"], "t": b["t"], "lt": b.get("_lt")} for b in ep["blocks"]],
               "captions": ep.get("captions", [])}, open(os.path.join(outdir, "timing.json"), "w"),
              ensure_ascii=False, indent=0)
    print(f"done in {time.time() - t0:.0f}s -> {out}")


if __name__ == "__main__":
    main()
