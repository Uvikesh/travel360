"""16:9 "छुट्टी प्लानर" long video (YouTube, 1920×1080) — a wall-calendar look of its own
(not the countdown, report-file, सफ़र ट्रैकर or स्नो रिपोर्ट templates).

    python -m engine.planner episodes/<name>.json [--preview] [--stills 12,80] [--silent]

Look: full-screen trip photo (Ken Burns + push / cross transitions) with paper confetti drifting all the time,
a 12-month strip at the top, and for every long weekend a paper wall-calendar page on the right that swings in:
weekends tinted, holidays get a red marker circle drawn round them, the days to take leave get a yellow
highlighter swipe, a green band then runs across the whole break day by day while the counters
"छुट्टी ली → घूमने के दिन" tick up. Left: "कैसे पहुँचें" route strip, write-on fact notes, a paper bill that types
itself out (or a railway-ticket card). Each weekend opens with a big tear-off month sheet that flies into the page.
Other blocks: hook (title, chips, swinging tag), rules / tips (list cards with ticks), lost (holidays that fall
on a weekend, stamped), outro (the whole year as a table with day bars), end.

week = {n, month, mname, hol [{d, name, line, off}], maybe [{d, name, line}], leave [{d, line, off}],
        span [d0, d1], span_line, span_off, leaves, days, route [...], bill [...], bill_sub, total, total_line,
        ticket {head, big, sub, count, line}}
"""
import argparse
import calendar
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
from .snow import F, _chip, _e, _fitH, _reveal, _rs
from .story import PHOTOS, ROOT, _alpha, _paste, _pop, ease_out_back, grade

G = {}
INK2 = (30, 22, 58)          # deep indigo (base colour)
GOLD = (255, 186, 30)
PEACH = (255, 214, 160)
WHITE = (255, 255, 255)
RED = (226, 46, 56)
GREEN = (34, 182, 104)
HL = (255, 230, 40)
PAPER = (253, 250, 242)
INK = (34, 32, 44)
WKND = (222, 232, 252)
PANEL = (1290, 112, 1890, 1012)
MODE_E = {"bus": "🚌", "train": "🚆", "jeep": "🚙", "taxi": "🚕", "walk": "🥾"}
MON = ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"]
MON_S = ["जन.", "फ़र.", "मार्च", "अप्रै.", "मई", "जून", "जुला.", "अग.", "सित.", "अक्टू.", "नवं.", "दिसं."]
WD = ["रवि", "सोम", "मंगल", "बुध", "गुरु", "शुक्र", "शनि"]
YEAR = 2027


