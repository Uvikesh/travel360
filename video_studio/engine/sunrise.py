"""16:9 "सूर्योदय ट्रैकर" long video (YouTube, 1920×1080), a look of its own
(not the countdown, report-file, सफ़र ट्रैकर, स्नो रिपोर्ट, छुट्टी प्लानर, मेला पासपोर्ट or ब्लूप्रिंट templates).

    python -m engine.sunrise episodes/<name>.json [--preview] [--stills 12,80] [--silent]

Look: full-screen photo (Ken Burns + push / cross transitions) under a dawn-sky tint whose colour follows the clock,
with glowing motes of light rising all the time. Right: the "सूर्योदय ट्रैकर" card: a big digital clock that runs
to each place's sunrise time and the official India map, coloured pixel by pixel from real sunrise calculations
for the episode's date: a glowing dawn line sweeps from east to west, the lit part turns gold, and every place pin
bursts into a little sun when the line reaches it. Below the map: info rows that count up. Top: a time line
(5:30 → 8:00) with a marker per place and a sun that slides to the current time. Left: corner notes and a
"सफ़र कार्ड" (how to reach + cost) that slides up. Other blocks: hook (title, chips, the map sweeping across
the whole country in a loop), tips (strips that get a drawn sun-tick), outro (a sunrise timetable with bars that
grow from the first sunrise), end.

place block: {"kind": "place", "pl": {n, name, short, state, lat, lon, rise ("05:53"), badge, specs [{label, text |
v unit dec, line, off}], card {rows [[emoji, text]], fare}, map_line/off, card_line/off}}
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

G = {}
NIGHT = (22, 20, 58)          # pre-dawn indigo (base colour of this look)
DUSK = (64, 36, 104)
SUN = (255, 150, 40)
GOLD = (255, 206, 84)
CREAM = (255, 246, 228)
ROSE = (238, 104, 92)
WHITE = (255, 255, 255)
RED = (226, 56, 56)
INK = (40, 28, 40)
PANEL = (1250, 112, 1892, 1004)
MAPBOX = (16, 172, 626, 700)    # map area inside the panel (panel-local, unscaled)
TL = (540, 22, 1880, 88)        # time line across the top
T0, T1 = 5 * 60 + 30, 8 * 60    # time line range (minutes IST)


def _hm(m):
    m = int(round(m))
    return f"{m // 60}:{m % 60:02d}"


def _mins(txt):
    h, m = txt.split(":")
    return int(h) * 60 + int(m)


# ------------------------------------------------------------------ astronomy (NOAA approximation)
def sunrise_ist(lat, lon, date=(2027, 1, 1)):
    """Sunrise in minutes after midnight IST (standard refraction, sea level). Works on numpy arrays."""
    import datetime as _dt
    doy = _dt.date(*date).timetuple().tm_yday
    g = 2 * math.pi / 365 * (doy - 1 + (6 - 12) / 24)
    eqt = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g) - 0.014615 * math.cos(2 * g)
                    - 0.040849 * math.sin(2 * g))
    dec = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
           + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    phi = np.radians(lat)
    c = np.cos(np.radians(90.833)) / (np.cos(phi) * np.cos(dec)) - np.tan(phi) * np.tan(dec)
    ha = np.degrees(np.arccos(np.clip(c, -1, 1)))
    return 720 - 4 * (np.asarray(lon) + ha) - eqt + 330


# ------------------------------------------------------------------ helpers
def _rounded(w, h, s, fill, radius=16, shadow=True):
    p = 14 if shadow else 0
    im = Image.new("RGBA", (w + 2 * p, h + 2 * p), (0, 0, 0, 0))
    if shadow:
        sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle((p + 4, p + 8, p + w + 4, p + h + 8), radius=radius, fill=(0, 0, 0, 120))
        im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(8)))
    ImageDraw.Draw(im).rounded_rectangle((p, p, p + w, p + h), radius=radius, fill=fill)
    return im


def _sun_icon(r, rays=10, rot=0.0, col=GOLD, core=SUN):
    sz = int(r * 4)
    im = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = sz / 2
    for k in range(rays):
        a = rot + 2 * math.pi * k / rays
        d.line((c + math.cos(a) * r * 1.25, c + math.sin(a) * r * 1.25, c + math.cos(a) * r * 1.85, c + math.sin(a) * r * 1.85),
               fill=col + (255,), width=max(2, int(r * 0.22)))
    d.ellipse((c - r, c - r, c + r, c + r), fill=core + (255,), outline=col + (255,), width=max(2, int(r * 0.2)))
    return im


def _glow(r, col, a=150):
    sz = int(r * 2)
    yy, xx = np.mgrid[0:sz, 0:sz]
    d = np.hypot(xx - r, yy - r) / r
    al = (np.clip(1 - d, 0, 1) ** 2 * a).astype(np.uint8)
    return Image.fromarray(np.dstack([np.full((sz, sz, 3), col, np.uint8), al]), "RGBA")


def _note_card(head, text, s, maxw=620):
    f = F(36 * s, "Bold")
    lines = _wrap(text, f, int(maxw * s))
    lh = int(48 * s)
    w = int(maxw * s + 70 * s)
    h = int(70 * s) + len(lines) * lh
    im = _rounded(w, h, s, (30, 22, 56, 236), radius=int(16 * s))
    d = ImageDraw.Draw(im)
    p = 14
    d.rounded_rectangle((p, p, p + int(10 * s), p + h), radius=int(5 * s), fill=SUN + (255,))
    hd = _chip("☀️ " + head, 0.62 * s, fill=SUN, fg=WHITE, size=40)
    im.alpha_composite(hd, (p + int(26 * s), p + int(12 * s)))
    for k, li in enumerate(lines):
        d.text((p + int(32 * s), p + int(70 * s) + k * lh + lh // 2), li, font=f, fill=WHITE, anchor="lm")
    return im


def _dawn_scene(w, h, seed=0):
    """Illustrated dawn: night-to-gold sky, a rising sun with glow and layered mountain ridges (our own graphic)."""
    ys = np.linspace(0, 1, h)[:, None, None]
    top, mid, hor = np.array((26, 22, 70.)), np.array((150, 70, 120.)), np.array((255, 176, 96.))
    sky = np.where(ys < 0.45, top + (mid - top) * (ys / 0.45), mid + (hor - mid) * ((ys - 0.45) / 0.3).clip(0, 1))
    sky = np.repeat(sky, w, 1)
    rng = np.random.default_rng(seed)
    st = (rng.random((h, w)) > 0.9985) * np.clip(0.45 - ys[..., 0], 0, 1) * 500
    sky = sky + st[..., None]
    sx, sy, sr = w * (0.42 + 0.16 * (seed % 3)), h * 0.66, h * 0.075
    yy, xx = np.mgrid[0:h, 0:w]
    dd = np.hypot(xx - sx, yy - sy)
    glow = np.exp(-(dd / (h * 0.32)) ** 2)[..., None]
    sky = sky * (1 - 0.6 * glow) + np.array((255, 214, 140.)) * 0.6 * glow
    disc = (dd < sr)[..., None]
    sky = np.where(disc, np.array((255, 236, 180.)), sky)
    im = Image.fromarray(np.clip(sky, 0, 255).astype(np.uint8), "RGB")
    d = ImageDraw.Draw(im)
    cols = [(118, 62, 112), (82, 40, 92), (52, 26, 66), (26, 14, 38)]
    for k, col in enumerate(cols):
        base = h * (0.62 + 0.09 * k)
        amp = h * (0.10 - 0.012 * k)
        ph = rng.uniform(0, 6.28, 3)
        pts = [(0, h)]
        for x in range(0, w + 8, 8):
            u = x / w
            y = base - amp * (1.1 * (1 - abs(math.sin(u * 4.2 + ph[0]))) ** 1.6 + 0.45 * (1 - abs(math.sin(u * 11 + ph[1]))) ** 2
                              + 0.12 * math.sin(u * 41 + ph[2]) - 0.5)
            pts.append((x, y))
        pts.append((w, h))
        d.polygon(pts, fill=col)
    return im


# ------------------------------------------------------------------ the map raster
class SunMap:
    """India map (official 36-region outline) with per-pixel sunrise times, rendered at w×h."""

    def __init__(self, w, h, date=(2027, 1, 1)):
        st = geo.india_states()
        xs = [p[0] for v in st.values() for r in v["rings"] for p in r]
        ys = [p[1] for v in st.values() for r in v["rings"] for p in r]
        bx0, bx1, by0, by1 = min(xs), max(xs), min(ys), max(ys)
        k = min((w - 20) / (bx1 - bx0), (h - 20) / (by1 - by0))
        ox = (w - (bx1 - bx0) * k) / 2 - bx0 * k
        oy = (h - (by1 - by0) * k) / 2 - by0 * k
        self.k, self.ox, self.oy, self.w, self.h = k, ox, oy, w, h
        ss = 3
        m = Image.new("L", (w * ss, h * ss), 0)
        d = ImageDraw.Draw(m)
        for v in st.values():
            for r in v["rings"]:
                if len(r) > 2:
                    d.polygon([((x * k + ox) * ss, (y * k + oy) * ss) for x, y in r], fill=255)
        self.mask = np.asarray(m.resize((w, h), Image.LANCZOS)).astype(np.float32) / 255.0
        bd = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(bd)
        for v in st.values():
            for r in v["rings"]:
                if len(r) > 2:
                    d.line([((x * k + ox) * ss, (y * k + oy) * ss) for x, y in r] + [((r[0][0] * k + ox) * ss, (r[0][1] * k + oy) * ss)],
                           fill=(255, 255, 255, 70), width=ss)
        self.borders = bd.resize((w, h), Image.LANCZOS)
        # pixel -> lon/lat (inverse of geo.project)
        P = geo.PROJ or geo.fit_projection()
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
        sx = (xx - ox) / k
        sy = (yy - oy) / k
        lon = (sx - P["x0"]) / P["k"]
        merc = (P["y0"] - sy) / P["ky"]
        lat = np.degrees(2 * np.arctan(np.exp(merc)) - math.pi / 2)
        self.rise = sunrise_ist(lat, lon, date).astype(np.float32)
        rng = np.random.default_rng(5)
        self.stars = (rng.random((h, w)) > 0.996).astype(np.float32)

    def xy(self, lat, lon):
        x, y = geo.project(lon, lat)
        return x * self.k + self.ox, y * self.k + self.oy

    def frame(self, T, t):
        """RGBA map for clock time T (minutes IST)."""
        r = self.rise
        lit = np.clip((T - r) / 7.0 + 0.5, 0, 1)
        age = np.clip((T - r) / 60.0, 0, 1)[..., None]
        day = np.array(SUN, np.float32) * (1 - age) + np.array(GOLD, np.float32) * age
        day = day * (0.86 + 0.14 * age)
        night = np.array((38, 34, 92), np.float32)[None, None, :] * np.ones_like(day)
        tw = 0.5 + 0.5 * np.sin(t * 2.0 + np.arange(self.w)[None, :] * 0.7)
        night = night + (self.stars * tw * (1 - lit))[..., None] * 160
        rgb = night * (1 - lit[..., None]) + day * lit[..., None]
        band = np.exp(-((T - r) / 3.2) ** 2)
        rgb = rgb + band[..., None] * np.array((255, 236, 170), np.float32) * 0.85
        a = self.mask * 255
        im = Image.fromarray(np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), a.astype(np.uint8)]), "RGBA")
        # glow halo outside the coast along the dawn line
        gl = np.clip(band * self.mask, 0, 1)
        halo = Image.fromarray((gl * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(9))
        hal = np.asarray(halo).astype(np.float32) * 0.9
        hi = Image.fromarray(np.dstack([np.full((self.h, self.w, 3), (255, 214, 120), np.uint8), hal.astype(np.uint8)]), "RGBA")
        out = Image.new("RGBA", (self.w, self.h), (0, 0, 0, 0))
        out.alpha_composite(hi)
        out.alpha_composite(im)
        out.alpha_composite(self.borders)
        return out


# ------------------------------------------------------------------ state
class Sunrise:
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
        self.tag = _chip(ep.get("tag", "🌅 सूर्योदय ट्रैकर"), 0.62 * s, fill=NIGHT, fg=GOLD, size=40)
        self.places = [b["pl"] for b in bl if b["kind"] == "place"]
        for p in self.places:
            p["_rise"] = _mins(p["rise"])
        self.extra = ep.get("map_pins", [])
        for p in self.extra:
            p["_rise"] = _mins(p["rise"])
        mw, mh = int((MAPBOX[2] - MAPBOX[0]) * s), int((MAPBOX[3] - MAPBOX[1]) * s)
        self.map = SunMap(mw, mh, tuple(ep.get("date", [2027, 1, 1])))
        self.captions = []
        f = F(44 * s, "Bold")
        for a, bb, txt in ep.get("captions", []):
            self.captions.append((a, bb, self._cap(txt, f)))
        for b in bl:
            self._prep(b)
        self.panel_base = self._panel_base()
        self.tl_base = self._tl_base()

    # -- clock time for the map / time line at video time t
    def clock(self, b, t):
        dt = t - b["t"]
        k = b["kind"]
        if k == "hook":
            per = b.get("sweep", 9.0)
            u = ((dt - b.get("map_at", 1.0)) % per) / per
            return T0 + 10 + (T1 - T0 - 10) * _e(min(1.0, u / 0.8))
        if k == "place":
            pl = b["pl"]
            i = self.places.index(pl)
            prev = self.places[i - 1]["_rise"] if i > 0 else pl["_rise"] - 16
            u = _e((dt - pl.get("map_at", 0.8)) / 3.0)
            return prev + (pl["_rise"] - prev) * u + max(0.0, dt - pl.get("map_at", 0.8) - 3.0) * 0.05
        if k == "outro":
            rows = b.get("rows", [])
            last = self.places[0]["_rise"] - 5
            for r in rows:
                ra = r.get("at", 99)
                if dt >= ra:
                    last = _mins(r["time"]) if dt >= ra + 1.2 else last + (_mins(r["time"]) - last) * _e((dt - ra) / 1.2)
            return last
        return self.places[-1]["_rise"] + 10 if self.places else 420

    def _cap(self, txt, f):
        s = self.s
        d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
        lines = _wrap(txt, f, int(980 * s))
        lh = int(60 * s)
        w = int(max(d0.textlength(x, font=f) for x in lines) + 60 * s)
        h = len(lines) * lh + int(24 * s)
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=int(h / 2 if len(lines) == 1 else 22 * s), fill=(26, 18, 50, 224))
        d.rounded_rectangle((int(10 * s), h - int(6 * s), w - int(10 * s), h - int(2 * s)), radius=2, fill=SUN + (255,))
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
            if f.startswith("@dawn"):
                G[key] = _dawn_scene(int(w * 1.15), int(h * 1.15), int(f[5:] or 0))
                return G[key]
            if not os.path.exists(fp):
                print("  MISSING PHOTO", f)
                im = Image.new("RGB", (w, h), (90, 80, 120))
            else:
                im = grade(Image.open(fp).convert("RGB"))
            if fit:
                s = self.s
                bg = _cover(im, w, h, 0.5, 0.5).filter(ImageFilter.GaussianBlur(28))
                bg = Image.blend(bg, Image.new("RGB", bg.size, NIGHT), 0.4)
                bw, bh = int(700 * s), int(640 * s)
                k = min(bw / im.width, bh / im.height)
                sm = im.resize((int(im.width * k), int(im.height * k)), Image.LANCZOS)
                pad = int(10 * s)
                fr = Image.new("RGB", (sm.width + 2 * pad, sm.height + 2 * pad), CREAM)
                fr.paste(sm, (pad, pad))
                bg.paste(fr, (int(900 * s) - fr.width // 2, int(560 * s) - fr.height // 2))
                G[key] = bg
            else:
                G[key] = _cover(im, int(w * 1.15), int(h * 1.15), fx, fy)
        return G[key]

    def _panel_base(self):
        s = self.s
        w, h = int((PANEL[2] - PANEL[0]) * s), int((PANEL[3] - PANEL[1]) * s)
        im = _rounded(w, h, s, (20, 16, 46, 238), radius=int(22 * s))
        d = ImageDraw.Draw(im)
        p = 14
        ys = np.linspace(0, 1, int(150 * s))[:, None]
        sky = (np.array(NIGHT)[None, None, :] * (1 - ys[..., None]) + np.array(DUSK)[None, None, :] * ys[..., None])
        sky = np.repeat(sky, w, 1).astype(np.uint8)
        sk = Image.fromarray(sky, "RGB").convert("RGBA")
        m = Image.new("L", sk.size, 0)
        ImageDraw.Draw(m).rounded_rectangle((0, 0, w, sk.height + 40), radius=int(22 * s), fill=255)
        im.paste(sk, (p, p), m)
        d.text((p + int(26 * s), p + int(34 * s)), "सूर्योदय ट्रैकर", font=F(30 * s, "Bold"), fill=GOLD, anchor="lm")
        d.text((p + w - int(26 * s), p + int(34 * s)), self.ep.get("date_label", "1 जनवरी 2027"), font=F(28 * s, "Bold"),
               fill=CREAM, anchor="rm")
        d.line((p + int(20 * s), p + int(160 * s), p + w - int(20 * s), p + int(160 * s)), fill=SUN + (160,), width=2)
        return im

    def _tl_base(self):
        s = self.s
        x0, y0, x1, y1 = [int(v * s) for v in TL]
        w, h = x1 - x0, y1 - y0
        im = Image.new("RGBA", (w, h + int(40 * s)), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, w, h), radius=int(h / 2), fill=(20, 16, 46, 210))
        g = np.linspace(0, 1, w - int(80 * s))[None, :]
        bar = (np.array((60, 50, 140))[None, None, :] * (1 - g[..., None]) + np.array(SUN)[None, None, :] * g[..., None])
        bh = int(8 * s)
        bar = Image.fromarray(np.repeat(bar, bh, 0).astype(np.uint8), "RGB").convert("RGBA")
        im.alpha_composite(bar, (int(40 * s), h // 2 - bh // 2))
        f = F(20 * s, "Bold")
        for m in range(T0, T1 + 1, 30):
            x = self.tl_x(m) - x0
            d.line((x, h // 2 - int(14 * s), x, h // 2 + int(14 * s)), fill=WHITE + (180,), width=2)
            d.text((x, h - int(2 * s)), _hm(m), font=f, fill=WHITE + (200,), anchor="mb")
        return im

    def tl_x(self, m):
        s = self.s
        x0, x1 = (TL[0] + 40) * s, (TL[2] - 40) * s
        return x0 + (x1 - x0) * (m - T0) / (T1 - T0)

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
        for x in b.get("notes", []):
            slot.append([b["t"] + x.get("at", 0), (x, _note_card(x.get("head", "जानकारी"), x["text"], s))])
        slot.sort(key=lambda z: z[0])
        for q, z in enumerate(slot):
            nxt = slot[q + 1][0] - 0.25 if q + 1 < len(slot) else b["t1"] - 0.3
            z.append(min(nxt, z[0] + z[1][0].get("dur", 9.0)))
        b["_slot"] = slot
        k = b["kind"]
        if k == "place" and b["pl"].get("card"):
            b["_card"] = _card_img(self, b["pl"]["card"])
        if k == "hook":
            b["_t"] = [graphics.title_text(x, int(100 * s), fill=[WHITE, GOLD][q % 2], stroke=NIGHT, stroke_w=int(10 * s))
                       for q, x in enumerate(b.get("big_title", []))]
            b["_chips"] = [(x.get("at", 0), _chip(x["text"], 1.0 * s, fill=CREAM, fg=NIGHT)) for x in b.get("chips", [])]
        if k in ("rules", "tips"):
            b["_list"] = _check_rows(self, b.get("items", []))
            b["_ltitle"] = _fit(b.get("title", ""), int(1100 * s), int(66 * s), fill=GOLD, stroke=NIGHT)
        if k == "outro":
            b["_ltitle"] = _fit(b.get("title", ""), int(1300 * s), int(62 * s), fill=WHITE, stroke=NIGHT)
            if b.get("sum"):
                b["_sum"] = _fit(b["sum"], int(1400 * s), int(46 * s), fill=GOLD, stroke=NIGHT)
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


# ------------------------------------------------------------------ panel (clock + map + rows)
def _panel(frame, st, b, t, dt, T, active=None, rows=None, at=0.6):
    s = st.s
    if dt < at:
        return
    im = st.panel_base.copy()
    p = 14
    d = ImageDraw.Draw(im)
    w = im.width - 2 * p
    # clock
    cx = p + w // 2
    sun = _sun_icon(int(22 * s), rot=t * 0.6)
    im.alpha_composite(sun, (p + int(36 * s), p + int(110 * s) - sun.height // 2))
    d.text((cx + int(20 * s), p + int(108 * s)), _hm(T), font=F(92 * s, "ExtraBold"), fill=WHITE, anchor="mm")
    d.text((p + w - int(30 * s), p + int(126 * s)), "बजे", font=F(30 * s, "Bold"), fill=GOLD, anchor="rm")
    # map
    mp_ = st.map
    mx, my = p + int(MAPBOX[0] * s), p + int(MAPBOX[1] * s)
    im.alpha_composite(mp_.frame(T, t), (mx, my))
    fl = F(19 * s, "Bold")
    pins = list(st.places) + list(st.extra)
    for q, pl in enumerate(pins):
        x, y = mp_.xy(pl["lat"], pl["lon"])
        x, y = mx + x, my + y
        up = T >= pl["_rise"] - 0.2
        is_act = active is not None and pl is active
        if up:
            r = int((15 if is_act else 10) * s)
            if is_act:
                ph = (t * 0.8) % 1.0
                rr = int(r * (1.6 + 2.4 * ph))
                d.ellipse((x - rr, y - rr, x + rr, y + rr), outline=GOLD + (int(220 * (1 - ph)),), width=max(2, int(3 * s)))
                g = _glow(int(r * 3), GOLD, 160)
                im.alpha_composite(g, (int(x - g.width / 2), int(y - g.height / 2)))
            sic = _sun_icon(r, rays=8, rot=t * 0.9 + q)
            im.alpha_composite(sic, (int(x - sic.width / 2), int(y - sic.height / 2)))
        else:
            r = int(7 * s)
            d.ellipse((x - r, y - r, x + r, y + r), outline=CREAM + (230,), width=max(2, int(3 * s)), fill=(38, 34, 92, 255))
        if pl.get("short") and (is_act or (up and pl in st.extra) or (up and active is None and b["kind"] != "hook")):
            lab = f"{pl['short']} {pl['rise']}"
            fl = F(26 * s, "ExtraBold")
            side = pl.get("label_side", "r")
            tx = x + int(18 * s) if side == "r" else x - int(18 * s)
            d.text((tx, y + int(pl.get("label_dy", 0) * s)), lab, font=fl, fill=WHITE, anchor="lm" if side == "r" else "rm", stroke_width=max(2, int(3 * s)), stroke_fill=NIGHT)
    # info rows
    if rows:
        y = p + int(704 * s)
        rh = int(58 * s)
        fr = F(28 * s, "Bold")
        fv = F(36 * s, "ExtraBold")
        for r in rows:
            ra = r.get("at", 0)
            if dt < ra:
                y += rh
                continue
            u = _e((dt - ra) / 0.5)
            a = int(255 * u)
            d.text((p + int(28 * s), y + rh // 2), r["label"], font=fr, fill=CREAM + (a,), anchor="lm")
            if "v" in r:
                v = r["v"] * _e((dt - ra) / 1.0)
                txt = (f"{v:.{r.get('dec', 0)}f}" if r.get("dec") else f"{int(round(v)):,}") + " " + r.get("unit", "")
            else:
                txt = r["text"]
            d.text((p + w - int(28 * s), y + rh // 2), txt.strip(), font=fv, fill=GOLD + (a,), anchor="rm")
            d.line((p + int(28 * s), y + rh - 3, p + int(28 * s) + (w - int(56 * s)) * u, y + rh - 3), fill=SUN + (150,), width=2)
            y += rh
    u = _e((dt - at) / 0.6)
    x0, y0 = int(PANEL[0] * s) - p, int(PANEL[1] * s) - p
    _paste(frame, _alpha(im, u), int(x0 + (1 - u) * 160 * s), y0)


def _timeline(frame, st, T, t, active=None):
    s = st.s
    x0, y0 = int(TL[0] * s), int(TL[1] * s)
    im = st.tl_base
    frame.alpha_composite(im, (x0, y0))
    d = ImageDraw.Draw(frame)
    h = int((TL[3] - TL[1]) * s)
    cy = y0 + h // 2
    f = F(19 * s, "Bold")
    for q, pl in enumerate(st.places):
        x = st.tl_x(pl["_rise"])
        up = T >= pl["_rise"] - 0.2
        r = int(8 * s)
        d.ellipse((x - r, cy - r, x + r, cy + r), fill=(GOLD if up else (70, 60, 130)) + (255,), outline=WHITE + (255,), width=2)
        if pl is active:
            rr = int(13 * s)
            d.ellipse((x - rr, cy - rr, x + rr, cy + rr), outline=GOLD + (255,), width=max(2, int(3 * s)))
    x = st.tl_x(min(max(T, T0), T1))
    g = _glow(int(30 * s), GOLD, 150)
    frame.alpha_composite(g, (int(x - g.width / 2), int(cy - g.height / 2)))
    sic = _sun_icon(int(13 * s), rot=t)
    frame.alpha_composite(sic, (int(x - sic.width / 2), int(cy - sic.height / 2)))


# ------------------------------------------------------------------ travel card (left)
def _card_img(st, cd):
    s = st.s
    w = int(600 * s)
    rows = cd.get("rows", [])
    f = F(32 * s, "Bold")
    lines = []
    for e, txt in rows:
        for q, li in enumerate(_wrap(txt, f, int(470 * s))):
            lines.append((e if q == 0 else None, li))
    lh = int(46 * s)
    h = int(84 * s) + len(lines) * lh + (int(80 * s) if cd.get("fare") else int(18 * s))
    im = _rounded(w, h, s, CREAM + (255,), radius=int(18 * s))
    d = ImageDraw.Draw(im)
    p = 14
    hb = int(64 * s)
    band = Image.new("RGBA", (w, hb))
    g = np.linspace(0, 1, w)[None, :]
    arr = (np.array(ROSE)[None, None, :] * (1 - g[..., None]) + np.array(SUN)[None, None, :] * g[..., None])
    band = Image.fromarray(np.repeat(arr, hb, 0).astype(np.uint8), "RGB").convert("RGBA")
    m = Image.new("L", (w, hb), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, w, hb + 30), radius=int(18 * s), fill=255)
    im.paste(band, (p, p), m)
    d.text((p + int(24 * s), p + hb // 2), cd.get("head", "सफ़र कार्ड: कैसे पहुँचें"), font=F(32 * s), fill=WHITE, anchor="lm")
    sic = _sun_icon(int(16 * s), col=WHITE, core=GOLD)
    im.alpha_composite(sic, (p + w - sic.width - int(10 * s), p + (hb - sic.height) // 2))
    y = p + int(80 * s)
    for e, li in lines:
        if e:
            em = _emoji(e, int(32 * s))
            if em.width > 44 * s:
                em = em.resize((int(44 * s), max(1, int(em.height * 44 * s / em.width))), Image.LANCZOS)
            im.alpha_composite(em, (p + int(20 * s), y + (lh - em.height) // 2))
        d.text((p + int(76 * s), y + lh // 2), li, font=f, fill=INK, anchor="lm")
        y += lh
    if cd.get("fare"):
        c = _chip(cd["fare"], 0.82 * s, fill=NIGHT, fg=GOLD, size=40)
        im.alpha_composite(c, (p + int(20 * s), y + int(10 * s)))
    return im


def _card(frame, st, b, dt):
    s = st.s
    im = b.get("_card")
    if im is None:
        return
    at = b["pl"].get("card_at", 99)
    if dt < at:
        return
    u = _e((dt - at) / 0.6)
    x = int(40 * s)
    y = int(st.H - im.height - 170 * s + (1 - u) * 300 * s)
    _paste(frame, _alpha(im, u), x, y)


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
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=int(h / 2.4), fill=(26, 18, 50, 226))
        d.ellipse((int(22 * s), h // 2 - int(28 * s), int(78 * s), h // 2 + int(28 * s)), outline=GOLD, width=max(2, int(4 * s)))
        em = _emoji(x.get("e", "📌"), int(44 * s))
        if em.width > 56 * s:
            em = em.resize((int(56 * s), max(1, int(em.height * 56 * s / em.width))), Image.LANCZOS)
        im.alpha_composite(em, (int(104 * s), (h - em.height) // 2))
        for q, li in enumerate(lines):
            d.text((int(178 * s), int(17 * s) + q * lh + lh // 2), li, font=f, fill=WHITE, anchor="lm")
        out.append((x.get("at", 0), im))
    return out


def _check_list(frame, st, b, t, dt):
    s = st.s
    tl = b["_ltitle"]
    x, y = int(60 * s), int(140 * s)
    _paste(frame, _alpha(tl, _e(dt / 0.4)), x, y)
    y += tl.height + int(10 * s)
    for at, im in b["_list"]:
        if dt >= at:
            u = _e((dt - at) / 0.45)
            ux = int(x - (1 - u) * 260 * s)
            _paste(frame, _alpha(im, u), ux, y)
            v = _e((dt - at - 0.55) / 0.4)
            if v > 0:
                cx, cy = ux + int(50 * s), y + im.height // 2
                sic = _sun_icon(int(14 * s * v), rays=8, rot=t)
                frame.alpha_composite(sic, (int(cx - sic.width / 2), int(cy - sic.height / 2)))
        y += im.height + int(10 * s)


# ------------------------------------------------------------------ outro: sunrise timetable
def _outro(frame, st, b, t, dt):
    s = st.s
    W = st.W
    w, h = int(1560 * s), int(800 * s)
    x0, y0 = (W - w) // 2, int(130 * s)
    key = ("table", W)
    rows = b.get("rows", [])
    if key not in G:
        im = _rounded(w, h, s, (20, 16, 46, 240), radius=int(24 * s), shadow=False)
        d = ImageDraw.Draw(im)
        tl = b["_ltitle"]
        im.alpha_composite(tl, ((w - tl.width) // 2, int(24 * s)))
        hy = int(118 * s)
        fh = F(26 * s, "Bold")
        for cx, lab in ((60, "जगह"), (430, "सूर्योदय"), (640, "पहले सूरज के बाद")):
            d.text((int(cx * s), hy + int(20 * s)), lab, font=fh, fill=GOLD, anchor="lm")
        d.line((int(40 * s), hy + int(46 * s), w - int(40 * s), hy + int(46 * s)), fill=SUN + (160,), width=2)
        G[key] = im
    im = G[key].copy()
    d = ImageDraw.Draw(im)
    hy = int(178 * s)
    rh = int(76 * s)
    fr = F(36 * s, "Bold")
    fn = F(44 * s, "ExtraBold")
    first = _mins(rows[0]["time"]) if rows else 0
    span = max(1, max(_mins(r["time"]) for r in rows) - first) if rows else 1
    bx0, bx1 = int(640 * s), w - int(330 * s)
    for k, r in enumerate(rows):
        ra = r.get("at", 99)
        u = _e((dt - ra) / 0.6)
        y = hy + rh * k
        if u <= 0:
            continue
        a = int(255 * u)
        col = WHITE if not r.get("dim") else (190, 180, 220)
        d.text((int(60 * s), y + rh // 2), r["name"], font=fr, fill=col + (a,), anchor="lm")
        d.text((int(430 * s), y + rh // 2), r["time"], font=fn, fill=GOLD + (a,), anchor="lm")
        v = _e((dt - ra - 0.2) / 1.2)
        L = (_mins(r["time"]) - first) / span
        xe = bx0 + (bx1 - bx0) * L * v
        bh = int(20 * s)
        d.rounded_rectangle((bx0, y + rh // 2 - bh // 2, max(bx0 + bh, xe), y + rh // 2 + bh // 2), radius=bh // 2,
                            fill=(SUN if not r.get("dim") else (120, 100, 170)) + (a,))
        sic = _sun_icon(int(14 * s), rays=8, rot=t + k)
        im.alpha_composite(_alpha(sic, u), (int(max(bx0 + bh, xe) - sic.width / 2), y + rh // 2 - sic.height // 2))
        gap = _mins(r["time"]) - first
        lab = "सबसे पहले" if gap == 0 else (f"+{gap} मिनट" if gap < 60 else f"+{gap // 60} घंटा {gap % 60} मिनट")
        d.text((w - int(40 * s), y + rh // 2), lab, font=F(28 * s, "Bold"), fill=CREAM + (a,), anchor="rm")
    if "_sum" in b:
        sa = b.get("sum_at", 99)
        if dt >= sa:
            _pop(im, b["_sum"], w / 2, h - int(56 * s), dt - sa, 0.4)
    u = _e(dt / 0.7)
    _paste(frame, _alpha(im, u), x0, int(y0 + (1 - u) * 60 * s))


# ------------------------------------------------------------------ sky tint + light motes
def _sky(frame, st, T, t):
    W, H, s = st.W, st.H, st.s
    key = ("skyg", W)
    if key not in G:
        ys = np.linspace(0, 1, H)[:, None]
        G[key] = np.clip((0.45 - ys) / 0.45, 0, 1) ** 1.4
    u = min(1.0, max(0.0, (T - T0) / (T1 - T0)))
    c0 = np.array((90, 50, 140), np.float32)
    c1 = np.array((255, 140, 60), np.float32)
    col = (c0 * (1 - u) + c1 * u).astype(np.uint8)
    ck = ("sky", W, tuple(col // 6))
    if ck not in G:
        a = (G[key] * 110).astype(np.uint8)
        a = np.repeat(a, W, 1)
        G[ck] = Image.fromarray(np.dstack([np.full((H, W, 3), (col // 6) * 6, np.uint8), a]), "RGBA")
        if len([k for k in G if isinstance(k, tuple) and k[0] == "sky"]) > 24:
            del G[[k for k in G if isinstance(k, tuple) and k[0] == "sky"][0]]
    frame.alpha_composite(G[ck])
    # motes of light rising slowly
    mk = ("mote", W)
    if mk not in G:
        G[mk] = [_glow(int(r * s), GOLD, 120) for r in (6, 9, 13)]
    rng = random.Random(11)
    for k in range(26):
        x0 = rng.uniform(0, W * 0.64)
        sp = rng.uniform(18, 44) * s
        ph = rng.uniform(0, 1000)
        y = H - ((t * sp + ph * sp) % (H * 1.1))
        x = x0 + math.sin(t * 0.6 + ph) * 22 * s
        g = G[mk][k % 3]
        a = 0.35 + 0.35 * math.sin(t * 1.7 + ph)
        frame.alpha_composite(_alpha(g, max(0.05, a)), (int(x), int(y)))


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
        g = np.clip((0.12 - ys) / 0.12, 0, 1) * 140 + np.clip((ys - 0.74) / 0.26, 0, 1) ** 1.3 * 140
        g = np.maximum(g, np.clip((0.36 - xs) / 0.36, 0, 1) * 90)
        G["shade"] = Image.fromarray(np.dstack([np.full((H, W, 3), (14, 10, 34), np.uint8), g.astype(np.uint8)]), "RGBA")
    frame.alpha_composite(G["shade"])
    T = st.clock(b, t)
    if kind == "end":
        frame.alpha_composite(Image.new("RGBA", (W, H), NIGHT + (int(228 * _e(dt / 0.5)),)))
        _sky(frame, st, T, t)
        sz = int(280 * s)
        lg = G.setdefault(("logo_big", W), st.logo_src.resize((sz, sz), Image.LANCZOS))
        gl = G.setdefault(("logo_glow", W), _glow(int(220 * s), SUN, 120))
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
        frame.alpha_composite(st.logo, (int(30 * s), int(18 * s)))
        return frame.convert("RGB").tobytes()
    _sky(frame, st, T, t)
    if kind == "hook":
        y = int(180 * s)
        for q, ti in enumerate(b["_t"]):
            ta = b.get("title_at", [0, 0, 0])
            at = ta[q] if q < len(ta) else 0
            if dt >= at:
                u = _e((dt - at) / 0.35) if at > 0 else 1.0
                _paste(frame, _alpha(ti, u), int(60 * s - (1 - u) * 120 * s), y)
            y += ti.height - int(8 * s)
        cy, cx = int(H * 0.60), int(60 * s)
        for q, (at, im) in enumerate(b["_chips"]):
            if dt >= at:
                _pop(frame, im, cx + im.width / 2, cy + (q // 2) * int(104 * s) + im.height / 2, dt - at, 0.3)
            cx += im.width + int(18 * s)
            if q % 2 == 1:
                cx = int(60 * s)
        _panel(frame, st, b, t, dt, T, rows=b.get("specs"), at=b.get("map_at", 1.0))
    elif kind in ("rules", "tips"):
        _check_list(frame, st, b, t, dt)
    elif kind == "outro":
        _outro(frame, st, b, t, dt)
    elif kind == "place":
        pl = b["pl"]
        _panel(frame, st, b, t, dt, T, active=pl, rows=pl.get("specs"), at=pl.get("panel_at", 0.4))
        _card(frame, st, b, dt)
        for t0, (x, im), t1 in b["_slot"]:
            if t0 <= t < t1:
                q = _e((t - t0) / 0.4) * (1 - _e((t - t1 + 0.35) / 0.35))
                _paste(frame, _alpha(im, q), int(60 * s - (1 - q) * 80 * s), int(250 * s))
        bd = b.get("_badge")
        if bd is None and pl.get("badge"):
            bd = b["_badge"] = _chip(pl["badge"], 0.9 * s, fill=SUN, fg=WHITE, size=44)
    if kind in ("place", "tips", "hook"):
        _timeline(frame, st, T, t, active=b.get("pl"))
    frame.alpha_composite(st.logo, (int(30 * s), int(18 * s)))
    frame.alpha_composite(st.tag, (int(30 * s) + st.logo.width + int(14 * s), int(118 * s)))
    if kind == "place" and b.get("_badge") is not None:
        bd = b["_badge"]
        at = b["pl"].get("badge_at", 2.0)
        if dt >= at:
            _pop(frame, bd, int(60 * s) + bd.width / 2, int(118 * s) + st.tag.height + int(16 * s) + bd.height / 2, dt - at, 0.4)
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
    g = np.clip((0.62 - xs) / 0.62, 0, 1) * 215
    im.alpha_composite(Image.fromarray(np.dstack([np.full((H, W, 3), (18, 12, 40), np.uint8),
                                                  np.repeat(g, H, 0).astype(np.uint8)]), "RGBA"))
    # mini sunrise map on the right
    sm = None if th.get("map") is False else SunMap(380, 420, tuple(ep.get("date", [2027, 1, 1])))
    if sm is not None:
        mi = sm.frame(_mins(th.get("map_time", "6:20")), 0.0)
        gl = _glow(240, SUN, 90)
        im.alpha_composite(gl, (W - 400 - 40, 120))
        im.alpha_composite(mi, (W - 400, 150))
    for pin in (th.get("pins", []) if sm is not None else []):
        x, y = sm.xy(pin["lat"], pin["lon"])
        sic = _sun_icon(14, rays=8)
        im.alpha_composite(sic, (int(W - 400 + x - sic.width / 2), int(150 + y - sic.height / 2)))
    y = 34
    for q, li in enumerate(th["lines"]):
        x = _fit(li, 780, [84, 150, 70][q % 3], fill=[WHITE, GOLD, CREAM][q % 3], stroke=NIGHT)
        im.alpha_composite(x, (40, y))
        y += x.height - 4
    c = None
    if th.get("chip"):
        c = _chip(th["chip"], 1.0, fill=RED, fg=WHITE, size=44)
        im.alpha_composite(c, (40, H - c.height - 30))
    lg = st.logo_src.resize((110, 110), Image.LANCZOS)
    im.alpha_composite(lg, (40 + (c.width + 20 if c is not None else 0), H - 140))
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
        for key in ("panel", "map", "card", "badge"):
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
    st = Sunrise(ep, W, H, duration)
    G.update(st=st, W=W, H=H, fps=fps)
    print(f"duration {duration:.1f}s; blocks at " + ", ".join(f"{b['id']}={b['t']:.1f}" for b in st.blocks))
    if args.stills:
        for x in args.stills.split(","):
            Image.frombytes("RGB", (W, H), render_frame(int(float(x) * fps))).save(
                os.path.join(outdir, f"still_{float(x):06.1f}.png"))
        thumbnail(ep, st, os.path.join(outdir, "still_thumb.jpg"))
        print("stills ->", outdir)
        return
    music = score.score(duration, st.sections(), [], bpm=ep.get("bpm", 92), seed=ep.get("music_seed", 81))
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
    lines += ["", "आवाज़: AI (Google Gemini TTS). संगीत: चैनल का अपना (सिंथेसाइज़्ड).",
              "नक्शा: © OpenStreetMap contributors (ODbL). सूर्योदय समय: NOAA सौर गणना (अनुमानित)."]
    open(os.path.join(outdir, "credits.txt"), "w", encoding="utf-8").write("\n".join(lines))
    json.dump({"blocks": [{"id": b["id"], "t": b["t"], "lt": b.get("_lt")} for b in ep["blocks"]],
               "captions": ep.get("captions", [])}, open(os.path.join(outdir, "timing.json"), "w"),
              ensure_ascii=False, indent=0)
    print(f"done in {time.time() - t0:.0f}s -> {out}")


if __name__ == "__main__":
    main()
