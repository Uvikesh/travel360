"""Cinematic "viral" Shorts renderer (series 2026: रुलाया भी, झुमाया भी).

    python -m engine.cine episodes/<name>.json [--preview] [--stills 0,5.5]

Every scene is a FULL-SCREEN photo (cover crop, focus per photo) with a strong Ken Burns move and a punch-zoom on
every cut; several photos per line are cut on the beat. On top: logo + red "भाग N/15" tag, a 12-month timeline with a
glowing dot, a giant month name that slams in, a ✅ पाया / 💔 खोया tag, an optional big count-up number, and big
word-by-word karaoke captions (current word yellow + bigger). Sad lines turn the photo black & white, fade through
black and the score drops to piano. Music = engine.score (follows the edit: impacts + risers on cuts).

Segment keys: text, photos [{"f", "fx", "fy"}] or names, month (0-11), verdict, counter {to, suffix, at},
mood (hype|sad), hook {big, lines, badge}, endcard.
"""
import argparse
import json
import math
import multiprocessing as mp
import os
import re
import subprocess
import time

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from . import audio, graphics, score
from .recap import RED, GOLD, WHITE, _cover, _fit, _highlight, _tag, _tricolour
from .story import PHOTOS, ROOT, Story, _alpha, _paste, _pop, grade, smooth

MONTHS = ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"]
VERDICT = {"पाया": ("✅", (22, 160, 70)), "खोया": ("💔", (40, 40, 48)), "2027": ("⏳", (40, 90, 230))}


def _photos(seg):
    out = []
    for p in seg.get("photos") or ([seg["photo"]] if seg.get("photo") else []):
        out.append(p if isinstance(p, dict) else {"f": p})
    return out


def _chunks(words, maxw=3):
    """Group words into caption chunks of <= maxw words, breaking after punctuation."""
    out, cur = [], []
    for k, w in enumerate(words):
        cur.append(k)
        if len(cur) >= maxw or re.search(r"[,!?।…]$", w["w"]):
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def _snap_to_pauses(words, wav):
    """Move word times so that words after punctuation start right after a real pause in the audio."""
    x = audio.read_wav(wav)
    hop = int(0.01 * audio.SR)
    e = np.sqrt(np.convolve(x ** 2, np.ones(hop) / hop, mode="same")[::hop])
    quiet = e < max(1e-4, np.percentile(e, 90) * 0.06)
    ends = [k * 0.01 for k in range(1, len(quiet)) if quiet[k - 1] and not quiet[k]]   # speech (re)starts
    out = [dict(w) for w in words]
    for k in range(1, len(out)):
        if re.search(r"[,!?।…]$", out[k - 1]["w"]) and ends:
            near = min(ends, key=lambda s: abs(s - out[k]["t"]))
            if abs(near - out[k]["t"]) < 0.45:
                shift = near - out[k]["t"]
                for j in range(k, len(out)):
                    out[j]["t"] += shift * (1 - (j - k) / max(1, len(out) - k))
    return out


