"""16:9 long-video renderer (YouTube, 1920×1080) for countdown / list videos voiced by the owner.

    python -m engine.longform episodes/<name>.json [--preview] [--stills 12,80] [--thumb]

Episode keys
  size [1920,1080], fps, logo, voice (owner's recording; null = silent test using "duration"),
  voice_clean {cuts: [[a,b],..] seconds to delete (retakes), max_pause 0.55}
  blocks: [{id, t (start in the CLEANED voice), kind, ...}] in order; a block lasts until the next one starts.
     kind "hook":   shots + "wrong": [{"name": "गोवा", "f": photo, "at": s}] (three options stamped ❌), title
     kind "search": Google-style search bar typing "query", then a rising graph with "badge"
     kind "rank":   rank, name, sub, shots [{"f", "fx", "fy", "at"}] or [{"clip": mp4, "from": s, "at", "dur"}],
                    cards [{"type": "fact"|"cost"|"when"|"note", "text", "at", "dur"}]
     kind "outro":  collage of every rank's first photo + "ask"
     kind "end":    end screen (logo, subscribe) — leave the last 20 s free for YouTube end-screen elements
  captions: [[a, b, "text"], ...] burned-in subtitles (from the transcription)
  thumbnail {photo, big, lines, badge}
Right-hand countdown rail: 10 → 1, upcoming names hidden as "???", current one gold.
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

from . import audio, graphics, score
from .recap import GOLD, RED, WHITE, _cover, _fit, _highlight, _tag
from .story import PHOTOS, ROOT, _alpha, _paste, _pop, ease_out_back, grade, smooth

G = {}
GLASS = (12, 14, 28)
BLUE = (60, 130, 255)


def _shots(b):
    out = []
    for p in b.get("shots") or []:
        out.append(p if isinstance(p, dict) else {"f": p})
    return out


def _panel(w, h, r=26, fill=GLASS + (200,), outline=(255, 255, 255, 70)):
    im = Image.new("RGBA", (w + 16, h + 20), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((8, 14, w + 8, h + 14), radius=r, fill=(0, 0, 0, 90))
    d.rounded_rectangle((8, 6, w + 8, h + 6), radius=r, fill=fill, outline=outline, width=3)
    return im


def _emoji(e, size):
    from PIL import ImageFont
    f = ImageFont.truetype(graphics.EMOJI_FONT, 109)
    im = Image.new("RGBA", (160, 160), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((80, 80), e, font=f, embedded_color=True, anchor="mm")
    im = im.crop(im.getbbox() or (0, 0, 160, 160))
    return im.resize((int(im.width * size / im.height), size), Image.LANCZOS)


def _wrap(text, f, maxw):
    d = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    lines, cur = [], ""
    for w in text.split():
        nxt = (cur + " " + w).strip()
        if d.textlength(nxt, font=f) <= maxw or not cur:
            cur = nxt
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


CARD = {"fact": ("🤯", "क्या आप जानते हो?", RED), "cost": ("💰", "कितना ख़र्च?", (230, 160, 0)),
        "when": ("🗓️", "कब जाएँ?", BLUE), "note": ("📍", "", (22, 150, 80))}


def _card(c, s):
    """Lower-left glass card: coloured header strip with emoji + title, big body text."""
    em, head, col = CARD[c["type"]]
    head = c.get("head", head)
    fb, fh = graphics.font(int(50 * s)), graphics.font(int(32 * s), weight="Bold")
    maxw = int((760 if c["type"] == "fact" else 640) * s)
    lines = _wrap(c["text"], fb, maxw)
    d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    tw = max(d0.textlength(x, font=fb) for x in lines)
    lh = int(68 * s)
    hh = int(58 * s) if head else 0
    pad = int(30 * s)
    w = int(max(tw, d0.textlength(head, font=fh) + 80 * s if head else 0) + 2 * pad)
    h = hh + len(lines) * lh + 2 * pad - int(8 * s)
    im = _panel(w, h)
    d = ImageDraw.Draw(im)
    if head:
        d.rounded_rectangle((8, 6, w + 8, 6 + hh), radius=26, fill=col + (255,))
        d.rectangle((8, 6 + hh - 20, w + 8, 6 + hh), fill=col + (255,))
        e = _emoji(em, int(40 * s))
        im.alpha_composite(e, (8 + pad - int(6 * s), 6 + (hh - e.height) // 2))
        d.text((8 + pad + e.width + int(10 * s), 6 + hh // 2), head, font=fh, fill=WHITE, anchor="lm")
    y = 6 + hh + pad - int(6 * s)
    for k, x in enumerate(lines):
        fill = GOLD if c["type"] == "cost" else WHITE
        d.text((8 + pad, y + k * lh + lh // 2), x, font=fb, fill=fill, anchor="lm")
    return im


class Long:
    def __init__(self, ep, W, H, duration):
        self.ep, self.W, self.H = ep, W, H
        s = self.s = W / 1920
        self.duration = duration
        bl = self.blocks = [dict(b) for b in ep["blocks"]]
        for k, b in enumerate(bl):
            b["t1"] = bl[k + 1]["t"] if k + 1 < len(bl) else duration
        lg = Image.open(os.path.join(ROOT, ep["logo"])).convert("RGBA")
        self.logo_src = lg
        self.logo = lg.resize((int(132 * s),) * 2, Image.LANCZOS)
        self.tag = _tag(ep.get("tag", "गूगल ट्रेंड्स 2026"), int(30 * s))
        self.ranks = [b for b in bl if b["kind"] == "rank"]
        self.cuts = []
        for b in bl:
            self._prep(b)
        self.captions = []
        f = graphics.font(int(46 * s), weight="Bold")
        for a, bb, txt in ep.get("captions", []):
            self.captions.append((a, bb, self._cap(txt, f)))

    # ------------------------------------------------------------ preparation
    def _img(self, p):
        key = ("img", p["f"], p.get("fx", 0.5), p.get("fy", 0.5), self.W)
        if key not in G:
            imgs = [k for k in G if isinstance(k, tuple) and k[0] == "img"]
            if len(imgs) >= 8:                     # keep memory per worker small
                del G[imgs[0]]
            fp = os.path.join(PHOTOS, p["f"])
            if not os.path.exists(fp):
                print("  MISSING PHOTO", p["f"])
                im = Image.new("RGB", (1920, 1080), (90, 90, 90))
            else:
                im = grade(Image.open(fp).convert("RGB"))
            G[key] = _cover(im, int(self.W * 1.18), int(self.H * 1.18), p.get("fx", 0.5), p.get("fy", 0.5))
        return G[key]

    def _prep(self, b):
        W, H, s = self.W, self.H, self.s
        dur = b["t1"] - b["t"]
        sh = _shots(b)
        n = len(sh)
        for q, p in enumerate(sh):
            p["t0"] = b["t"] + p.get("at", dur * q / max(1, n))
            p["dir"] = (hash(p.get("f", p.get("clip", ""))) + q) % 4
        for q, p in enumerate(sh):
            p["t1"] = sh[q + 1]["t0"] if q + 1 < n else b["t1"]
            if p.get("clip"):
                p["t1"] = min(p["t1"], p["t0"] + p.get("dur", p["t1"] - p["t0"]))
        # a clip shot ends early -> the previous photo shot continues after it
        b["_shots"] = sh
        self.cuts += [p["t0"] for p in sh if p["t0"] > 0.5]
        b["_cards"] = [(b["t"] + c.get("at", 2), b["t"] + c.get("at", 2) + c.get("dur", 7), _card(c, s))
                       for c in b.get("cards", [])]
        if b["kind"] == "rank":
            b["_num"] = graphics.title_text(f"#{b['rank']}", int(260 * s), fill=GOLD, stroke=(40, 14, 0),
                                            stroke_w=int(14 * s))
            b["_name"] = _highlight(b["name"], int(110 * s))
            b["_sub"] = graphics.title_text(b.get("sub", ""), int(46 * s)) if b.get("sub") else None
            b["_small"] = graphics.label_pill(f"#{b['rank']}  {b['name']}", int(36 * s))
        if b["kind"] == "hook":
            b["_title"] = [_fit(x, int(W * 0.9), int(104 * s)) for x in b.get("title", [])]
            b["_wrong"] = []
            for w in b.get("wrong", []):
                im = grade(Image.open(os.path.join(PHOTOS, w["f"])).convert("RGB"))
                im = _cover(im, int(520 * s), int(330 * s), w.get("fx", 0.5), w.get("fy", 0.5)).convert("RGBA")
                card = Image.new("RGBA", (im.width + 16, im.height + 90 * int(s) + 16), (0, 0, 0, 0))
                ImageDraw.Draw(card).rounded_rectangle((0, 0, card.width - 1, card.height - 1), radius=22,
                                                       fill=(255, 255, 255, 255))
                card.alpha_composite(im, (8, 8))
                ImageDraw.Draw(card).text((card.width // 2, im.height + 8 + int(45 * s)), w["name"],
                                          font=graphics.font(int(52 * s)), fill=(20, 16, 10), anchor="mm")
                x = Image.new("RGBA", card.size, (0, 0, 0, 0))
                dx = ImageDraw.Draw(x)
                m, lw = int(40 * s), int(30 * s)
                dx.line((m, m, card.width - m, card.height - m), fill=RED + (255,), width=lw)
                dx.line((card.width - m, m, m, card.height - m), fill=RED + (255,), width=lw)
                b["_wrong"].append((b["t"] + w["at"], card, x))
                self.cuts.append(b["t"] + w["at"])
            b["_big"] = graphics.title_text(b.get("big", ""), int(150 * s), fill=GOLD, stroke=(60, 0, 0),
                                            stroke_w=int(12 * s)) if b.get("big") else None
        if b["kind"] == "search":
            b["_q"] = b.get("query", "")
            b["_badge"] = _tag(b.get("badge", ""), int(54 * s)) if b.get("badge") else None
            b["_lines"] = [(x.get("at", 0.8 + 0.4 * q), graphics.title_text(x["text"], int(64 * s), fill=GOLD if q else WHITE))
                           for q, x in enumerate(b.get("search_lines", []))]
        if b["kind"] == "outro":
            tiles = []
            for r in sorted(self.ranks, key=lambda r: r["rank"]):
                p = _shots(r)[0] if _shots(r) and not _shots(r)[0].get("clip") else None
                if p and not os.path.exists(os.path.join(PHOTOS, p["f"])):
                    p = None
                tw, th = int(340 * s), int(250 * s)
                im = _cover(grade(Image.open(os.path.join(PHOTOS, p["f"])).convert("RGB")), tw, th,
                            p.get("fx", 0.5), p.get("fy", 0.5)).convert("RGBA") if p else Image.new("RGBA", (tw, th), GLASS + (255,))
                d = ImageDraw.Draw(im)
                d.rectangle((0, th - int(60 * s), tw, th), fill=(0, 0, 0, 170))
                d.text((int(14 * s), th - int(30 * s)), f"#{r['rank']} {r['name']}", font=graphics.font(int(36 * s)),
                       fill=WHITE, anchor="lm")
                tiles.append(im)
            b["_tiles"] = tiles
            b["_ask"] = _highlight(b.get("ask", ""), int(72 * s)) if b.get("ask") else None
        if b["kind"] == "end":
            b["_title"] = graphics.title_text(b.get("title", "वीडियो पसंद आया?"), int(84 * s))
            b["_btns"] = [graphics.icon_pill("👍", "लाइक", int(44 * s)), graphics.icon_pill("🔔", "सब्सक्राइब", int(44 * s),
                                                                                        fill=RED, fg=WHITE, outline=WHITE)]
            b["_ask"] = graphics.title_text(b.get("ask", ""), int(52 * s), fill=GOLD) if b.get("ask") else None

    def _cap(self, txt, f):
        s = self.s
        d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
        lines = _wrap(txt, f, int(1250 * s))
        lh = int(64 * s)
        w = int(max(d0.textlength(x, font=f) for x in lines) + 50 * s)
        h = len(lines) * lh + int(26 * s)
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=int(16 * s), fill=(0, 0, 0, 165))
        for k, x in enumerate(lines):
            d.text((w // 2, int(13 * s) + k * lh + lh // 2), x, font=f, fill=WHITE, anchor="mm")
        return im

    def block_at(self, t):
        for k, b in enumerate(self.blocks):
            if b["t"] <= t < b["t1"]:
                return k
        return len(self.blocks) - 1

    def sections(self):
        out = []
        for b in self.blocks:
            m = {"hook": "hook", "search": "tense", "end": "end", "outro": "travel"}.get(b["kind"], "travel")
            out.append((b["t"], b["t1"], b.get("mood", m)))
        return out


# ---------------------------------------------------------------- drawing
def _photo(st, p, t):
    W, H = st.W, st.H
    im = st._img(p)
    u = min(1.0, max(0.0, (t - p["t0"]) / max(1.0, p["t1"] - p["t0"])))
    punch = 0.035 * (1 - smooth((t - p["t0"]) / 0.4))
    z = 1.0 + 0.12 * (u if p["dir"] % 2 else 1 - u) + punch
    cw, ch = int(W * 1.18 / z), int(H * 1.18 / z)
    cw, ch = min(cw, im.width), min(ch, im.height)
    dx = [(-1, 0), (1, 0), (0, -1), (0, 1)][p["dir"]]
    cx = im.width / 2 + dx[0] * (im.width - cw) / 2 * (u - 0.5) * 1.6
    cy = im.height / 2 + dx[1] * (im.height - ch) / 2 * (u - 0.5) * 1.6
    x0 = int(min(max(cx - cw / 2, 0), im.width - cw))
    y0 = int(min(max(cy - ch / 2, 0), im.height - ch))
    return im.crop((x0, y0, x0 + cw, y0 + ch)).resize((W, H), Image.BILINEAR).convert("RGBA")


def _clip_frame(st, p, t):
    """Vertical Short shown in the middle; blurred copy behind it; 'हमारी शॉर्ट से' tag."""
    W, H, s = st.W, st.H, st.s
    fps = G["fps"]
    d = G["clipdir"][p["clip"]]
    files = G.setdefault(("clipfiles", d), sorted(os.listdir(d)))
    k = min(len(files) - 1, int((t - p["t0"]) * fps))
    fr = Image.open(os.path.join(d, files[k])).convert("RGB")
    bg = _cover(fr, W, H).filter(ImageFilter.GaussianBlur(int(28 * s))).convert("RGBA")
    bg.alpha_composite(Image.new("RGBA", (W, H), (0, 0, 0, 110)))
    h = int(H * 0.88)
    fg = fr.resize((int(fr.width * h / fr.height), h), Image.BILINEAR).convert("RGBA")
    x, y = (W - fg.width) // 2, (H - fg.height) // 2
    ImageDraw.Draw(bg).rounded_rectangle((x - 8, y - 8, x + fg.width + 8, y + fg.height + 8), radius=20,
                                         fill=(255, 255, 255, 255))
    bg.alpha_composite(fg, (x, y))
    tag = G.setdefault(("cliptag", W), _tag(p.get("label", "हमारी शॉर्ट से 🎬".replace(" 🎬", "")), int(40 * s), fill=RED))
    bg.alpha_composite(tag, (x + fg.width + int(30 * s), int(H * 0.42)))
    return bg


def _rail(frame, st, t, cur_rank, hide_cur=False):
    """Right-hand countdown 10 → 1."""
    W, H, s = st.W, st.H, st.s
    key = ("rail", cur_rank, hide_cur, W)
    if key not in G:
        rw, rh = int(250 * s), int(64 * s)
        im = Image.new("RGBA", (rw + 20, rh * 10 + 20), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        f, fn = graphics.font(int(30 * s), weight="Bold"), graphics.font(int(30 * s))
        for q, r in enumerate(sorted(st.ranks, key=lambda r: -r["rank"])):
            y = 10 + q * rh
            done = cur_rank is not None and r["rank"] > cur_rank
            now = r["rank"] == cur_rank
            fill = GOLD + (255,) if now else ((20, 22, 40, 215) if not done else (20, 22, 40, 160))
            d.rounded_rectangle((10, y + 4, rw + 10, y + rh - 4), radius=int(14 * s), fill=fill,
                                outline=(255, 255, 255, 90), width=2)
            fg = (20, 16, 10) if now else WHITE
            d.text((10 + int(20 * s), y + rh // 2), f"{r['rank']}", font=fn, fill=fg if now else GOLD, anchor="lm")
            name = r["name"] if (done or (now and not hide_cur) or cur_rank == 0) else "? ? ?"
            d.text((10 + int(70 * s), y + rh // 2), name, font=f, fill=fg if (done or now) else (200, 200, 210),
                   anchor="lm")
        G[key] = im
    frame.alpha_composite(G[key], (W - G[key].width - int(24 * s), int(H * 0.17)))


def _search(frame, st, b, dt):
    W, H, s = st.W, st.H, st.s
    frame.alpha_composite(Image.new("RGBA", (W, H), (8, 10, 24, 190)))
    q = b["_q"]
    n = int(min(len(q), max(0, dt - 0.3) * 18))
    bw, bh = int(1200 * s), int(110 * s)
    x0, y0 = (W - bw) // 2, int(H * 0.22)
    d = ImageDraw.Draw(frame)
    d.rounded_rectangle((x0, y0, x0 + bw, y0 + bh), radius=bh // 2, fill=(255, 255, 255, 255))
    e = G.setdefault(("mag", W), _emoji("🔍", int(56 * s)))
    frame.alpha_composite(e, (x0 + int(34 * s), y0 + (bh - e.height) // 2))
    txt = q[:n] + ("|" if int(dt * 2.5) % 2 == 0 or n < len(q) else "")
    d.text((x0 + int(120 * s), y0 + bh // 2), txt, font=graphics.font(int(48 * s), weight="Bold"), fill=(30, 30, 40),
           anchor="lm")
    # rising search-interest graph
    g0 = b.get("graph_at", 1.6)
    if dt > g0:
        u = smooth((dt - g0) / 2.0)
        gx0, gy0, gw, gh = int(W * 0.22), int(H * 0.92), int(W * 0.56), int(H * 0.30)
        pts = []
        for k in range(41):
            x = k / 40
            if x > u:
                break
            y = 0.12 + 0.08 * math.sin(x * 9) + (max(0, x - 0.55) / 0.45) ** 2 * 0.85
            pts.append((gx0 + x * gw, gy0 - y * gh))
        d.line((gx0, gy0, gx0 + gw, gy0), fill=(255, 255, 255, 120), width=3)
        if len(pts) > 1:
            d.line(pts, fill=GOLD + (255,), width=int(10 * s), joint="curve")
            d.ellipse((pts[-1][0] - 14 * s, pts[-1][1] - 14 * s, pts[-1][0] + 14 * s, pts[-1][1] + 14 * s),
                      fill=RED + (255,), outline=WHITE + (255,), width=4)
        if b["_badge"] is not None:
            _pop(frame, b["_badge"], gx0 + gw * 0.62, gy0 - gh * 0.80, dt - g0 - 1.8, 0.4)
    y = int(H * 0.36)
    for k, (at, li) in enumerate(b["_lines"]):
        _pop(frame, li, W / 2, y + li.height / 2, dt - at, 0.35)
        y += li.height


def render_frame(i):
    st, W, H, fps = G["st"], G["W"], G["H"], G["fps"]
    s = st.s
    t = i / fps
    k = st.block_at(t)
    b = st.blocks[k]
    dt = t - b["t"]
    sh = b["_shots"]
    act = [p for p in sh if p["t0"] <= t < p["t1"]]
    if act:
        p = act[-1]
    else:      # after a clip: continue the last photo shot
        prev = [p for p in sh if p["t0"] <= t and not p.get("clip")]
        p = dict(prev[-1], t1=b["t1"]) if prev else None
    if p is None:
        frame = Image.new("RGBA", (W, H), (10, 10, 22, 255))
    elif p.get("clip"):
        frame = _clip_frame(st, p, t)
    else:
        frame = _photo(st, p, t)
    if "shade" not in G:
        ys = np.linspace(0, 1, H)[:, None]
        g = np.clip((0.14 - ys) / 0.14, 0, 1) * 150 + np.clip((ys - 0.62) / 0.38, 0, 1) ** 1.3 * 190
        G["shade"] = Image.fromarray(np.dstack([np.full((H, W, 3), (4, 4, 14), np.uint8),
                                                np.repeat(g, W, 1).astype(np.uint8)]), "RGBA")
    is_clip = p is not None and p.get("clip")
    if not is_clip:
        frame.alpha_composite(G["shade"])

    kind = b["kind"]
    cur_rank = b.get("rank") if kind == "rank" else (0 if kind in ("outro", "end") else None)
    if kind == "rank":
        rv = b.get("reveal_at", 0.0)           # name hidden ("? ? ?") until it is spoken
        hidden = dt < rv
        T = rv + 3.2                            # intro ends 3.2 s after the reveal
        intro = dt < T
        if intro:
            frame.alpha_composite(Image.new("RGBA", (W, H), (0, 0, 0, int(120 * (1 - smooth((dt - T + 0.6) / 0.6))))))
            q = smooth(dt / 0.25)
            n = b["_num"]
            pul = 1.0 + (0.04 * math.sin(dt * 6) if hidden else 0.0)
            z = (1.0 + 0.8 * (1 - q)) * pul
            img = _alpha(n.resize((int(n.width * z), int(n.height * z)), Image.BILINEAR), q * (1 - smooth((dt - T + 0.5) / 0.5)))
            _paste(frame, img, (W - img.width) // 2, int(H * 0.36 - img.height / 2))
            fo = (dt - T + 0.5) / 0.5 if dt > T - 0.5 else None
            if hidden:
                qm = G.setdefault(("qmark", W), _highlight("? ? ?", int(110 * s)))
                _pop(frame, qm, W / 2, H * 0.60, dt - 0.35, 0.4)
            else:
                _pop(frame, b["_name"], W / 2, H * 0.60, dt - max(0.35, rv), 0.4, fade_out=fo)
                if b["_sub"] is not None:
                    _pop(frame, b["_sub"], W / 2, H * 0.72, dt - max(0.6, rv + 0.25), 0.4, fade_out=fo)
        else:
            sm = b["_small"]
            _pop(frame, sm, int(28 * s) + sm.width / 2, H * 0.17 + sm.height / 2 + 8 * s, dt - T, 0.35)
        live = [c for c in b["_cards"] if c[0] <= t < c[1]]
        if live and not is_clip:
            c0, c1, im = live[-1]
            q = smooth((t - c0) / 0.35) * (1 - smooth((t - (c1 - 0.35)) / 0.35))
            x = int(40 * s - (1 - q) * 120 * s)
            _paste(frame, _alpha(im, q), x, int(H * 0.80 - im.height))
    elif kind == "hook":
        if b["_big"] is not None and dt < 99:
            pass
        y = int(H * 0.08)
        for ti in b["_title"]:
            _paste(frame, ti, (W - ti.width) // 2, y)
            y += ti.height - int(14 * s)
        n = len(b["_wrong"])
        hide = b.get("wrong_until") is not None and dt >= b["wrong_until"]
        for q, (ta, card, x) in enumerate(b["_wrong"]):
            if t < ta or hide:
                continue
            cx = W / 2 + (q - (n - 1) / 2) * (card.width + 40 * s)
            _pop(frame, card, cx, H * 0.60, t - ta, 0.35)
            if t - ta > 0.6:
                _pop(frame, x, cx, H * 0.60, t - ta - 0.6, 0.25)
        if b["_big"] is not None and b.get("big_at") is not None and dt >= b["big_at"] and not hide:
            frame.alpha_composite(Image.new("RGBA", (W, H), (0, 0, 0, int(120 * smooth((dt - b["big_at"]) / 0.3)))))
            _pop(frame, b["_big"], W / 2, H * 0.55, dt - b["big_at"], 0.35)
    elif kind == "search":
        _search(frame, st, b, dt)
    elif kind == "outro":
        frame.alpha_composite(Image.new("RGBA", (W, H), (8, 10, 24, int(200 * smooth(dt / 0.5)))))
        tiles = b["_tiles"]
        cols = 5
        tw, th = tiles[0].width, tiles[0].height
        gx = (W - cols * tw - (cols - 1) * 20 * s) / 2
        for q, im in enumerate(tiles):
            r, c = divmod(q, cols)
            _pop(frame, im, gx + c * (tw + 20 * s) + tw / 2, H * 0.30 + r * (th + 24 * s), dt - 0.25 * q, 0.35)
        if b["_ask"] is not None:
            _pop(frame, b["_ask"], W / 2, H * 0.84, dt - b.get("ask_at", 9), 0.4)
    elif kind == "end":
        frame.alpha_composite(Image.new("RGBA", (W, H), (8, 10, 24, int(215 * smooth(dt / 0.5)))))
        sz = int(300 * s)
        lg = G.setdefault(("logo_big", W), st.logo_src.resize((sz, sz), Image.LANCZOS))
        _pop(frame, lg, W * 0.5, H * 0.24, dt, 0.5)
        _pop(frame, b["_title"], W * 0.5, H * 0.46, dt - 0.2)
        bt = b["_btns"]
        x = (W - sum(z.width for z in bt) - 30 * s) / 2
        for q, z in enumerate(bt):
            _pop(frame, z, x + z.width / 2, H * 0.60, dt - 0.4 - 0.15 * q)
            x += z.width + 30 * s
        if b["_ask"] is not None:
            _pop(frame, b["_ask"], W * 0.5, H * 0.74, dt - 0.8)

    # constant overlays
    frame.alpha_composite(st.logo, (int(24 * s), int(20 * s)))
    if kind not in ("end",):
        frame.alpha_composite(st.tag, (int(24 * s) + st.logo.width + int(16 * s), int(20 * s) + (st.logo.height - st.tag.height) // 2))
    if kind == "rank" or (kind == "outro" and dt < 1):
        _rail(frame, st, t, cur_rank, hide_cur=kind == "rank" and dt < b.get("reveal_at", 0.0))
    for a, bb, im in st.captions:
        if a <= t < bb and kind not in ("end",):
            _paste(frame, im, (W - im.width) // 2, int(H * 0.965 - im.height))
            break
    # cut flash
    for c in st.cuts:
        d2 = t - c
        if 0 <= d2 < 0.10:
            frame.alpha_composite(Image.new("RGBA", (W, H), (255, 255, 255, int(110 * (1 - d2 / 0.10)))))
    return frame.convert("RGB").tobytes()


def thumbnail(ep, st, out):
    th = ep["thumbnail"]
    W, H = 1280, 720
    im = _cover(grade(Image.open(os.path.join(PHOTOS, th["photo"])).convert("RGB")), W, H, th.get("fx", 0.5),
                th.get("fy", 0.5)).convert("RGBA")
    ys = np.linspace(0, 1, W)[None, :]
    g = np.clip((0.62 - ys) / 0.62, 0, 1) * 215
    im.alpha_composite(Image.fromarray(np.dstack([np.zeros((H, W, 3), np.uint8),
                                                  np.repeat(g, H, 0).astype(np.uint8)]), "RGBA"))
    y = 120
    big = graphics.title_text(th["big"], 170, fill=GOLD, stroke=(60, 0, 0), stroke_w=12)
    im.alpha_composite(big, (40, y))
    y += big.height - 10
    for li in th.get("lines", []):
        x = _fit(li, 720, 84)
        im.alpha_composite(x, (44, y))
        y += x.height - 8
    if th.get("badge"):
        bd = _tag(th["badge"], 58)
        im.alpha_composite(bd, (50, min(H - bd.height - 30, y + 10)))
    lg = st.logo_src.resize((150, 150), Image.LANCZOS)
    im.alpha_composite(lg, (W - 170, 20))
    im.convert("RGB").save(out, quality=92)


def _ts(x):
    h, r = divmod(x, 3600)
    m, s_ = divmod(r, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s_):02d},{int((s_ % 1) * 1000):03d}"


def clean_voice(src, out, cuts=(), max_pause=0.55):
    """Owner's recording -> cleaned mono wav: delete retake ranges, shorten long pauses, de-noise, EQ, compress."""
    x = audio.read_wav(src)
    SR = audio.SR
    keep = np.ones(len(x), bool)
    for a, b in cuts:
        keep[int(a * SR):int(b * SR)] = False
    x = x[keep]
    hop = int(0.01 * SR)
    e = np.sqrt(np.convolve(x ** 2, np.ones(hop) / hop, mode="same")[::hop])
    thr = max(1e-4, np.percentile(e, 90) * 0.05)
    quiet = e < thr
    segs, k = [], 0
    while k < len(quiet):
        if quiet[k]:
            j = k
            while j < len(quiet) and quiet[j]:
                j += 1
            if (j - k) * 0.01 > max_pause:
                segs.append((k * hop + int(max_pause / 2 * SR), j * hop - int(max_pause / 2 * SR)))
            k = j
        else:
            k += 1
    keep = np.ones(len(x), bool)
    for a, b in segs:
        keep[a:b] = False
    x = x[keep]
    fx = ("highpass=f=80,afftdn=nf=-28:nr=12,lowpass=f=13000,"
          "equalizer=f=200:t=q:w=1:g=1.5,equalizer=f=3000:t=q:w=1.2:g=2.5,deesser=i=0.4,"
          "acompressor=threshold=-22dB:ratio=3:attack=5:release=120:makeup=4")
    y = audio.process_voice(x, fx)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-", out],
                   input=y.astype(np.float32).tobytes(), check=True)
    return out


