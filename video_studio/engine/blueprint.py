"""16:9 "इंजीनियरिंग ब्लूप्रिंट" long video (YouTube, 1920×1080), a look of its own
(not the countdown, report-file, सफ़र ट्रैकर, स्नो रिपोर्ट, छुट्टी प्लानर or मेला पासपोर्ट templates).

    python -m engine.blueprint episodes/<name>.json [--preview] [--stills 12,80] [--silent]

Look: full-screen photo (Ken Burns + push / cross transitions) under a faint blueprint grid with a cyan survey
scan line sweeping across it. Top: a ruler with a mark per project and a cursor that slides to the current one.
For every wonder a blueprint sheet unrolls on the right (from a paper roll): name + place, an animated line
drawing (height bars with silhouettes, horizontal length bars, a vertical-lift span that rises while a ship passes,
a double-deck bridge with cars on top and a train below, a mountain with a tunnel and a car running through it),
dimension lines that draw themselves while their numbers count up, and an engineering title block.
Left: corner-bracket annotation notes and a "ख़ुद सफ़र करें" ticket that slides in and gets punched.
Other blocks: hook (title, chips, a sheet with the height bars), tips (checklist strips that get a drawn tick),
outro (a "रिकॉर्ड बुक" table that fills row by row), end.

wonder block: {"kind": "wonder", "wd": {n, name, place, opened, dwg, diagram {type, ...}, specs [{label, v, unit, dec,
line, off}], ticket {rows [[emoji, text]], fare}, sheet_line/off, diag_line/off, ticket_line/off}}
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
from .recap import _cover, _fit
from .snow import F, _chip, _e, _rs
from .story import PHOTOS, ROOT, _alpha, _paste, _pop, grade

G = {}
BP = (14, 58, 122)           # blueprint blue (base colour of this look)
BPD = (8, 34, 78)
LINE = (214, 234, 255)
GRID = (120, 170, 235)
AMBER = (255, 200, 40)
CYAN = (90, 220, 255)
WHITE = (255, 255, 255)
RED = (230, 60, 60)
INK = (24, 30, 48)
SHEET = (1296, 122, 1892, 1004)


def _num(v, dec=0):
    if dec:
        return f"{v:,.{dec}f}".replace(",", "X").replace("X", ",")
    return _rs(v)


def _dash(d, p0, p1, col, w, on=12, off=8):
    x0, y0 = p0
    x1, y1 = p1
    L = math.hypot(x1 - x0, y1 - y0)
    if L < 1:
        return
    ux, uy = (x1 - x0) / L, (y1 - y0) / L
    a = 0.0
    while a < L:
        b = min(L, a + on)
        d.line((x0 + ux * a, y0 + uy * a, x0 + ux * b, y0 + uy * b), fill=col, width=w)
        a = b + off


def _arrow(d, x, y, ang, sz, col):
    p = [(x, y), (x - sz * math.cos(ang - 0.45), y - sz * math.sin(ang - 0.45)),
         (x - sz * math.cos(ang + 0.45), y - sz * math.sin(ang + 0.45))]
    d.polygon(p, fill=col)


def _dim_h(d, x0, x1, y, u, col, s, tick=14):
    """Horizontal dimension line drawn from the centre outwards with arrow heads and end ticks."""
    if u <= 0:
        return
    cx = (x0 + x1) / 2
    a, b = cx - (cx - x0) * u, cx + (x1 - cx) * u
    w = max(2, int(3 * s))
    d.line((a, y, b, y), fill=col, width=w)
    t = tick * s
    d.line((x0, y - t, x0, y + t), fill=col, width=w)
    d.line((x1, y - t, x1, y + t), fill=col, width=w)
    if u > 0.98:
        _arrow(d, x0, y, math.pi, 14 * s, col)
        _arrow(d, x1, y, 0, 14 * s, col)


def _dim_v(d, x, y0, y1, u, col, s, tick=12):
    if u <= 0:
        return
    w = max(2, int(3 * s))
    yb = y1 - (y1 - y0) * u
    d.line((x, y1, x, yb), fill=col, width=w)
    t = tick * s
    d.line((x - t, y1, x + t, y1), fill=col, width=w)
    if u > 0.98:
        d.line((x - t, y0, x + t, y0), fill=col, width=w)
        _arrow(d, x, y0, -math.pi / 2, 14 * s, col)
        _arrow(d, x, y1, math.pi / 2, 14 * s, col)


def _grid_img(w, h, s, step=24, major=5, a1=34, a2=70, col=GRID):
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    st = max(6, int(step * s))
    for k, x in enumerate(range(0, w, st)):
        d.line((x, 0, x, h), fill=col + (a2 if k % major == 0 else a1,), width=1)
    for k, y in enumerate(range(0, h, st)):
        d.line((0, y, w, y), fill=col + (a2 if k % major == 0 else a1,), width=1)
    return im


def _shadowed(w, h, s, fill, radius=14, outline=None, ow=3):
    pad = 14
    im = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((pad + 4, pad + 8, pad + w + 4, pad + h + 8), radius=radius, fill=(0, 0, 0, 120))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(8)))
    ImageDraw.Draw(im).rounded_rectangle((pad, pad, pad + w, pad + h), radius=radius, fill=fill + (255,) if len(fill) == 3 else fill,
                                         outline=outline, width=ow)
    return im


def _brackets(d, x0, y0, x1, y1, col, s, L=26):
    w = max(2, int(4 * s))
    L = L * s
    for (x, y, dx, dy) in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)):
        d.line((x, y, x + dx * L, y), fill=col, width=w)
        d.line((x, y, x, y + dy * L), fill=col, width=w)


# ------------------------------------------------------------------ notes (annotation boxes)
def _note_card(head, text, s, maxw=600):
    f = F(36 * s, "Bold")
    fh = F(26 * s, "Bold")
    lines = _wrap(text, f, int(maxw * s))
    d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    lh = int(48 * s)
    w = int(max([d0.textlength(x, font=f) for x in lines] + [d0.textlength(head, font=fh) + 40 * s]) + 60 * s)
    h = int(66 * s) + len(lines) * lh + int(22 * s)
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, w - 1, h - 1), fill=BPD + (222,))
    gl = _grid_img(w, h, s, step=20, a1=22, a2=40)
    im.alpha_composite(gl)
    _brackets(d, 3, 3, w - 4, h - 4, AMBER, s)
    hw = int(d0.textlength(head, font=fh) + 30 * s)
    d.rectangle((int(26 * s), int(16 * s), int(26 * s) + hw, int(52 * s)), fill=AMBER + (255,))
    d.text((int(26 * s) + hw // 2, int(34 * s)), head, font=fh, fill=INK, anchor="mm")
    for k, x in enumerate(lines):
        d.text((int(30 * s), int(66 * s) + k * lh + lh // 2), x, font=f, fill=WHITE, anchor="lm")
    return im


# ------------------------------------------------------------------ top ruler
def _ruler(frame, st, b, t):
    s = st.s
    n = st.nw
    if n == 0:
        return
    x0, x1 = int(560 * s), int(1892 * s)
    y0, y1 = int(22 * s), int(98 * s)
    key = ("ruler", st.W)
    if key not in G:
        im = Image.new("RGBA", (x1 - x0, y1 - y0), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, im.width - 1, im.height - 1), radius=int(10 * s), fill=BPD + (215,), outline=LINE + (150,), width=2)
        for k, x in enumerate(range(int(20 * s), im.width - int(10 * s), max(4, int(10 * s)))):
            hh = 16 if k % 10 == 0 else (10 if k % 5 == 0 else 6)
            d.line((x, 0, x, int(hh * s)), fill=LINE + (170,), width=1)
        f = F(24 * s, "Bold")
        for k, w in enumerate(st.wonders):
            cx = st.ruler_x(k) - x0
            d.ellipse((cx - int(9 * s), int(28 * s), cx + int(9 * s), int(46 * s)), outline=LINE + (255,), width=2)
            d.text((cx, int(62 * s)), f"{w['n']} {w.get('short', w['name'])}", font=f, fill=LINE + (230,), anchor="mm")
        G[key] = im
    frame.alpha_composite(G[key], (x0, y0))
    d = ImageDraw.Draw(frame)
    done = st.done(t)
    for k, w in enumerate(st.wonders):
        if w["n"] in done:
            cx = st.ruler_x(k)
            cy = y0 + int(37 * s)
            d.ellipse((cx - int(11 * s), cy - int(11 * s), cx + int(11 * s), cy + int(11 * s)), fill=AMBER)
            d.line((cx - int(6 * s), cy, cx - int(1 * s), cy + int(5 * s), cx + int(7 * s), cy - int(6 * s)), fill=INK, width=max(2, int(3 * s)))
    cur = b.get("wd")
    if cur is not None:
        k = [w["n"] for w in st.wonders].index(cur["n"])
        pk = k - 1 if k > 0 else 0
        u = _e((t - b["t"]) / 1.1)
        cx = st.ruler_x(pk) + (st.ruler_x(k) - st.ruler_x(pk)) * u
        cy = y0 + int(37 * s)
        pul = 1 + 0.25 * math.sin(t * 6)
        r = int(15 * s * pul)
        d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=CYAN, width=max(2, int(3 * s)))
        _arrow(d, cx, y1 + int(4 * s), -math.pi / 2, 16 * s, CYAN)


# ------------------------------------------------------------------ the sheet
def _sheet_base(st, b):
    s = st.s
    wd = b.get("wd", {})
    w, h = int((SHEET[2] - SHEET[0]) * s), int((SHEET[3] - SHEET[1]) * s)
    im = Image.new("RGBA", (w, h), BP + (244,))
    im.alpha_composite(_grid_img(w, h, s))
    d = ImageDraw.Draw(im)
    m = int(12 * s)
    d.rectangle((m, m, w - m, h - m), outline=LINE + (255,), width=max(2, int(3 * s)))
    d.rectangle((m + 6, m + 6, w - m - 6, h - m - 6), outline=LINE + (120,), width=1)
    d.rectangle((m, m, w - m, m + int(58 * s)), fill=BPD + (255,))
    head = b.get("sheet_head") or "ब्लूप्रिंट"
    d.text((m + int(20 * s), m + int(29 * s)), head, font=F(30 * s), fill=AMBER, anchor="lm")
    if wd.get("n"):
        d.text((w - m - int(20 * s), m + int(29 * s)), f"प्रोजेक्ट {wd['n']}/{st.nw}", font=F(26 * s, "Bold"), fill=LINE, anchor="rm")
    if wd.get("name"):
        nm = _fit(wd["name"], int(w - 2 * m - 40 * s), int(54 * s), minsize=30, fill=WHITE, stroke=BPD)
        im.alpha_composite(nm, (m + int(20 * s), m + int(70 * s)))
    if wd.get("place"):
        d.text((m + int(24 * s), m + int(166 * s)), "📍 " if False else wd["place"], font=F(30 * s, "Bold"), fill=CYAN, anchor="lm")
    # title block
    ty = h - m - int(104 * s)
    ty2 = ty + int(52 * s)
    d.rectangle((m, ty, w - m, h - m), fill=BPD + (255,), outline=LINE + (255,), width=2)
    d.line((m, ty2, w - m, ty2), fill=LINE + (200,), width=1)
    c1 = m + int((w - 2 * m) * 0.55)
    d.line((c1, ty2, c1, h - m), fill=LINE + (200,), width=1)
    fs = F(19 * s, "Bold")
    fb = F(27 * s, "Bold")
    cells = [(m, w - m, ty, "रिकॉर्ड", wd.get("record", "")), (m, c1, ty2, "खुला", wd.get("opened", "")),
             (c1, w - m, ty2, "ड्रॉइंग नं.", wd.get("dwg", f"बीपी-0{wd.get('n', 0)}"))]
    for a, bb, yy, lab, val in cells:
        if not val:
            continue
        lw = d.textlength(lab, font=fs)
        d.text((a + int(12 * s), yy + int(26 * s)), lab, font=fs, fill=LINE + (200,), anchor="lm")
        vv = val
        while d.textlength(vv, font=fb) > (bb - a - lw - 40 * s) and len(vv) > 3:
            vv = vv[:-1]
        if vv != val:
            print("  WARN title block text too long:", val)
        d.text((a + int(24 * s) + lw, yy + int(26 * s)), vv, font=fb, fill=WHITE, anchor="lm")
    return im


DIAG = (24, 192, 572, 530)   # diagram box inside the sheet (sheet-local, unscaled)


def _silhouette(d, kind, x0, yt, x1, yb, col, w):
    cx = (x0 + x1) / 2
    bw = x1 - x0
    hh = yb - yt
    if kind == "tower":
        pts = [(x0, yb), (x0 + bw * 0.22, yb - hh * 0.30), (cx - bw * 0.12, yb - hh * 0.62), (cx - bw * 0.03, yt),
               (cx + bw * 0.03, yt), (cx + bw * 0.12, yb - hh * 0.62), (x1 - bw * 0.22, yb - hh * 0.30), (x1, yb)]
        d.line(pts, fill=col, width=w)
        d.line((x0 + bw * 0.16, yb - hh * 0.30, x1 - bw * 0.16, yb - hh * 0.30), fill=col, width=w)
        d.line((cx - bw * 0.15, yb - hh * 0.62, cx + bw * 0.15, yb - hh * 0.62), fill=col, width=w)
        d.arc((x0 + bw * 0.2, yb - hh * 0.22, x1 - bw * 0.2, yb + hh * 0.12), 180, 360, fill=col, width=w)
    elif kind == "minar":
        pts = [(cx - bw * 0.32, yb), (cx - bw * 0.14, yt), (cx + bw * 0.14, yt), (cx + bw * 0.32, yb)]
        d.line(pts + [pts[0]], fill=col, width=w)
        for q in (0.25, 0.5, 0.72, 0.9):
            yy = yb - hh * q
            hwid = bw * (0.32 - 0.18 * q)
            d.line((cx - hwid - 4, yy, cx + hwid + 4, yy), fill=col, width=w)
    elif kind == "arch":
        d.line((x0 - bw * 0.25, yt, x1 + bw * 0.25, yt), fill=col, width=w + 1)
        pts = []
        for k in range(31):
            u = k / 30
            x = x0 + bw * u
            y = yb - (hh * 0.86) * (1 - (2 * u - 1) ** 2)
            pts.append((x, y))
        d.line(pts, fill=col, width=w)
        for k in range(1, 8):
            u = k / 8
            x = x0 + bw * u
            y = yb - (hh * 0.86) * (1 - (2 * u - 1) ** 2)
            d.line((x, y, x, yt), fill=col, width=max(1, w - 1))
    else:
        d.rectangle((x0, yt, x1, yb), outline=col, width=w)
        for yy in range(int(yt) + 10, int(yb), 14):
            d.line((x0, yy, x0 + min(bw, yb - yy), min(yb, yy + bw)), fill=col, width=1)


def _diagram(im, st, dg, u, t, s):
    """Draw the animated line drawing into the sheet image. u = draw-in progress 0..1, t = time (for loops)."""
    d = ImageDraw.Draw(im)
    X0, Y0, X1, Y1 = [int(v * s) for v in DIAG]
    w = max(2, int(3 * s))
    typ = dg["type"]
    fl = F(24 * s, "Bold")
    fv = F(32 * s, "ExtraBold")
    unit = dg.get("unit", "")
    if typ == "bars":
        bars = dg["bars"]
        mx = max(x["v"] for x in bars)
        n = len(bars)
        gw = (X1 - X0) / n
        base = Y1 - int(46 * s)
        top = Y0 + int(56 * s)
        d.line((X0, base, X1, base), fill=LINE, width=w)
        for k, x in enumerate(bars):
            uk = _e((u - 0.12 * k) / 0.7)
            hh = (base - top) * x["v"] / mx
            bx0, bx1 = X0 + gw * k + gw * 0.18, X0 + gw * (k + 1) - gw * 0.18
            col = AMBER if x.get("hi") else LINE
            if uk > 0:
                lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
                ld = ImageDraw.Draw(lay)
                _silhouette(ld, x.get("shape", "box"), bx0, base - hh, bx1, base, col + (255,), w)
                cut = int(base - hh * uk) - int(4 * s)
                mask = Image.new("L", im.size, 0)
                ImageDraw.Draw(mask).rectangle((0, cut, im.width, im.height), fill=255)
                lay.putalpha(Image.composite(lay.getchannel("A"), Image.new("L", im.size, 0), mask))
                im.alpha_composite(lay)
                d = ImageDraw.Draw(im)
                val = _num(x["v"] * uk, dg.get("dec", 0) if x["v"] % 1 else 0) + " " + unit
                d.text(((bx0 + bx1) / 2, base - hh * uk - int(22 * s)), val, font=fv, fill=col, anchor="mm")
            d.text(((bx0 + bx1) / 2, base + int(24 * s)), x["label"], font=fl, fill=LINE, anchor="mm")
        if dg.get("delta") and u > 0.95:
            a, bb = bars[0], bars[1]
            ya = base - (base - top) * a["v"] / mx
            yb2 = base - (base - top) * bb["v"] / mx
            xr = X0 + gw * 1.82 + int(6 * s)
            _dash(d, (X0 + gw * 0.82, ya), (xr, ya), AMBER, 2)
            uu = _e((u - 0.95) / 0.05)
            _dim_v(d, xr + int(14 * s), ya, yb2, uu, RED, s, tick=8)
            d.text((xr + int(30 * s), (ya + yb2) / 2), dg["delta"], font=F(26 * s, "ExtraBold"), fill=RED, anchor="lm")
    elif typ == "hbars":
        bars = dg["bars"]
        mx = max(x["v"] for x in bars)
        n = len(bars)
        lx = X0 + int(10 * s)
        bx = X0 + int(10 * s)
        rh = (Y1 - Y0 - int(30 * s)) / n
        for k, x in enumerate(bars):
            uk = _e((u - 0.15 * k) / 0.7)
            y = Y0 + int(20 * s) + rh * k
            col = AMBER if x.get("hi") else LINE
            d.text((lx, y + int(18 * s)), x["label"], font=fl, fill=LINE, anchor="lm")
            L = (X1 - bx - int(20 * s)) * x["v"] / mx
            yy0, yy1 = y + int(40 * s), y + int(40 * s) + rh * 0.42
            d.rectangle((bx, yy0, bx + L * uk, yy1), outline=col, width=w)
            for xx in range(int(bx) + 6, int(bx + L * uk), max(6, int(16 * s))):
                d.line((xx, yy1 - 2, min(bx + L * uk, xx + (yy1 - yy0)), yy0 + 2), fill=col, width=1)
            if uk > 0:
                val = _num(x["v"] * uk, dg.get("dec", 1)) + " " + unit
                tx = bx + L * uk + int(10 * s)
                anc = "lm"
                if tx > X1 - int(150 * s):
                    tx, anc = bx + L * uk - int(12 * s), "rm"
                    dd = ImageDraw.Draw(im)
                    tb = dd.textbbox((tx, (yy0 + yy1) / 2), val, font=fv, anchor=anc)
                    dd.rectangle((tb[0] - 6, tb[1] - 4, tb[2] + 6, tb[3] + 4), fill=BPD + (255,))
                d.text((tx, (yy0 + yy1) / 2), val, font=fv, fill=col, anchor=anc)
            if x.get("hi") and uk >= 1:
                ph = (t * 0.18) % 1.0
                vx = bx + L * ph
                d.ellipse((vx - int(8 * s), yy0 - int(16 * s), vx + int(8 * s), yy0 - int(2 * s)), fill=CYAN)
        if dg.get("foot"):
            d.text(((X0 + X1) / 2, Y1 - int(6 * s)), dg["foot"], font=fl, fill=CYAN, anchor="mm")
    elif typ == "lift":
        wl = Y1 - int(84 * s)
        deck = wl - int(100 * s)
        # water (moving waves)
        for row in range(3):
            pts = []
            for k in range(0, X1 - X0 + 1, max(4, int(8 * s))):
                pts.append((X0 + k, wl + row * int(16 * s) + math.sin(k / (22 * s) + t * 2.2 + row) * 4 * s))
            d.line(pts, fill=CYAN + (200 - row * 50,), width=max(1, w - 1))
        reveal = X0 + (X1 - X0) * _e(u / 0.6)
        cx = (X0 + X1) / 2
        sw = (X1 - X0) * 0.30
        ta, tb = cx - sw / 2, cx + sw / 2
        # piers + fixed deck
        for px in np.linspace(X0 + 10 * s, X1 - 10 * s, 9):
            if ta - 6 < px < tb + 6 or px > reveal:
                continue
            d.line((px, deck, px, wl), fill=LINE, width=w)
        for a, bb in ((X0, ta), (tb, X1)):
            if reveal > a:
                d.line((a, deck, min(bb, reveal), deck), fill=LINE, width=w + 2)
                for xx in np.arange(a, min(bb, reveal) - 20 * s, 28 * s):
                    d.line((xx, deck, xx + 14 * s, deck - 18 * s, xx + 28 * s, deck), fill=LINE, width=1)
        # towers
        tt = deck - int(150 * s)
        if u > 0.5:
            for x in (ta, tb):
                d.rectangle((x - 10 * s, tt, x + 10 * s, wl), outline=AMBER, width=w)
        # lifting span: rises and falls in a loop, ship passes while it is up
        lift_px = int(110 * s)
        if u > 0.7:
            ph = (t % 9.0) / 9.0
            if ph < 0.25:
                z = _e(ph / 0.25)
            elif ph < 0.65:
                z = 1.0
            elif ph < 0.9:
                z = 1 - _e((ph - 0.65) / 0.25)
            else:
                z = 0.0
            y = deck - lift_px * z
            d.line((ta + 10 * s, y, tb - 10 * s, y), fill=AMBER, width=w + 3)
            for xx in np.arange(ta + 12 * s, tb - 30 * s, 24 * s):
                d.line((xx, y, xx + 12 * s, y - 16 * s, xx + 24 * s, y), fill=AMBER, width=1)
            d.line((ta, tt + 8 * s, ta + 10 * s, y), fill=AMBER, width=1)
            d.line((tb, tt + 8 * s, tb - 10 * s, y), fill=AMBER, width=1)
            if 0.22 < ph < 0.68:
                sp = (ph - 0.22) / 0.46
                sx = X0 - 80 * s + (X1 - X0 + 160 * s) * sp
                hull = [(sx - 60 * s, wl - 4 * s), (sx + 60 * s, wl - 4 * s), (sx + 44 * s, wl + 16 * s), (sx - 44 * s, wl + 16 * s)]
                d.polygon(hull, outline=WHITE, fill=BPD)
                d.line((sx, wl - 4 * s, sx, wl - 118 * s), fill=WHITE, width=w)
                d.polygon([(sx + 4 * s, wl - 112 * s), (sx + 4 * s, wl - 30 * s), (sx + 50 * s, wl - 30 * s)], outline=WHITE)
            if z > 0.9:
                _dim_v(d, tb + int(34 * s), y, deck, 1.0, RED, s, tick=8)
                d.text((tb + int(48 * s), (y + deck) / 2), dg.get("lift_label", ""), font=F(26 * s, "ExtraBold"), fill=RED, anchor="lm")
        _dim_h(d, ta, tb, wl + int(44 * s), _e((u - 0.6) / 0.3), AMBER, s)
        if u > 0.85:
            d.text((cx, wl + int(68 * s)), dg.get("span_label", ""), font=fl, fill=AMBER, anchor="mm")
    elif typ == "deck":
        top = Y0 + int(62 * s)
        mid = top + int(104 * s)
        bot = mid + int(92 * s)
        wl = bot + int(30 * s)
        reveal = X0 + (X1 - X0) * _e(u / 0.6)
        for row in range(2):
            pts = []
            for k in range(0, X1 - X0 + 1, max(4, int(8 * s))):
                pts.append((X0 + k, wl + row * int(16 * s) + math.sin(k / (22 * s) - t * 2.0 + row) * 4 * s))
            d.line(pts, fill=CYAN + (200 - row * 60,), width=max(1, w - 1))
        d.line((X0, top, reveal, top), fill=LINE, width=w + 1)
        d.line((X0, mid, reveal, mid), fill=LINE, width=w + 1)
        d.line((X0, bot, reveal, bot), fill=LINE, width=w + 1)
        for xx in np.arange(X0, reveal - 40 * s, 40 * s):
            d.line((xx, mid, xx + 20 * s, bot, xx + 40 * s, mid), fill=LINE, width=1)
        for px in np.linspace(X0 + 30 * s, X1 - 30 * s, 5):
            if px < reveal:
                d.rectangle((px - 8 * s, bot, px + 8 * s, wl + 30 * s), outline=LINE, width=w)
        if u > 0.6:
            # three road lanes on top (dashed), cars moving right
            for q in range(1, 3):
                yy = top + (mid - top) * (0.25 + 0.25 * q) - int(30 * s)
                _dash(d, (X0, yy), (X1, yy), LINE + (120,), 1, 10, 10)
            for q in range(5):
                lane = q % 3
                yy = top + int(12 * s) + lane * int(26 * s)
                x = X0 + ((t * (90 + 25 * lane) * s + q * 210 * s) % (X1 - X0 + 80 * s)) - 40 * s
                if X0 <= x <= X1 - 44 * s:
                    d.rounded_rectangle((x, yy, x + 44 * s, yy + 18 * s), radius=int(5 * s), fill=AMBER if q % 2 else WHITE)
            # two rail lines below, a train moving left
            for q in range(2):
                yy = mid + int(42 * s) + q * int(36 * s)
                d.line((X0, yy, X1, yy), fill=LINE + (170,), width=1)
            tx = X1 - ((t * 120 * s) % (X1 - X0 + 600 * s)) + 100 * s
            for c in range(5):
                x = tx + c * 70 * s
                if X0 <= x <= X1 - 64 * s:
                    d.rounded_rectangle((x, mid + int(18 * s), x + 64 * s, mid + int(40 * s)), radius=int(4 * s), fill=CYAN)
        if u > 0.75:
            d.text((X0 + int(6 * s), Y0 + int(40 * s)), dg.get("top_label", ""), font=fl, fill=AMBER, anchor="lm")
            d.text((X0 + int(6 * s), wl + int(46 * s)), dg.get("bot_label", ""), font=fl, fill=CYAN, anchor="lm")
    elif typ == "tunnel":
        base = Y1 - int(40 * s)
        peak = Y0 + int(40 * s)
        pts = [(X0, base), (X0 + (X1 - X0) * 0.18, base - (base - peak) * 0.45), (X0 + (X1 - X0) * 0.36, base - (base - peak) * 0.8),
               (X0 + (X1 - X0) * 0.5, peak), (X0 + (X1 - X0) * 0.64, base - (base - peak) * 0.86),
               (X0 + (X1 - X0) * 0.82, base - (base - peak) * 0.5), (X1, base)]
        n = max(2, int(len(pts) * _e(u / 0.5) + 0.999))
        d.line(pts[:n], fill=LINE, width=w + 1)
        if u > 0.25:
            # snow caps
            for k in (2, 3, 4):
                x, y = pts[k]
                d.line((x - 30 * s, y + 22 * s, x, y, x + 30 * s, y + 22 * s), fill=WHITE, width=w + 2)
        ty = base - int(70 * s)
        ta, tb = X0 + (X1 - X0) * 0.16, X0 + (X1 - X0) * 0.84
        if u > 0.45:
            # old road over the pass (dashed zig-zag)
            zz = [(ta, ty), (ta + 40 * s, ty - 70 * s), (ta + 10 * s, ty - 120 * s), (X0 + (X1 - X0) * 0.4, ty - 170 * s),
                  (X0 + (X1 - X0) * 0.5, peak + 30 * s), (X0 + (X1 - X0) * 0.6, ty - 170 * s), (tb - 10 * s, ty - 120 * s),
                  (tb - 40 * s, ty - 70 * s), (tb, ty)]
            for p0, p1 in zip(zz, zz[1:]):
                _dash(d, p0, p1, RED + (220,), max(1, w - 1), 8, 8)
            d.text((X0 + (X1 - X0) * 0.5, peak - int(14 * s)), dg.get("pass_label", ""), font=fl, fill=RED, anchor="mm")
        uu = _e((u - 0.55) / 0.35)
        if uu > 0:
            d.line((ta, ty, ta + (tb - ta) * uu, ty), fill=AMBER, width=w + 4)
            d.ellipse((ta - 14 * s, ty - 14 * s, ta + 14 * s, ty + 14 * s), outline=AMBER, width=w)
            if uu >= 1:
                d.ellipse((tb - 14 * s, ty - 14 * s, tb + 14 * s, ty + 14 * s), outline=AMBER, width=w)
                ph = (t * 0.22) % 1.0
                cxp = ta + (tb - ta) * ph
                d.ellipse((cxp - 9 * s, ty - 9 * s, cxp + 9 * s, ty + 9 * s), fill=CYAN)
                _dim_h(d, ta, tb, ty + int(40 * s), 1.0, AMBER, s)
                d.text(((ta + tb) / 2, ty + int(62 * s)), dg.get("len_label", ""), font=F(26 * s, "ExtraBold"), fill=AMBER, anchor="mm")
        if u > 0.8:
            d.text((X0, base + int(22 * s)), dg.get("left", ""), font=fl, fill=LINE, anchor="lm")
            d.text((X1, base + int(22 * s)), dg.get("right", ""), font=fl, fill=LINE, anchor="rm")


def _specs(im, st, specs, t_rel, s):
    d = ImageDraw.Draw(im)
    X0, X1 = int(36 * s), im.width - int(36 * s)
    y = int(548 * s)
    rh = int(70 * s)
    fl = F(26 * s, "Bold")
    fv = F(38 * s, "ExtraBold")
    for k, sp in enumerate(specs[:3]):
        at = sp.get("at", 0)
        u = _e((t_rel - at) / 0.9)
        if t_rel < at:
            y += rh
            continue
        d.text((X0, y + int(14 * s)), sp["label"], font=fl, fill=LINE, anchor="lm")
        v = sp.get("v")
        if v is not None:
            txt = _num(v * u, sp.get("dec", 0)) + " " + sp.get("unit", "")
        else:
            txt = sp.get("text", "")
        d.text((X1, y + int(14 * s)), txt.strip(), font=fv, fill=AMBER if k == 0 else WHITE, anchor="rm")
        _dim_h(d, X0 + int(4 * s), X1 - int(4 * s), y + int(50 * s), u, CYAN, s, tick=10)
        y += rh


def _compass(im, cx, cy, r, t, s):
    d = ImageDraw.Draw(im)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=LINE + (200,), width=max(1, int(2 * s)))
    a = t * 0.6
    for k in range(4):
        ang = a + k * math.pi / 2
        x, y = cx + math.cos(ang) * r * 0.9, cy + math.sin(ang) * r * 0.9
        x2, y2 = cx + math.cos(ang + 0.5) * r * 0.25, cy + math.sin(ang + 0.5) * r * 0.25
        x3, y3 = cx + math.cos(ang - 0.5) * r * 0.25, cy + math.sin(ang - 0.5) * r * 0.25
        d.polygon([(x, y), (x2, y2), (cx, cy), (x3, y3)], fill=(AMBER if k == 0 else LINE) + (230,))


def _place_sheet(frame, st, b, t, dt):
    s = st.s
    wd = b["wd"]
    at = wd.get("sheet_at", 0.2)
    if dt < at:
        return
    im = b["_sbase"].copy()
    _compass(im, im.width - int(70 * s), int(150 * s), int(34 * s), t, s)
    dg = wd.get("diagram")
    if dg:
        da = wd.get("diag_at", at + 1.0)
        u = min(1.0, max(0.0, (dt - da) / dg.get("draw", 2.6)))
        if dt >= da:
            _diagram(im, st, dg, u, t, s)
    _specs(im, st, wd.get("specs", []), dt, s)
    u = _e((dt - at) / 0.8)
    x0, y0 = int(SHEET[0] * s), int(SHEET[1] * s)
    if u < 0.999:
        hh = max(2, int(im.height * u))
        im = im.crop((0, 0, im.width, hh))
        _paste(frame, im, x0, y0)
        # the paper roll at the bottom edge while it unrolls
        rr = int(22 * s)
        roll = Image.new("RGBA", (im.width + int(16 * s), 2 * rr), (0, 0, 0, 0))
        rd = ImageDraw.Draw(roll)
        for k in range(2 * rr):
            c = int(150 + 90 * math.sin(math.pi * k / (2 * rr)))
            rd.line((0, k, roll.width, k), fill=(int(c * 0.35), int(c * 0.55), c, 255))
        _paste(frame, roll, x0 - int(8 * s), y0 + hh - rr)
    else:
        _paste(frame, im, x0, y0)


def _ticket_img(st, tk):
    s = st.s
    w = int(560 * s)
    rows = tk.get("rows", [])
    f = F(32 * s, "Bold")
    lines = []
    for e, txt in rows:
        for q, li in enumerate(_wrap(txt, f, int(400 * s))):
            lines.append((e if q == 0 else None, li))
    lh = int(46 * s)
    h = int(78 * s) + len(lines) * lh + (int(76 * s) if tk.get("fare") else int(16 * s))
    im = _shadowed(w, h, s, (246, 242, 228), radius=int(12 * s))
    d = ImageDraw.Draw(im)
    p = 14
    d.rounded_rectangle((p, p, p + w, p + int(62 * s)), radius=int(12 * s), fill=BP + (255,))
    d.rectangle((p, p + int(40 * s), p + w, p + int(62 * s)), fill=BP + (255,))
    d.text((p + int(24 * s), p + int(32 * s)), tk.get("head", "🎫 ख़ुद सफ़र करें").split(" ", 1)[-1], font=F(32 * s), fill=AMBER, anchor="lm")
    # perforation on the right
    px = p + w - int(96 * s)
    for yy in range(p + int(72 * s), p + h - 4, int(18 * s)):
        d.ellipse((px - 4, yy, px + 4, yy + 8), fill=(200, 196, 182, 255))
    y = p + int(78 * s)
    for e, li in lines:
        if e:
            em = _emoji(e, int(32 * s))
            if em.width > 44 * s:
                em = em.resize((int(44 * s), max(1, int(em.height * 44 * s / em.width))), Image.LANCZOS)
            im.alpha_composite(em, (p + int(20 * s), y + (lh - em.height) // 2))
        d.text((p + int(76 * s), y + lh // 2), li, font=f, fill=INK, anchor="lm")
        y += lh
    if tk.get("fare"):
        c = _chip(tk["fare"], 0.82 * s, fill=RED, fg=WHITE, size=40)
        im.alpha_composite(c, (p + int(20 * s), y + int(8 * s)))
    im._punch = (px + int(48 * s), p + int(110 * s))
    return im


def _ticket(frame, st, b, dt):
    s = st.s
    wd = b["wd"]
    im = b.get("_ticket")
    if im is None:
        return
    at = wd.get("ticket_at", 99)
    if dt < at:
        return
    u = _e((dt - at) / 0.55)
    x = int(40 * s - (1 - u) * 700 * s)
    y = int(st.H - im.height - 190 * s)
    fr = im
    pu = dt - at - 1.0
    if pu > 0:
        fr = im.copy()
        d = ImageDraw.Draw(fr)
        cx, cy = im._punch
        r = int(20 * s * min(1.0, pu / 0.15))
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(0, 0, 0, 0))
        if pu < 0.5:
            rng = random.Random(3)
            for _ in range(8):
                a = rng.uniform(0, 6.28)
                rr = pu * 160 * s * rng.uniform(0.5, 1)
                d.ellipse((cx + math.cos(a) * rr - 3, cy + math.sin(a) * rr - 3, cx + math.cos(a) * rr + 3, cy + math.sin(a) * rr + 3),
                          fill=(246, 242, 228, 255))
    _paste(frame, _alpha(fr, u), x, y)


# ------------------------------------------------------------------ lists (checklist strips)
def _check_rows(st, items):
    s = st.s
    out = []
    f = F(42 * s, "Bold")
    for x in items:
        lines = _wrap(x["text"], f, int(860 * s))
        lh = int(54 * s)
        h = len(lines) * lh + int(34 * s)
        w = int(1100 * s)
        im = Image.new("RGBA", (w, h), BPD + (225,))
        im.alpha_composite(_grid_img(w, h, s, step=20, a1=20, a2=40))
        d = ImageDraw.Draw(im)
        _brackets(d, 2, 2, w - 3, h - 3, LINE, s, L=18)
        d.rectangle((int(26 * s), h // 2 - int(26 * s), int(78 * s), h // 2 + int(26 * s)), outline=AMBER, width=max(2, int(4 * s)))
        em = _emoji(x.get("e", "📌"), int(44 * s))
        if em.width > 56 * s:
            em = em.resize((int(56 * s), max(1, int(em.height * 56 * s / em.width))), Image.LANCZOS)
        im.alpha_composite(em, (int(104 * s), (h - em.height) // 2))
        for q, li in enumerate(lines):
            d.text((int(178 * s), int(17 * s) + q * lh + lh // 2), li, font=f, fill=WHITE, anchor="lm")
        out.append((x.get("at", 0), im))
    return out


def _check_list(frame, st, b, dt):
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
            v = _e((dt - at - 0.55) / 0.35)
            if v > 0:
                d = ImageDraw.Draw(frame)
                cy = y + im.height // 2
                p0 = (ux + int(32 * s), cy)
                p1 = (ux + int(48 * s), cy + int(18 * s))
                p2 = (ux + int(86 * s), cy - int(30 * s))
                ww = max(3, int(7 * s))
                if v < 0.4:
                    q = v / 0.4
                    d.line((p0, (p0[0] + (p1[0] - p0[0]) * q, p0[1] + (p1[1] - p0[1]) * q)), fill=AMBER, width=ww)
                else:
                    q = (v - 0.4) / 0.6
                    d.line((p0, p1, (p1[0] + (p2[0] - p1[0]) * q, p1[1] + (p2[1] - p1[1]) * q)), fill=AMBER, width=ww)
        y += im.height + int(10 * s)


# ------------------------------------------------------------------ outro: record book
def _outro(frame, st, b, dt):
    s = st.s
    W = st.W
    w, h = int(1560 * s), int(800 * s)
    x0, y0 = (W - w) // 2, int(130 * s)
    key = ("book", W)
    if key not in G:
        im = Image.new("RGBA", (w, h), BP + (246,))
        im.alpha_composite(_grid_img(w, h, s))
        d = ImageDraw.Draw(im)
        m = int(12 * s)
        d.rectangle((m, m, w - m, h - m), outline=LINE + (255,), width=max(2, int(3 * s)))
        tl = b["_ltitle"]
        im.alpha_composite(tl, ((w - tl.width) // 2, int(26 * s)))
        hy = int(130 * s)
        cols = b["_cols"]
        fh = F(26 * s, "Bold")
        d.rectangle((m + int(10 * s), hy, w - m - int(10 * s), hy + int(50 * s)), fill=BPD + (255,))
        for (cx, lab) in cols:
            d.text((cx, hy + int(25 * s)), lab, font=fh, fill=AMBER, anchor="lm")
        G[key] = im
    im = G[key].copy()
    d = ImageDraw.Draw(im)
    rows = b["_rows"]
    hy = int(190 * s)
    rh = int(86 * s)
    at = b.get("rows_at", 1.5)
    gap = b.get("rows_gap", 1.4)
    fr = F(34 * s, "Bold")
    fn = F(40 * s, "ExtraBold")
    cols = b["_cols"]
    for k, r in enumerate(rows):
        ra = r.get("at", at + gap * k)
        u = _e((dt - ra) / 0.6)
        y = hy + rh * k
        if u <= 0:
            continue
        d.line((int(30 * s), y + rh - 4, int(30 * s) + (w - int(60 * s)) * u, y + rh - 4), fill=LINE + (120,), width=1)
        a = int(255 * u)
        d.text((cols[0][0], y + rh // 2), str(r["n"]), font=fn, fill=AMBER + (a,), anchor="lm")
        d.text((cols[1][0], y + rh // 2), r["name"], font=fr, fill=WHITE + (a,), anchor="lm")
        d.text((cols[2][0], y + rh // 2), r["rec"], font=fr, fill=LINE + (a,), anchor="lm")
        v = r.get("v")
        txt = (_num(v * _e((dt - ra) / 1.0), r.get("dec", 0)) + " " + r.get("unit", "")) if v is not None else r.get("num", "")
        d.text((cols[3][0], y + rh // 2), txt, font=fn, fill=AMBER + (a,), anchor="lm")
        d.text((cols[4][0], y + rh // 2), r.get("year", ""), font=fr, fill=WHITE + (a,), anchor="lm")
    if "_sum" in b:
        sa = b.get("sum_at", at + gap * len(rows) + 0.6)
        if dt >= sa:
            sm = b["_sum"]
            _pop(im, sm, w / 2, h - int(66 * s), dt - sa, 0.4)
    u = _e(dt / 0.7)
    if u < 0.999:
        im = im.crop((0, 0, w, max(2, int(h * u))))
    _paste(frame, im, x0, y0)


# ------------------------------------------------------------------ state
class Blueprint:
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
        self.tag = _chip(ep.get("tag", "📐 इंजीनियरिंग ब्लूप्रिंट"), 0.62 * s, fill=BP, fg=AMBER, size=40)
        self.wonders = [b["wd"] for b in bl if b["kind"] == "wonder"]
        self.nw = len(self.wonders)
        self.captions = []
        f = F(44 * s, "Bold")
        for a, bb, txt in ep.get("captions", []):
            self.captions.append((a, bb, self._cap(txt, f)))
        for b in bl:
            self._prep(b)

    def ruler_x(self, k):
        s = self.s
        x0, x1 = 560 * s + 90 * s, 1892 * s - 90 * s
        return x0 + (x1 - x0) * (k / max(1, self.nw - 1))

    def done(self, t):
        return {b["wd"]["n"] for b in self.blocks if b["kind"] == "wonder" and b["t1"] <= t + 0.01}

    def _cap(self, txt, f):
        s = self.s
        d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
        lines = _wrap(txt, f, int(640 * s))
        lh = int(60 * s)
        w = int(max(d0.textlength(x, font=f) for x in lines) + 56 * s)
        h = len(lines) * lh + int(24 * s)
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rectangle((0, 0, w - 1, h - 1), fill=BPD + (226,))
        _brackets(d, 1, 1, w - 2, h - 2, CYAN, s, L=14)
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
                im = Image.new("RGB", (w, h), (90, 80, 120))
            else:
                im = grade(Image.open(fp).convert("RGB"))
            if fit:
                s = self.s
                bg = _cover(im, w, h, 0.5, 0.5).filter(ImageFilter.GaussianBlur(28))
                bg = Image.blend(bg, Image.new("RGB", bg.size, BPD), 0.4)
                bw, bh = int(700 * s), int(640 * s)
                k = min(bw / im.width, bh / im.height)
                sm = im.resize((int(im.width * k), int(im.height * k)), Image.LANCZOS)
                pad = int(10 * s)
                fr = Image.new("RGB", (sm.width + 2 * pad, sm.height + 2 * pad), LINE)
                fr.paste(sm, (pad, pad))
                bg.paste(fr, (int(940 * s) - fr.width // 2, int(560 * s) - fr.height // 2))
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
        slot = []
        for x in b.get("notes", []):
            slot.append([b["t"] + x.get("at", 0), (x, _note_card(x.get("head", "जानकारी"), x["text"], s))])
        slot.sort(key=lambda z: z[0])
        for q, z in enumerate(slot):
            nxt = slot[q + 1][0] - 0.25 if q + 1 < len(slot) else b["t1"] - 0.3
            z.append(min(nxt, z[0] + z[1][0].get("dur", 9.0)))
        b["_slot"] = slot
        k = b["kind"]
        if k in ("wonder", "hook"):
            b["_sbase"] = _sheet_base(self, b)
        if k == "wonder" and b["wd"].get("ticket"):
            b["_ticket"] = _ticket_img(self, b["wd"]["ticket"])
        if k == "hook":
            b["_t"] = [graphics.title_text(x, int(100 * s), fill=[WHITE, AMBER][q % 2], stroke=BPD, stroke_w=int(10 * s))
                       for q, x in enumerate(b.get("big_title", []))]
            b["_chips"] = [(x.get("at", 0), _chip(x["text"], 1.0 * s, fill=WHITE, fg=BP)) for x in b.get("chips", [])]
            b["wd"] = b.get("wd", {})
        if k in ("rules", "tips"):
            b["_list"] = _check_rows(self, b.get("items", []))
            b["_ltitle"] = _fit(b.get("title", ""), int(1100 * s), int(66 * s), fill=AMBER, stroke=BPD)
        if k == "outro":
            b["_ltitle"] = _fit(b.get("title", ""), int(1300 * s), int(62 * s), fill=WHITE, stroke=BPD)
            if b.get("sum"):
                b["_sum"] = _fit(b["sum"], int(1400 * s), int(50 * s), fill=AMBER, stroke=BPD)
            b["_rows"] = b.get("rows", [])
            b["_cols"] = [(int(x * s), lab) for x, lab in zip((50, 120, 560, 1050, 1350), ("#", "अजूबा", "रिकॉर्ड", "आंकड़ा", "खुला"))]
        if k == "end":
            b["_etitle"] = graphics.title_text(b.get("title", "वीडियो पसंद आया?"), int(84 * s))
            b["_btns"] = [graphics.icon_pill("👍", "लाइक", int(44 * s)),
                          graphics.icon_pill("🔔", "सब्सक्राइब", int(44 * s), fill=RED, fg=WHITE, outline=WHITE)]
            b["_eask"] = _fit(b.get("ask", ""), int(self.W * 0.5), int(48 * s), fill=AMBER) if b.get("ask") else None

    def block_at(self, t):
        for k, b in enumerate(self.blocks):
            if b["t"] <= t < b["t1"]:
                return k
        return len(self.blocks) - 1

    def sections(self):
        return [(b["t"], b["t1"], b.get("mood", {"hook": "hook", "end": "end"}.get(b["kind"], "travel")))
                for b in self.blocks]


def _overlay(frame, st, t, strength=1.0):
    """Blueprint grid over the photo + a cyan survey scan line sweeping across it."""
    W, H, s = st.W, st.H, st.s
    key = ("ovl", W)
    if key not in G:
        g = _grid_img(W, H, s, step=40, a1=16, a2=34, col=(170, 210, 255))
        d = ImageDraw.Draw(g)
        for (x, y, dx, dy) in ((24, 120, 1, 1), (W - 24, 120, -1, 1), (24, H - 24, 1, -1), (W - 24, H - 24, -1, -1)):
            L = 40 * s
            d.line((x, y, x + dx * L, y), fill=CYAN + (170,), width=2)
            d.line((x, y, x, y + dy * L), fill=CYAN + (170,), width=2)
        G[key] = g
        sl = Image.new("RGBA", (int(220 * s), H), (0, 0, 0, 0))
        a = np.zeros((H, sl.width), np.uint8)
        xs = np.linspace(0, 1, sl.width)
        prof = (np.exp(-((xs - 0.85) / 0.12) ** 2) * 60 + np.clip(xs, 0, 0.85) / 0.85 * 22).astype(np.uint8)
        a[:] = prof[None, :]
        sl = Image.fromarray(np.dstack([np.full((H, sl.width, 3), CYAN, np.uint8), a]), "RGBA")
        ImageDraw.Draw(sl).line((int(sl.width * 0.85), 0, int(sl.width * 0.85), H), fill=CYAN + (150,), width=2)
        G[("scan", W)] = sl
    frame.alpha_composite(G[key])
    sl = G[("scan", W)]
    per = 7.0
    ph = (t % per) / per
    x = int(-sl.width + (W * 0.66 + sl.width) * ph)
    if strength > 0:
        frame.alpha_composite(sl, (x, 0)) if x >= 0 else frame.alpha_composite(sl.crop((-x, 0, sl.width, H)), (0, 0))


def _hook_sheet(frame, st, b, t, dt):
    s = st.s
    at = b.get("sheet_at", 1.0)
    if dt < at:
        return
    im = b["_sbase"].copy()
    _compass(im, im.width - int(70 * s), int(150 * s), int(34 * s), t, s)
    dg = b.get("diagram")
    if dg:
        u = min(1.0, max(0.0, (dt - at - 0.6) / dg.get("draw", 2.6)))
        _diagram(im, st, dg, u, t, s)
    _specs(im, st, b.get("specs", []), dt, s)
    u = _e((dt - at) / 0.8)
    x0, y0 = int(SHEET[0] * s), int(SHEET[1] * s)
    if u < 0.999:
        im = im.crop((0, 0, im.width, max(2, int(im.height * u))))
    _paste(frame, im, x0, y0)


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
        g = np.clip((0.15 - ys) / 0.15, 0, 1) * 150 + np.clip((ys - 0.74) / 0.26, 0, 1) ** 1.3 * 140
        g = np.maximum(g, np.clip((0.36 - xs) / 0.36, 0, 1) * 100)
        G["shade"] = Image.fromarray(np.dstack([np.full((H, W, 3), (4, 16, 40), np.uint8), g.astype(np.uint8)]), "RGBA")
    frame.alpha_composite(G["shade"])
    if kind == "end":
        frame.alpha_composite(Image.new("RGBA", (W, H), BP + (int(232 * _e(dt / 0.5)),)))
        _overlay(frame, st, t)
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
    _overlay(frame, st, t)
    if kind == "hook":
        y = int(150 * s)
        for q, ti in enumerate(b["_t"]):
            ta = b.get("title_at", [0, 0, 0])
            at = ta[q] if q < len(ta) else 0
            if dt >= at:
                u = _e((dt - at) / 0.35)
                _paste(frame, _alpha(ti, u), int(60 * s - (1 - u) * 120 * s), y)
            y += ti.height - int(8 * s)
        cy, cx = int(H * 0.62), int(60 * s)
        for q, (at, im) in enumerate(b["_chips"]):
            if dt >= at:
                _pop(frame, im, cx + im.width / 2, cy + (q // 2) * int(104 * s) + im.height / 2, dt - at, 0.3)
            cx += im.width + int(18 * s)
            if q % 2 == 1:
                cx = int(60 * s)
        _hook_sheet(frame, st, b, t, dt)
    elif kind in ("rules", "tips"):
        _check_list(frame, st, b, dt)
    elif kind == "outro":
        _outro(frame, st, b, dt)
    elif kind == "wonder":
        _place_sheet(frame, st, b, t, dt)
        _ticket(frame, st, b, dt)
        for t0, (x, im), t1 in b["_slot"]:
            if t0 <= t < t1:
                q = _e((t - t0) / 0.4) * (1 - _e((t - t1 + 0.35) / 0.35))
                ww = int(im.width * _e((t - t0) / 0.45))
                if ww < 4:
                    continue
                fr = im.crop((0, 0, ww, im.height)) if ww < im.width else im
                _paste(frame, _alpha(fr, q), int(60 * s), int(140 * s))
    if kind in ("wonder", "tips", "rules"):
        _ruler(frame, st, b, t)
    frame.alpha_composite(st.logo, (int(30 * s), int(18 * s)))
    frame.alpha_composite(st.tag, (int(30 * s) + st.logo.width + int(14 * s), int(18 * s) + (st.logo.height - st.tag.height) // 2))
    for a, bb, im in st.captions:
        if a <= t < bb:
            cxp = W * 0.35 if kind == "wonder" else W * 0.5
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
    g = np.clip((0.62 - xs) / 0.62, 0, 1) * 225
    im.alpha_composite(Image.fromarray(np.dstack([np.full((H, W, 3), (6, 22, 56), np.uint8),
                                                  np.repeat(g, H, 0).astype(np.uint8)]), "RGBA"))
    im.alpha_composite(_grid_img(W, H, 1.0, step=32, a1=18, a2=40, col=(170, 210, 255)))
    # a vertical dimension line with the big number on the right side
    d = ImageDraw.Draw(im)
    dm = th.get("dim")
    if dm:
        x = W - 130
        y0, y1 = 70, H - 70
        _dim_v(d, x, y0, y1, 1.0, AMBER, 1.6, tick=16)
        lab = _fit(dm, 520, 96, fill=AMBER, stroke=BPD)
        lab = lab.rotate(90, expand=True, resample=Image.BICUBIC)
        im.alpha_composite(lab, (x - lab.width - 18, (H - lab.height) // 2))
    y = 30
    for q, li in enumerate(th["lines"]):
        x = _fit(li, 760, [88, 136, 72][q % 3], fill=[WHITE, AMBER, (200, 230, 255)][q % 3], stroke=BPD)
        im.alpha_composite(x, (40, y))
        y += x.height - 6
    c = None
    if th.get("chip"):
        c = _chip(th["chip"], 1.0, fill=RED, fg=WHITE, size=44)
        im.alpha_composite(c, (40, H - c.height - 30))
    lg = st.logo_src.resize((110, 110), Image.LANCZOS)
    im.alpha_composite(lg, (40 + (c.width + 20 if c is not None else 0), H - 140))
    im.convert("RGB").save(out, quality=92)


# ------------------------------------------------------------------ timing
def resolve(ep):
    for idx, b in enumerate(ep["blocks"]):
        lt = b.get("_lt")
        if not lt:
            continue

        def at(x):
            return lt[min(x["line"], len(lt) - 1)] - b["t"] + x.get("off", 0)
        for key in ("shots", "notes", "chips", "items", "rows"):
            for x in b.get(key, []):
                if isinstance(x, dict) and "line" in x:
                    x["at"] = at(x)
        if "title_lines" in b:
            b["title_at"] = [at({"line": l_, "off": o_}) for l_, o_ in b["title_lines"]]
        for key in ("rows", "sum", "sheet"):
            if f"{key}_line" in b:
                b[f"{key}_at"] = at({"line": b[f"{key}_line"], "off": b.get(f"{key}_off", 0)})
        for x in b.get("specs", []):
            if "line" in x:
                x["at"] = at(x)
        wd = b.get("wd")
        if not wd:
            continue
        for x in wd.get("specs", []):
            if "line" in x:
                x["at"] = at(x)
        for key in ("sheet", "diag", "ticket"):
            if f"{key}_line" in wd:
                wd[f"{key}_at"] = at({"line": wd[f"{key}_line"], "off": wd.get(f"{key}_off", 0)})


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
    st = Blueprint(ep, W, H, duration)
    G.update(st=st, W=W, H=H, fps=fps)
    print(f"duration {duration:.1f}s; blocks at " + ", ".join(f"{b['id']}={b['t']:.1f}" for b in st.blocks))
    if args.stills:
        for x in args.stills.split(","):
            Image.frombytes("RGB", (W, H), render_frame(int(float(x) * fps))).save(
                os.path.join(outdir, f"still_{float(x):06.1f}.png"))
        thumbnail(ep, st, os.path.join(outdir, "still_thumb.jpg"))
        print("stills ->", outdir)
        return
    music = score.score(duration, st.sections(), [], bpm=ep.get("bpm", 96), seed=ep.get("music_seed", 71))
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
    lines += ["", "आवाज़: AI (Google Gemini TTS). संगीत: चैनल का अपना (सिंथेसाइज़्ड)."]
    open(os.path.join(outdir, "credits.txt"), "w", encoding="utf-8").write("\n".join(lines))
    json.dump({"blocks": [{"id": b["id"], "t": b["t"], "lt": b.get("_lt")} for b in ep["blocks"]],
               "captions": ep.get("captions", [])}, open(os.path.join(outdir, "timing.json"), "w"),
              ensure_ascii=False, indent=0)
    print(f"done in {time.time() - t0:.0f}s -> {out}")


if __name__ == "__main__":
    main()