class Cine(Story):
    def __init__(self, ep, W, H):
        super().__init__(ep, W, H)
        s = self.s
        from . import gemini_tts
        pre = gemini_tts.narrate(ep)
        ser = ep.get("series", {})
        self.part_tag = _tag(f"भाग {ser.get('part', 1)}/{ser.get('of', 15)}", int(42 * s))
        self.logo_sm = self.logo_src.resize((int(118 * s), int(118 * s)), Image.LANCZOS)
        rows = []
        for k, sc in enumerate(self.scenes):
            seg = sc["seg"]
            for key in ("bg", "card", "title", "cost", "fact", "time", "hook", "full", "shade", "badge", "hook_pill"):
                sc.pop(key, None)
            ph = _photos(seg)
            n = max(1, len(ph))
            span = (sc["t1"] - sc["t0"]) / n
            shots = []
            for j, p in enumerate(ph):
                im = grade(Image.open(os.path.join(PHOTOS, p["f"])).convert("RGB"))
                im = ImageEnhance.Contrast(im).enhance(1.08)
                big = _cover(im, int(W * 1.16), int(H * 1.16), p.get("fx", 0.5), p.get("fy", 0.5)).convert("RGBA")
                if seg.get("mood") == "sad":
                    g = ImageEnhance.Color(big).enhance(0.0)
                    big = ImageEnhance.Brightness(g).enhance(0.78)
                elif seg.get("mood") == "tense":
                    g = ImageEnhance.Color(big).enhance(0.3)
                    big = ImageEnhance.Brightness(g).enhance(0.8)
                shots.append({"im": big, "t0": sc["t0"] + j * span, "dir": (j + k) % 4})
            sc["shots"] = shots
            # captions
            wav, dur, words = pre[k]
            words = _snap_to_pauses(words, wav) if words else []
            ch = []
            for idx in _chunks(words):
                ws = [words[i] for i in idx]
                ch.append({"t0": sc["t0"] + ws[0]["t"], "t1": sc["t0"] + ws[-1]["t"] + ws[-1]["d"], "words": ws})
            for a, b in zip(ch, ch[1:]):
                a["t1"] = b["t0"]
            if ch:
                ch[-1]["t1"] = sc["t1"]
            sc["chunks"] = ch
            if seg.get("month") is not None:
                sc["month"] = graphics.title_text(MONTHS[seg["month"]], int(150 * s), fill=WHITE, stroke_w=int(12 * s))
                sc["year"] = graphics.title_text("2026", int(54 * s), fill=GOLD, stroke_w=int(6 * s))
            if seg.get("verdict"):
                ic, col = VERDICT.get(seg["verdict"], ("⭐", (40, 90, 230)))
                v = graphics.icon_pill(ic, seg["verdict"], size=int(60 * s), fill=col, fg=WHITE, outline=WHITE)
                sc["verdict"] = v.rotate(-6, resample=Image.BICUBIC, expand=True)
            if seg.get("name"):
                sc["name"] = _player_card(seg["name"], W, s)
            if seg.get("hook"):
                hk = seg["hook"]
                sc["hbig"] = graphics.title_text(hk.get("big", "2026"), int(330 * s), fill=GOLD, stroke=(30, 12, 0),
                                                 stroke_w=int(16 * s))
                sc["hl1"] = _fit(hk["lines"][0], W * 0.92, int(120 * s))
                sc["hl2"] = _highlight(hk["lines"][1], int(130 * s)) if len(hk["lines"]) > 1 else None
                if hk.get("badge"):
                    b = graphics.icon_pill(hk.get("badge_icon", "⏱️"), hk["badge"], size=int(58 * s), fill=RED,
                                           fg=WHITE, outline=WHITE)
                    sc["hbadge"] = b.rotate(4, resample=Image.BICUBIC, expand=True)
            rows.append((sc["t0"], seg.get("mood", "hook" if seg.get("hook") else ("end" if seg.get("endcard") else "hype"))))
        self.sections = [(t0, (rows[i + 1][0] if i + 1 < len(rows) else self.duration + 1), m) for i, (t0, m) in enumerate(rows)]
        self.cuts = [sh["t0"] for sc in self.scenes for sh in sc["shots"]][1:]
        self.sfx = [x for x in self.sfx if x[1] != "whoosh"]
        self.months = [sc["seg"].get("month") for sc in self.scenes]
        self._init_end()

    def _init_end(self):
        ec, s, W = self.ep["endcard"], self.s, self.W
        ser = self.ep.get("series", {})
        nxt = ec.get("next_part") or f"भाग {ser.get('part', 1) + 1}/{ser.get('of', 15)}"
        card_w = int(W * 0.88)
        head = _tag(f"अगला: {nxt}", int(44 * s))
        body = _fit(ec["next"], card_w - int(60 * s), int(78 * s), int(44 * s), fill=GOLD)
        chh = head.height + body.height + int(64 * s)
        card = Image.new("RGBA", (card_w + 20, chh + 20), (0, 0, 0, 0))
        d = ImageDraw.Draw(card)
        d.rounded_rectangle((10, 18, card_w + 10, chh + 18), radius=int(28 * s), fill=(0, 0, 0, 140))
        d.rounded_rectangle((4, 4, card_w + 4, chh + 4), radius=int(28 * s), fill=(12, 12, 28, 235),
                            outline=GOLD + (255,), width=int(6 * s))
        card.alpha_composite(head, ((card_w - head.width) // 2 + 4, int(24 * s)))
        card.alpha_composite(body, ((card_w - body.width) // 2 + 4, head.height + int(34 * s)))
        self.end = {
            "title": graphics.title_text(ec.get("title", "वीडियो पसंद आया?"), int(86 * s)),
            "buttons": [graphics.icon_pill(e, t, size=int(52 * s)) for e, t in
                        [["👍", "लाइक"], ["🔁", "शेयर"], ["🔔", "सब्सक्राइब"]]],
            "card": card,
            "ask": graphics.icon_pill("💬", ec.get("ask", "आपकी राय?"), size=int(48 * s), fill=GOLD, outline=WHITE),
        }


G = {}


def _caption(st, sc, t):
    for ci, c in enumerate(sc["chunks"]):
        if c["t0"] <= t < c["t1"]:
            break
    else:
        return None, 0
    cur = 0
    for j, w in enumerate(c["words"]):
        if sc["t0"] + w["t"] <= t:
            cur = j
    key = ("cap", id(sc), ci, cur)
    if key not in G:
        s = st.s
        f = graphics.font(int(86 * s))
        fb = graphics.font(int(98 * s))
        d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
        parts = []
        for j, w in enumerate(c["words"]):
            ff = fb if j == cur else f
            l, tp, r, b = d0.textbbox((0, 0), w["w"], font=ff, anchor="ls", stroke_width=int(9 * s))
            parts.append((w["w"], ff, r - l, l, j == cur))
        gap = int(24 * s)
        total = sum(p[2] for p in parts) + gap * (len(parts) - 1)
        scale = min(1.0, st.W * 0.9 / total)
        Hh = int(170 * s)
        im = Image.new("RGBA", (total + 40, Hh), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        x = 20
        for w, ff, wd, l, on in parts:
            d.text((x - l, int(Hh * 0.68) + 6), w, font=ff, fill=(0, 0, 0, 150), anchor="ls",
                   stroke_width=int(9 * s), stroke_fill=(0, 0, 0, 150))
            d.text((x - l, int(Hh * 0.68)), w, font=ff, fill=GOLD if on else WHITE, anchor="ls",
                   stroke_width=int(9 * s), stroke_fill=(0, 0, 0))
            x += wd + gap
        if scale < 1:
            im = im.resize((int(im.width * scale), int(im.height * scale)), Image.LANCZOS)
        G[key] = im
    return G[key], t - c["t0"]


def _player_card(nm, W, s):
    """Broadcast player card (no photo needed): emoji badge, role, big name, stat chips."""
    cw = int(W * 0.84)
    ef = graphics.ImageFont.truetype(graphics.EMOJI_FONT, 109)
    e = Image.new("RGBA", (160, 160), (0, 0, 0, 0))
    ImageDraw.Draw(e).text((80, 80), nm.get("icon", "🏏"), font=ef, embedded_color=True, anchor="mm")
    e = e.crop(e.getbbox()).resize((int(120 * s), int(120 * s)), Image.LANCZOS)
    role = _tag(nm.get("role", "हीरो"), int(36 * s))
    name = _fit(nm["n"], cw - int(60 * s), int(104 * s), int(60 * s), fill=WHITE)
    chips = [graphics.label_pill(x, size=int(46 * s), fill=GOLD) for x in nm.get("stats", [])]
    rowh = max([c.height for c in chips] or [0])
    ch = int(30 * s) + e.height + role.height + name.height + rowh + int(60 * s)
    card = Image.new("RGBA", (cw + 24, ch + 24), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle((12, 22, cw + 12, ch + 22), radius=int(34 * s), fill=(0, 0, 0, 140))
    d.rounded_rectangle((4, 4, cw + 4, ch + 4), radius=int(34 * s), fill=(14, 22, 60, 238), outline=GOLD + (255,),
                        width=int(6 * s))
    d.rectangle((4 + int(34 * s), 4, cw + 4 - int(34 * s), 4 + int(10 * s)), fill=(255, 153, 51, 255))
    y = int(30 * s)
    card.alpha_composite(e, ((cw - e.width) // 2 + 4, y)); y += e.height + int(6 * s)
    card.alpha_composite(role, ((cw - role.width) // 2 + 4, y)); y += role.height
    card.alpha_composite(name, ((cw - name.width) // 2 + 4, y)); y += name.height
    tw = sum(c.width for c in chips) + int(14 * s) * max(0, len(chips) - 1)
    x = (cw - tw) // 2 + 4
    for c in chips:
        card.alpha_composite(c, (x, y)); x += c.width + int(14 * s)
    return card


def _scorebar(frame, st, t, k, W, s):
    """Broadcast-style score bug: team | runs/wkts (counts up) | overs / target."""
    sc = st.scenes[k]
    sb = sc["seg"].get("score")
    if not sb:
        return
    prev = next((x["seg"]["score"] for x in reversed(st.scenes[:k]) if x["seg"].get("score")), None)
    r0 = prev["r"] if prev and prev["team"] == sb["team"] else 0
    q = smooth((t - sc["t0"] - 0.3) / 1.4)
    runs = int(round(r0 + (sb["r"] - r0) * q))
    key = ("sb", k, runs)
    if key not in G:
        h = int(96 * s)
        team = graphics.label_pill(sb["team"], size=int(44 * s), fill=(20, 60, 160) if sb["team"] == "भारत" else (20, 20, 24),
                                   fg=WHITE)
        sc_txt = graphics.title_text(f"{runs}/{sb['w']}", int(66 * s), fill=GOLD, stroke_w=int(5 * s))
        ov = graphics.label_pill(f"{sb['o']} ओवर" if sb.get("o") else sb.get("note", ""), size=int(38 * s), fill=WHITE)
        w = team.width + sc_txt.width + ov.width + int(50 * s)
        im = Image.new("RGBA", (w + 16, h + 16), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((6, 12, w + 6, h + 12), radius=h // 2, fill=(0, 0, 0, 120))
        d.rounded_rectangle((2, 2, w + 2, h + 2), radius=h // 2, fill=(10, 12, 30, 235), outline=GOLD + (255,), width=int(4 * s))
        x = int(12 * s)
        for part in (team, sc_txt, ov):
            im.alpha_composite(part, (x, 2 + (h - part.height) // 2 + (int(4 * s) if part is sc_txt else 0)))
            x += part.width + int(12 * s)
        G[key] = im
    im = G[key]
    _paste(frame, im, (W - im.width) // 2, int(150 * s))


def _timeline(frame, st, t, k, W, s):
    m = st.months[k]
    if m is None:
        return
    prev = next((x for x in reversed(st.months[:k]) if x is not None), m)
    pos = prev + (m - prev) * smooth((t - st.scenes[k]["t0"]) / 0.6)
    x0, x1, y = int(60 * s), W - int(60 * s), int(186 * s)
    d = ImageDraw.Draw(frame)
    d.rounded_rectangle((x0, y - int(5 * s), x1, y + int(5 * s)), radius=int(5 * s), fill=(255, 255, 255, 90))
    xp = x0 + (x1 - x0) * pos / 11
    d.rounded_rectangle((x0, y - int(5 * s), xp, y + int(5 * s)), radius=int(5 * s), fill=GOLD + (255,))
    for i in range(12):
        xi = x0 + (x1 - x0) * i / 11
        r = int(7 * s)
        d.ellipse((xi - r, y - r, xi + r, y + r), fill=(GOLD if i <= pos + 0.01 else (200, 200, 210)) + (255,))
    R = int(17 * s)
    glow = Image.new("RGBA", (R * 6, R * 6), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((R, R, R * 5, R * 5), fill=GOLD + (120,))
    glow = glow.filter(ImageFilter.GaussianBlur(R / 1.5))
    frame.alpha_composite(glow, (int(xp - R * 3), int(y - R * 3)))
    d = ImageDraw.Draw(frame)
    d.ellipse((xp - R, y - R, xp + R, y + R), fill=WHITE + (255,), outline=GOLD + (255,), width=int(5 * s))


def _shot_img(sh, t, t_end, W, H, sad):
    im = sh["im"]
    u = min(1.0, max(0.0, (t - sh["t0"]) / max(0.8, t_end - sh["t0"])))
    punch = 0.06 * (1 - smooth((t - sh["t0"]) / 0.35)) if not sad else 0.0
    z = 1.14 - 0.10 * u + punch                       # slow push-out + punch on the cut
    cw, ch = int(W * 1.16 / z), int(H * 1.16 / z)
    cw, ch = min(cw, im.width), min(ch, im.height)
    dx = [(-1, 0), (1, 0), (0, -1), (0, 1)][sh["dir"]]
    cx = im.width / 2 + dx[0] * (im.width - cw) / 2 * (u - 0.5)
    cy = im.height / 2 + dx[1] * (im.height - ch) / 2 * (u - 0.5)
    x0, y0 = int(cx - cw / 2), int(cy - ch / 2)
    return im.crop((x0, y0, x0 + cw, y0 + ch)).resize((W, H), Image.BILINEAR)


def render_frame(i):
    st, W, H, fps = G["st"], G["W"], G["H"], G["fps"]
    s = st.s
    t = i / fps
    k = st.scene_at(t)
    sc = st.scenes[k]
    seg = sc["seg"]
    dt = t - sc["t0"]
    sad = seg.get("mood") in ("sad", "tense")
    shots = sc["shots"]
    j = max([q for q, sh in enumerate(shots) if sh["t0"] <= t] or [0])
    t_end = shots[j + 1]["t0"] if j + 1 < len(shots) else sc["t1"]
    frame = _shot_img(shots[j], t, t_end, W, H, sad) if shots else Image.new("RGBA", (W, H), (10, 10, 20, 255))
    if "shade" not in G:
        ys = np.linspace(0, 1, H)[:, None]
        g = np.clip((0.16 - ys) / 0.16, 0, 1) * 190 + np.clip((ys - 0.48) / 0.52, 0, 1) ** 1.2 * 205
        G["shade"] = Image.fromarray(np.dstack([np.full((H, W, 3), (4, 4, 14), np.uint8),
                                                np.repeat(g, W, 1).astype(np.uint8)]), "RGBA")
        v = Image.new("L", (W, H), 0)
        ImageDraw.Draw(v).ellipse((-W * 0.35, -H * 0.2, W * 1.35, H * 1.2), fill=255)
        v = v.filter(ImageFilter.GaussianBlur(W / 6))
        G["vig"] = Image.merge("RGBA", [Image.new("L", (W, H), 0)] * 3 + [v.point(lambda a: int((255 - a) * 0.7))])
    frame.alpha_composite(G["shade"])
    frame.alpha_composite(G["vig"])

    if seg.get("endcard"):
        frame.alpha_composite(Image.new("RGBA", (W, H), (6, 6, 18, int(170 * smooth(dt / 0.4)))))
        e = st.end
        sz = int(W * 0.30)
        if "logo_big" not in G:
            G["logo_big"] = st.logo_src.resize((sz, sz), Image.LANCZOS)
        _pop(frame, G["logo_big"], W / 2, H * 0.15, dt, 0.5)
        _pop(frame, e["title"], W / 2, H * 0.265, dt - 0.2)
        x = (W - (sum(b.width for b in e["buttons"]) + 20 * s)) / 2
        for q, b in enumerate(e["buttons"]):
            pul = 1.0 + 0.05 * math.sin((dt - 0.6 - 0.2 * q) * 6) if dt > 1.2 else 1.0
            img = b if pul == 1.0 else b.resize((int(b.width * pul), int(b.height * pul)), Image.BILINEAR)
            _pop(frame, img, x + b.width / 2, H * 0.345, dt - 0.4 - 0.12 * q)
            x += b.width + 10 * s
        c = e["card"]
        pul = 1.0 + 0.03 * math.sin((dt - 1.4) * 5) if dt > 1.4 else 1.0
        img = c if pul == 1.0 else c.resize((int(c.width * pul), int(c.height * pul)), Image.BILINEAR)
        _pop(frame, img, W / 2, H * 0.47, dt - 0.7)
        _pop(frame, e["ask"], W / 2, H * 0.585, dt - 1.0)
    else:
        # top bar
        frame.alpha_composite(st.logo_sm, (int(22 * s), int(26 * s)))
        frame.alpha_composite(st.part_tag, (W - st.part_tag.width - int(22 * s), int(40 * s)))
        if st.ep.get("scorebar"):
            _scorebar(frame, st, t, k, W, s)
        else:
            _timeline(frame, st, t, k, W, s)
        if "name" in sc:
            _pop(frame, sc["name"], W / 2, H * 0.445, dt - 0.3, 0.4)
        if "hbig" in sc:
            punch = 1.0 + 0.14 * (1 - smooth(dt / 0.4))
            b = sc["hbig"]
            b2 = b.resize((int(b.width * punch), int(b.height * punch)), Image.BILINEAR) if punch > 1.001 else b
            _paste(frame, b2, (W - b2.width) // 2, int(H * 0.30 - b2.height / 2))
            y = H * 0.30 + b.height / 2 - 20 * s
            _paste(frame, sc["hl1"], (W - sc["hl1"].width) // 2, int(y))
            y += sc["hl1"].height - 10 * s
            if sc["hl2"] is not None:
                _paste(frame, sc["hl2"], (W - sc["hl2"].width) // 2, int(y))
                y += sc["hl2"].height + 10 * s
            if "hbadge" in sc:
                bd = sc["hbadge"]
                wob = 1.0 + 0.05 * math.sin(dt * 7)
                img = bd.resize((int(bd.width * wob), int(bd.height * wob)), Image.BILINEAR)
                _paste(frame, img, (W - img.width) // 2, int(y))
        if "month" in sc:
            q = smooth(dt / 0.22)
            sz = 1.0 + 0.7 * (1 - q)
            m = sc["month"]
            img = _alpha(m.resize((int(m.width * sz), int(m.height * sz)), Image.BILINEAR), q)
            _paste(frame, img, (W - img.width) // 2, int(H * 0.215 - img.height / 2 + 40 * s))
            _pop(frame, sc["year"], W / 2, H * 0.135 + 10 * s, dt - 0.05, 0.3)
        if "verdict" in sc:
            _pop(frame, sc["verdict"], W / 2, H * 0.335, dt - 0.55, 0.35)
        cnt = seg.get("counter")
        if cnt:
            q = smooth((dt - cnt.get("at", 0.8)) / 1.1)
            if q > 0:
                val = int(round(cnt.get("from", 0) + (cnt["to"] - cnt.get("from", 0)) * q))
                key = ("cnt", k, val)
                if key not in G:
                    G[key] = graphics.title_text(f"{val}{cnt.get('suffix', '')}", int(180 * s), fill=GOLD,
                                                 stroke=(30, 12, 0), stroke_w=int(12 * s))
                im = G[key]
                pul = 1.0 + (0.12 * (1 - smooth((dt - cnt.get("at", 0.8) - 1.1) / 0.3)) if q >= 1 else 0)
                if pul > 1.001:
                    im = im.resize((int(im.width * pul), int(im.height * pul)), Image.BILINEAR)
                _paste(frame, im, (W - im.width) // 2, int(H * 0.45 - im.height / 2))
        cap, cdt = _caption(st, sc, t)
        if cap is not None:
            p = 1.0 + 0.12 * (1 - smooth(cdt / 0.12))
            img = cap if p < 1.001 else cap.resize((int(cap.width * p), int(cap.height * p)), Image.BILINEAR)
            _paste(frame, img, (W - img.width) // 2, int(H * (0.70 if "hbig" not in sc else 0.735) - img.height / 2))

    # transitions: white flash on hype cuts, dip to black into / out of sad lines
    for sh in [x for x in sc["shots"]]:
        d2 = t - sh["t0"]
        if 0 <= d2 < 0.14 and sh["t0"] > 0.05 and not sad:
            frame.alpha_composite(Image.new("RGBA", (W, H), (255, 255, 255, int(170 * (1 - d2 / 0.14)))))
    if sad and dt < 0.5:
        frame.alpha_composite(Image.new("RGBA", (W, H), (0, 0, 0, int(255 * (1 - smooth(dt / 0.5))))))
    nxt = st.scenes[k + 1] if k + 1 < len(st.scenes) else None
    if nxt is not None and nxt["seg"].get("mood") == "sad" and sc["t1"] - t < 0.3:
        frame.alpha_composite(Image.new("RGBA", (W, H), (0, 0, 0, int(255 * smooth(1 - (sc["t1"] - t) / 0.3)))))
    return frame.convert("RGB").tobytes()


def thumbnail(ep, st, out):
    W, H = 1080, 1920
    th = ep["thumbnail"]
    frame = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    halves = th.get("split") or [th["photo"]]
    hw = W // len(halves)
    for q, p in enumerate(halves):
        p = p if isinstance(p, dict) else {"f": p}
        im = grade(Image.open(os.path.join(PHOTOS, p["f"])).convert("RGB"))
        if p.get("bw"):
            im = ImageEnhance.Color(im).enhance(0)
        frame.alpha_composite(_cover(im, hw, H, p.get("fx", 0.5), p.get("fy", 0.4)).convert("RGBA"), (q * hw, 0))
    if len(halves) == 2:
        d = ImageDraw.Draw(frame)
        d.polygon([(W // 2 - 8, 0), (W // 2 + 8, 0), (W // 2 + 8, H), (W // 2 - 8, H)], fill=GOLD + (255,))
    ys = np.linspace(0, 1, H)[:, None]
    g = np.clip((ys - 0.35) / 0.65, 0, 1) * 200 + np.clip((0.2 - ys) / 0.2, 0, 1) * 150
    frame.alpha_composite(Image.fromarray(np.dstack([np.full((H, W, 3), (4, 4, 14), np.uint8),
                                                     np.repeat(g, W, 1).astype(np.uint8)]), "RGBA"))
    big = graphics.title_text(th.get("big", "2026"), 380, fill=GOLD, stroke=(30, 12, 0), stroke_w=18)
    frame.alpha_composite(big, ((W - big.width) // 2, int(H * 0.50)))
    y = int(H * 0.50) + big.height - 30
    for q, line in enumerate(th["lines"]):
        im = _highlight(line, 118) if q % 2 else _fit(line, W * 0.94, 128)
        frame.alpha_composite(im, ((W - im.width) // 2, y))
        y += im.height - (0 if q % 2 else 10)
    ser = ep.get("series", {})
    tag = _tag(f"भाग {ser.get('part', 1)}/{ser.get('of', 15)}", 60)
    frame.alpha_composite(tag, (W - tag.width - 34, 50))
    frame.alpha_composite(st.logo_src.resize((190, 190), Image.LANCZOS), (30, 30))
    for q, lab in enumerate(th.get("labels", [])):
        ic, col = VERDICT.get(lab, ("⭐", (40, 90, 230)))
        p = graphics.icon_pill(ic, lab, size=70, fill=col, fg=WHITE, outline=WHITE)
        frame.alpha_composite(p, (int((q + 0.5) * W / 2 - p.width / 2), int(H * 0.40)))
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
    ap.add_argument("--music-only", action="store_true")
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
    st = Cine(ep, W, H)
    G.update(st=st, W=W, H=H, fps=fps)
    print(f"duration {st.duration:.1f}s, scenes at " + ", ".join(f"{sc['t0']:.1f}" for sc in st.scenes))
    if args.stills:
        for x in args.stills.split(","):
            Image.frombytes("RGB", (W, H), render_frame(int(float(x) * fps))).save(
                os.path.join(outdir, f"still_{float(x):05.1f}.png"))
        thumbnail(ep, st, os.path.join(outdir, "still_thumb.png"))
        print("stills ->", outdir)
        return
    clips = [(tt, audio.read_wav(p)) for tt, p in st.voice]
    music = score.score(st.duration, st.sections, st.cuts, bpm=ep.get("bpm", 120), seed=ep.get("music_seed", 5))
    if args.music_only:
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "f32le", "-ar", str(audio.SR), "-ac", "1", "-i", "-",
                        os.path.join(outdir, "music.wav")], input=music.tobytes(), check=True)
        print("music ->", outdir)
        return
    wav = audio.mix(st.duration, clips, [], music, ep.get("music_gain_db", -16),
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
    used = {p["f"] for sc in st.scenes for p in _photos(sc["seg"])}
    th = ep["thumbnail"]
    used |= {(p if isinstance(p, str) else p["f"]) for p in (th.get("split") or [th.get("photo")]) if p}
    lines = ["फ़ोटो क्रेडिट (Wikimedia Commons):"]
    seen = set()
    for f_, c in creds.items():
        if f_ in used and c["page"] not in seen:
            seen.add(c["page"])
            lines.append(f"- {c['title'][5:]} — {c['artist']} — {c['license']} — {c['page']}")
    lines += ["", "आवाज़: AI (Google Gemini TTS). संगीत: चैनल का अपना (सिंथेसाइज़्ड)."]
    open(os.path.join(outdir, "credits.txt"), "w", encoding="utf-8").write("\n".join(lines))
    print(f"done in {time.time() - t0:.0f}s -> {out}")


if __name__ == "__main__":
    main()