def build_voice(ep, gap_line=0.30, gap_block=0.75, lead=0.25, gap_part=None):
    """AI narration (Gemini TTS, one request per "part"): voices every block's "lines", lays them out one after
    another, sets each block's start "t", per-line times "_lt" and word captions. Returns [(t, samples)], end time."""
    from . import gemini_tts
    clips, caps, t = [], [], 0.15
    for pn in sorted({b.get("part", 1) for b in ep["blocks"]}):
        bl = [b for b in ep["blocks"] if b.get("part", 1) == pn]
        sub = {"tts": dict(ep["tts"], **ep.get("tts_parts", {}).get(str(pn), {})), "segments": [{"text": x} for b in bl for x in b["lines"]]}
        res = gemini_tts.narrate(sub)
        k = 0
        for b in bl:
            b["t"] = max(0.0, t - lead) if b is not ep["blocks"][0] else 0.0
            b["_lt"] = []
            for x in b["lines"]:
                wav, dur, words = res[k]
                k += 1
                t += b.get("pre", {}).get(str(len(b["_lt"])), 0)
                b["_lt"].append(t)
                b.setdefault("_lw", []).append(words)
                clips.append((t, audio.read_wav(wav)))
                cur = []
                toks = x.split()
                if len(toks) == len(words):        # show the script's own words (with punctuation)
                    words = [dict(w, w=tk) for w, tk in zip(words, toks)]
                for q, w in enumerate(words):
                    cur.append(w)
                    end_p = w["w"][-1:] in ",!?।…:"
                    if len(cur) >= 7 or q == len(words) - 1 or (end_p and len(cur) >= 2):
                        if len(cur) >= 2 or q == len(words) - 1:
                            caps.append([t + cur[0]["t"], t + cur[-1]["t"] + cur[-1]["d"] + 0.15,
                                         " ".join(c["w"] for c in cur)])
                            cur = []
                t += dur + gap_line
            t += gap_block - gap_line
        if gap_part is not None:
            t += gap_part - (gap_block - gap_line) - gap_line
    for k in range(len(caps) - 1):
        caps[k][1] = min(caps[k][1], caps[k + 1][0])
    ep["captions"] = caps
    return clips, t