def _card_bg(w, h, s, a=228, outline=PEACH):
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle((0, 0, w - 1, h - 1), radius=int(20 * s), fill=INK2 + (a,),
                                         outline=outline + (200,), width=max(2, int(3 * s)))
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
    d.rounded_rectangle((10, 10, w + 10, h + 10), radius=int(20 * s), fill=INK2 + (238,), outline=GOLD + (255,),
                        width=max(2, int(3 * s)))
    hw = int(d0.textlength(head, font=fh) + 56 * s)
    d.rounded_rectangle((10 + int(24 * s), 10 + int(16 * s), 10 + int(24 * s) + hw, 10 + int(58 * s)),
                        radius=int(20 * s), fill=GOLD + (255,))
    d.ellipse((10 + int(36 * s), 10 + int(30 * s), 10 + int(50 * s), 10 + int(44 * s)), fill=RED + (255,))
    d.text((10 + int(58 * s), 10 + int(37 * s)), head, font=fh, fill=INK2, anchor="lm")
    blank = im.copy()
    for k, x in enumerate(lines):
        d.text((10 + int(34 * s), 10 + int(78 * s) + k * lh + lh // 2), x, font=fb, fill=WHITE, anchor="lm")
    im._blank = blank
    im._txt_x = (10 + int(34 * s), 10 + int(34 * s) + int(tw))
    return im


# ------------------------------------------------------------------ confetti
def _confetti_sprites(s):
    cols = [GOLD, RED, PEACH, GREEN, WHITE, (120, 170, 255)]
    out = []
    for c in cols:
        frames = []
        for k in range(12):
            w, h = max(3, int(14 * s)), max(2, int(7 * s))
            im = Image.new("RGBA", (w * 2, w * 2), (0, 0, 0, 0))
            sq = abs(math.cos(k / 12 * math.pi)) * 0.85 + 0.15      # flipping paper
            hh = max(1, int(h * sq))
            ImageDraw.Draw(im).rectangle((w // 2, w - hh // 2, w // 2 + w, w + hh // 2), fill=c + (225,))
            frames.append(im.rotate(k * 30, resample=Image.BICUBIC))
        out.append(frames)
    return out


def _confetti(frame, st, t, amount):
    W, H = st.W, st.H
    n = int(len(st.conf) * amount)
    for k in range(n):
        x0, y0, v, c, ph, amp, spin = st.conf[k]
        y = (y0 + v * t) % (H + 60) - 30
        x = (x0 + amp * math.sin(t * 0.9 + ph)) % W
        im = st.csp[c][int((t * spin + ph * 3) % 12)]
        if 0 <= x < W - im.width and 0 <= y < H - im.height:
            frame.alpha_composite(im, (int(x), int(y)))


# ------------------------------------------------------------------ calendar page
def _cal_geo(st, wk):
    s = st.s
    pw = int((PANEL[2] - PANEL[0]) * s)
    cw = (pw - 40 * s) / 7
    y0, rh = 186 * s, 66 * s
    first = (calendar.weekday(YEAR, wk["month"], 1) + 1) % 7          # Sunday-first column
    def cell(d):
        k = first + d - 1
        r, c = divmod(k, 7)
        x = 20 * s + c * cw
        y = y0 + r * rh
        return x, y, cw, rh, c
    return pw, cell


def _cal_base(st, wk):
    key = ("calbase", wk["month"], st.W)
    if key in G:
        return G[key]
    s = st.s
    pw, cell = _cal_geo(st, wk)
    ph = int((PANEL[3] - PANEL[1]) * s)
    im = Image.new("RGBA", (pw + 30, ph + 30), (0, 0, 0, 0))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((14, 22, pw + 10, ph + 18), radius=int(18 * s), fill=(0, 0, 0, 130))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(10)))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((6, 6, pw + 6, ph + 6), radius=int(18 * s), fill=PAPER + (255,))
    d.rounded_rectangle((6, 6, pw + 6, int(118 * s)), radius=int(18 * s), fill=RED + (255,))
    d.rectangle((6, int(90 * s), pw + 6, int(118 * s)), fill=RED + (255,))
    for k in range(9):                                              # spiral rings
        cx = 6 + int(40 * s + k * (pw - 80 * s) / 8)
        d.ellipse((cx - 9 * s, 6 + 10 * s, cx + 9 * s, 6 + 28 * s), fill=(120, 20, 26))
        d.rounded_rectangle((cx - 4 * s, 6 - 10 * s, cx + 4 * s, 6 + 22 * s), radius=int(4 * s), fill=(70, 70, 80))
    hd = _fit(f"{wk['mname']} {YEAR}", int(pw - 60 * s), int(58 * s), fill=WHITE, stroke=(120, 20, 26))
    im.alpha_composite(hd, (6 + (pw - hd.width) // 2, 6 + int(66 * s) - hd.height // 2))
    fw = F(26 * s, "Bold")
    cw = (pw - 40 * s) / 7
    for c in range(7):
        d.text((6 + 20 * s + c * cw + cw / 2, 6 + 150 * s), WD[c], font=fw, fill=RED if c in (0, 6) else (90, 90, 100), anchor="mm")
    nd = calendar.monthrange(YEAR, wk["month"])[1]
    fn = F(32 * s, "Bold")
    for dd in range(1, nd + 1):
        x, y, w, h, c = cell(dd)
        if c in (0, 6):
            d.rounded_rectangle((6 + x + 3 * s, 6 + y + 3 * s, 6 + x + w - 3 * s, 6 + y + h - 3 * s), radius=int(10 * s), fill=WKND + (255,))
        d.text((6 + x + w / 2, 6 + y + h / 2), str(dd), font=fn, fill=(70, 70, 84), anchor="mm")
    G[key] = im
    return im


def _arc(d, box, u, col, w, dashed=False):
    a0 = -100
    if dashed:
        n = 14
        for k in range(int(n * u)):
            d.arc(box, a0 + k * 360 / n, a0 + k * 360 / n + 360 / n * 0.55, fill=col, width=w)
    else:
        if u > 0:
            d.arc(box, a0, a0 + 375 * u, fill=col, width=w)


def _cal_img(st, b, t):
    """Calendar page for week block b at time t (already timed: wk[..]['at'] absolute offsets)."""
    s = st.s
    wk = b["wk"]
    base = _cal_base(st, wk)
    im = base.copy()
    d = ImageDraw.Draw(im)
    pw, cell = _cal_geo(st, wk)
    T = b["t"]
    fn = F(32 * s, "Bold")
    O = 6
    # green band over the break, day by day
    span_at = T + wk.get("span_at", 9e9)
    d0, d1 = wk["span"]
    ndays = d1 - d0 + 1
    lit_days = 0
    if t >= span_at:
        per = min(0.42, 3.0 / ndays)
        for q, dd in enumerate(range(d0, d1 + 1)):
            u = _e((t - span_at - q * per) / per)
            if u <= 0:
                break
            if u >= 0.98:
                lit_days += 1
            x, y, w, h, c = cell(dd)
            xa = O + x + (2 * s if c == 0 or dd == d0 else -2 * s)
            xb = xa + (w + (0 if c == 6 or dd == d1 else 4 * s) - 2 * s) * u
            band = Image.new("RGBA", im.size, (0, 0, 0, 0))
            ImageDraw.Draw(band).rounded_rectangle((xa, O + y + 12 * s, xb, O + y + h - 12 * s), radius=int(14 * s), fill=GREEN + (120,))
            im.alpha_composite(band)
        d = ImageDraw.Draw(im)
    # highlighter on leave days
    nleave = 0
    for x_ in wk.get("leave", []):
        a = T + x_.get("at", 9e9)
        if t < a:
            continue
        u = _e((t - a) / 0.4)
        if u > 0.95:
            nleave += 1
        x, y, w, h, c = cell(x_["d"])
        hl = Image.new("RGBA", im.size, (0, 0, 0, 0))
        ImageDraw.Draw(hl).polygon([(O + x + 4 * s, O + y + 16 * s), (O + x + 4 * s + (w - 8 * s) * u, O + y + 12 * s),
                                    (O + x + 4 * s + (w - 8 * s) * u, O + y + h - 14 * s), (O + x + 4 * s, O + y + h - 10 * s)],
                                   fill=HL + (190,))
        im.alpha_composite(hl)
        d = ImageDraw.Draw(im)
        d.text((O + x + w / 2, O + y + h / 2), str(x_["d"]), font=fn, fill=INK, anchor="mm")
    # red marker circles on holidays, dashed orange on "maybe"
    for key, col, dashed in (("hol", RED, False), ("maybe", (240, 130, 20), True)):
        for x_ in wk.get(key, []):
            a = T + x_.get("at", 9e9)
            if t < a:
                continue
            u = _e((t - a) / 0.55)
            x, y, w, h, c = cell(x_["d"])
            cx, cy = O + x + w / 2, O + y + h / 2
            r = min(w, h) / 2 + 4 * s
            _arc(d, (cx - r, cy - r * 0.92, cx + r, cy + r * 0.92), u, col, max(3, int(5 * s)), dashed)
            d.text((cx, cy), str(x_["d"]), font=fn, fill=col, anchor="mm")
    # ticks on finished band days
    if lit_days:
        for dd in range(d0, d0 + lit_days):
            x, y, w, h, c = cell(dd)
            tx, ty = O + x + w - 15 * s, O + y + 14 * s
            d.ellipse((tx - 9 * s, ty - 9 * s, tx + 9 * s, ty + 9 * s), fill=GREEN)
            d.line([(tx - 5 * s, ty), (tx - 1 * s, ty + 4 * s), (tx + 5 * s, ty - 4 * s)], fill=WHITE, width=max(2, int(2.5 * s)))
    # counters: छुट्टी ली → घूमने के दिन
    cy0 = O + 186 * s + 6 * 66 * s + 14 * s
    bw, bh = (pw - 110 * s) / 2, 120 * s
    for q, (lab, val, tot, col) in enumerate((("छुट्टी ली", nleave, wk["leaves"], HL),
                                              ("घूमने के दिन", lit_days, wk["days"], GREEN))):
        bx = O + 20 * s + q * (bw + 70 * s)
        d.rounded_rectangle((bx, cy0, bx + bw, cy0 + bh), radius=int(16 * s), fill=INK2)
        lb = G.setdefault(("clab", lab, st.W), _fit(lab, int(bw - 20 * s), int(28 * s), fill=PEACH, stroke=INK2))
        im.alpha_composite(lb, (int(bx + (bw - lb.width) / 2), int(cy0 + 8 * s)))
        on = (t >= span_at) if q else any(t >= T + x_.get("at", 9e9) for x_ in wk.get("leave", [])) or t >= span_at
        txt = str(val) if on else "?"
        nm = G.setdefault(("cnum", txt, col, st.W), graphics.title_text(txt, int(70 * s), fill=col, stroke=INK2, stroke_w=int(5 * s)))
        im.alpha_composite(nm, (int(bx + (bw - nm.width) / 2), int(cy0 + 34 * s)))
    ax = O + 20 * s + bw + 14 * s
    ay = cy0 + bh / 2
    d.polygon([(ax, ay - 8 * s), (ax + 26 * s, ay - 8 * s), (ax + 26 * s, ay - 20 * s), (ax + 44 * s, ay),
               (ax + 26 * s, ay + 20 * s), (ax + 26 * s, ay + 8 * s), (ax, ay + 8 * s)], fill=RED)
    # legend lines (appear with their marks)
    ly = cy0 + bh + 18 * s
    fl = F(28 * s, "Bold")
    ent = []
    for x_ in wk.get("hol", []):
        ent.append((T + x_.get("at", 9e9), RED, f"{x_['d']} {MON_S[wk['month'] - 1]}  {WD[cell(x_['d'])[4]]}", x_["name"]))
    for x_ in wk.get("maybe", []):
        ent.append((T + x_.get("at", 9e9), (240, 130, 20), f"{x_['d']} {MON_S[wk['month'] - 1]}  {WD[cell(x_['d'])[4]]}", x_["name"]))
    lv = wk.get("leave", [])
    if lv:
        ent.append((T + min(x_.get("at", 9e9) for x_ in lv), (200, 160, 0), ", ".join(str(x_["d"]) for x_ in lv) + f" {MON_S[wk['month'] - 1]}",
                    "छुट्टी लें"))
    ent.sort(key=lambda z: z[0])
    for a, col, left, right in ent[:3]:
        if t < a:
            continue
        u = _e((t - a) / 0.4)
        lx = O + 24 * s - (1 - u) * 40 * s
        d.ellipse((lx, ly + 10 * s, lx + 18 * s, ly + 28 * s), fill=col)
        d.text((lx + 30 * s, ly + 19 * s), left, font=fl, fill=INK, anchor="lm")
        d.text((O + pw - 24 * s, ly + 19 * s), right, font=fl, fill=col if col != (200, 160, 0) else (150, 110, 0), anchor="rm")
        ly += 42 * s
    return im


def _panel(frame, st, b, t, dt, RC):
    s = st.s
    im = _cal_img(st, b, t)
    u = dt - RC + 0.35
    if u < 0:
        return
    # the page drops in and swings on its nail, then hangs with a slow sway
    drop = 1 - _e(u / 0.5)
    ang = 7 * math.sin(u * 5.0) * math.exp(-u * 1.6) + 0.6 * math.sin(t * 0.9)
    rim = im.rotate(ang, resample=Image.BICUBIC, center=(im.width // 2, 0))
    _paste(frame, rim, int(PANEL[0] * s) - 6, int(PANEL[1] * s - 6 - drop * 900 * s))


def _month_card(wk, s):
    W, H = int(760 * s), int(640 * s)
    im = Image.new("RGBA", (W + 40, H + 40), (0, 0, 0, 0))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((26, 32, W + 20, H + 26), radius=int(26 * s), fill=(0, 0, 0, 150))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(12)))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((20, 20, W + 20, H + 20), radius=int(26 * s), fill=PAPER + (255,))
    d.rounded_rectangle((20, 20, W + 20, 20 + int(150 * s)), radius=int(26 * s), fill=RED + (255,))
    d.rectangle((20, 20 + int(110 * s), W + 20, 20 + int(150 * s)), fill=RED + (255,))
    for k in range(10):
        cx = 20 + int(50 * s + k * (W - 100 * s) / 9)
        d.ellipse((cx - 11 * s, 20 + 14 * s, cx + 11 * s, 20 + 36 * s), fill=(120, 20, 26))
    yr = graphics.title_text(f"लंबा वीकेंड #{wk['n']}", int(64 * s), fill=WHITE, stroke=(120, 20, 26), stroke_w=int(6 * s))
    im.alpha_composite(yr, (20 + (W - yr.width) // 2, 20 + int(92 * s) - yr.height // 2))
    nm = _fit(wk["mname"], int(W - 80 * s), int(170 * s), fill=INK2, stroke=PAPER)
    im.alpha_composite(nm, (20 + (W - nm.width) // 2, 20 + int(170 * s)))
    dr = _fit(wk["range"], int(W - 80 * s), int(62 * s), fill=RED, stroke=PAPER)
    im.alpha_composite(dr, (20 + (W - dr.width) // 2, 20 + int(170 * s) + nm.height))
    c1 = _chip(f"🟢 {wk['days']} दिन घूमना", s, fill=GREEN, fg=WHITE, size=40)
    c2 = _chip(f"🟡 {wk['leaves']} छुट्टी" if wk["leaves"] else "🎉 बिना छुट्टी", s, fill=HL, fg=INK2, size=40)
    gx = 20 + (W - c1.width - c2.width - int(24 * s)) // 2
    yy = 20 + H - c1.height - int(40 * s)
    im.alpha_composite(c1, (gx, yy))
    im.alpha_composite(c2, (gx + c1.width + int(24 * s), yy))
    return im


def _yearstrip(frame, st, b, t):
    s = st.s
    x0, x1 = 900 * s, 1890 * s
    gap = (x1 - x0) / 12
    y = 62 * s
    d = ImageDraw.Draw(frame)
    f = F(21 * s, "Bold")
    cur = b["wk"]["month"] if b["kind"] == "week" else None
    done = st.done_months(b["t"])
    d.rounded_rectangle((x0 - 10 * s, y - 30 * s, x1 + 10 * s, y + 30 * s), radius=int(30 * s), fill=INK2 + (205,), outline=PEACH + (150,), width=max(1, int(2 * s)))
    for m in range(1, 13):
        cx = x0 + gap * (m - 0.5)
        now = m == cur
        wkm = m in st.wk_months
        if now:
            r = 30 * s + 2 * s * math.sin(t * 4)
            d.ellipse((cx - r, y - r, cx + r, y + r), fill=GOLD)
        elif m in done:
            d.ellipse((cx - 27 * s, y - 25 * s, cx + 27 * s, y + 25 * s), fill=GREEN)
        elif wkm:
            d.ellipse((cx - 27 * s, y - 25 * s, cx + 27 * s, y + 25 * s), outline=GOLD, width=max(2, int(3 * s)))
        d.text((cx, y + 1 * s), ["जन", "फ़र", "मार्च", "अप्रै", "मई", "जून", "जुला", "अग", "सित", "अक्टू", "नव", "दिस"][m - 1], font=f, fill=INK2 if now else WHITE, anchor="mm")


def _route_strip(st, route):
    s = st.s
    fn = F(34 * s, "Bold")
    d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    gap = int(110 * s)
    xs, x = [], int(30 * s)
    for r in route:
        tw = int(d0.textlength(r["name"], font=fn) + 40 * s)
        xs.append((x, tw))
        x += tw + gap
    w, h = x - gap + int(30 * s), int(150 * s)
    base = _card_bg(w, h, s)
    ImageDraw.Draw(base).text((int(26 * s), int(26 * s)), "कैसे पहुँचें", font=F(28 * s), fill=GOLD, anchor="lm")
    return {"w": w, "h": h, "cy": int(96 * s), "pills": [(px + tw / 2, px, tw) for px, tw in xs], "base": base, "fn": fn}


def _route(frame, st, b, t, x, y, a):
    wk = b["wk"]
    R = b["_route"]
    s = st.s
    im = R["base"].copy()
    d = ImageDraw.Draw(im)
    pills = R["pills"]
    ats = [b["t"] + r.get("at", 0) for r in wk["route"]]
    cy = R["cy"]
    for q, ((cx, px, tw), r) in enumerate(zip(pills, wk["route"])):
        lit = t >= ats[q]
        if q > 0:
            pcx, ppx, ptw = pills[q - 1]
            xa, xb = ppx + ptw, px
            if t >= ats[q - 1]:
                u = _e((t - ats[q - 1] - 0.2) / max(0.6, min(2.2, ats[q] - ats[q - 1] - 0.2)))
                for xx in range(int(xa + 6 * s), int(xb - 6 * s), int(16 * s)):
                    d.line((xx, cy, xx + int(8 * s), cy), fill=(120, 110, 160, 255), width=max(2, int(4 * s)))
                xe = xa + (xb - xa) * u
                d.line((xa + 4 * s, cy, xe, cy), fill=GOLD + (255,), width=max(3, int(6 * s)))
                em = G.setdefault(("mode", r.get("mode", "bus"), st.W), _emoji(MODE_E.get(r.get("mode", "bus"), "🚌"), int(46 * s)))
                if u < 1:
                    bob = math.sin(t * 14) * 2 * s
                    im.alpha_composite(em, (int(min(xb - em.width, max(xa, xe - em.width / 2))), int(cy - em.height - 4 * s + bob)))
                else:
                    im.alpha_composite(em, (int((xa + xb) / 2 - em.width / 2), int(cy - em.height - 4 * s)))
        fill = GOLD if lit else (60, 50, 96)
        fg = INK2 if lit else (190, 180, 220)
        hh = int(54 * s)
        p = ease_out_back((t - ats[q]) / 0.35) if lit else 1.0
        bw = tw * p
        d.rounded_rectangle((cx - bw / 2, cy - hh / 2, cx + bw / 2, cy + hh / 2), radius=hh // 2, fill=fill + (255,))
        if (not lit) or p > 0.6:
            d.text((cx, cy + 2 * s), r["name"], font=R["fn"], fill=fg, anchor="mm")
    _paste(frame, _alpha(im, a), int(x), int(y))


def _bill_img(bill, total, sub, s, upto, typed, stamp_u, show_total):
    w = int(540 * s)
    fh, fr, ft = F(40 * s), F(30 * s, "Bold"), F(44 * s)
    rh = int(52 * s)
    top = int(120 * s)
    h = top + (min(upto, len(bill) - 1) + 1) * rh + (int(150 * s) if show_total else int(30 * s))
    im = Image.new("RGBA", (w + 24, h + 24), (0, 0, 0, 0))
    zz = [(12, 12), (w + 12, 12)]
    n = 18
    for k in range(n, -1, -1):
        zz.append((12 + w * k / n, 12 + h - (0 if k % 2 else int(14 * s))))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).polygon([(x + 6, y + 10) for x, y in zz], fill=(0, 0, 0, 120))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(8)))
    d = ImageDraw.Draw(im)
    d.polygon(zz, fill=PAPER + (255,))
    d.text((12 + w // 2, 12 + int(46 * s)), "ट्रिप का ख़र्च", font=fh, fill=INK, anchor="mm")
    d.text((12 + w // 2, 12 + int(92 * s)), sub, font=F(25 * s, "Bold"), fill=(110, 110, 120), anchor="mm")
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
            txt = txt[:max(1, int(len(txt) * typed))]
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
                sw, shh = int(190 * s), int(66 * s)
                st_im = Image.new("RGBA", (sw, shh), (0, 0, 0, 0))
                sd = ImageDraw.Draw(st_im)
                sd.rounded_rectangle((3, 3, sw - 4, shh - 4), radius=int(12 * s), outline=RED + (230,), width=int(6 * s))
                sd.text((sw // 2, shh // 2 + int(3 * s)), "अनुमान", font=F(36 * s), fill=RED + (230,), anchor="mm")
                st_im = st_im.rotate(-12, expand=True, resample=Image.BICUBIC)
                G[("stamp", s)] = st_im
            z = 1.0 + 0.7 * (1 - _e(stamp_u / 0.25))
            sti = st_im.resize((int(st_im.width * z), int(st_im.height * z)), Image.BILINEAR)
            _paste(im, _alpha(sti, min(1.0, stamp_u / 0.12)), int(12 + w * 0.43 - sti.width / 2), int(yy + int(58 * s) - sti.height / 2))
    return im


def _bill(frame, st, b, t, x, y):
    wk = b["wk"]
    bill = wk.get("bill", [])
    if not bill:
        return
    ats = [b["t"] + r.get("at", 9e9) for r in bill]
    if t < ats[0] - 0.1:
        return
    upto, typed = 0, 0.0
    for q, a in enumerate(ats):
        if t >= a:
            upto, typed = q, min(1.0, (t - a) / 0.55)
    ta = b["t"] + wk.get("total_at", 9e9)
    show_total = t >= ta
    key = ("bill", b["id"], upto, round(typed, 1) if typed < 1 else 1, show_total,
           round(min(1.0, (t - ta)) / 0.04) if show_total and t - ta < 0.4 else (99 if show_total else 0))
    im = G.get(key)
    if im is None:
        im = _bill_img(bill, wk["total"], wk.get("bill_sub", "1 व्यक्ति · दिल्ली से"), st.s, upto, typed,
                       max(0.0, t - ta) if show_total else 0, show_total)
        old = [k for k in G if isinstance(k, tuple) and k[0] == "bill"]
        if len(old) > 40:
            for k in old[:20]:
                del G[k]
        G[key] = im
    q = _e((t - ats[0] + 0.1) / 0.45) * (1 - _e((t - b["t1"] + 0.45) / 0.4))
    rot = im.rotate(0.6 * math.sin(t * 0.7) - 1.0, resample=Image.BICUBIC, expand=True)
    _paste(frame, _alpha(rot, q), int(x), int(y + (1 - q) * 300 * st.s))


def _ticket(frame, st, b, t, x, y):
    tk = b["wk"].get("ticket")
    if not tk:
        return
    s = st.s
    a = b["t"] + tk.get("at", 9e9)
    if t < a:
        return
    key = ("tkt", b["id"], st.W)
    if key not in G:
        w, h = int(620 * s), int(420 * s)
        im = Image.new("RGBA", (w + 30, h + 30), (0, 0, 0, 0))
        sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle((18, 24, w + 12, h + 20), radius=int(20 * s), fill=(0, 0, 0, 140))
        im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(9)))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((10, 10, w + 10, h + 10), radius=int(20 * s), fill=(255, 246, 225, 255))
        d.rounded_rectangle((10, 10, w + 10, 10 + int(84 * s)), radius=int(20 * s), fill=(24, 70, 140, 255))
        d.rectangle((10, 10 + int(60 * s), w + 10, 10 + int(84 * s)), fill=(24, 70, 140, 255))
        em = _emoji("🚆", int(52 * s))
        im.alpha_composite(em, (10 + int(24 * s), 10 + int(42 * s) - em.height // 2))
        d.text((10 + int(92 * s), 10 + int(44 * s)), tk["head"], font=F(36 * s), fill=WHITE, anchor="lm")
        for k in range(int(10 + 30 * s), int(w - 20 * s), int(22 * s)):      # perforation
            d.ellipse((k, 10 + h - int(118 * s), k + int(8 * s), 10 + h - int(110 * s)), fill=(200, 190, 170))
        big = _fit(tk["big"], int(w - 60 * s), int(96 * s), fill=RED, stroke=(255, 246, 225))
        im.alpha_composite(big, (10 + (w - big.width) // 2, 10 + int(100 * s)))
        sb = _fit(tk["sub"], int(w - 60 * s), int(34 * s), fill=INK, stroke=(255, 246, 225))
        im.alpha_composite(sb, (10 + (w - sb.width) // 2, 10 + int(112 * s) + big.height))
        G[key] = im
    im = G[key].copy()
    d = ImageDraw.Draw(im)
    w = im.width - 30
    n = tk.get("count", 60)
    u = _e((t - a - 0.6) / 1.6)
    txt = f"सफ़र से {int(round(n * u))} दिन पहले"
    lab = _fit(txt, int(w - 60 * s), int(46 * s), fill=(24, 70, 140), stroke=(255, 246, 225))
    im.alpha_composite(lab, (10 + (w - lab.width) // 2, im.height - 20 - int(90 * s)))
    q = _e((t - a) / 0.45) * (1 - _e((t - b["t1"] + 0.45) / 0.4))
    rot = im.rotate(1.2 * math.sin(t * 0.8), resample=Image.BICUBIC, expand=True)
    _paste(frame, _alpha(rot, q), int(x - (1 - q) * 200 * s), int(y))


def _list_rows(st, items):
    s = st.s
    out = []
    f = F(44 * s, "Bold")
    for x in items:
        lines = _wrap(x["text"], f, int(860 * s))
        lh = int(56 * s)
        h = len(lines) * lh + int(30 * s)
        im = _card_bg(int(1060 * s), h, s, a=230)
        d = ImageDraw.Draw(im)
        em = _emoji(x.get("e", "📅"), int(60 * s))
        im.alpha_composite(em, (int(24 * s), (h - em.height) // 2))
        for k, li in enumerate(lines):
            d.text((int(110 * s), int(15 * s) + k * lh + lh // 2), li, font=f, fill=WHITE, anchor="lm")
        out.append((x.get("at", 0), im))
    return out


def _list_card(frame, st, b, dt):
    s = st.s
    tl = b["_ltitle"]
    x, y = int(70 * s), int(150 * s)
    _paste(frame, _alpha(tl, _e(dt / 0.4)), x, y)
    y += tl.height + int(10 * s)
    for at, im in b["_list"]:
        if dt >= at:
            u = _e((dt - at) / 0.45)
            _paste(frame, _alpha(im, u), int(x - (1 - u) * 160 * s), y)
            if dt - at > 0.6:
                tk = min(1.0, (dt - at - 0.6) / 0.3)
                d = ImageDraw.Draw(frame)
                cx, cy = x + im.width - int(50 * s), y + im.height // 2
                d.ellipse((cx - 24 * s, cy - 24 * s, cx + 24 * s, cy + 24 * s), fill=GREEN)
                pts = [(cx - 12 * s, cy), (cx - 3 * s, cy + 10 * s), (cx + 14 * s, cy - 10 * s)]
                if tk < 0.5:
                    e = tk / 0.5
                    d.line([pts[0], (pts[0][0] + (pts[1][0] - pts[0][0]) * e, pts[0][1] + (pts[1][1] - pts[0][1]) * e)], fill=WHITE, width=int(5 * s))
                else:
                    e = (tk - 0.5) / 0.5
                    d.line([pts[0], pts[1], (pts[1][0] + (pts[2][0] - pts[1][0]) * e, pts[1][1] + (pts[2][1] - pts[1][1]) * e)], fill=WHITE, width=int(5 * s), joint="curve")
        y += im.height + int(14 * s)


def _tile(x_, s):
    w, h = int(310 * s), int(380 * s)
    im = Image.new("RGBA", (w + 30, h + 30), (0, 0, 0, 0))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((18, 24, w + 12, h + 20), radius=int(18 * s), fill=(0, 0, 0, 140))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(9)))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((10, 10, w + 10, h + 10), radius=int(18 * s), fill=PAPER + (255,))
    d.rounded_rectangle((10, 10, w + 10, 10 + int(70 * s)), radius=int(18 * s), fill=RED + (255,))
    d.rectangle((10, 10 + int(50 * s), w + 10, 10 + int(70 * s)), fill=RED + (255,))
    d.text((10 + w // 2, 10 + int(38 * s)), MON[x_["m"] - 1], font=F(36 * s), fill=WHITE, anchor="mm")
    d.text((10 + w // 2, 10 + int(150 * s)), str(x_["d"]), font=F(120 * s), fill=INK, anchor="mm")
    wd = WD[(calendar.weekday(YEAR, x_["m"], x_["d"]) + 1) % 7] + "वार"
    d.text((10 + w // 2, 10 + int(240 * s)), wd, font=F(40 * s), fill=RED, anchor="mm")
    nm = _fit(x_["name"], int(w - 30 * s), int(34 * s), fill=INK2, stroke=PAPER)
    im.alpha_composite(nm, (10 + (w - nm.width) // 2, 10 + int(300 * s)))
    return im


def _lost(frame, st, b, dt):
    s = st.s
    tl = b["_ltitle"]
    _paste(frame, _alpha(tl, _e(dt / 0.4)), int((st.W - tl.width) / 2), int(140 * s))
    tiles = b["_tiles"]
    n = len(tiles)
    tw = tiles[0][1].width
    gap = int(20 * s)
    x0 = (st.W - (n * tw + (n - 1) * gap)) / 2
    if "_stamp" not in b:
        sw, shh = int(250 * s), int(78 * s)
        sim = Image.new("RGBA", (sw, shh), (0, 0, 0, 0))
        sd = ImageDraw.Draw(sim)
        sd.rounded_rectangle((3, 3, sw - 4, shh - 4), radius=int(12 * s), outline=RED + (235,), width=int(7 * s))
        sd.text((sw // 2, shh // 2 + int(3 * s)), "वीकेंड पर", font=F(42 * s), fill=RED + (235,), anchor="mm")
        b["_stamp"] = sim.rotate(-14, expand=True, resample=Image.BICUBIC)
    for q, (at, im) in enumerate(tiles):
        if dt < at:
            continue
        p = ease_out_back((dt - at) / 0.5)
        yy = int(290 * s + (1 - min(1, p)) * 200 * s + 6 * s * math.sin(dt * 1.5 + q))
        x = int(x0 + q * (tw + gap))
        ang = (q - 2) * 2.0
        _paste(frame, _alpha(im.rotate(ang, resample=Image.BICUBIC, expand=True), min(1.0, (dt - at) / 0.3)), x, yy)
        su = dt - at - 0.8
        if su > 0:
            z = 1.0 + 0.8 * (1 - _e(su / 0.25))
            sti = b["_stamp"].resize((int(b["_stamp"].width * z), int(b["_stamp"].height * z)), Image.BILINEAR)
            _paste(frame, _alpha(sti, min(1.0, su / 0.12)), int(x + tw / 2 - sti.width / 2), int(yy + 452 * s - sti.height / 2))


def _outro(frame, st, b, dt):
    s = st.s
    x0, y0 = int(80 * s), int(118 * s)
    w = int(1760 * s)
    rows = st.weeks
    rh = int(92 * s)
    hgt = int(140 * s) + len(rows) * rh + int(118 * s)
    card = G.get(("ocard", st.W))
    if card is None:
        card = _card_bg(w, hgt, s, a=225, outline=GOLD)
        tl = _fit(b.get("title", "2027 का पूरा छुट्टी प्लान"), int(1400 * s), int(62 * s), fill=GOLD, stroke=INK2)
        card.alpha_composite(tl, ((w - tl.width) // 2, int(18 * s)))
        d = ImageDraw.Draw(card)
        fh = F(28 * s, "Bold")
        for txt, xx, an in (("कब", 40, "lm"), ("छुट्टी", 560, "mm"), ("घूमने के दिन", 900, "mm"), ("कहाँ", 1290, "lm"), ("ख़र्च", 1720, "rm")):
            d.text((int(xx * s), int(112 * s)), txt, font=fh, fill=PEACH, anchor=an)
        G[("ocard", st.W)] = card
    _paste(frame, _alpha(card, _e(dt / 0.4)), x0, y0)
    d = ImageDraw.Draw(frame)
    f, fb = F(38 * s, "Bold"), F(42 * s)
    tot_l = tot_d = 0
    for k, wk in enumerate(rows):
        a = b.get("rows_at", 0.6) + b.get("rows_gap", 0.55) * k
        if dt < a:
            continue
        u = _e((dt - a) / 0.8)
        y = y0 + int(140 * s) + k * rh
        d.text((x0 + int(40 * s), y + rh // 2), wk["range"], font=f, fill=WHITE, anchor="lm")
        d.text((x0 + int(560 * s), y + rh // 2), str(wk["leaves"]), font=fb, fill=HL, anchor="mm")
        bx0 = x0 + int(700 * s)
        unit = 42 * s
        bwid = wk["days"] * unit * u
        d.rounded_rectangle((bx0, y + int(28 * s), bx0 + max(int(10 * s), bwid), y + rh - int(28 * s)), radius=int(14 * s), fill=GREEN)
        lw = wk["leaves"] * unit * u
        if lw > 0:
            d.rounded_rectangle((bx0, y + int(28 * s), bx0 + lw, y + rh - int(28 * s)), radius=int(14 * s), fill=HL)
        d.text((bx0 + bwid + 14 * s, y + rh // 2), str(round(wk["days"] * u)), font=fb, fill=WHITE, anchor="lm")
        d.text((x0 + int(1290 * s), y + rh // 2), wk.get("trip", "—"), font=f, fill=WHITE, anchor="lm")
        d.text((x0 + int(1720 * s), y + rh // 2), ("₹" + _rs(wk["total"])) if wk.get("total") else "", font=fb, fill=GOLD, anchor="rm")
        tot_l += wk["leaves"] if u >= 1 else 0
        tot_d += wk["days"] if u >= 1 else 0
    a = b.get("sum_at", b.get("rows_at", 0.6) + b.get("rows_gap", 0.55) * len(rows) + 0.4)
    if dt >= a:
        y = y0 + int(136 * s) + len(rows) * rh
        d.line((x0 + int(40 * s), y, x0 + w - int(40 * s), y), fill=PEACH, width=max(2, int(3 * s)))
        u = _e((dt - a) / 1.0)
        txt = f"कुल: {round(sum(r['leaves'] for r in rows) * u)} छुट्टी = {round(sum(r['days'] for r in rows) * u)} दिन घूमना"
        im = _fit(txt, int(1500 * s), int(70 * s), fill=GOLD, stroke=INK2)
        z = 1 + 0.12 * max(0.0, 1 - (dt - a - 1.0) / 0.5) if dt - a > 1.0 else 1.0
        im = im.resize((int(im.width * z), int(im.height * z)), Image.BILINEAR)
        _paste(frame, im, int(x0 + (w - im.width) / 2), int(y + 14 * s))


class Planner:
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
        self.tag = _chip(ep.get("tag", "📅 छुट्टी प्लानर"), 0.62 * s, fill=INK2, fg=GOLD, size=40)
        rng = random.Random(11)
        self.conf = [(rng.uniform(0, W), rng.uniform(0, H), rng.uniform(40, 95) * s, rng.randrange(6), rng.uniform(0, 6.28),
                      rng.uniform(10, 40) * s, rng.uniform(4, 10)) for _ in range(110)]
        self.csp = _confetti_sprites(s)
        self.weeks = [b["wk"] for b in bl if b["kind"] == "week"]
        self.wk_months = {w["month"] for w in self.weeks}
        self.captions = []
        f = F(44 * s, "Bold")
        for a, bb, txt in ep.get("captions", []):
            self.captions.append((a, bb, self._cap(txt, f)))
        for b in bl:
            self._prep(b)

    def done_months(self, t):
        return {b["wk"]["month"] for b in self.blocks if b["kind"] == "week" and b["t1"] <= t + 0.01}

    def _cap(self, txt, f):
        s = self.s
        d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
        lines = _wrap(txt, f, int(640 * s))
        lh = int(60 * s)
        w = int(max(d0.textlength(x, font=f) for x in lines) + 56 * s)
        h = len(lines) * lh + int(24 * s)
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=int(14 * s), fill=INK2 + (226,))
        d.rounded_rectangle((0, h - int(8 * s), w - 1, h - 1), radius=int(4 * s), fill=GOLD + (255,))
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
                im = Image.blend(im, Image.new("RGB", im.size, (255, 214, 170)), 0.05)     # warm tint
            if fit:
                s = self.s
                bg = _cover(im, w, h, 0.5, 0.5).filter(ImageFilter.GaussianBlur(28))
                bg = Image.blend(bg, Image.new("RGB", bg.size, INK2), 0.35)
                bw, bh = int(820 * s), int(660 * s)
                k = min(bw / im.width, bh / im.height)
                sm = im.resize((int(im.width * k), int(im.height * k)), Image.LANCZOS)
                pad = int(12 * s)
                fr = Image.new("RGB", (sm.width + 2 * pad, sm.height + 2 * pad), (250, 246, 236))
                fr.paste(sm, (pad, pad))
                bg.paste(fr, (int(870 * s) - fr.width // 2, int(590 * s) - fr.height // 2))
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
        wk = b.get("wk")
        if wk and wk.get("route"):
            slot.append([b["t"] + wk["route"][0].get("at", 0) - 0.3, "route", None])
        for x in b.get("notes", []):
            slot.append([b["t"] + x.get("at", 0), "note", (x, _note_card(x.get("head", "जानकारी"), x["text"], s))])
        slot.sort(key=lambda z: z[0])
        for q, z in enumerate(slot):
            nxt = slot[q + 1][0] - 0.25 if q + 1 < len(slot) else b["t1"] - 0.3
            lim = (z[2][0].get("dur", 10.0) if z[1] == "note" else 40.0)
            z.append(min(nxt, z[0] + lim))
        b["_slot"] = slot
        k = b["kind"]
        if k == "week":
            b["_mc"] = _month_card(wk, s)
            b["_route"] = _route_strip(self, wk["route"]) if wk.get("route") else None
        if k == "hook":
            b["_t"] = [graphics.title_text(x, int(100 * s), fill=[WHITE, GOLD][q % 2], stroke=INK2, stroke_w=int(10 * s))
                       for q, x in enumerate(b.get("big_title", []))]
            b["_chips"] = [(x.get("at", 0), _chip(x["text"], 1.1 * s, fill=WHITE, fg=INK2)) for x in b.get("chips", [])]
            if b.get("tag"):
                b["_tag"] = self._big_tag(b["tag"]["text"], b["tag"].get("sub", ""))
        if k in ("rules", "tips"):
            b["_list"] = _list_rows(self, b.get("items", []))
            b["_ltitle"] = _fit(b.get("title", ""), int(1000 * s), int(66 * s), fill=GOLD, stroke=INK2)
        if k == "lost":
            b["_ltitle"] = _fit(b.get("title", ""), int(1500 * s), int(70 * s), fill=GOLD, stroke=INK2)
            b["_tiles"] = [(x.get("at", 0), _tile(x, s)) for x in b["tiles"]]
        if k == "end":
            b["_etitle"] = graphics.title_text(b.get("title", "वीडियो पसंद आया?"), int(84 * s))
            b["_btns"] = [graphics.icon_pill("👍", "लाइक", int(44 * s)),
                          graphics.icon_pill("🔔", "सब्सक्राइब", int(44 * s), fill=RED, fg=WHITE, outline=WHITE)]
            b["_eask"] = _fit(b.get("ask", ""), int(self.W * 0.5), int(48 * s), fill=PEACH) if b.get("ask") else None

    def _big_tag(self, text, sub):
        """A tear-off calendar sheet hanging on a string: big text + small line."""
        s = self.s
        f = F(110 * s)
        d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
        tw = int(d0.textlength(text, font=f))
        w, h = max(tw + int(120 * s), int(460 * s)), int(300 * s)
        im = Image.new("RGBA", (w + 40, h + int(170 * s)), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        cx = (w + 40) // 2
        d.line((cx, 0, cx, int(160 * s)), fill=(235, 235, 235, 255), width=int(5 * s))
        y0 = int(150 * s)
        d.rounded_rectangle((20, y0, 20 + w, y0 + h), radius=int(22 * s), fill=PAPER + (255,), outline=INK2 + (255,), width=int(4 * s))
        d.rounded_rectangle((20, y0, 20 + w, y0 + int(70 * s)), radius=int(22 * s), fill=RED + (255,))
        d.rectangle((20, y0 + int(46 * s), 20 + w, y0 + int(70 * s)), fill=RED + (255,))
        d.ellipse((cx - 14 * s, y0 + 14 * s, cx + 14 * s, y0 + 42 * s), fill=(120, 20, 26, 255))
        d.text((cx, y0 + int(160 * s)), text, font=f, fill=INK2, anchor="mm")
        if sub:
            d.text((cx, y0 + h - int(42 * s)), sub, font=F(40 * s, "Bold"), fill=RED, anchor="mm")
        return im

    def block_at(self, t):
        for k, b in enumerate(self.blocks):
            if b["t"] <= t < b["t1"]:
                return k
        return len(self.blocks) - 1

    def sections(self):
        return [(b["t"], b["t1"], b.get("mood", {"hook": "hook", "end": "end"}.get(b["kind"], "travel")))
                for b in self.blocks]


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
        g = np.clip((0.16 - ys) / 0.16, 0, 1) * 150 + np.clip((ys - 0.72) / 0.28, 0, 1) ** 1.3 * 150
        g = np.maximum(g, np.clip((0.38 - xs) / 0.38, 0, 1) * 80)
        G["shade"] = Image.fromarray(np.dstack([np.full((H, W, 3), (14, 8, 30), np.uint8), g.astype(np.uint8)]), "RGBA")
    frame.alpha_composite(G["shade"])
    if kind == "end":
        frame.alpha_composite(Image.new("RGBA", (W, H), INK2 + (int(228 * _e(dt / 0.5)),)))
        _confetti(frame, st, t, 0.9)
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
    _confetti(frame, st, t, {"hook": 1.0, "week": 0.45, "outro": 0.9, "lost": 0.3}.get(kind, 0.55))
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
        if b.get("_tag") is not None:
            at = b["tag"].get("at", 0)
            if dt >= at:
                tg = b["_tag"]
                sw = math.sin((dt - at) * 2.4) * 9 * math.exp(-(dt - at) * 0.25) + math.sin(t * 1.3) * 2
                im = tg.rotate(sw, resample=Image.BICUBIC, center=(tg.width // 2, 0))
                u = _e((dt - at) / 0.5)
                _paste(frame, _alpha(im, u), int(W * 0.76 - im.width / 2), int(-(1 - u) * 300 * s))
    elif kind in ("rules", "tips"):
        _list_card(frame, st, b, dt)
    elif kind == "lost":
        _lost(frame, st, b, dt)
    elif kind == "outro":
        _outro(frame, st, b, dt)
    elif kind == "week":
        RC = 2.3
        _panel(frame, st, b, t, dt, RC)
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
        _ticket(frame, st, b, t, 60 * s, 400 * s)
        if dt < RC:
            q = _e(dt / 0.3)
            out = _e((dt - RC + 0.55) / 0.55)
            frame.alpha_composite(Image.new("RGBA", (W, H), (14, 8, 30, int(150 * q * (1 - out)))))
            im = b["_mc"]
            p = ease_out_back(dt / 0.5)
            z = (0.6 + 0.4 * p) * (1 - 0.55 * out)
            im2 = im.resize((max(2, int(im.width * z)), max(2, int(im.height * z))), Image.BILINEAR)
            cx = W * 0.5 + (W * 0.82 - W * 0.5) * out
            cy = H * 0.48 + (H * 0.30 - H * 0.48) * out
            ang = -6 * out + 2 * math.sin(dt * 3)
            im2 = im2.rotate(ang, resample=Image.BICUBIC, expand=True)
            _paste(frame, _alpha(im2, q * (1 - out)), int(cx - im2.width / 2), int(cy - im2.height / 2))
    if kind in ("week", "lost", "tips", "outro", "rules"):
        _yearstrip(frame, st, b, t)
    frame.alpha_composite(st.logo, (int(30 * s), int(18 * s)))
    frame.alpha_composite(st.tag, (int(30 * s) + st.logo.width + int(14 * s), int(18 * s) + (st.logo.height - st.tag.height) // 2))
    for a, bb, im in st.captions:
        if a <= t < bb:
            cxp = W * 0.48 if kind == "week" else W * 0.5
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
    g = np.clip((0.70 - xs) / 0.70, 0, 1) * 220
    im.alpha_composite(Image.fromarray(np.dstack([np.full((H, W, 3), (18, 10, 40), np.uint8),
                                                  np.repeat(g, H, 0).astype(np.uint8)]), "RGBA"))
    # the finished calendar page of the showcase weekend, tilted on the right
    b = next(x for x in st.blocks if x["kind"] == "week" and x["wk"]["month"] == th.get("cal_month", 3))
    cal = _cal_img(st, b, 1e9)
    k = 640 / cal.height
    cal = cal.resize((int(cal.width * k), int(cal.height * k)), Image.LANCZOS).rotate(5, expand=True, resample=Image.BICUBIC)
    im.alpha_composite(cal, (W - cal.width - 18, 50))
    y = 30
    for q, li in enumerate(th["lines"]):
        x = _fit(li, 760, [88, 150, 76][q % 3], fill=[WHITE, GOLD, PEACH][q % 3], stroke=INK2)
        im.alpha_composite(x, (40, y))
        y += x.height - 6
    if th.get("chip"):
        c = _chip(th["chip"], 1.0, fill=RED, fg=WHITE, size=44)
        im.alpha_composite(c, (40, H - c.height - 30))
    lg = st.logo_src.resize((110, 110), Image.LANCZOS)
    im.alpha_composite(lg, (40 + (c.width + 20 if th.get("chip") else 0), H - 140))
    im.convert("RGB").save(out, quality=92)


# ------------------------------------------------------------------ timing
def resolve(ep):
    for idx, b in enumerate(ep["blocks"]):
        lt = b.get("_lt")
        if not lt:
            continue

        def at(x):
            return lt[min(x["line"], len(lt) - 1)] - b["t"] + x.get("off", 0)
        for key in ("shots", "notes", "chips", "items", "tiles"):
            for x in b.get(key, []):
                if isinstance(x, dict) and "line" in x:
                    x["at"] = at(x)
        if b.get("tag") and "line" in b["tag"]:
            b["tag"]["at"] = at(b["tag"])
        if "title_lines" in b:
            b["title_at"] = [at({"line": l_, "off": o_}) for l_, o_ in b["title_lines"]]
        for key in ("rows", "sum"):
            if f"{key}_line" in b:
                b[f"{key}_at"] = at({"line": b[f"{key}_line"], "off": b.get(f"{key}_off", 0)})
        wk = b.get("wk")
        if not wk:
            continue
        for key in ("route", "bill", "hol", "maybe", "leave"):
            for x in wk.get(key, []):
                if "line" in x:
                    x["at"] = at(x)
        for key in ("span", "total"):
            if f"{key}_line" in wk:
                wk[f"{key}_at"] = at({"line": wk[f"{key}_line"], "off": wk.get(f"{key}_off", 0)})
        if wk.get("ticket") and "line" in wk["ticket"]:
            wk["ticket"]["at"] = at(wk["ticket"])
        nb = ep["blocks"][idx + 1] if idx + 1 < len(ep["blocks"]) else None
        dur = (nb["t"] - b["t"]) if nb else 99.0
        for key in ("bill", "route"):
            xs = [x for x in wk.get(key, []) if "at" in x]
            lim = dur - (2.2 if key == "bill" else 3.0)
            if xs and max(x["at"] for x in xs) > lim:
                a0 = min(x["at"] for x in xs if x["at"] > lim - 6) if key == "bill" else xs[0]["at"]
                a0 = min(a0, lim - 1.0)
                mx = max(x["at"] for x in xs)
                for x in xs:
                    if x["at"] > a0:
                        x["at"] = a0 + (x["at"] - a0) * (lim - a0) / max(0.01, mx - a0)
        if wk.get("bill") and "total_at" in wk:
            wk["total_at"] = max(wk["total_at"], max(x.get("at", 0) for x in wk["bill"]) + 0.9)
            wk["total_at"] = min(wk["total_at"], dur - 1.0)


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
    st = Planner(ep, W, H, duration)
    G.update(st=st, W=W, H=H, fps=fps)
    print(f"duration {duration:.1f}s; blocks at " + ", ".join(f"{b['id']}={b['t']:.1f}" for b in st.blocks))
    if args.stills:
        for x in args.stills.split(","):
            Image.frombytes("RGB", (W, H), render_frame(int(float(x) * fps))).save(
                os.path.join(outdir, f"still_{float(x):06.1f}.png"))
        thumbnail(ep, st, os.path.join(outdir, "still_thumb.jpg"))
        print("stills ->", outdir)
        return
    music = score.score(duration, st.sections(), [], bpm=ep.get("bpm", 96), seed=ep.get("music_seed", 41))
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
