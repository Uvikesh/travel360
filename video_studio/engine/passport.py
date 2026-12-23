"""16:9 "फ़ेस्टिवल पासपोर्ट" long video (YouTube, 1920×1080), a look of its own
(not the countdown, report-file, सफ़र ट्रैकर, स्नो रिपोर्ट or छुट्टी प्लानर templates).

    python -m engine.passport episodes/<name>.json [--preview] [--stills 12,80] [--silent]

Look: full-screen festival photo (Ken Burns + push / cross transitions) with paper kites drifting across the
sky all the time, a January date ribbon at the top with a coloured flag per festival and a paper plane that flies
to the current dates. For every festival a passport page flips in on the right: its fields type themselves out
(मेला, शहर, तारीख़, दिल्ली से), a little train runs along the route line, and a big rubber stamp thumps down with a
shake and ink specks. Left: a "ख़र्च का गुल्लक" (coin jar) that fills as coins drop in for every cost item while the
total counts up, and luggage-tag notes that swing in on a string.
Other blocks: hook (title, chips, a page that gets all the stamps in a row), rules / tips (visa-entry rows that get
a round "ओके" stamp), outro (a two-page spread with every stamp and its cost), end.

fest = {n, name, city, dates, wd, d0, d1, more, col, how, route [from, to, mode], fields_line, fields_off, stamp_line,
        stamp_off, bill [{item, price, line, off}], total, total_line, total_off, free}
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
from .story import PHOTOS, ROOT, _alpha, _paste, _pop, ease_out_back, grade

G = {}
NAVY = (16, 46, 84)          # passport cover colour (base colour of this look)
TEAL = (18, 120, 128)
GOLD = (255, 190, 40)
SAFF = (255, 140, 30)
WHITE = (255, 255, 255)
RED = (214, 40, 52)
GREEN = (30, 150, 90)
PAPER = (250, 246, 232)
INK = (30, 34, 52)
GREY = (120, 124, 140)
PAGE = (1300, 136, 1890, 1006)
MODE_E = {"bus": "🚌", "train": "🚆", "metro": "🚇", "walk": "🥾"}


def _hex(c):
    return tuple(int(c[k:k + 2], 16) for k in (1, 3, 5)) if isinstance(c, str) else tuple(c)


# ------------------------------------------------------------------ kites
def _kite_sprite(col, size, seed):
    rng = random.Random(seed)
    w, h = int(size * 0.72), int(size)
    tail = int(size * 1.4)
    im = Image.new("RGBA", (w + 20, h + tail + 20), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx, top = (w + 20) // 2, 10
    pts = [(cx, top), (cx + w // 2, top + int(h * 0.38)), (cx, top + h), (cx - w // 2, top + int(h * 0.38))]
    d.polygon(pts, fill=col + (235,))
    d.polygon([pts[0], pts[1], (cx, top + int(h * 0.38))], fill=tuple(min(255, v + 45) for v in col) + (235,))
    d.line((cx, top, cx, top + h), fill=(255, 255, 255, 170), width=max(1, size // 40))
    d.line((cx - w // 2, top + int(h * 0.38), cx + w // 2, top + int(h * 0.38)), fill=(255, 255, 255, 170),
           width=max(1, size // 40))
    yy = top + h
    prev = (cx, yy)
    for k in range(1, 9):
        p = (cx + int(math.sin(k * 1.1 + rng.random()) * size * 0.10), yy + k * tail // 9)
        d.line((prev, p), fill=(255, 255, 255, 150), width=max(1, size // 45))
        if k % 2 == 0:
            r = max(2, size // 16)
            d.polygon([(p[0] - r, p[1] - r), (p[0] + r, p[1] + r), (p[0] + r, p[1] - r), (p[0] - r, p[1] + r)],
                      fill=(255, 220, 120, 220))
        prev = p
    return im


def _kites(frame, st, t, amount):
    W, H = st.W, st.H
    n = int(len(st.kites) * amount)
    for k in range(n):
        x0, y0, vx, vy, sp, ph, amp = st.kites[k]
        im = st.ksp[sp]
        x = (x0 + vx * t + amp * math.sin(t * 0.5 + ph)) % (W + 300) - 150
        y = (y0 - vy * t + 0.4 * amp * math.sin(t * 0.8 + ph * 2)) % (H + 400) - 300
        ang = 14 * math.sin(t * 1.1 + ph)
        key = ("krot", sp, int(ang))
        r = G.get(key)
        if r is None:
            r = G[key] = im.rotate(int(ang), resample=Image.BICUBIC, expand=True, center=(im.width // 2, 12))
        _paste(frame, r, int(x - r.width / 2), int(y))


# ------------------------------------------------------------------ cards
def _shadowed(w, h, s, fill, radius=18, outline=None, ow=3):
    im = Image.new("RGBA", (w + 30, h + 30), (0, 0, 0, 0))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((16, 22, w + 12, h + 20), radius=int(radius * s), fill=(0, 0, 0, 130))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(9)))
    ImageDraw.Draw(im).rounded_rectangle((10, 10, w + 10, h + 10), radius=int(radius * s), fill=fill + (255,),
                                         outline=(outline + (255,)) if outline else None, width=max(2, int(ow * s)))
    return im


def _tag_card(head, text, s, maxw=600):
    """Luggage tag: paper card with a punched hole on the left and a string; text is written on."""
    fb, fh = F(40 * s, "Bold"), F(27 * s)
    lines = _wrap(text, fb, int(maxw * s))
    d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    tw = max(d0.textlength(x, font=fb) for x in lines)
    lh = int(54 * s)
    hole = int(80 * s)
    w = int(max(tw, d0.textlength(head, font=fh) + 60 * s) + hole + 50 * s)
    h = int(len(lines) * lh + 96 * s)
    im = _shadowed(w, h, s, (255, 236, 190), radius=14)
    d = ImageDraw.Draw(im)
    # cut corners on the hole side
    c = int(34 * s)
    d.polygon([(10, 10), (10 + c, 10), (10, 10 + c)], fill=(0, 0, 0, 0))
    d.polygon([(10, 10 + h), (10 + c, 10 + h), (10, 10 + h - c)], fill=(0, 0, 0, 0))
    d.ellipse((10 + int(26 * s), 10 + h // 2 - int(14 * s), 10 + int(54 * s), 10 + h // 2 + int(14 * s)),
              fill=(0, 0, 0, 0), outline=(170, 130, 60, 255), width=max(2, int(4 * s)))
    d.line((10 + hole - int(8 * s), 10 + int(14 * s), 10 + hole - int(8 * s), 10 + h - int(14 * s)),
           fill=(200, 160, 90, 255), width=max(1, int(2 * s)))
    hw = int(d0.textlength(head, font=fh) + 40 * s)
    d.rounded_rectangle((10 + hole + int(10 * s), 10 + int(16 * s), 10 + hole + int(10 * s) + hw, 10 + int(56 * s)),
                        radius=int(18 * s), fill=TEAL + (255,))
    d.text((10 + hole + int(30 * s), 10 + int(36 * s)), head, font=fh, fill=WHITE, anchor="lm")
    blank = im.copy()
    for k, x in enumerate(lines):
        d.text((10 + hole + int(14 * s), 10 + int(76 * s) + k * lh + lh // 2), x, font=fb, fill=INK, anchor="lm")
    im._blank = blank
    im._txt_x = (10 + hole + int(14 * s), 10 + hole + int(14 * s) + int(tw))
    return im


def _stamp_img(fe, s, scale=1.0):
    """Round rubber stamp: double ring, month on top, city big, dates below, in the festival colour."""
    col = _hex(fe.get("col", RED))
    R = int(190 * s * scale)
    im = Image.new("RGBA", (2 * R + 20, 2 * R + 20), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = R + 10
    d.ellipse((c - R, c - R, c + R, c + R), outline=col + (235,), width=max(3, int(10 * s * scale)))
    r2 = R - int(22 * s * scale)
    d.ellipse((c - r2, c - r2, c + r2, c + r2), outline=col + (235,), width=max(2, int(4 * s * scale)))
    d.text((c, c - int(108 * s * scale)), fe.get("stamp_top", "जनवरी 2027"), font=F(30 * s * scale), fill=col + (235,), anchor="mm")
    city = fe["city"]
    fs = 74
    while fs > 34 and d.textlength(city, font=F(fs * s * scale)) > 2 * r2 - 40 * s * scale:
        fs -= 4
    d.text((c, c - int(14 * s * scale)), city, font=F(fs * s * scale), fill=col + (240,), anchor="mm")
    d.line((c - r2 + int(30 * s * scale), c + int(40 * s * scale), c + r2 - int(30 * s * scale), c + int(40 * s * scale)),
           fill=col + (220,), width=max(2, int(4 * s * scale)))
    d.text((c, c + int(86 * s * scale)), fe["dates"], font=F(34 * s * scale, "Bold"), fill=col + (235,), anchor="mm")
    for k in range(5):
        a = math.radians(-150 + k * 30 + 180)
        x, y = c + (R - int(11 * s * scale)) * math.cos(a), c + (R - int(11 * s * scale)) * math.sin(a)
        d.text((x, y), "★", font=graphics.font(int(16 * s * scale), weight="Bold"), fill=col + (235,), anchor="mm")
    # worn ink: knock out random specks
    rng = random.Random(hash(city) & 0xffff)
    a = np.array(im)
    m = a[..., 3] > 0
    noise = rng.random()
    ys, xs = np.nonzero(m)
    if len(xs):
        pick = np.random.default_rng(int(noise * 1e6)).random(len(xs)) < 0.10
        a[ys[pick], xs[pick], 3] = (a[ys[pick], xs[pick], 3] * 0.35).astype(np.uint8)
    im = Image.fromarray(a, "RGBA")
    return im.rotate(fe.get("tilt", -10), resample=Image.BICUBIC, expand=True)


def _ok_stamp(s):
    key = ("ok", s)
    if key not in G:
        R = int(46 * s)
        im = Image.new("RGBA", (2 * R + 8, 2 * R + 8), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.ellipse((4, 4, 2 * R + 4, 2 * R + 4), outline=GREEN + (240,), width=max(3, int(6 * s)))
        d.text((R + 4, R + 6), "ओके", font=F(30 * s), fill=GREEN + (240,), anchor="mm")
        G[key] = im.rotate(-14, resample=Image.BICUBIC, expand=True)
    return G[key]


def _thump(dst, im, cx, cy, u):
    """u = seconds since the stamp started to fall: big + faint -> slam to size."""
    if u <= 0:
        return
    p = min(1.0, u / 0.20)
    z = 1.0 + 1.3 * (1 - p) ** 2
    a = 0.25 + 0.75 * p
    sm = im if z == 1.0 else im.resize((max(2, int(im.width * z)), max(2, int(im.height * z))), Image.BILINEAR)
    _paste(dst, _alpha(sm, a), int(cx - sm.width / 2), int(cy - sm.height / 2))


def _specks(dst, cx, cy, u, col, s, seed):
    """Ink specks flying out at the moment of impact."""
    if not 0.18 < u < 0.75:
        return
    rng = random.Random(seed)
    d = ImageDraw.Draw(dst)
    k = (u - 0.18) / 0.57
    for _ in range(16):
        ang = rng.uniform(0, 6.283)
        dist = (rng.uniform(150, 260) + 120 * k) * s
        r = rng.uniform(3, 8) * s * (1 - k)
        x, y = cx + math.cos(ang) * dist, cy + math.sin(ang) * dist
        d.ellipse((x - r, y - r, x + r, y + r), fill=col + (int(200 * (1 - k)),))


# ------------------------------------------------------------------ passport page
def _guilloche(w, h, s, seed=3):
    im = Image.new("RGBA", (w, h), PAPER + (255,))
    d = ImageDraw.Draw(im)
    rng = random.Random(seed)
    for k in range(9):
        ph, fr, amp = rng.uniform(0, 6.28), rng.uniform(0.008, 0.016) / s, rng.uniform(16, 40) * s
        y0 = h * (0.15 + 0.09 * k)
        pts = [(x, y0 + amp * math.sin(x * fr + ph) + 0.4 * amp * math.sin(x * fr * 2.7 + ph * 2)) for x in range(0, w, 6)]
        d.line(pts, fill=(214, 226, 222, 255), width=max(1, int(2 * s)))
    # faint national-emblem-free watermark: a big compass rose
    cx, cy, R = w * 0.5, h * 0.62, w * 0.36
    for k in range(16):
        a = k * math.pi / 8
        r = R if k % 2 == 0 else R * 0.55
        d.line((cx, cy, cx + r * math.cos(a), cy + r * math.sin(a)), fill=(226, 234, 230, 255), width=max(1, int(3 * s)))
    d.ellipse((cx - R * 0.3, cy - R * 0.3, cx + R * 0.3, cy + R * 0.3), outline=(226, 234, 230, 255), width=max(1, int(3 * s)))
    return im


def _page_base(st, fe):
    """The static part of a festival page (header, guilloche, field labels)."""
    s = st.s
    w, h = int((PAGE[2] - PAGE[0]) * s), int((PAGE[3] - PAGE[1]) * s)
    im = Image.new("RGBA", (w + 30, h + 30), (0, 0, 0, 0))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((16, 22, w + 12, h + 20), radius=int(16 * s), fill=(0, 0, 0, 150))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(10)))
    pg = _guilloche(w, h, s, seed=fe.get("n", 1))
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=int(16 * s), fill=255)
    im.paste(pg, (10, 10), mask)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((10, 10, 10 + w, 10 + int(92 * s)), radius=int(16 * s), fill=NAVY + (255,))
    d.rectangle((10, 10 + int(60 * s), 10 + w, 10 + int(92 * s)), fill=NAVY + (255,))
    d.text((10 + int(28 * s), 10 + int(46 * s)), "मेला पासपोर्ट", font=F(38 * s), fill=GOLD, anchor="lm")
    d.text((10 + w - int(26 * s), 10 + int(46 * s)), f"पेज {fe['n']}/{st.nfest}" if fe["n"] else "सारी मुहरें",
           font=F(30 * s, "Bold"), fill=(200, 214, 236), anchor="rm")
    if not fe["n"]:
        return im
    # spine stitches on the left edge
    for y in range(10 + int(110 * s), 10 + h - int(20 * s), int(26 * s)):
        d.line((10 + int(12 * s), y, 10 + int(12 * s), y + int(12 * s)), fill=(170, 180, 190, 255), width=max(1, int(3 * s)))
    labels = ["मेला", "शहर", "तारीख़", "दिल्ली से"]
    for k, lb in enumerate(labels):
        y = 10 + int((126 + k * 86) * s)
        d.text((10 + int(36 * s), y), lb, font=F(24 * s, "Bold"), fill=GREY, anchor="lt")
        for x in range(10 + int(36 * s), 10 + w - int(30 * s), int(12 * s)):
            d.line((x, y + int(78 * s), x + int(6 * s), y + int(78 * s)), fill=(190, 196, 206, 255), width=max(1, int(2 * s)))
    return im


def _page(st, b, t):
    fe = b["fe"]
    s = st.s
    base = b["_pbase"]
    im = base.copy()
    d = ImageDraw.Draw(im)
    w = base.width - 30
    fat = b["t"] + fe.get("fields_at", 1.0)
    vals = [fe["name"], fe["city"], f"{fe['dates']} ({fe['wd']})" if fe.get("wd") else fe["dates"], fe["how"]]
    fv = F(38 * s, "Bold")
    for k, v in enumerate(vals):
        a = fat + k * 0.55
        if t < a:
            break
        u = min(1.0, (t - a) / 0.45)
        txt = v[:max(1, int(len(v) * u))] if u < 1 else v
        y = 10 + int((126 + k * 86) * s) + int(52 * s)
        fs = fv
        if d.textlength(v, font=fv) > w - 80 * s:
            fs = F(30 * s, "Bold")
        d.text((10 + int(36 * s), y), txt, font=fs, fill=INK if k != 2 else RED, anchor="lm")
    # route line with a little train
    ra = fat + 4 * 0.55
    ry = 10 + int(500 * s)
    if t >= ra and fe.get("route"):
        fr, to, mode = fe["route"]
        u = _e((t - ra) / 1.8)
        xa, xb = 10 + int(130 * s), 10 + w - int(130 * s)
        fn = F(28 * s, "Bold")
        d.text((10 + int(36 * s), ry), fr, font=fn, fill=NAVY, anchor="lm")
        d.text((10 + w - int(30 * s), ry), to, font=fn, fill=NAVY, anchor="rm")
        xa = 10 + int(36 * s) + d.textlength(fr, font=fn) + int(16 * s)
        xb = 10 + w - int(30 * s) - d.textlength(to, font=fn) - int(16 * s)
        for x in range(int(xa), int(xb), int(16 * s)):
            d.line((x, ry, x + int(8 * s), ry), fill=(150, 160, 180, 255), width=max(2, int(3 * s)))
        xe = xa + (xb - xa) * u
        d.line((xa, ry, xe, ry), fill=SAFF + (255,), width=max(3, int(6 * s)))
        em = G.setdefault(("mode", mode, st.W), _emoji(MODE_E.get(mode, "🚆"), int(44 * s)))
        bob = math.sin(t * 12) * 2 * s if u < 1 else 0
        im.alpha_composite(em, (int(max(xa, min(xb - em.width, xe - em.width / 2))), int(ry - em.height - 2 * s + bob)))
    # stamp
    sa = b["t"] + fe.get("stamp_at", 3.0)
    scx, scy = 10 + w // 2, 10 + int(678 * s)
    if t >= sa:
        _thump(im, b["_stamp"], scx, scy, t - sa)
    # cost written at the bottom once the total is known
    ta = b["t"] + fe.get("total_at", 9e9)
    if t >= ta and fe.get("total") is not None:
        u = _e((t - ta) / 0.4)
        lab = b["_pcost"]
        _paste(im, _alpha(lab, u), int(10 + (w - lab.width) / 2), int(10 + int(860 * s) - lab.height - (1 - u) * 20 * s))
    return im, (scx, scy), sa


def _place_page(frame, st, b, t, dt):
    s = st.s
    im, (scx, scy), sa = _page(st, b, t)
    # page turn in: the page opens from its spine (left edge)
    u = _e(dt / 0.7)
    out = _e((t - b["t1"] + 0.5) / 0.5)
    sx = max(0.04, u) * (1 - 0.96 * out)
    x0, y0 = int(PAGE[0] * s) - 10, int(PAGE[1] * s) - 10
    sa_u = t - sa
    if 0.18 < sa_u < 0.55:                       # impact shake
        k = (sa_u - 0.18) / 0.37
        x0 += int(math.sin(sa_u * 90) * 9 * s * (1 - k))
        y0 += int(math.cos(sa_u * 70) * 6 * s * (1 - k))
    if sx < 0.999:
        im = im.resize((max(2, int(im.width * sx)), im.height), Image.BILINEAR)
        shade = Image.new("RGBA", im.size, (0, 0, 0, int(110 * (1 - sx))))
        im.alpha_composite(shade)
    _paste(frame, im, x0, y0)
    if sx > 0.99:
        _specks(frame, x0 + scx, y0 + scy, sa_u, _hex(b["fe"].get("col", RED)), s, b["fe"]["n"])


# ------------------------------------------------------------------ the coin jar
def _jar(frame, st, b, t):
    fe = b["fe"]
    bill = fe.get("bill", [])
    if not bill:
        return
    s = st.s
    ats = [b["t"] + r.get("at", 9e9) for r in bill]
    if t < ats[0] - 0.2:
        return
    x, y = int(40 * s), int(470 * s)
    w, h = int(520 * s), int(540 * s)
    key = ("jarbg", st.W)
    if key not in G:
        bg = _shadowed(w, h, s, NAVY, radius=20, outline=GOLD, ow=3)
        bg.putalpha(bg.getchannel("A").point(lambda v: min(v, 236)))
        dd = ImageDraw.Draw(bg)
        dd.text((10 + int(26 * s), 10 + int(36 * s)), "ख़र्च का गुल्लक", font=F(34 * s), fill=GOLD, anchor="lm")
        G[key] = bg
    im = G[key].copy()
    d = ImageDraw.Draw(im)
    d.text((10 + w - int(24 * s), 10 + int(38 * s)), fe.get("bill_sub", "1 व्यक्ति · दिल्ली से"), font=F(22 * s, "Bold"),
           fill=(190, 205, 230), anchor="rm")
    # jar geometry (inside the card)
    jx0, jx1 = 10 + int(28 * s), 10 + int(210 * s)
    jy0, jy1 = 10 + int(150 * s), 10 + h - int(34 * s)
    shown = [k for k, a in enumerate(ats) if t >= a]
    paid = 0.0
    for k in shown:
        paid += bill[k]["price"] * _e((t - ats[k] - 0.35) / 0.5)
    level = min(0.92, paid / max(1.0, st.max_total) * 0.92)
    lvl_y = jy1 - (jy1 - jy0) * level
    d.rounded_rectangle((jx0, lvl_y, jx1, jy1), radius=int(18 * s), fill=(255, 196, 60, 255))
    for yy in range(int(jy1 - 14 * s), int(lvl_y), -int(18 * s)):     # coin stack lines
        d.arc((jx0 + 8 * s, yy - 10 * s, jx1 - 8 * s, yy + 8 * s), 0, 180, fill=(214, 150, 30, 255), width=max(1, int(3 * s)))
    d.rounded_rectangle((jx0, jy0, jx1, jy1), radius=int(18 * s), outline=(220, 236, 255, 255), width=max(2, int(5 * s)))
    d.rectangle((jx0 + int(22 * s), jy0 - int(26 * s), jx1 - int(22 * s), jy0 + int(4 * s)), fill=(150, 110, 60, 255))
    d.rectangle((jx0 + int(60 * s), jy0 - int(20 * s), jx1 - int(60 * s), jy0 - int(12 * s)), fill=(40, 30, 20, 255))
    d.line((jx0 + int(20 * s), jy0 + int(24 * s), jx0 + int(20 * s), jy1 - int(30 * s)), fill=(255, 255, 255, 110), width=max(2, int(6 * s)))
    # falling coins for the newest item
    for k in shown:
        u = t - ats[k]
        if u < 0.7:
            for c in range(3):
                cu = (u - c * 0.08) / 0.45
                if 0 < cu < 1:
                    cxp = (jx0 + jx1) / 2 + (c - 1) * 30 * s
                    cyp = jy0 - 60 * s + (lvl_y - jy0 + 50 * s) * cu * cu
                    r = 15 * s
                    d.ellipse((cxp - r, cyp - r * 0.55, cxp + r, cyp + r * 0.55), fill=(255, 210, 70, 255), outline=(190, 130, 20, 255),
                              width=max(1, int(2 * s)))
    # items
    fr = F(27 * s, "Bold")
    ix0, ix1 = 10 + int(232 * s), 10 + w - int(22 * s)
    iy = 10 + int(72 * s)
    rh = int(50 * s)
    for k in shown:
        u = _e((t - ats[k]) / 0.35)
        r = bill[k]
        yy = iy + k * rh + rh // 2
        xo = (1 - u) * 60 * s
        txt = r["item"]
        pr = "फ़्री" if r["price"] == 0 else "₹" + _rs(r["price"])
        if d.textlength(txt, font=fr) > (ix1 - ix0) - d.textlength(pr, font=fr) - 14 * s:
            print("  WARNING jar item too long:", txt)
        d.text((ix0 + xo, yy), txt, font=fr, fill=(235, 240, 250, int(255 * u)), anchor="lm")
        d.text((ix1, yy), pr, font=fr, fill=(GOLD if r["price"] else (120, 230, 160)) + (int(255 * u),), anchor="rm")
    # total
    ta = b["t"] + fe.get("total_at", 9e9)
    yb = 10 + h - int(70 * s)
    if t >= ta:
        u = _e((t - ta) / 0.9)
        val = fe["total"] * u
        d.line((ix0, yb - int(44 * s), ix1, yb - int(44 * s)), fill=(200, 210, 230, 255), width=max(2, int(3 * s)))
        d.text((ix0, yb), "कुल", font=F(36 * s), fill=WHITE, anchor="lm")
        d.text((ix1, yb), "₹" + _rs(val), font=F(52 * s), fill=GOLD, anchor="rm")
        if fe.get("free_note"):
            d.text((ix1, yb + int(42 * s)), fe["free_note"], font=F(20 * s, "Bold"), fill=(170, 190, 220), anchor="rm")
    q = _e((t - ats[0] + 0.2) / 0.45) * (1 - _e((t - b["t1"] + 0.45) / 0.4))
    _paste(frame, _alpha(im, q), int(x - 10), int(y + (1 - q) * 260 * s))


# ------------------------------------------------------------------ January ribbon
def _ribbon(frame, st, b, t):
    s = st.s
    x0, x1, y0 = int(640 * s), int(1890 * s), int(26 * s)
    n = 31
    cw = (x1 - x0) / n
    key = ("rib", st.W)
    if key not in G:
        im = Image.new("RGBA", (x1 - x0 + 20, int(110 * s)), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, x1 - x0 + 10, int(100 * s)), radius=int(16 * s), fill=NAVY + (220,))
        f = F(19 * s, "Bold")
        for k in range(n):
            dd = k + 1
            wd = (5 + k) % 7      # 1 Jan 2027 is a Friday (Sun = 0): Sundays in red
            cx = 5 + cw * k + cw / 2
            col = (255, 150, 150) if wd == 0 else (210, 220, 240)
            d.text((cx, int(64 * s)), str(dd), font=f, fill=col, anchor="mm")
        d.text((int(14 * s), int(20 * s)), "जनवरी 2027", font=F(20 * s), fill=GOLD, anchor="lm")
        G[key] = im
    im = G[key].copy()
    d = ImageDraw.Draw(im)
    cur = b.get("fe")
    for fe in st.fests:
        a, z = fe["d0"], fe["d1"]
        xa, xb = 5 + cw * (a - 1) + 3 * s, 5 + cw * z - 3 * s
        col = _hex(fe.get("col", RED))
        on = cur is not None and fe["n"] == cur["n"]
        done = fe["n"] in st.done_fests(t)
        if not (on or done or b["kind"] in ("outro", "tips")):
            continue
        u = _e((t - b["t"] - 0.4) / 0.8) if on else 1.0
        yb = int(82 * s)
        d.rounded_rectangle((xa, yb, xa + (xb - xa) * u, yb + int(12 * s)), radius=int(6 * s), fill=col + (255 if on else 170,))
        if on:
            for dd in range(a, z + 1):
                cx = 5 + cw * (dd - 1) + cw / 2
                d.ellipse((cx - 15 * s, 64 * s - 15 * s, cx + 15 * s, 64 * s + 15 * s), outline=col + (255,), width=max(2, int(3 * s)))
        if fe.get("more") and (on or done):
            d.text((x1 - x0 + 4, yb + int(6 * s)), "→", font=F(20 * s), fill=col + (255,), anchor="rm")
    _paste(frame, im, x0 - 5, y0)
    # paper plane flies to the current festival's first day
    if cur is not None:
        prev = st.prev_fest(b)
        ta = 5 + cw * (cur["d0"] - 1) + cw / 2
        fa = 5 + cw * (prev["d0"] - 1) + cw / 2 if prev else 0
        u = _e((t - b["t"]) / 1.3)
        xx = fa + (ta - fa) * u
        pl = G.setdefault(("plane", st.W), _emoji("✈️", int(34 * s)))
        yy = y0 + int(2 * s) + math.sin(u * math.pi) * -10 * s
        _paste(frame, pl, int(x0 - 5 + xx - pl.width / 2), int(yy - 6 * s))


# ------------------------------------------------------------------ lists, outro
def _visa_rows(st, items):
    s = st.s
    out = []
    f = F(42 * s, "Bold")
    for k, x in enumerate(items):
        lines = _wrap(x["text"], f, int(820 * s))
        lh = int(54 * s)
        h = len(lines) * lh + int(34 * s)
        w = int(1080 * s)
        im = _shadowed(w, h, s, PAPER, radius=12)
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((10, 10, 10 + int(96 * s), 10 + h), radius=int(12 * s), fill=TEAL + (255,))
        d.rectangle((10 + int(60 * s), 10, 10 + int(96 * s), 10 + h), fill=TEAL + (255,))
        for yy in range(10 + int(8 * s), 10 + h, int(16 * s)):
            d.ellipse((10 + int(92 * s), yy, 10 + int(100 * s), yy + int(8 * s)), fill=PAPER + (255,))
        em = _emoji(x.get("e", "📌"), int(54 * s))
        im.alpha_composite(em, (10 + int(48 * s) - em.width // 2, 10 + (h - em.height) // 2))
        for q, li in enumerate(lines):
            d.text((10 + int(124 * s), 10 + int(17 * s) + q * lh + lh // 2), li, font=f, fill=INK, anchor="lm")
        out.append((x.get("at", 0), im))
    return out


def _visa_list(frame, st, b, dt):
    s = st.s
    tl = b["_ltitle"]
    x, y = int(60 * s), int(150 * s)
    _paste(frame, _alpha(tl, _e(dt / 0.4)), x, y)
    y += tl.height + int(6 * s)
    ok = _ok_stamp(s)
    for at, im in b["_list"]:
        if dt >= at:
            u = _e((dt - at) / 0.45)
            _paste(frame, _alpha(im, u), int(x + (1 - u) * 200 * s), y)
            _thump(frame, ok, x + im.width - int(70 * s), y + im.height // 2, dt - at - 0.55)
        y += im.height + int(8 * s)


def _outro(frame, st, b, dt):
    s = st.s
    W = st.W
    frame.alpha_composite(Image.new("RGBA", (W, st.H), (8, 18, 36, int(150 * _e(dt / 0.6)))))
    key = ("spread", W)
    w, h = int(1500 * s), int(800 * s)
    if key not in G:
        im = Image.new("RGBA", (w + 30, h + 30), (0, 0, 0, 0))
        sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle((16, 22, w + 12, h + 20), radius=int(18 * s), fill=(0, 0, 0, 160))
        im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(10)))
        ImageDraw.Draw(im).rounded_rectangle((4, 4, w + 16, h + 16), radius=int(22 * s), fill=NAVY + (255,))
        for side in (0, 1):
            pg = _guilloche(w // 2 - int(8 * s), h - int(8 * s), s, seed=20 + side)
            im.paste(pg, (10 + side * (w // 2 + int(4 * s)), 14))
        d = ImageDraw.Draw(im)
        d.line((10 + w // 2, 14, 10 + w // 2, 10 + h - 4), fill=(170, 176, 190, 255), width=max(2, int(4 * s)))
        G[key] = im
    im = G[key].copy()
    title = b["_ltitle"]
    im.alpha_composite(title, (10 + (w - title.width) // 2, int(18 * s)))
    ra = b.get("rows_at", 0.5)
    gap = b.get("rows_gap", 1.0)
    pos = [(0.25, 0.34), (0.13, 0.67), (0.37, 0.67), (0.75, 0.34), (0.75, 0.67)]
    for k, fe in enumerate(st.fests):
        px, py = pos[k % 5]
        cx, cy = 10 + w * px, 10 + h * py
        sm = G.setdefault(("ostamp", fe["n"], W), _stamp_img(fe, s, 0.52))
        _thump(im, sm, cx, cy - 20 * s, dt - ra - gap * k)
        if dt - ra - gap * k > 0.3:
            lab = G.setdefault(("olab", fe["n"], W), _chip("₹" + _rs(fe["total"]) + (" · " + fe["short"] if fe.get("short") else ""),
                                                             0.72 * s, fill=_hex(fe.get("col", RED)), fg=WHITE, size=40))
            _paste(im, lab, int(cx - lab.width / 2), int(cy + 86 * s))
    sa = b.get("sum_at", 99)
    if dt >= sa:
        sl = b["_sum"]
        _paste(im, _alpha(sl, _e((dt - sa) / 0.4)), int(10 + (w - sl.width) / 2), int(10 + h - sl.height - 6 * s))
    u = ease_out_back(dt / 0.6)
    z = 0.7 + 0.3 * u
    im2 = im if z >= 0.999 else im.resize((max(2, int(im.width * z)), max(2, int(im.height * z))), Image.BILINEAR)
    _paste(frame, _alpha(im2, min(1.0, dt / 0.3)), int(W / 2 - im2.width / 2), int(st.H * 0.53 - im2.height / 2))


# ------------------------------------------------------------------ state
class Passport:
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
        self.tag = _chip(ep.get("tag", "🛂 मेला पासपोर्ट"), 0.62 * s, fill=NAVY, fg=GOLD, size=40)
        rng = random.Random(7)
        cols = [(230, 50, 60), (255, 170, 30), (40, 160, 220), (150, 70, 200), (30, 170, 110), (255, 100, 160)]
        self.ksp = [_kite_sprite(cols[k % 6], int((50 + 22 * (k // 6)) * s), k) for k in range(18)]
        self.kites = [(rng.uniform(0, W), rng.uniform(0, H), rng.uniform(14, 34) * s, rng.uniform(6, 22) * s, rng.randrange(18),
                       rng.uniform(0, 6.28), rng.uniform(30, 90) * s) for _ in range(16)]
        self.fests = [b["fe"] for b in bl if b["kind"] == "fest"]
        self.nfest = len(self.fests)
        self.max_total = max([f.get("total", 0) for f in self.fests] + [1])
        self.captions = []
        f = F(44 * s, "Bold")
        for a, bb, txt in ep.get("captions", []):
            self.captions.append((a, bb, self._cap(txt, f)))
        for b in bl:
            self._prep(b)

    def done_fests(self, t):
        return {b["fe"]["n"] for b in self.blocks if b["kind"] == "fest" and b["t1"] <= t + 0.01}

    def prev_fest(self, b):
        p = None
        for x in self.blocks:
            if x is b:
                return p
            if x["kind"] == "fest":
                p = x["fe"]
        return p

    def _cap(self, txt, f):
        s = self.s
        d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
        lines = _wrap(txt, f, int(640 * s))
        lh = int(60 * s)
        w = int(max(d0.textlength(x, font=f) for x in lines) + 56 * s)
        h = len(lines) * lh + int(24 * s)
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=int(14 * s), fill=NAVY + (226,))
        d.rounded_rectangle((0, h - int(8 * s), w - 1, h - 1), radius=int(4 * s), fill=SAFF + (255,))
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
                im = Image.new("RGB", (w, h), (90, 80, 120))
            else:
                im = grade(Image.open(fp).convert("RGB"))
            if fit:
                s = self.s
                bg = _cover(im, w, h, 0.5, 0.5).filter(ImageFilter.GaussianBlur(28))
                bg = Image.blend(bg, Image.new("RGB", bg.size, NAVY), 0.35)
                bw, bh = int(680 * s), int(600 * s)
                k = min(bw / im.width, bh / im.height)
                sm = im.resize((int(im.width * k), int(im.height * k)), Image.LANCZOS)
                pad = int(12 * s)
                fr = Image.new("RGB", (sm.width + 2 * pad, sm.height + 2 * pad), (250, 246, 236))
                fr.paste(sm, (pad, pad))
                bg.paste(fr, (int(930 * s) - fr.width // 2, int(540 * s) - fr.height // 2))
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
            slot.append([b["t"] + x.get("at", 0), (x, _tag_card(x.get("head", "जानकारी"), x["text"], s))])
        slot.sort(key=lambda z: z[0])
        for q, z in enumerate(slot):
            nxt = slot[q + 1][0] - 0.25 if q + 1 < len(slot) else b["t1"] - 0.3
            z.append(min(nxt, z[0] + z[1][0].get("dur", 9.0)))
        b["_slot"] = slot
        k = b["kind"]
        if k == "fest":
            fe = b["fe"]
            b["_pbase"] = _page_base(self, fe)
            b["_stamp"] = _stamp_img(fe, s, 0.74)
            if fe.get("total") is not None:
                b["_pcost"] = _chip("💰 ख़र्च ₹" + _rs(fe["total"]), 0.8 * s, fill=_hex(fe.get("col", RED)), fg=WHITE, size=40)
        if k == "hook":
            b["_t"] = [graphics.title_text(x, int(100 * s), fill=[WHITE, GOLD][q % 2], stroke=NAVY, stroke_w=int(10 * s))
                       for q, x in enumerate(b.get("big_title", []))]
            b["_chips"] = [(x.get("at", 0), _chip(x["text"], 1.05 * s, fill=WHITE, fg=NAVY)) for x in b.get("chips", [])]
            b["_hpage"] = _page_base(self, {"n": 0})
            b["_hst"] = [_stamp_img(fe, s, 0.55) for fe in self.fests]
        if k in ("rules", "tips"):
            b["_list"] = _visa_rows(self, b.get("items", []))
            b["_ltitle"] = _fit(b.get("title", ""), int(1000 * s), int(66 * s), fill=GOLD, stroke=NAVY)
        if k == "outro":
            b["_ltitle"] = _fit(b.get("title", ""), int(1300 * s), int(62 * s), fill=NAVY, stroke=PAPER)
            b["_sum"] = _fit(b.get("sum", ""), int(1400 * s), int(56 * s), fill=RED, stroke=PAPER)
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


def _hook_page(frame, st, b, dt):
    """A passport page on the right that collects every festival stamp in quick succession."""
    s = st.s
    at = b.get("stamps_at", 2.0)
    if dt < at - 0.6:
        return
    im = b["_hpage"].copy()
    d = ImageDraw.Draw(im)
    w = im.width - 30
    d.text((10 + w // 2, 10 + int(160 * s)), "जनवरी 2027", font=F(40 * s), fill=NAVY, anchor="mm")
    d.text((10 + w // 2, 10 + int(214 * s)), "5 मेले · 5 मुहर", font=F(34 * s, "Bold"), fill=RED, anchor="mm")
    pos = [(0.30, 0.37), (0.72, 0.41), (0.30, 0.61), (0.72, 0.65), (0.50, 0.835)]
    gap = b.get("stamps_gap", 0.45)
    hits = []
    for k, sm in enumerate(b["_hst"]):
        px, py = pos[k % 5]
        u = dt - at - gap * k
        _thump(im, sm, 10 + w * px, 10 + im.height * py, u)
        hits.append(u)
    u = _e((dt - at + 0.6) / 0.6)
    x0, y0 = int(PAGE[0] * s) - 10, int(PAGE[1] * s) - 10
    for hu in hits:
        if 0.18 < hu < 0.45:
            x0 += int(math.sin(hu * 90) * 7 * s)
    if u < 0.999:
        im = im.resize((max(2, int(im.width * max(0.04, u))), im.height), Image.BILINEAR)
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
        g = np.clip((0.15 - ys) / 0.15, 0, 1) * 150 + np.clip((ys - 0.74) / 0.26, 0, 1) ** 1.3 * 150
        g = np.maximum(g, np.clip((0.34 - xs) / 0.34, 0, 1) * 90)
        G["shade"] = Image.fromarray(np.dstack([np.full((H, W, 3), (6, 14, 30), np.uint8), g.astype(np.uint8)]), "RGBA")
    frame.alpha_composite(G["shade"])
    if kind == "end":
        frame.alpha_composite(Image.new("RGBA", (W, H), NAVY + (int(228 * _e(dt / 0.5)),)))
        _kites(frame, st, t, 1.0)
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
    _kites(frame, st, t, {"hook": 1.0, "fest": b.get("kites", 0.45), "outro": 0.8}.get(kind, 0.55))
    if kind == "hook":
        y = int(150 * s)
        for q, ti in enumerate(b["_t"]):
            ta = b.get("title_at", [0, 0, 0])
            at = ta[q] if q < len(ta) else 0
            if dt >= at:
                u = _e((dt - at) / 0.35)
                _paste(frame, _alpha(ti, u), int(60 * s - (1 - u) * 120 * s), y)
            y += ti.height - int(8 * s)
        cy, cx = int(H * 0.60), int(60 * s)
        for q, (at, im) in enumerate(b["_chips"]):
            if dt >= at:
                _pop(frame, im, cx + im.width / 2, cy + (q // 2) * int(110 * s) + im.height / 2, dt - at, 0.3)
            cx += im.width + int(18 * s)
            if q % 2 == 1:
                cx = int(60 * s)
        _hook_page(frame, st, b, dt)
    elif kind in ("rules", "tips"):
        _visa_list(frame, st, b, dt)
    elif kind == "outro":
        _outro(frame, st, b, dt)
    elif kind == "fest":
        _place_page(frame, st, b, t, dt)
        _jar(frame, st, b, t)
        for t0, (x, im), t1 in b["_slot"]:
            if t0 <= t < t1:
                q = _e((t - t0) / 0.4) * (1 - _e((t - t1 + 0.35) / 0.35))
                u = min(1.0, (t - t0 - 0.2) / 0.9)
                full = im
                if u < 1:
                    xc = int(im._txt_x[0] + (im._txt_x[1] - im._txt_x[0]) * max(0.0, u))
                    full = im._blank.copy()
                    full.paste(im.crop((0, 0, xc, im.height)), (0, 0))
                sw = math.sin((t - t0) * 3.0) * 6 * math.exp(-(t - t0) * 0.8) + math.sin(t * 1.2) * 1.2
                rot = full.rotate(sw, resample=Image.BICUBIC, expand=True, center=(int(40 * s), full.height // 2))
                tx, ty = int(60 * s), int(150 * s - (1 - q) * 200 * s)
                d = ImageDraw.Draw(frame)
                d.line((tx + int(50 * s), int(126 * s), tx + int(50 * s), ty + rot.height // 2), fill=(240, 230, 210), width=max(1, int(3 * s)))
                _paste(frame, _alpha(rot, q), tx, ty)
    if kind in ("fest", "tips", "rules"):
        _ribbon(frame, st, b, t)
    frame.alpha_composite(st.logo, (int(30 * s), int(18 * s)))
    frame.alpha_composite(st.tag, (int(30 * s) + st.logo.width + int(14 * s), int(18 * s) + (st.logo.height - st.tag.height) // 2))
    for a, bb, im in st.captions:
        if a <= t < bb:
            cxp = W * 0.484 if kind == "fest" else W * 0.5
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
    g = np.clip((0.66 - xs) / 0.66, 0, 1) * 225
    im.alpha_composite(Image.fromarray(np.dstack([np.full((H, W, 3), (8, 18, 40), np.uint8),
                                                  np.repeat(g, H, 0).astype(np.uint8)]), "RGBA"))
    # a passport page with all the stamps, tilted on the right
    s = 1.0
    w, h = 470, 600
    page = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gl = _guilloche(w, h, 0.8, seed=4)
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=16, fill=255)
    page.paste(gl, (0, 0), mask)
    d = ImageDraw.Draw(page)
    d.rounded_rectangle((0, 0, w - 1, 70), radius=16, fill=NAVY + (255,))
    d.rectangle((0, 46, w - 1, 70), fill=NAVY + (255,))
    d.text((24, 36), "मेला पासपोर्ट", font=F(32), fill=GOLD, anchor="lm")
    pos = [(0.28, 0.27), (0.72, 0.30), (0.29, 0.55), (0.72, 0.58), (0.50, 0.82)]
    for k, fe in enumerate(st.fests):
        sm = _stamp_img(fe, s, 0.50)
        px, py = pos[k % 5]
        page.alpha_composite(sm, (int(w * px - sm.width / 2), int(h * py - sm.height / 2)))
    page = page.rotate(6, expand=True, resample=Image.BICUBIC)
    im.alpha_composite(page, (W - page.width - 14, (H - page.height) // 2))
    y = 30
    for q, li in enumerate(th["lines"]):
        x = _fit(li, 760, [92, 140, 74][q % 3], fill=[WHITE, GOLD, (255, 220, 190)][q % 3], stroke=NAVY)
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
        for key in ("shots", "notes", "chips", "items"):
            for x in b.get(key, []):
                if isinstance(x, dict) and "line" in x:
                    x["at"] = at(x)
        if "title_lines" in b:
            b["title_at"] = [at({"line": l_, "off": o_}) for l_, o_ in b["title_lines"]]
        for key in ("rows", "sum", "stamps"):
            if f"{key}_line" in b:
                b[f"{key}_at"] = at({"line": b[f"{key}_line"], "off": b.get(f"{key}_off", 0)})
        fe = b.get("fe")
        if not fe:
            continue
        for x in fe.get("bill", []):
            if "line" in x:
                x["at"] = at(x)
        for key in ("fields", "stamp", "total"):
            if f"{key}_line" in fe:
                fe[f"{key}_at"] = at({"line": fe[f"{key}_line"], "off": fe.get(f"{key}_off", 0)})
        nb = ep["blocks"][idx + 1] if idx + 1 < len(ep["blocks"]) else None
        dur = (nb["t"] - b["t"]) if nb else 99.0
        xs = [x for x in fe.get("bill", []) if "at" in x]
        lim = dur - 2.4
        if xs and max(x["at"] for x in xs) > lim:
            a0 = min(xs[0]["at"], lim - 1.0)
            mx = max(x["at"] for x in xs)
            for x in xs:
                if x["at"] > a0:
                    x["at"] = a0 + (x["at"] - a0) * (lim - a0) / max(0.01, mx - a0)
        if fe.get("bill") and "total_at" in fe:
            fe["total_at"] = max(fe["total_at"], max(x.get("at", 0) for x in fe["bill"]) + 0.9)
            fe["total_at"] = min(fe["total_at"], dur - 1.2)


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
    st = Passport(ep, W, H, duration)
    G.update(st=st, W=W, H=H, fps=fps)
    print(f"duration {duration:.1f}s; blocks at " + ", ".join(f"{b['id']}={b['t']:.1f}" for b in st.blocks))
    if args.stills:
        for x in args.stills.split(","):
            Image.frombytes("RGB", (W, H), render_frame(int(float(x) * fps))).save(
                os.path.join(outdir, f"still_{float(x):06.1f}.png"))
        thumbnail(ep, st, os.path.join(outdir, "still_thumb.jpg"))
        print("stills ->", outdir)
        return
    music = score.score(duration, st.sections(), [], bpm=ep.get("bpm", 100), seed=ep.get("music_seed", 61))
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