def resolve_anchors(ep):
    """{"line": k, "off": s} on shots / cards / wrong items -> "at" relative to the block start."""
    for b in ep["blocks"]:
        lt = b.get("_lt")
        if not lt:
            continue
        def at(x):
            return lt[min(x["line"], len(lt) - 1)] - b["t"] + x.get("off", 0)
        for key in ("shots", "cards", "wrong", "search_lines"):
            for x in b.get(key, []):
                if isinstance(x, dict) and "line" in x:
                    x["at"] = at(x)
        if "big_line" in b:
            b["big_at"] = at({"line": b["big_line"], "off": b.get("big_off", 0)})
        if b.get("reveal_word"):
            for li, ws in enumerate(b.get("_lw", [])):
                hit = [w for w in ws if b["reveal_word"] in w["w"]]
                if hit:
                    b["reveal_at"] = lt[li] - b["t"] + hit[0]["t"]
                    break
        if "wrong_until_line" in b:
            b["wrong_until"] = at({"line": b["wrong_until_line"]})
        if "graph_line" in b:
            b["graph_at"] = at({"line": b["graph_line"]})
        if "ask_line" in b:
            b["ask_at"] = at({"line": b["ask_line"]})
        cs = b.get("cards", [])
        for q, c in enumerate(cs):
            if "dur" not in c:
                nxt = cs[q + 1]["at"] if q + 1 < len(cs) else None
                c["dur"] = (nxt - c["at"] - 0.2) if nxt is not None else 7.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("episode")
    ap.add_argument("--preview", action="store_true")
    ap.add_argument("--stills", type=str, default=None)
    ap.add_argument("--thumb", action="store_true")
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
    voice = None
    clips = []
    if ep.get("tts"):
        clips, tend = build_voice(ep)
        resolve_anchors(ep)
        duration = tend + ep.get("tail", 10)
    elif ep.get("voice"):
        voice = os.path.join(outdir, "voice_clean.wav")
        vc = ep.get("voice_clean", {})
        if not os.path.exists(voice) or os.path.getmtime(voice) < os.path.getmtime(args.episode):
            clean_voice(os.path.join(ROOT, ep["voice"]), voice, vc.get("cuts", []), vc.get("max_pause", 0.55))
        duration = len(audio.read_wav(voice)) / audio.SR + ep.get("tail", 0)
    else:
        duration = ep["duration"]
    st = Long(ep, W, H, duration)
    # pre-extract clip frames
    G["clipdir"] = {}
    for b in st.blocks:
        for p in b["_shots"]:
            if p.get("clip"):
                d = os.path.join(outdir, "clips", f"{os.path.basename(p['clip'])}_{p.get('from', 0)}_{fps}_{H}")
                if not os.path.isdir(d):
                    os.makedirs(d)
                    subprocess.run(["ffmpeg", "-v", "error", "-ss", str(p.get("from", 0)), "-t",
                                    str(p["t1"] - p["t0"] + 0.5), "-i", os.path.join(ROOT, p["clip"]), "-vf",
                                    f"fps={fps},scale=-2:{int(H * 0.88)}", "-q:v", "3", os.path.join(d, "%05d.jpg")],
                                   check=True)
                G["clipdir"][p["clip"]] = d
    G.update(st=st, W=W, H=H, fps=fps)
    print(f"duration {duration:.1f}s; blocks at " + ", ".join(f"{b['id']}={b['t']:.1f}" for b in st.blocks))
    if args.stills or args.thumb:
        for x in (args.stills.split(",") if args.stills else []):
            Image.frombytes("RGB", (W, H), render_frame(int(float(x) * fps))).save(
                os.path.join(outdir, f"still_{float(x):06.1f}.png"))
        thumbnail(ep, st, os.path.join(outdir, "still_thumb.jpg"))
        print("stills ->", outdir)
        return
    music = score.score(duration, st.sections(), st.cuts, bpm=ep.get("bpm", 96), seed=ep.get("music_seed", 11))
    if voice:
        clips = [(0.0, audio.read_wav(voice))]
    wav = audio.mix(duration, clips, [], music, ep.get("music_gain_db", -22), os.path.join(outdir, "mix.wav"),
                    voice_fx=None if voice else ep.get("voice_fx", audio.VOICE_FX))
    n = int(duration * fps)
    out = os.path.join(outdir, f"{name}{'_preview' if args.preview else ''}.mp4")
    ff = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                           "-r", str(fps), "-i", "-", "-i", wav, "-c:v", "libx264", "-preset",
                           "veryfast" if args.preview else "medium", "-crf", "26" if args.preview else "19",
                           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-shortest",
                           "-movflags", "+faststart", out], stdin=subprocess.PIPE)
    with mp.get_context("fork").Pool(args.workers) as pool:
        step = fps * 10            # bounded batches: workers must not run ahead of the encoder (memory)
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
    # chapters for the description
    ch = []
    for b in st.blocks:
        if b.get("chapter"):
            m, s_ = divmod(int(b["t"]), 60)
            ch.append(f"{m}:{s_:02d} {b['chapter']}")
    open(os.path.join(outdir, "chapters.txt"), "w", encoding="utf-8").write("\n".join(ch))
    creds = json.load(open(os.path.join(PHOTOS, "credits.json"), encoding="utf-8"))
    used = {p["f"] for b in st.blocks for p in b["_shots"] if p.get("f")}
    used |= {w["f"] for b in st.blocks for w in b.get("wrong", [])}
    used.add(ep["thumbnail"]["photo"])
    lines = ["फ़ोटो क्रेडिट (Wikimedia Commons):"]
    seen = set()
    for f_, c in creds.items():
        if f_ in used and c["page"] not in seen:
            seen.add(c["page"])
            lines.append(f"- {c['title'][5:]} — {c['artist']} — {c['license']} — {c['page']}")
    lines += ["", ("आवाज़: चैनल के होस्ट की अपनी आवाज़." if voice else "आवाज़: AI (Google Gemini TTS).") + " संगीत: चैनल का अपना (सिंथेसाइज़्ड)."]
    open(os.path.join(outdir, "credits.txt"), "w", encoding="utf-8").write("\n".join(lines))
    json.dump({"blocks": [{"id": b["id"], "t": b["t"], "lt": b.get("_lt")} for b in ep["blocks"]],
               "captions": ep.get("captions", [])}, open(os.path.join(outdir, "timing.json"), "w"),
              ensure_ascii=False, indent=0)
    print(f"done in {time.time() - t0:.0f}s -> {out}")


