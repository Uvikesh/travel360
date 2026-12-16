"""16:9 "सरकारी रिपोर्ट" long video (YouTube, 1920×1080) — a look of its own (not the countdown template).

    python -m engine.report episodes/<name>.json [--preview] [--stills 12,80] [--thumb]

Look: an opened report file. Navy desk background, a pinned photograph on the left (white border, slow Ken Burns,
cross-fades), a cream "paper" page on the right with the data (count-up stats, bar charts, donut, India map with
bubbles, comparison table, checklist). A chapter strip at the top shows which "पन्ना" (page) we are on, every data
page carries its source line, and each chapter opens with a paper title sheet + rubber stamp.

Block kinds (all voiced by AI narration "lines", grouped into "part"s, one Gemini request per part):
  tickets  full-bleed photo, title (visible on frame 0), two ticket stubs {who, price, sub, line}
  stats    stats [{value, dec, unit, label, sub, line, dots?}] count up one under the other
  bars     title, items [{label, value, text, line}] horizontal bars grow in
  donut    title, items [{label, value, line, color?}]
  map      title, items [{id (state id), label, value, text, line}] bubbles on the official India map
  table    title, cols [a, b, c], rows [{cells: [..], line}]
  tips     title, items [{text, line}] ticks in one by one
  photo    full-bleed photo shots + paper notes [{text, head, line}]
  summary  items [{text, line}] + ask (ask_line)
  end      end screen (logo, like/subscribe, ask); the right side stays free for YouTube end-screen elements
Common: shots [{f, fx, fy, line, off}], chapter_no + chapter_title (opening sheet), chapter (YouTube chapter name),
        source (footnote), part.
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
from .longform import _wrap, _ts, build_voice
from .recap import _cover, _fit
from .story import PHOTOS, ROOT, _alpha, _paste, _pop, grade, smooth

G = {}
NAVY = (16, 26, 52)
DESK = (12, 19, 40)
PAPER = (247, 241, 228)
PAPER2 = (236, 228, 210)
INK = (24, 34, 60)
MUTED = (112, 112, 124)
SAFF = (236, 118, 22)
TEAL = (16, 132, 120)
STAMPRED = (196, 36, 40)
WHITE = (255, 255, 255)
PALETTE = [SAFF, TEAL, (64, 110, 200), (160, 70, 160), (120, 130, 140), (200, 160, 40)]

# layout at 1920×1080 (scaled by s)
PH_BOX = (40, 140, 1000, 890)
PANEL = (1040, 140, 1880, 890)


def F(size, w="ExtraBold"):
    return graphics.font(int(size), weight=w)


def _fmt(v, dec):
    return f"{v:.{dec}f}" if dec else f"{int(round(v))}"


def _ease(x):
    return smooth(min(1.0, max(0.0, x)))


# ------------------------------------------------------------------ static pieces
def _paper(w, h, r=18):
    im = Image.new("RGBA", (w + 24, h + 28), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((12, 20, w + 12, h + 20), radius=r, fill=(0, 0, 0, 120))
    im = im.filter(ImageFilter.GaussianBlur(8))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((12, 8, w + 12, h + 8), radius=r, fill=PAPER + (255,))
    # faint ruled lines + red margin line, like a report page
    for y in range(8 + 70, h + 8 - 20, 46):
        d.line((30, y, w - 6, y), fill=(222, 214, 196, 255), width=1)
    d.line((12 + 54, 14, 12 + 54, h + 2), fill=(232, 170, 160, 255), width=2)
    return im


def _desk(W, H):
    ys = np.linspace(0, 1, H)[:, None]
    xs = np.linspace(0, 1, W)[None, :]
    v = 1 - 0.35 * ((xs - 0.5) ** 2 + (ys - 0.45) ** 2) * 2
    base = np.array(NAVY, np.float32)[None, None, :] * v[..., None]
    rng = np.random.default_rng(3)
    base += rng.normal(0, 2.0, (H, W, 1))
    return Image.fromarray(np.clip(base, 0, 255).astype(np.uint8), "RGB").convert("RGBA")


def _stamp(text, size, col=STAMPRED, angle=-12):
    f = F(size)
    d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    tw = int(d0.textlength(text, font=f))
    w, h = tw + size, int(size * 1.7)
    im = Image.new("RGBA", (w + 20, h + 20), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    lw = max(4, size // 10)
    d.rounded_rectangle((10, 10, w + 10, h + 10), radius=size // 4, outline=col + (230,), width=lw)
    d.rounded_rectangle((10 + lw * 2, 10 + lw * 2, w + 10 - lw * 2, h + 10 - lw * 2), radius=size // 5,
                        outline=col + (200,), width=max(2, lw // 2))
    d.text((10 + w // 2, 10 + h // 2), text, font=f, fill=col + (235,), anchor="mm")
    # ink texture: knock out random specks
    a = np.array(im)
    rng = np.random.default_rng(len(text))
    mask = rng.random(a.shape[:2]) < 0.10
    a[..., 3][mask] = (a[..., 3][mask] * 0.3).astype(np.uint8)
    return Image.fromarray(a, "RGBA").rotate(angle, resample=Image.BICUBIC, expand=True)


def _ticket(who, price, sub, col, s):
    w, h = int(560 * s), int(330 * s)
    im = Image.new("RGBA", (w + 30, h + 30), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((15, 25, w + 15, h + 25), radius=int(26 * s), fill=(0, 0, 0, 120))
    im = im.filter(ImageFilter.GaussianBlur(9))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((15, 15, w + 15, h + 15), radius=int(26 * s), fill=PAPER + (255,))
    hh = int(92 * s)
    d.rounded_rectangle((15, 15, w + 15, 15 + hh), radius=int(26 * s), fill=col + (255,))
    d.rectangle((15, 15 + hh - 26, w + 15, 15 + hh), fill=col + (255,))
    d.text((15 + w // 2, 15 + hh // 2), who, font=F(52 * s), fill=WHITE, anchor="mm")
    # perforation
    for x in range(15 + 20, w + 15 - 10, int(26 * s)):
        d.ellipse((x, 15 + hh + 6, x + 8, 15 + hh + 14), fill=(200, 190, 170, 255))
    d.text((15 + w // 2, 15 + hh + int(120 * s)), price, font=F(150 * s), fill=INK, anchor="mm")
    if sub:
        d.text((15 + w // 2, 15 + h - int(42 * s)), sub, font=F(36 * s, "Bold"), fill=MUTED, anchor="mm")
    return im


# ------------------------------------------------------------------ state
class Report:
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
        self.chapters = [b for b in bl if b.get("chapter_no")]
        self.n_ch = max([b["chapter_no"] for b in self.chapters] or [1])
        self.desk = _desk(W, H)
        self.box = tuple(int(v * s) for v in PH_BOX)
        self.panel = tuple(int(v * s) for v in PANEL)
        pw, ph = self.panel[2] - self.panel[0], self.panel[3] - self.panel[1]
        self.paper = _paper(pw, ph)
        self.cuts = []
        for b in bl:
            self._prep(b)
        self.captions = []
        f = F(44 * s, "Bold")
        for a, bb, txt in ep.get("captions", []):
            self.captions.append((a, bb, self._cap(txt, f)))
        self.tag = self._tag(ep.get("tag", "सरकारी रिपोर्ट 2026"))

    def _tag(self, text):
        s = self.s
        f = F(30 * s)
        d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
        w, h = int(d0.textlength(text, font=f) + 44 * s), int(54 * s)
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=int(10 * s), fill=PAPER + (255,))
        d.rectangle((0, 0, int(10 * s), h - 1), fill=SAFF + (255,))
        d.text((w // 2 + int(5 * s), h // 2), text, font=f, fill=INK, anchor="mm")
        return im

    def _cap(self, txt, f):
        s = self.s
        d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
        lines = _wrap(txt, f, int(1300 * s))
        lh = int(60 * s)
        w = int(max(d0.textlength(x, font=f) for x in lines) + 64 * s)
        h = len(lines) * lh + int(24 * s)
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=int(12 * s), fill=(10, 16, 34, 225))
        d.rectangle((0, int(8 * s), int(8 * s), h - int(8 * s)), fill=SAFF + (255,))
        for k, x in enumerate(lines):
            d.text((w // 2 + int(4 * s), int(12 * s) + k * lh + lh // 2), x, font=f, fill=WHITE, anchor="mm")
        return im

    def _img(self, f, fx, fy, w, h):
        key = ("img", f, fx, fy, w, h)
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
            G[key] = _cover(im, int(w * 1.15), int(h * 1.15), fx, fy)
        return G[key]

    def _prep(self, b):
        s, W = self.s, self.W
        dur = b["t1"] - b["t"]
        sh = [p if isinstance(p, dict) else {"f": p} for p in b.get("shots") or []]
        n = len(sh)
        for q, p in enumerate(sh):
            p["t0"] = b["t"] + p.get("at", dur * q / max(1, n))
            p["dir"] = (hash(p["f"]) + q) % 4
        for q, p in enumerate(sh):
            p["t1"] = sh[q + 1]["t0"] if q + 1 < n else b["t1"]
        b["_shots"] = sh
        full = b["kind"] in ("tickets", "photo")
        if full:
            self.cuts += [p["t0"] for p in sh if p["t0"] > 0.5]
        pw = self.panel[2] - self.panel[0]
        if b.get("title"):
            b["_title"] = self._fit_ink(b["title"], pw - int(120 * s), int(58 * s))
        if b.get("source"):
            b["_src"] = self._small("स्रोत: " + b["source"])
        if b.get("chapter_no"):
            b["_sheet"] = self._sheet(b)
        k = b["kind"]
        if k == "tickets":
            b["_t"] = [graphics.title_text(x, int(100 * s), stroke_w=int(9 * s)) for x in b.get("big_title", [])]
            cols = [STAMPRED, TEAL]
            b["_tk"] = [(_ticket(x["who"], x["price"], x.get("sub", ""), cols[q % 2], s)) for q, x in
                        enumerate(b["tickets"])]
            b["_stampim"] = _stamp(b["stamp"], int(60 * s), angle=-10) if b.get("stamp") else None
        if k == "photo":
            b["_notes"] = [self._note(x) for x in b.get("notes", [])]
        if k == "summary":
            b["_ask"] = self._fit_ink(b.get("ask", ""), pw - int(80 * s), int(46 * s), col=SAFF) if b.get("ask") else None
        if k == "end":
            b["_etitle"] = graphics.title_text(b.get("title", "वीडियो पसंद आया?"), int(84 * s))
            b["_btns"] = [graphics.icon_pill("👍", "लाइक", int(44 * s)),
                          graphics.icon_pill("🔔", "सब्सक्राइब", int(44 * s), fill=STAMPRED, fg=WHITE, outline=WHITE)]
            b["_eask"] = _fit(b.get("ask", ""), int(W * 0.5), int(48 * s), fill=(255, 200, 120)) if b.get("ask") else None

    def _fit_ink(self, text, maxw, size, col=INK):
        d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
        while d0.textlength(text, font=F(size)) > maxw and size > 30:
            size -= 2
        f = F(size)
        w = int(d0.textlength(text, font=f)) + 10
        im = Image.new("RGBA", (w, int(size * 1.6)), (0, 0, 0, 0))
        ImageDraw.Draw(im).text((5, int(size * 0.8)), text, font=f, fill=col, anchor="lm")
        return im

    def _small(self, text):
        s = self.s
        f = F(24 * s, "Bold")
        d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
        w = int(d0.textlength(text, font=f)) + 8
        im = Image.new("RGBA", (w, int(40 * s)), (0, 0, 0, 0))
        ImageDraw.Draw(im).text((4, int(20 * s)), text, font=f, fill=MUTED, anchor="lm")
        return im

    def _note(self, x):
        s = self.s
        fb, fh = F(46 * s), F(30 * s, "Bold")
        lines = _wrap(x["text"], fb, int(760 * s))
        d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
        tw = max(d0.textlength(z, font=fb) for z in lines)
        head = x.get("head", "रिपोर्ट नोट")
        pad, lh, hh = int(30 * s), int(64 * s), int(54 * s)
        w = int(max(tw, d0.textlength(head, font=fh) + 40 * s) + 2 * pad + 40 * s)
        h = hh + len(lines) * lh + 2 * pad - int(10 * s)
        im = Image.new("RGBA", (w + 24, h + 28), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rectangle((12, 20, w + 12, h + 20), fill=(0, 0, 0, 120))
        im = im.filter(ImageFilter.GaussianBlur(8))
        d = ImageDraw.Draw(im)
        d.rectangle((12, 8, w + 12, h + 8), fill=PAPER + (255,))
        d.rectangle((12, 8, 12 + int(12 * s), h + 8), fill=SAFF + (255,))
        d.text((12 + pad + int(20 * s), 8 + pad // 2 + hh // 2), head, font=fh, fill=SAFF, anchor="lm")
        for k, z in enumerate(lines):
            d.text((12 + pad + int(20 * s), 8 + pad // 2 + hh + k * lh + lh // 2), z, font=fb, fill=INK, anchor="lm")
        return im

    def _sheet(self, b):
        s = self.s
        w, h = int(1150 * s), int(470 * s)
        im = _paper(w, h, r=10)
        d = ImageDraw.Draw(im)
        d.text((12 + int(100 * s), 8 + int(85 * s)), f"पन्ना {b['chapter_no']} / {self.n_ch}", font=F(44 * s),
               fill=SAFF, anchor="lm")
        tl = _wrap(b["chapter_title"], F(92 * s), int(950 * s))
        for q, x in enumerate(tl):
            d.text((12 + int(100 * s), 8 + int(205 * s) + q * int(115 * s)), x, font=F(92 * s), fill=INK, anchor="lm")
        st = _stamp("रिपोर्ट", int(46 * s), angle=-14)
        im.alpha_composite(st, (im.width - st.width - int(40 * s), im.height - st.height - int(40 * s)))
        return im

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
        return [(b["t"], b["t1"], b.get("mood", {"tickets": "hook", "end": "end"}.get(b["kind"], "travel")))
                for b in self.blocks]


# ------------------------------------------------------------------ drawing helpers
def _kb(st, p, t, w, h):
    """Ken Burns crop of shot p, output size w×h."""
    im = st._img(p["f"], p.get("fx", 0.5), p.get("fy", 0.5), w, h)
    u = min(1.0, max(0.0, (t - p["t0"]) / max(1.0, p["t1"] - p["t0"])))
    z = 1.0 + 0.11 * (u if p["dir"] % 2 else 1 - u)
    cw, ch = min(int(w * 1.15 / z), im.width), min(int(h * 1.15 / z), im.height)
    dx = [(-1, 0), (1, 0), (0, -1), (0, 1)][p["dir"]]
    cx = im.width / 2 + dx[0] * (im.width - cw) / 2 * (u - 0.5) * 1.6
    cy = im.height / 2 + dx[1] * (im.height - ch) / 2 * (u - 0.5) * 1.6
    x0 = int(min(max(cx - cw / 2, 0), im.width - cw))
    y0 = int(min(max(cy - ch / 2, 0), im.height - ch))
    return im.crop((x0, y0, x0 + cw, y0 + ch)).resize((w, h), Image.BILINEAR).convert("RGBA")


def _shot_img(st, b, t, w, h, fade=0.45):
    sh = b["_shots"]
    if not sh:
        return None
    act = [q for q, p in enumerate(sh) if p["t0"] <= t] or [0]
    q = act[-1]
    im = _kb(st, sh[q], t, w, h)
    if q > 0 and t - sh[q]["t0"] < fade:
        prev = _kb(st, sh[q - 1], t, w, h)
        im = Image.blend(prev, im, smooth((t - sh[q]["t0"]) / fade))
    return im


def _photo_box(frame, st, b, t):
    x0, y0, x1, y1 = st.box
    w, h = x1 - x0, y1 - y0
    im = _shot_img(st, b, t, w - 2 * int(14 * st.s), h - 2 * int(14 * st.s))
    if im is None:
        return
    key = ("boxframe", w, h)
    if key not in G:
        fr = Image.new("RGBA", (w + 40, h + 40), (0, 0, 0, 0))
        d = ImageDraw.Draw(fr)
        d.rectangle((20, 30, w + 20, h + 30), fill=(0, 0, 0, 140))
        fr = fr.filter(ImageFilter.GaussianBlur(10))
        ImageDraw.Draw(fr).rectangle((20, 20, w + 20, h + 20), fill=(252, 250, 244, 255))
        G[key] = fr
    frame.alpha_composite(G[key], (x0 - 20, y0 - 20))
    m = int(14 * st.s)
    frame.alpha_composite(im, (x0 + m, y0 + m))
    # paper-clip tab
    d = ImageDraw.Draw(frame)
    d.rounded_rectangle((x0 + int(60 * st.s), y0 - int(22 * st.s), x0 + int(90 * st.s), y0 + int(60 * st.s)),
                        radius=int(12 * st.s), outline=(190, 196, 206, 255), width=int(6 * st.s))


def _panel_open(frame, st, b, dt):
    x0, y0, _, _ = st.panel
    q = _ease(dt / 0.45)
    img = _alpha(st.paper, q) if q < 1 else st.paper
    frame.alpha_composite(img, (x0 - 12, int(y0 - 8 + (1 - q) * 60 * st.s)))
    s = st.s
    if b.get("_title") is not None:
        frame.alpha_composite(b["_title"], (x0 + int(76 * s), y0 + int(18 * s)))
        d = ImageDraw.Draw(frame)
        d.line((x0 + int(76 * s), y0 + int(18 * s) + b["_title"].height, x0 + int(76 * s) + int(180 * s),
                y0 + int(18 * s) + b["_title"].height), fill=SAFF + (255,), width=int(6 * s))
    if b.get("_src") is not None:
        frame.alpha_composite(b["_src"], (x0 + int(76 * s), st.panel[3] - int(48 * s)))
    return q


def _stats(frame, st, b, dt):
    s = st.s
    x0, y0, x1, y1 = st.panel
    d = ImageDraw.Draw(frame)
    y = y0 + int(130 * s)
    items = b.get("stats", [])
    gap = min(int(200 * s), (y1 - y0 - int(200 * s)) / max(1, len(items)))
    for q, it in enumerate(items):
        at = it.get("at", 0)
        if dt < at:
            break
        u = _ease((dt - at) / 1.1)
        a = _ease((dt - at) / 0.3)
        yy = int(y + q * gap)
        col = SAFF if q == len([z for z in items if z.get("at", 0) <= dt]) - 1 else INK
        if it.get("dots"):
            n_on = it.get("dots_on", 1)
            r = int(13 * s)
            for k in range(100):
                cx = x0 + int(100 * s) + (k % 25) * int(30 * s)
                cy = yy + int(14 * s) + (k // 25) * int(30 * s)
                if k / 100 > u * 1.2:
                    continue
                on = k < n_on
                d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(SAFF if on else (196, 190, 176)) + (int(255 * a),))
            d.text((x0 + int(100 * s), yy + int(150 * s)), it.get("label", ""), font=F(34 * s, "Bold"),
                   fill=INK + (int(255 * a),), anchor="lm")
            continue
        val = _fmt(it["value"] * u, it.get("dec", 0)) if "value" in it else ""
        txt = it.get("pre", "") + val + (" " + it["unit"] if it.get("unit") else "")
        f = F(it.get("size", 96) * s)
        d.text((x0 + int(96 * s), yy + int(50 * s)), txt, font=f, fill=col + (int(255 * a),), anchor="lm")
        if it.get("badge"):
            tw = d.textlength(txt, font=f)
            bx = x0 + int(96 * s) + tw + int(26 * s)
            bf = F(36 * s)
            bw = d.textlength(it["badge"], font=bf) + int(30 * s)
            d.rounded_rectangle((bx, yy + int(24 * s), bx + bw, yy + int(78 * s)), radius=int(10 * s),
                                fill=(it.get("badge_col") and tuple(it["badge_col"]) or STAMPRED) + (int(255 * a),))
            d.text((bx + bw / 2, yy + int(51 * s)), it["badge"], font=bf, fill=WHITE, anchor="mm")
        d.text((x0 + int(100 * s), yy + int(112 * s)), it.get("label", ""), font=F(34 * s, "Bold"),
               fill=MUTED + (int(255 * a),), anchor="lm")


def _bars(frame, st, b, dt):
    s = st.s
    x0, y0, x1, y1 = st.panel
    d = ImageDraw.Draw(frame)
    items = b["items"]
    top = y0 + int(120 * s)
    rh = min(int(66 * s), (y1 - top - int(70 * s)) // len(items))
    vmax = max(it["value"] for it in items)
    lw = int(b.get("label_w", 250) * s)
    bx0 = x0 + int(76 * s) + lw
    bwmax = x1 - bx0 - int(190 * s)
    shown = [it for it in items if it.get("at", 0) <= dt]
    for q, it in enumerate(items):
        at = it.get("at", 0)
        if dt < at:
            continue
        u = _ease((dt - at) / 0.7)
        y = top + q * rh
        cur = it is shown[-1] and dt - at < it.get("hold", 99)
        col = SAFF if (cur or it.get("hi")) else (it.get("col") and tuple(it["col"]) or TEAL)
        ff = F(min(38, rh * 0.58 / s) * s)
        d.text((x0 + int(76 * s), y + rh // 2), it["label"], font=ff, fill=INK + (int(255 * min(1, u * 2)),), anchor="lm")
        bw = max(4, int(bwmax * it["value"] / vmax * u))
        d.rounded_rectangle((bx0, y + int(rh * 0.16), bx0 + bw, y + int(rh * 0.84)), radius=int(8 * s), fill=col + (255,))
        if u > 0.6:
            d.text((bx0 + bw + int(14 * s), y + rh // 2), it.get("text", _fmt(it["value"], 1)), font=ff,
                   fill=INK + (int(255 * _ease((u - 0.6) / 0.4)),), anchor="lm")


def _donut(frame, st, b, dt):
    s = st.s
    x0, y0, x1, y1 = st.panel
    items = b["items"]
    tot = sum(it["value"] for it in items)
    R = int(150 * s)
    cx, cy = x0 + int(76 * s) + R + int(10 * s), y0 + int(130 * s) + R
    key = ("donut", id(b), int(dt * 30))
    im = Image.new("RGBA", (2 * R + 4, 2 * R + 4), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    a0 = -90.0
    live = [it for it in items if it.get("at", 0) <= dt]
    for q, it in enumerate(items):
        sweep = 360 * it["value"] / tot
        at = it.get("at", 0)
        u = _ease((dt - at) / 0.8) if dt >= at else 0
        col = tuple(it["col"]) if it.get("col") else PALETTE[q % len(PALETTE)]
        if u > 0:
            grow = 8 * s if (live and it is live[-1]) else 0
            d.pieslice((2 - grow + 8 * s, 2 - grow + 8 * s, 2 * R + grow - 8 * s, 2 * R + grow - 8 * s), a0, a0 + sweep * u,
                       fill=col + (255,))
        a0 += sweep
    d.ellipse((R * 0.45, R * 0.45, R * 1.55, R * 1.55), fill=PAPER + (255,))
    frame.alpha_composite(im, (cx - R, cy - R))
    dd = ImageDraw.Draw(frame)
    if live:
        it = live[-1]
        dd.text((cx, cy - int(12 * s)), it.get("big", f"{it['value']:g}%"), font=F(44 * s), fill=INK, anchor="mm")
    # legend below
    ly = cy + R + int(30 * s)
    lx = x0 + int(80 * s)
    for q, it in enumerate(items):
        at = it.get("at", 0)
        if dt < at:
            continue
        a = int(255 * _ease((dt - at) / 0.3))
        col = tuple(it["col"]) if it.get("col") else PALETTE[q % len(PALETTE)]
        col_x = lx
        row_y = ly + q * int(46 * s)
        dd.rounded_rectangle((col_x, row_y - int(14 * s), col_x + int(28 * s), row_y + int(14 * s)), radius=int(6 * s),
                             fill=col + (a,))
        dd.text((col_x + int(40 * s), row_y), f"{it['label']}  {it['value']:g}%", font=F(32 * s, "Bold"),
                fill=INK + (a,), anchor="lm")
    # right of the donut: a stamp/remark for the current slice
    if live and live[-1].get("remark"):
        it = live[-1]
        key = ("remark", it["remark"], st.W)
        if key not in G:
            lines = _wrap(it["remark"], F(40 * s), int(300 * s))
            im2 = Image.new("RGBA", (int(330 * s), int(60 * s) * len(lines) + 10), (0, 0, 0, 0))
            d2 = ImageDraw.Draw(im2)
            for k, z in enumerate(lines):
                d2.text((0, k * int(60 * s) + int(30 * s)), z, font=F(40 * s), fill=SAFF, anchor="lm")
            G[key] = im2
        _pop(frame, G[key], cx + R + int(40 * s) + G[key].width / 2, cy, dt - it["at"], 0.3)


def _map_geom(st):
    key = ("map", st.W)
    if key in G:
        return G[key]
    states = geo.india_states()
    xs = [x for v in states.values() for r in v["rings"] for x, _ in r]
    ys = [y for v in states.values() for r in v["rings"] for _, y in r]
    x0, y0, x1, y1 = st.panel
    s = st.s
    bw, bh = int(500 * s), (y1 - y0) - int(190 * s)
    k = min(bw / (max(xs) - min(xs)), bh / (max(ys) - min(ys)))
    ox = x0 + int(76 * s)
    oy = y0 + int(120 * s)
    mx, my = min(xs), min(ys)

    def P(x, y):
        return (ox + (x - mx) * k, oy + (y - my) * k)
    base = Image.new("RGBA", (st.W, st.H), (0, 0, 0, 0))
    d = ImageDraw.Draw(base)
    for sid, v in states.items():
        for r in v["rings"]:
            if len(r) > 2:
                d.polygon([P(x, y) for x, y in r], fill=(226, 218, 200, 255), outline=(150, 150, 160, 255))
    cent = {}
    for sid in states:
        cx, cy = geo.state_centroid(sid)
        cent[sid] = P(cx, cy)
    G[key] = (base, cent, P, states)
    return G[key]


def _map(frame, st, b, dt):
    s = st.s
    base, cent, P, states = _map_geom(st)
    frame.alpha_composite(base)
    d = ImageDraw.Draw(frame)
    items = b["items"]
    vmax = max(it["value"] for it in items)
    live = [it for it in items if it.get("at", 0) <= dt]
    for it in live:
        u = _ease((dt - it["at"]) / 0.5)
        for r in states[it["id"]]["rings"]:
            if len(r) > 2:
                d.polygon([P(x, y) for x, y in r], fill=SAFF + (int(90 + 120 * u),))
    for q, it in enumerate(live):
        u = _ease((dt - it["at"]) / 0.6)
        cx, cy = cent[it["id"]]
        cx, cy = cx + it.get("dx", 0) * s, cy + it.get("dy", 0) * s
        r = (12 + 26 * math.sqrt(it["value"] / vmax)) * s * u
        cur = it is live[-1]
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(STAMPRED if cur else TEAL) + (200,), outline=WHITE + (255,),
                  width=int(3 * s))
    # ranked list on the right of the map
    lx = st.panel[0] + int(560 * s)
    ly = st.panel[1] + int(150 * s)
    for q, it in enumerate(live):
        a = int(255 * _ease((dt - it["at"]) / 0.3))
        cur = it is live[-1]
        d.text((lx, ly + q * int(96 * s)), it["label"], font=F(34 * s), fill=(STAMPRED if cur else INK) + (a,), anchor="lm")
        d.text((lx, ly + q * int(96 * s) + int(42 * s)), it["text"], font=F(30 * s, "Bold"), fill=MUTED + (a,), anchor="lm")


def _table(frame, st, b, dt):
    s = st.s
    x0, y0, x1, y1 = st.panel
    d = ImageDraw.Draw(frame)
    cols = b["cols"]
    cx = [x0 + int(76 * s), x0 + int(430 * s), x0 + int(650 * s)]
    hy = y0 + int(140 * s)
    for k, c in enumerate(cols):
        d.text((cx[k], hy), c, font=F(34 * s), fill=[INK, STAMPRED, TEAL][k], anchor="lm")
    d.line((x0 + int(70 * s), hy + int(32 * s), x1 - int(40 * s), hy + int(32 * s)), fill=INK + (255,), width=int(3 * s))
    for q, r in enumerate(b["rows"]):
        at = r.get("at", 0)
        if dt < at:
            continue
        a = int(255 * _ease((dt - at) / 0.35))
        y = hy + int(100 * s) + q * int(118 * s)
        for k, c in enumerate(r["cells"]):
            col = [INK, STAMPRED, TEAL][k]
            d.text((cx[k], y), c, font=F((40 if k == 0 else 54) * s), fill=col + (a,), anchor="lm")
        if r.get("note"):
            d.text((cx[0], y + int(46 * s)), r["note"], font=F(26 * s, "Bold"), fill=MUTED + (a,), anchor="lm")
        d.line((x0 + int(70 * s), y + int(72 * s), x1 - int(40 * s), y + int(72 * s)), fill=(210, 200, 180, a), width=2)


def _tick(d, x, y, r, a, col=TEAL):
    d.ellipse((x - r, y - r, x + r, y + r), fill=col + (a,))
    d.line((x - r * 0.45, y + r * 0.02, x - r * 0.1, y + r * 0.38, x + r * 0.5, y - r * 0.38), fill=WHITE + (a,),
           width=max(3, int(r * 0.28)), joint="curve")


def _tips(frame, st, b, dt, key="items"):
    s = st.s
    x0, y0, x1, y1 = st.panel
    d = ImageDraw.Draw(frame)
    y = y0 + int(150 * s)
    f = F(38 * s)
    maxw = x1 - x0 - int(220 * s)
    for q, it in enumerate(b[key]):
        at = it.get("at", 0)
        if dt < at:
            continue
        a = int(255 * _ease((dt - at) / 0.35))
        lines = _wrap(it["text"], f, maxw)
        _tick(d, x0 + int(112 * s), y + int(28 * s), int(24 * s), a, col=SAFF if b["kind"] == "tips" else TEAL)
        for k, z in enumerate(lines):
            d.text((x0 + int(156 * s), y + int(28 * s) + k * int(54 * s)), z, font=f, fill=INK + (a,), anchor="lm")
        y += len(lines) * int(54 * s) + int(40 * s)
    if b.get("_ask") is not None and dt >= b.get("ask_at", 1e9):
        _pop(frame, b["_ask"], (x0 + x1) / 2, y1 - int(110 * s), dt - b["ask_at"], 0.35)


def _chapter_strip(frame, st, t):
    s = st.s
    cur = st.chapter_at(t)
    n = st.n_ch
    x1 = st.W - int(40 * s)
    w = int(58 * s)
    x = x1 - n * (w + int(10 * s))
    y = int(40 * s)
    d = ImageDraw.Draw(frame)
    f = F(28 * s)
    d.text((x - int(18 * s), y + int(22 * s)), "पन्ना", font=F(28 * s, "Bold"), fill=(200, 205, 220), anchor="rm")
    for k in range(1, n + 1):
        col = SAFF if k == cur else ((70, 84, 120) if k > cur else (120, 134, 170))
        d.rounded_rectangle((x, y, x + w, y + int(44 * s)), radius=int(8 * s), fill=col + (255,))
        d.text((x + w // 2, y + int(22 * s)), str(k), font=f, fill=WHITE, anchor="mm")
        x += w + int(10 * s)


def render_frame(i):
    st, W, H, fps = G["st"], G["W"], G["H"], G["fps"]
    s = st.s
    t = i / fps
    b = st.blocks[st.block_at(t)]
    dt = t - b["t"]
    kind = b["kind"]
    if kind in ("tickets", "photo") or (kind == "end" and b["_shots"]):
        im = _shot_img(st, b, t, W, H)
        frame = im if im is not None else st.desk.copy()
        if "shade" not in G:
            ys = np.linspace(0, 1, H)[:, None]
            g = np.clip((0.16 - ys) / 0.16, 0, 1) * 160 + np.clip((ys - 0.66) / 0.34, 0, 1) ** 1.3 * 170
            G["shade"] = Image.fromarray(np.dstack([np.full((H, W, 3), (6, 10, 24), np.uint8),
                                                    np.repeat(g, W, 1).astype(np.uint8)]), "RGBA")
        frame.alpha_composite(G["shade"])
    else:
        frame = st.desk.copy()
        _photo_box(frame, st, b, t)

    sheet_T = b.get("sheet_dur", 2.4) if b.get("_sheet") is not None else 0
    if kind == "tickets":
        y = int(H * 0.06) + int(90 * s)
        for ti in b["_t"]:
            _paste(frame, ti, (W - ti.width) // 2, y)
            y += ti.height - int(10 * s)
        tk = b["_tk"]
        for q, (x, im) in enumerate(zip(b["tickets"], tk)):
            at = x.get("at", 0)
            if dt >= at:
                cx = W / 2 + (q - (len(tk) - 1) / 2) * (im.width + 90 * s)
                _pop(frame, im, cx, H * 0.60, dt - at, 0.35)
        if b.get("_stampim") is not None and dt >= b.get("stamp_at", 1e9):
            q = _ease((dt - b["stamp_at"]) / 0.18)
            z = 1.6 - 0.6 * q
            im = b["_stampim"]
            im2 = _alpha(im.resize((int(im.width * z), int(im.height * z)), Image.BILINEAR), q)
            _paste(frame, im2, int(W * 0.5 - im2.width / 2), int(H * 0.86 - im2.height / 2))
    elif kind == "photo":
        live = [(x, im) for x, im in zip(b.get("notes", []), b["_notes"]) if x.get("at", 0) <= dt < x.get("at", 0) + x.get("dur", 99)]
        if live:
            x, im = live[-1]
            q = _ease((dt - x["at"]) / 0.35) * (1 - _ease((dt - (x["at"] + x.get("dur", 99) - 0.35)) / 0.35))
            _paste(frame, _alpha(im, q), int(50 * s - (1 - q) * 100 * s), int(H * 0.82 - im.height))
    elif kind == "end":
        frame.alpha_composite(Image.new("RGBA", (W, H), DESK + (int(225 * _ease(dt / 0.5)),)))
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
    else:
        pd = dt - sheet_T + 0.3
        if pd > 0:
            _panel_open(frame, st, b, pd)
            if kind == "stats":
                _stats(frame, st, b, dt)
            elif kind == "bars":
                _bars(frame, st, b, dt)
            elif kind == "donut":
                _donut(frame, st, b, dt)
            elif kind == "map":
                _map(frame, st, b, dt)
            elif kind == "table":
                _table(frame, st, b, dt)
            elif kind in ("tips", "summary"):
                _tips(frame, st, b, dt)
    # chapter opening sheet
    if sheet_T and dt < sheet_T:
        q = _ease(dt / 0.35) * (1 - _ease((dt - sheet_T + 0.35) / 0.35))
        frame.alpha_composite(Image.new("RGBA", (W, H), (6, 10, 24, int(150 * q))))
        im = b["_sheet"]
        _paste(frame, _alpha(im, q), (W - im.width) // 2, int((H - im.height) / 2 + (1 - q) * 80 * s))

    # constant overlays
    frame.alpha_composite(st.logo, (int(30 * s), int(18 * s)))
    if kind != "end":
        frame.alpha_composite(st.tag, (int(30 * s) + st.logo.width + int(18 * s), int(18 * s) + (st.logo.height - st.tag.height) // 2))
        _chapter_strip(frame, st, t)
    for a, bb, im in st.captions:
        if a <= t < bb and kind != "end":
            _paste(frame, im, (W - im.width) // 2, int(H * 0.975 - im.height))
            break
    for c in st.cuts:
        d2 = t - c
        if 0 <= d2 < 0.08:
            frame.alpha_composite(Image.new("RGBA", (W, H), (255, 255, 255, int(90 * (1 - d2 / 0.08)))))
    return frame.convert("RGB").tobytes()


# ------------------------------------------------------------------ thumbnail
def thumbnail(ep, st, out):
    th = ep["thumbnail"]
    W, H = 1280, 720
    im = _cover(grade(Image.open(os.path.join(PHOTOS, th["photo"])).convert("RGB")), W, H, th.get("fx", 0.5),
                th.get("fy", 0.5)).convert("RGBA")
    ys = np.linspace(0, 1, H)[:, None]
    g = np.clip((ys - 0.35) / 0.65, 0, 1) * 200 + np.clip((0.22 - ys) / 0.22, 0, 1) * 120
    im.alpha_composite(Image.fromarray(np.dstack([np.full((H, W, 3), (6, 10, 24), np.uint8),
                                                  np.repeat(g, W, 1).astype(np.uint8)]), "RGBA"))
    top = graphics.title_text(th["top"], 74, fill=WHITE, stroke_w=7)
    im.alpha_composite(top, ((W - top.width) // 2, 14))
    tk = [_ticket(x["who"], x["price"], "", c, 0.92) for x, c in zip(th["tickets"], (STAMPRED, TEAL))]
    x = (W - sum(z.width for z in tk) - 50) // 2
    for z in tk:
        im.alpha_composite(z, (x, H - z.height - 40))
        x += z.width + 50
    if th.get("stamp"):
        sp = _stamp(th["stamp"], 54, angle=-12)
        im.alpha_composite(sp, (W - sp.width - 20, 120))
    lg = st.logo_src.resize((130, 130), Image.LANCZOS)
    im.alpha_composite(lg, (20, 130))
    im.convert("RGB").save(out, quality=92)


# ------------------------------------------------------------------ timing
def resolve(ep):
    for b in ep["blocks"]:
        lt = b.get("_lt")
        if not lt:
            continue

        def at(x):
            return lt[min(x["line"], len(lt) - 1)] - b["t"] + x.get("off", 0)
        for key in ("shots", "tickets", "stats", "items", "rows", "notes"):
            for x in b.get(key, []):
                if isinstance(x, dict) and "line" in x:
                    x["at"] = at(x)
        for k in ("stamp", "ask"):
            if f"{k}_line" in b:
                b[f"{k}_at"] = at({"line": b[f"{k}_line"], "off": b.get(f"{k}_off", 0)})
        ns = b.get("notes", [])
        for q, c in enumerate(ns):
            if "dur" not in c:
                c["dur"] = (ns[q + 1]["at"] - c["at"] - 0.2) if q + 1 < len(ns) else 1e9


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("episode")
    ap.add_argument("--preview", action="store_true")
    ap.add_argument("--stills", type=str, default=None)
    ap.add_argument("--thumb", action="store_true")
    ap.add_argument("--silent", action="store_true", help="layout test without voice")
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
    if ep.get("tts") and not args.silent:
        if ep["tts"].get("continuous"):     # each part = one unbroken take, laid out without gaps
            clips, tend = build_voice(ep, gap_line=0.0, gap_block=0.0, lead=0.1, gap_part=0.8)
        else:
            clips, tend = build_voice(ep)
        resolve(ep)
        duration = tend + ep.get("tail", 10)
    else:      # layout test without voice: estimate line times from word counts
        t = 0.15
        for b in ep["blocks"]:
            b["t"], b["_lt"] = max(0.0, t - 0.25) if b is not ep["blocks"][0] else 0.0, []
            for x in b["lines"]:
                b["_lt"].append(t)
                t += 0.40 * len(x.split()) + 0.30
            t += 0.45
        resolve(ep)
        duration = t + ep.get("tail", 10)
    st = Report(ep, W, H, duration)
    G.update(st=st, W=W, H=H, fps=fps)
    print(f"duration {duration:.1f}s; blocks at " + ", ".join(f"{b['id']}={b['t']:.1f}" for b in st.blocks))
    if args.stills or args.thumb:
        for x in (args.stills.split(",") if args.stills else []):
            Image.frombytes("RGB", (W, H), render_frame(int(float(x) * fps))).save(
                os.path.join(outdir, f"still_{float(x):06.1f}.png"))
        thumbnail(ep, st, os.path.join(outdir, "still_thumb.jpg"))
        print("stills ->", outdir)
        return
    music = score.score(duration, st.sections(), st.cuts, bpm=ep.get("bpm", 92), seed=ep.get("music_seed", 21))
    wav = audio.mix(duration, clips, [], music, ep.get("music_gain_db", -23), os.path.join(outdir, "mix.wav"),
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
    lines += ["", "नक़्शा: © OpenStreetMap contributors (ODbL), भारत सरकार की आधिकारिक सीमा के अनुसार.",
              "आवाज़: AI (Google Gemini TTS). संगीत: चैनल का अपना (सिंथेसाइज़्ड)."]
    open(os.path.join(outdir, "credits.txt"), "w", encoding="utf-8").write("\n".join(lines))
    json.dump({"blocks": [{"id": b["id"], "t": b["t"], "lt": b.get("_lt")} for b in ep["blocks"]],
               "captions": ep.get("captions", [])}, open(os.path.join(outdir, "timing.json"), "w"),
              ensure_ascii=False, indent=0)
    print(f"done in {time.time() - t0:.0f}s -> {out}")


if __name__ == "__main__":
    main()
