"""Year-recap countdown Shorts ("2026 में भारत ने क्या खोया, क्या पाया" series) — a look of its own.

    python -m engine.recap episodes/<name>.json [--preview] [--stills 0,5.5]

Look: dark navy "news countdown" with gold + tricolour accents. Top bar (logo + red "भाग N/15" tag), a scrolling
news ticker, a tricolour line, then the photo as an edge-to-edge band (whole photo, slides in with a flash), a giant
gold rank numeral slammed over the band's bottom edge, the title + calendar chip next to it, a rubber stamp
(✓ पाया green / खोया red / 2027 blue) slammed on the photo corner, a gold "lower-third" fact bar that wipes in,
and countdown dots (5 4 3 2 1). Hook = full-screen photo with a giant "2026" and a tabloid highlight title, all
visible on frame 0. End card = poster of the next part + like/share/subscribe + comment ask.

Segment keys: text, photo, rank, title, date, stamp, fact, focus_y (0..1, only if a tall photo is cropped);
hook: {big, lines, badge, badge_icon, pill, pill_icon, focus_x}; endcard: true.
Episode keys: series {part, of}, ticker, endcard {title, next, next_part, ask, ask2}, thumbnail {photo, big, lines, badge}.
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

from . import audio, graphics
from .story import PHOTOS, ROOT, Story, _alpha, _paste, ease_out_back, grade, smooth

NAVY = (9, 13, 36)
GOLD = (255, 198, 40)
RED = (226, 36, 48)
WHITE = (255, 255, 255)
SAFFRON, GREEN_T = (255, 153, 51), (19, 136, 8)
STAMP = {"पाया": (22, 168, 78), "खोया": (222, 38, 52)}
STAMP_OTHER = (60, 120, 255)

TOP_H, TICK_Y, TICK_H, BAND_Y = 172, 182, 54, 262      # at 1080 px width (scaled by s)


# ------------------------------------------------------------------ helpers
def _fit(text, maxw, size, minsize=40, fill=WHITE, stroke=(0, 0, 0)):
    while True:
        im = graphics.title_text(text, size, fill=fill, stroke=stroke)
        if im.width <= maxw or size <= minsize:
            return im
        size -= 4


def _cover(im, W, H, fx=0.5, fy=0.5):
    k = max(W / im.width, H / im.height)
    im = im.resize((max(W, int(im.width * k + 0.5)), max(H, int(im.height * k + 0.5))), Image.LANCZOS)
    x0 = int(min(max(fx * im.width - W / 2, 0), im.width - W))
    y0 = int(min(max(fy * im.height - H / 2, 0), im.height - H))
    return im.crop((x0, y0, x0 + W, y0 + H))


def _background(W, H):
    ys = np.linspace(0, 1, H)[:, None, None]
    top, bot = np.array(NAVY, np.float32), np.array((34, 14, 58), np.float32)
    rgb = np.repeat(top * (1 - ys) + bot * ys, W, axis=1)
    bg = Image.fromarray(rgb.astype(np.uint8)).convert("RGBA")
    glow = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(glow)
    rng = np.random.default_rng(7)
    for _ in range(14):
        x, y, r = rng.uniform(0, W), rng.uniform(0, H), rng.uniform(W * 0.04, W * 0.12)
        d.ellipse((x - r, y - r, x + r, y + r), fill=int(rng.uniform(18, 40)))
    glow = glow.filter(ImageFilter.GaussianBlur(W / 30))
    g = Image.new("RGBA", (W, H), GOLD + (255,))
    g.putalpha(glow)
    bg.alpha_composite(g)
    big = graphics.title_text("2026", int(W * 0.42), fill=(255, 255, 255), stroke=(255, 255, 255), stroke_w=0)
    big = big.rotate(90, expand=True, resample=Image.BICUBIC)
    big = _alpha(big, 0.05)
    bg.alpha_composite(big, (W - big.width + int(W * 0.06), int(H * 0.45)))
    return bg


def _tricolour(W, s):
    h = max(3, int(5 * s))
    im = Image.new("RGBA", (W, 3 * h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for k, c in enumerate((SAFFRON, WHITE, GREEN_T)):
        d.rectangle((0, k * h, W, (k + 1) * h - 1), fill=c + (255,))
    return im


def _tag(text, size, fill=RED, fg=WHITE):
    f = graphics.font(size)
    d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    l, t, r, b = d0.textbbox((0, 0), text, font=f, anchor="lm")
    padx, h = int(size * 0.55), int(size * 1.6)
    w = r - l + 2 * padx
    im = Image.new("RGBA", (w + 10, h + 14), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle((6, 10, w + 6, h + 10), fill=(0, 0, 0, 120))
    d.rectangle((2, 2, w + 2, h + 2), fill=fill + (255,), outline=WHITE + (255,), width=max(2, size // 14))
    d.text((2 + padx - l, 2 + h // 2), text, font=f, fill=fg, anchor="lm")
    return im


def _highlight(text, size, fill=GOLD, fg=(15, 12, 20)):
    """Tabloid title: dark text on a gold box."""
    f = graphics.font(size)
    d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    l, t, r, b = d0.textbbox((0, 0), text, font=f, anchor="ls")
    asc, desc = f.getmetrics()
    padx, pady = int(size * 0.28), int(size * 0.10)
    w, h = r - l + 2 * padx, asc + desc - int(size * 0.25) + 2 * pady
    im = Image.new("RGBA", (w + 20, h + 22), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle((14, 16, w + 14, h + 16), fill=(0, 0, 0, 140))
    d.rectangle((4, 4, w + 4, h + 4), fill=fill + (255,))
    d.text((4 + padx - l, 4 + pady + asc - int(size * 0.16)), text, font=f, fill=fg, anchor="ls")
    return im


def _stamp(word, D, seed=1):
    """Round rubber stamp: double ring, ★ 2026 ★, a big word, rough ink texture; rotated."""
    col = STAMP.get(word, STAMP_OTHER)
    S = D * 2
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    w1, w2 = int(S * 0.045), int(S * 0.016)
    d.ellipse((w1, w1, S - w1, S - w1), fill=(255, 255, 255, 235), outline=col + (255,), width=w1)
    m = int(S * 0.13)
    d.ellipse((m, m, S - m, S - m), outline=col + (255,), width=w2)
    small = graphics.font(int(S * 0.085))
    d.text((S / 2, S * 0.27), "• 2026 •", font=small, fill=col + (255,), anchor="mm")
    d.text((S / 2, S * 0.75), "• भारत •", font=small, fill=col + (255,), anchor="mm")
    size = int(S * 0.27)
    f = graphics.font(size)
    while d.textlength(word, font=f) > S * 0.66 and size > 20:
        size -= 4
        f = graphics.font(size)
    d.text((S / 2, S * 0.52), word, font=f, fill=col + (255,), anchor="mm")
    rng = np.random.default_rng(seed)
    a = np.asarray(im.getchannel("A"), np.float32)
    noise = rng.random((S // 4, S // 4))
    noise = np.asarray(Image.fromarray((noise * 255).astype(np.uint8)).resize((S, S), Image.BILINEAR), np.float32) / 255
    a = a * np.where(noise > 0.16, 1.0, 0.35)
    im.putalpha(Image.fromarray(a.astype(np.uint8)))
    im = im.rotate(-13, resample=Image.BICUBIC, expand=True)
    return im.resize((im.width // 2, im.height // 2), Image.LANCZOS)


def _numeral(n, size):
    im = graphics.title_text(str(n), size, fill=GOLD, stroke=(20, 10, 0), stroke_w=max(4, size // 22))
    lab = graphics.title_text("नंबर", int(size * 0.2), fill=WHITE)
    out = Image.new("RGBA", (max(im.width, lab.width), im.height + lab.height // 2), (0, 0, 0, 0))
    out.alpha_composite(lab, ((out.width - lab.width) // 2, 0))
    out.alpha_composite(im, ((out.width - im.width) // 2, lab.height // 2))
    return out


def _dot(label, D, state):
    """Countdown dot: done = gold, current = red (bigger), future = outline."""
    im = Image.new("RGBA", (D + 8, D + 8), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    if state == "done":
        d.ellipse((4, 4, D + 4, D + 4), fill=GOLD + (255,), outline=WHITE + (255,), width=3)
        fg = (20, 14, 0)
    elif state == "cur":
        d.ellipse((4, 4, D + 4, D + 4), fill=RED + (255,), outline=WHITE + (255,), width=5)
        fg = WHITE
    else:
        d.ellipse((4, 4, D + 4, D + 4), fill=(255, 255, 255, 30), outline=(255, 255, 255, 140), width=3)
        fg = (255, 255, 255, 160)
    d.text((4 + D / 2, 4 + D / 2), label, font=graphics.font(int(D * 0.5)), fill=fg, anchor="mm")
    return im


def _fact_bar(text, W, s):
    """Gold lower-third: '💡' block + text, square edges."""
    pill = graphics.icon_pill("💡", text, size=int(60 * s), fill=GOLD, outline=(255, 255, 255))
    if pill.width > W * 0.94:
        pill = pill.resize((int(W * 0.94), int(pill.height * W * 0.94 / pill.width)), Image.LANCZOS)
    return pill


# ------------------------------------------------------------------ timeline
class Recap(Story):
    def __init__(self, ep, W, H):
        super().__init__(ep, W, H)
        s = self.s
        self.base = _background(W, H)
        self.tri = _tricolour(W, s)
        ser = ep.get("series", {})
        self.part_tag = _tag(f"भाग {ser.get('part', 1)}/{ser.get('of', 15)}", int(44 * s))
        self.year_tag = graphics.title_text("2026 से 2027", int(34 * s), fill=GOLD)
        tick = ep.get("ticker") or "2026 में भारत ने क्या खोया, क्या पाया"
        tf = graphics.font(int(30 * s), weight="Bold")
        unit = f"   •   {tick}   •   भाग {ser.get('part', 1)}/{ser.get('of', 15)}   •   2027 के स्वागत में"
        d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
        uw = int(d0.textlength(unit, font=tf))
        strip = Image.new("RGBA", (uw * 3, int(TICK_H * s)), (0, 0, 0, 0))
        for k in range(3):
            ImageDraw.Draw(strip).text((k * uw, strip.height / 2), unit, font=tf, fill=WHITE, anchor="lm")
        self.tick_strip, self.tick_w = strip, uw
        self.tick_label = _tag("2026", int(30 * s), fill=RED)
        ranks = [sc["seg"]["rank"] for sc in self.scenes if sc["seg"].get("rank") is not None]
        self.ranks = sorted(ranks, reverse=True)
        rng = np.random.default_rng(11)
        self.sparks = [(rng.uniform(0, W), rng.uniform(0, H), rng.uniform(20, 70) * s, rng.uniform(2, 6) * s,
                        rng.uniform(0, 6.28)) for _ in range(46)]
        for k, sc in enumerate(self.scenes):
            seg = sc["seg"]
            for key in ("bg", "card"):
                sc.pop(key, None)
            sc.pop("title", None)
            if seg.get("hook"):
                hk = seg["hook"]
                im = grade(Image.open(os.path.join(PHOTOS, seg["photo"])).convert("RGB"))
                sc["full"] = _cover(im, int(W * 1.15), int(H * 1.15), hk.get("focus_x", 0.5), hk.get("focus_y", 0.5)).convert("RGBA")
                ys = np.linspace(0, 1, H)[:, None]
                g = np.clip((ys - 0.25) / 0.75, 0, 1) ** 1.1 * 225 + np.clip((0.2 - ys) / 0.2, 0, 1) * 150
                sc["shade"] = Image.fromarray(np.dstack([np.full((H, W, 3), (6, 8, 24), np.uint8),
                                                         np.repeat(g, W, 1).astype(np.uint8)]), "RGBA")
                sc["big"] = graphics.title_text(hk.get("big", "2026"), int(300 * s), fill=GOLD, stroke=(30, 12, 0),
                                                stroke_w=int(14 * s))
                lines = hk["lines"]
                sc["l1"] = _fit(lines[0], W * 0.92, int(100 * s))
                sc["l2"] = _highlight(lines[1], int(130 * s)) if len(lines) > 1 else None
                if hk.get("badge"):
                    b = graphics.icon_pill(hk.get("badge_icon", "🏆"), hk["badge"], size=int(62 * s), fill=RED,
                                           fg=WHITE, outline=WHITE)
                    sc["badge"] = b.rotate(5, resample=Image.BICUBIC, expand=True)
                if hk.get("pill"):
                    sc["pill"] = graphics.icon_pill(hk.get("pill_icon", "🎉"), hk["pill"], size=int(46 * s))
                continue
            if seg.get("endcard"):
                continue
            if seg.get("photo"):
                im = grade(Image.open(os.path.join(PHOTOS, seg["photo"])).convert("RGB"))
                bh = int(H * 0.38)
                sc["band"] = _cover(im, int(W * 1.06), int(bh * 1.06), seg.get("focus_x", 0.5), seg.get("focus_y", 0.5)).convert("RGBA")
                sc["band_h"] = bh
            if seg.get("rank") is not None:
                sc["num"] = _numeral(seg["rank"], int(300 * s))
            if seg.get("title"):
                sc["ttl"] = _fit(seg["title"], W * 0.62, int(96 * s), int(52 * s))
            if seg.get("date"):
                sc["date"] = graphics.icon_pill("🗓️", seg["date"], size=int(46 * s), outline=(255, 255, 255))
            if seg.get("stamp"):
                sc["stamp"] = _stamp(seg["stamp"], int(250 * s), seed=k)
            if seg.get("fact"):
                sc["fact"] = _fact_bar(seg["fact"], W, s)
            self.sfx.append((sc["t0"] + 0.55, "pop"))
        self._init_endcard2()

    def _init_endcard2(self):
        ec, s, W = self.ep["endcard"], self.s, self.W
        ser = self.ep.get("series", {})
        nxt = ec.get("next_part") or f"भाग {ser.get('part', 1) + 1}/{ser.get('of', 15)}"
        card_w = int(W * 0.86)
        head = _tag(f"🔜 {nxt} • जल्द आ रहा है".replace("🔜 ", ""), int(40 * s))
        body = _fit(ec["next"], card_w - int(60 * s), int(74 * s), int(44 * s), fill=GOLD)
        ch = head.height + body.height + int(60 * s)
        card = Image.new("RGBA", (card_w + 20, ch + 20), (0, 0, 0, 0))
        d = ImageDraw.Draw(card)
        d.rounded_rectangle((10, 18, card_w + 10, ch + 18), radius=int(26 * s), fill=(0, 0, 0, 120))
        d.rounded_rectangle((4, 4, card_w + 4, ch + 4), radius=int(26 * s), fill=(20, 24, 60, 255), outline=GOLD + (255,),
                            width=int(5 * s))
        card.alpha_composite(head, ((card_w - head.width) // 2 + 4, int(22 * s)))
        card.alpha_composite(body, ((card_w - body.width) // 2 + 4, head.height + int(30 * s)))
        self.ec2 = {
            "title": graphics.title_text(ec.get("title", "वीडियो पसंद आया?"), int(84 * s), fill=WHITE),
            "buttons": [graphics.icon_pill(e, t, size=int(50 * s)) for e, t in
                        [["👍", "लाइक"], ["🔁", "शेयर"], ["🔔", "सब्सक्राइब"]]],
            "next_head": graphics.title_text("अगला भाग", int(56 * s), fill=GOLD),
            "card": card,
            "ask": graphics.icon_pill("💬", ec.get("ask", "आपकी राय?"), size=int(46 * s), fill=GOLD, outline=WHITE),
            "ask2": graphics.title_text(ec.get("ask2", "कमेंट करके बताओ"), int(54 * s)),
        }


# ------------------------------------------------------------------ frames
G = {}


def _sparks(frame, st, t, W, H):
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for x, y, v, r, ph in st.sparks:
        yy = (y - v * t) % H
        xx = x + math.sin(t * 0.8 + ph) * 12
        a = int(120 + 110 * math.sin(t * 3 + ph))
        d.ellipse((xx - r, yy - r, xx + r, yy + r), fill=GOLD + (max(0, a),))
    frame.alpha_composite(layer)


def _topbar(frame, st, t, W, s):
    d = ImageDraw.Draw(frame)
    d.rectangle((0, 0, W, int(TOP_H * s)), fill=(5, 7, 22, 255))
    lg = st.logo
    frame.alpha_composite(lg, (int(24 * s), int((TOP_H * s - lg.height) / 2)))
    pt = st.part_tag
    frame.alpha_composite(pt, (W - pt.width - int(24 * s), int(30 * s)))
    yt = st.year_tag
    frame.alpha_composite(yt, (W - yt.width - int(30 * s) - (pt.width - yt.width) // 2 + (pt.width - yt.width) // 2,
                               int(30 * s) + pt.height))
    # ticker
    ty = int(TICK_Y * s)
    d.rectangle((0, ty, W, ty + int(TICK_H * s)), fill=(150, 18, 30, 255))
    off = int(t * 110 * s) % st.tick_w
    strip = st.tick_strip.crop((off, 0, off + W, st.tick_strip.height))
    frame.alpha_composite(strip, (0, ty))
    tl = st.tick_label
    d.rectangle((0, ty, tl.width + int(6 * s), ty + int(TICK_H * s)), fill=RED + (255,))
    frame.alpha_composite(tl, (int(2 * s), ty + (int(TICK_H * s) - tl.height) // 2 + int(4 * s)))
    frame.alpha_composite(st.tri, (0, ty + int(TICK_H * s)))


def _band_img(sc, t):
    b = sc["band"]
    W = int(b.width / 1.06 + 0.5)
    bh = sc["band_h"]
    u = (t - sc["t0"]) / max(1.0, sc["t1"] - sc["t0"])
    z = 1.06 - 0.06 * u
    cw, ch = int(W * z), int(bh * z)
    x0, y0 = (b.width - cw) // 2, (b.height - ch) // 2
    return b.crop((x0, y0, x0 + cw, y0 + ch)).resize((W, bh), Image.BILINEAR)


def render_frame(i):
    st, W, H, fps = G["st"], G["W"], G["H"], G["fps"]
    s = st.s
    t = i / fps
    k = st.scene_at(t)
    sc = st.scenes[k]
    seg = sc["seg"]
    dt = t - sc["t0"]
    frame = st.base.copy()
    _sparks(frame, st, t, W, H)

    if "full" in sc:
        f = sc["full"]
        z = 1.0 + 0.15 * (1 - min(1, dt / 2.4)) ** 2
        cw, ch = int(W * z), int(H * z)
        x0, y0 = (f.width - cw) // 2, (f.height - ch) // 2
        frame.alpha_composite(f.crop((x0, y0, x0 + cw, y0 + ch)).resize((W, H), Image.BILINEAR))
        frame.alpha_composite(sc["shade"])
        _topbar(frame, st, t, W, s)
        if "pill" in sc:
            p = sc["pill"]
            _paste(frame, p, (W - p.width) // 2, int(H * 0.165))
        punch = 1.0 + 0.12 * (1 - smooth(dt / 0.35))
        big = sc["big"]
        b2 = big.resize((int(big.width * punch), int(big.height * punch)), Image.BILINEAR) if punch > 1 else big
        _paste(frame, b2, (W - b2.width) // 2, int(H * 0.40 - b2.height / 2))
        y = H * 0.40 + big.height / 2 - 10 * s
        _paste(frame, sc["l1"], (W - sc["l1"].width) // 2, int(y))
        y += sc["l1"].height - 6 * s
        if sc["l2"] is not None:
            _paste(frame, sc["l2"], (W - sc["l2"].width) // 2, int(y))
            y += sc["l2"].height
        if "badge" in sc:
            bd = sc["badge"]
            wob = 1.0 + 0.05 * math.sin(dt * 7)
            img = bd.resize((int(bd.width * wob), int(bd.height * wob)), Image.BILINEAR)
            _paste(frame, img, (W - img.width) // 2, int(y + 30 * s))
        return frame.convert("RGB").tobytes()

    if seg.get("endcard"):
        _endcard(st, frame, dt, W, H)
        return frame.convert("RGB").tobytes()

    by = int(BAND_Y * s)
    # photo band: slides in from the right while the previous band slides out left
    shake = 0
    if "stamp" in sc and 0.55 < dt < 0.75:
        shake = int(10 * s * math.sin(dt * 90))
    if "band" in sc:
        p = smooth(dt / 0.32)
        if k > 0 and "band" in st.scenes[k - 1] and p < 1:
            prev = st.scenes[k - 1]
            _paste(frame, _band_img(prev, t), int(-W * p), by)
        img = _band_img(sc, t)
        _paste(frame, img, int(W * (1 - p)) + shake, by + shake)
        bb = by + sc["band_h"]
        d = ImageDraw.Draw(frame)
        d.rectangle((0, by - int(4 * s), W, by), fill=GOLD + (255,))
        d.rectangle((0, bb, W, bb + int(5 * s)), fill=GOLD + (255,))
    else:
        bb = by + int(W * 0.56)
    _topbar(frame, st, t, W, s)

    # stamp on the photo's bottom-right corner
    if "stamp" in sc:
        stp = sc["stamp"]
        if dt > 0.55:
            q = min(1, (dt - 0.55) / 0.18)
            sz = 1.0 + 0.9 * (1 - q) ** 2
            img = stp.resize((int(stp.width * sz), int(stp.height * sz)), Image.BILINEAR)
            img = _alpha(img, 0.4 + 0.55 * q)
            _paste(frame, img, int(W - 40 * s - stp.width / 2 - img.width / 2), int(bb - 30 * s - img.height / 2))

    # giant rank numeral (slams in), title + date to its right
    nx = int(28 * s)
    if "num" in sc:
        n = sc["num"]
        q = smooth(dt / 0.25)
        sz = 1.0 + 0.8 * (1 - q)
        img = n.resize((int(n.width * sz), int(n.height * sz)), Image.BILINEAR)
        img = _alpha(img, q)
        _paste(frame, img, int(nx + n.width / 2 - img.width / 2), int(bb - 70 * s + n.height / 2 - img.height / 2))
        tx = nx + n.width + int(16 * s)
    else:
        tx = int(40 * s)
    if "ttl" in sc:
        tt = sc["ttl"]
        q = smooth((dt - 0.1) / 0.3)
        x = tx + int((1 - q) * 80 * s)
        _paste(frame, _alpha(tt, q), x, int(bb + 60 * s))
        if "date" in sc:
            dd = sc["date"]
            q2 = smooth((dt - 0.3) / 0.3)
            _paste(frame, _alpha(dd, q2), tx + int((1 - q2) * 80 * s), int(bb + 60 * s + tt.height + 6 * s))

    # fact lower-third wipes in from the left
    if "fact" in sc:
        fb = sc["fact"]
        q = smooth((dt - 1.0) / 0.4)
        if q > 0:
            wv = max(1, int(fb.width * q))
            _paste(frame, fb.crop((0, 0, wv, fb.height)), int((W - fb.width) / 2), int(bb + 345 * s))

    # countdown dots
    if seg.get("rank") is not None and st.ranks:
        D = int(84 * s)
        gapx = int(22 * s)
        n = len(st.ranks)
        x = (W - (n * D + (n - 1) * gapx)) / 2
        y = bb + 500 * s
        for r in st.ranks:
            state = "cur" if r == seg["rank"] else ("done" if r > seg["rank"] else "todo")
            key = ("dot", r, state, D)
            if key not in G:
                G[key] = _dot(str(r), D if state != "cur" else int(D * 1.25), state)
            im = G[key]
            if state == "cur":
                pul = 1.0 + 0.07 * math.sin(dt * 6)
                im = im.resize((int(im.width * pul), int(im.height * pul)), Image.BILINEAR)
            _paste(frame, im, int(x + D / 2 - im.width / 2), int(y + D / 2 - im.height / 2))
            x += D + gapx

    # white flash on the cut
    if k > 0 and dt < 0.16:
        frame.alpha_composite(Image.new("RGBA", (W, H), (255, 255, 255, int(150 * (1 - dt / 0.16)))))
    return frame.convert("RGB").tobytes()


def _endcard(st, frame, dt, W, H):
    ec, s = st.ec2, st.s
    _topbar(frame, st, st.scenes[-1]["t0"] + dt, W, s)
    sz = int(W * 0.30)
    if ("logo_big", sz) not in G:
        G[("logo_big", sz)] = st.logo_src.resize((sz, sz), Image.LANCZOS)
    from .story import _pop
    _pop(frame, G[("logo_big", sz)], W / 2, H * 0.22, dt, 0.5)
    _pop(frame, ec["title"], W / 2, H * 0.335, dt - 0.25)
    bs = ec["buttons"]
    total = sum(b.width for b in bs) + 2 * 10 * s
    x = (W - total) / 2
    for j, b in enumerate(bs):
        pul = 1.0 + 0.05 * math.sin((dt - 0.6 - 0.2 * j) * 6) if dt > 1.2 else 1.0
        img = b if pul == 1.0 else b.resize((int(b.width * pul), int(b.height * pul)), Image.BILINEAR)
        _pop(frame, img, x + b.width / 2, H * 0.41, dt - 0.45 - 0.12 * j)
        x += b.width + 10 * s
    _pop(frame, ec["next_head"], W / 2, H * 0.495, dt - 0.8)
    pul = 1.0 + 0.03 * math.sin((dt - 1.4) * 5) if dt > 1.4 else 1.0
    c = ec["card"]
    img = c if pul == 1.0 else c.resize((int(c.width * pul), int(c.height * pul)), Image.BILINEAR)
    _pop(frame, img, W / 2, H * 0.495 + 40 * s + c.height / 2, dt - 0.95)
    _pop(frame, ec["ask"], W / 2, H * 0.73, dt - 1.3)
    _pop(frame, ec["ask2"], W / 2, H * 0.79, dt - 1.5)


# ------------------------------------------------------------------ thumbnail
def thumbnail(ep, st, out):
    W, H = 1080, 1920
    th = ep["thumbnail"]
    im = grade(Image.open(os.path.join(PHOTOS, th["photo"])).convert("RGB"))
    frame = _cover(im, W, H, th.get("focus_x", 0.5), th.get("focus_y", 0.5)).convert("RGBA")
    ys = np.linspace(0, 1, H)[:, None]
    g = np.clip((ys - 0.2) / 0.8, 0, 1) ** 1.0 * 215 + np.clip((0.25 - ys) / 0.25, 0, 1) * 170
    frame.alpha_composite(Image.fromarray(np.dstack([np.full((H, W, 3), (6, 8, 24), np.uint8),
                                                     np.repeat(g, W, 1).astype(np.uint8)]), "RGBA"))
    ser = ep.get("series", {})
    tag = _tag(f"भाग {ser.get('part', 1)}/{ser.get('of', 15)}", 64)
    frame.alpha_composite(tag, (W - tag.width - 40, 60))
    big = graphics.title_text(th.get("big", "2026"), 360, fill=GOLD, stroke=(30, 12, 0), stroke_w=16)
    frame.alpha_composite(big, ((W - big.width) // 2, int(H * 0.30)))
    y = int(H * 0.30) + big.height - 20
    lines = th["lines"]
    l1 = _fit(lines[0], W * 0.92, 120)
    frame.alpha_composite(l1, ((W - l1.width) // 2, y))
    y += l1.height
    if len(lines) > 1:
        l2 = _highlight(lines[1], 150)
        frame.alpha_composite(l2, ((W - l2.width) // 2, y))
        y += l2.height + 30
    if th.get("badge"):
        b = graphics.icon_pill(th.get("badge_icon", "🏆"), th["badge"], size=72, fill=RED, fg=WHITE, outline=WHITE)
        b = b.rotate(5, resample=Image.BICUBIC, expand=True)
        frame.alpha_composite(b, ((W - b.width) // 2, y))
    lg = st.logo_src.resize((200, 200), Image.LANCZOS)
    frame.alpha_composite(lg, (36, 40))
    frame.alpha_composite(_tricolour(W, 1.6), (0, H - 24))
    frame.convert("RGB").save(out, quality=92)


def _ts(x):
    h, m = int(x // 3600), int(x % 3600 // 60)
    return f"{h:02d}:{m:02d}:{x % 60:06.3f}".replace(".", ",")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("episode")
    ap.add_argument("--preview", action="store_true")
    ap.add_argument("--stills", type=str, default=None)
    ap.add_argument("--workers", type=int, default=max(1, os.cpu_count() or 1))
    args = ap.parse_args()
    ep = json.load(open(args.episode, encoding="utf-8"))
    name = os.path.splitext(os.path.basename(args.episode))[0]
    W, H = ep.get("size", [1080, 1920])
    fps = ep.get("fps", 30)
    if args.preview:
        W, H, fps = W // 2, H // 2, 15
    outdir = os.path.join(ROOT, "output", name)
    os.makedirs(outdir, exist_ok=True)
    t0 = time.time()
    st = Recap(ep, W, H)
    G.update(st=st, W=W, H=H, fps=fps)
    print(f"duration {st.duration:.1f}s, scenes at " + ", ".join(f"{sc['t0']:.1f}" for sc in st.scenes))
    if args.stills:
        for x in args.stills.split(","):
            Image.frombytes("RGB", (W, H), render_frame(int(float(x) * fps))).save(
                os.path.join(outdir, f"still_{float(x):05.1f}.png"))
        if not args.preview:
            thumbnail(ep, st, os.path.join(outdir, "still_thumb.png"))
        print("stills ->", outdir)
        return
    clips = [(tt, audio.read_wav(p)) for tt, p in st.voice]
    lib = {"whoosh": audio.whoosh(), "pop": audio.pop()}
    music = audio.music_bed(st.duration, bpm=ep.get("bpm", 112), seed=ep.get("music_seed", 2))
    wav = audio.mix(st.duration, clips, [(tt, lib[k]) for tt, k in st.sfx], music, ep.get("music_gain_db", -21),
                    os.path.join(outdir, "mix.wav"), ep.get("voice_fx", audio.VOICE_FX))
    n = int(st.duration * fps)
    out = os.path.join(outdir, f"{name}{'_preview' if args.preview else ''}.mp4")
    ff = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                           "-r", str(fps), "-i", "-", "-i", wav, "-c:v", "libx264", "-preset",
                           "veryfast" if args.preview else "medium", "-crf", "26" if args.preview else "17",
                           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-shortest",
                           "-movflags", "+faststart", out], stdin=subprocess.PIPE)
    with mp.get_context("fork").Pool(args.workers) as pool:
        for k, buf in enumerate(pool.imap(render_frame, range(n), chunksize=4)):
            ff.stdin.write(buf)
            if k % (fps * 10) == 0:
                print(f"  {k}/{n} frames ({time.time() - t0:.0f}s)", flush=True)
    ff.stdin.close()
    ff.wait()
    if not args.preview:
        thumbnail(ep, st, os.path.join(outdir, f"{name}_thumbnail.jpg"))
    with open(os.path.join(outdir, "captions.srt"), "w", encoding="utf-8") as f:
        for k, (a, b, txt) in enumerate(st.captions, 1):
            f.write(f"{k}\n{_ts(a)} --> {_ts(b)}\n{txt}\n\n")
    creds = json.load(open(os.path.join(PHOTOS, "credits.json"), encoding="utf-8"))
    used = {sc["seg"].get("photo") for sc in st.scenes} | {ep["thumbnail"].get("photo")}
    lines = ["फ़ोटो क्रेडिट (Wikimedia Commons):"]
    seen = set()
    for f_, c in creds.items():
        if f_ in used and c["page"] not in seen:
            seen.add(c["page"])
            lines.append(f"- {c['title'][5:]} — {c['artist']} — {c['license']} — {c['page']}")
    lines += ["", "आवाज़: AI (Google Gemini TTS)."]
    open(os.path.join(outdir, "credits.txt"), "w", encoding="utf-8").write("\n".join(lines))
    print(f"done in {time.time() - t0:.0f}s -> {out}")


if __name__ == "__main__":
    main()