if __name__ == "__main__":
    main()


def compress_pauses(ep, clips, tend, maxp=0.45, keep_after=0.20, keep_before=0.17, th=0.012):
    """Shorten long silences in the narration (Gemini storytelling takes pause a lot at every comma, which sounds
    halting). Every pause longer than `maxp` becomes keep_after+keep_before seconds. All timings set by build_voice
    (block/line starts, word times, captions) are moved with the audio. Returns ([(0, voice)], new end time)."""
    import numpy as np
    SR = audio.SR
    n = int((tend + 3) * SR)
    v = np.zeros(n, np.float32)
    for t0, x in clips:
        s = int(t0 * SR)
        v[s:s + len(x)] += x[: n - s]
    hop = int(0.01 * SR)
    m = len(v) // hop
    rms = np.sqrt(np.mean(v[: m * hop].reshape(m, hop) ** 2, axis=1))
    sil = rms < th
    cuts, k = [], 0
    while k < m:
        if sil[k]:
            j = k
            while j < m and sil[j]:
                j += 1
            if (j - k) / 100 > maxp and k > 0 and j < m:
                a, b = k / 100 + keep_after, j / 100 - keep_before
                if b > a:
                    cuts.append((a, b))
            k = j
        else:
            k += 1
    keep, last = [], 0
    fade = int(0.01 * SR)
    for a, b in cuts:
        seg = v[int(last * SR): int(a * SR)].copy()
        if len(seg) > 2 * fade:
            seg[:fade] *= np.linspace(0, 1, fade)
            seg[-fade:] *= np.linspace(1, 0, fade)
        keep.append(seg)
        last = b
    keep.append(v[int(last * SR):])
    out = np.concatenate(keep)
    starts = [a for a, _ in cuts]
    cum = np.cumsum([0.0] + [b - a for a, b in cuts])

    def f(t):
        import bisect
        q = bisect.bisect_right(starts, t)          # cuts starting at or before t
        if q and t < cuts[q - 1][1]:                 # inside a removed span -> its start
            return cuts[q - 1][0] - cum[q - 1]
        return t - cum[q]

    for b in ep["blocks"]:
        lt = b.get("_lt", [])
        if "_lw" in b:
            for L, ws in zip(lt, b["_lw"]):
                for w in ws:
                    a0, a1 = f(L + w["t"]), f(L + w["t"] + w["d"])
                    w["t"], w["d"] = a0 - f(L), max(0.05, a1 - a0)
        b["t"] = f(b["t"])
        b["_lt"] = [f(x) for x in lt]
    ep["captions"] = [[f(a), f(c), txt] for a, c, txt in ep.get("captions", [])]
    print(f"  pauses: shortened {len(cuts)} long pauses, saved {cum[-1]:.1f}s")
    return [(0.0, out)], f(tend)
