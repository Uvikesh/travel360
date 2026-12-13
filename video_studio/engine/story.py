"""Photo-story Shorts renderer (no map): "एक शहर, एक दिन" (city_day) and "बजट ट्रिप" (budget).

    python -m engine.story episodes/<name>.json [--preview] [--stills 1,5]

Each segment = one full-screen scene: the WHOLE photo (never cropped) on a blurred fill of itself, with a slow
Ken Burns push. Overlays: logo, clock + day-progress bar (city_day) or wallet meter (budget), place title,
cost pill, fact pill. Special segments: "hook" (big title), "recap" (list of all stops), "endcard"
(like/share/subscribe + next-video teaser).

Photos: engine.story.pick_photo(key, n) copies a Commons candidate to assets/photos/<key>.jpg and records its credit.
"""
import argparse
import json
import math
import multiprocessing as mp
import os
import shutil
import subprocess
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from . import audio, graphics

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PHOTOS = os.path.join(ROOT, "assets", "photos")
YELLOW = (255, 205, 30)
XF = 0.40   # crossfade seconds between scenes


def pick_photo(key, n, out_name=None):
    d = os.path.join(ROOT, "output", "commons", key)
    meta = json.load(open(os.path.join(d, "meta.json")))[n]
    os.makedirs(PHOTOS, exist_ok=True)
    out_name = out_name or f"{key}.jpg"
    shutil.copy(meta["file"], os.path.join(PHOTOS, out_name))
    cp = os.path.join(PHOTOS, "credits.json")
    creds = json.load(open(cp)) if os.path.exists(cp) else {}
    creds[out_name] = {k: meta[k] for k in ("title", "page", "license", "artist")}
    json.dump(creds, open(cp, "w"), ensure_ascii=False, indent=1)
    return out_name


def smooth(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def ease_out_back(x, s=1.7):
    x = min(1.0, max(0.0, x))
    return 1 + (s + 1) * (x - 1) ** 3 + s * (x - 1) ** 2


def _paste(dst, src, x, y):
    W, H = dst.size
    sx0, sy0 = max(0, -x), max(0, -y)
    dx0, dy0 = max(0, x), max(0, y)
    w, h = min(src.width - sx0, W - dx0), min(src.height - sy0, H - dy0)
    if w > 0 and h > 0:
        dst.alpha_composite(src.crop((sx0, sy0, sx0 + w, sy0 + h)), (dx0, dy0))


def _alpha(im, a):
    if a >= 0.999:
        return im
    im = im.copy()
    im.putalpha(im.getchannel("A").point(lambda v: int(v * a)))
    return im


def _pop(frame, img, cx, cy, dt, dur=0.4, fade_out=None):
    """Paste img centred at (cx, cy) with a pop-in starting when dt >= 0."""
    p = ease_out_back(dt / dur)
    if p <= 0.02:
        return
    a = 1.0 if fade_out is None else 1 - smooth(fade_out)
    if a <= 0:
        return
    w, h = max(2, int(img.width * p)), max(2, int(img.height * p))
    im = img if (w, h) == img.size else img.resize((w, h), Image.BILINEAR)
    _paste(frame, _alpha(im, a), int(cx - w / 2), int(cy - h / 2))


# ------------------------------------------------------------------ scene art
def _scene_layers(photo_path, W, H, box):
    """(background W×H RGBA, foreground card RGBA). The foreground shows the WHOLE photo."""
    im = grade(Image.open(photo_path).convert("RGB"))
    s = max(W / im.width, H / im.height) * 1.12
    bg = im.resize((int(im.width * s), int(im.height * s)), Image.BILINEAR)
    bg = bg.crop(((bg.width - int(W * 1.12)) // 2, (bg.height - int(H * 1.12)) // 2,
                  (bg.width + int(W * 1.12)) // 2, (bg.height + int(H * 1.12)) // 2))
    bg = bg.filter(ImageFilter.GaussianBlur(W / 40))
    bg = Image.fromarray((np.asarray(bg, np.float32) * 0.62).astype(np.uint8)).convert("RGBA")
    bw, bh = box
    k = min(bw / im.width, bh / im.height)
    fw, fh = int(im.width * k), int(im.height * k)
    fg = im.resize((fw, fh), Image.LANCZOS).convert("RGBA")
    r = int(W * 0.035)
    m = Image.new("L", (fw * 2, fh * 2), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, fw * 2 - 1, fh * 2 - 1), radius=r * 2, fill=255)
    fg.putalpha(m.resize((fw, fh), Image.LANCZOS))
    pad = int(W * 0.03)
    card = Image.new("RGBA", (fw + 2 * pad, fh + 2 * pad), (0, 0, 0, 0))
    sh = Image.new("L", card.size, 0)
    ImageDraw.Draw(sh).rounded_rectangle((pad, pad + pad // 2, pad + fw, pad + fh + pad // 2), radius=r, fill=150)
    sh = sh.filter(ImageFilter.GaussianBlur(pad / 2.5))
    card.alpha_composite(Image.merge("RGBA", [Image.new("L", card.size, 0)] * 3 + [sh]))
    ImageDraw.Draw(card).rounded_rectangle((pad - 5, pad - 5, pad + fw + 4, pad + fh + 4), radius=r + 4,
                                           fill=(255, 255, 255, 255))
    card.alpha_composite(fg, (pad, pad))
    return bg, card


def grade(im):
    """Gentle 'pro' look for Commons photos: auto levels (clip 0.5%), a bit more contrast, colour and sharpness."""
    from PIL import ImageEnhance, ImageOps
    im = ImageOps.autocontrast(im, cutoff=0.5, preserve_tone=True)
    im = ImageEnhance.Contrast(im).enhance(1.06)
    im = ImageEnhance.Color(im).enhance(1.12)
    return ImageEnhance.Sharpness(im).enhance(1.15)


_WCACHE = {}


def _wallet(left, budget, W):
    """Wallet meter: '👛 बचे ₹X' pill + a bar that empties (green → orange → red)."""
    left = int(round(left / 10.0) * 10)
    key = (left, budget, W)
    if key in _WCACHE:
        return _WCACHE[key]
    s = W / 1080
    pill = graphics.icon_pill("👛", f"बचे ₹{left}", size=int(52 * s), fill=(255, 255, 255))
    w, h = int(W * 0.50), int(24 * s)
    frac = max(0.0, min(1.0, left / budget))
    col = (60, 200, 90) if frac > 0.5 else (250, 160, 30) if frac > 0.2 else (235, 60, 50)
    bar = Image.new("RGBA", (w + 8, h + 12), (0, 0, 0, 0))
    d = ImageDraw.Draw(bar)
    d.rounded_rectangle((4, 8, w + 4, h + 8), radius=h // 2, fill=(0, 0, 0, 110))
    d.rounded_rectangle((4, 4, w + 4, h + 4), radius=h // 2, fill=(255, 255, 255, 230))
    if frac > 0.02:
        d.rounded_rectangle((7, 7, 4 + max(h, int(w * frac)) - 3, h + 1), radius=h // 2 - 3, fill=col + (255,))
    out = Image.new("RGBA", (max(pill.width, bar.width), pill.height + bar.height + 4), (0, 0, 0, 0))
    out.alpha_composite(pill, ((out.width - pill.width) // 2, 0))
    out.alpha_composite(bar, ((out.width - bar.width) // 2, pill.height + 4))
    if len(_WCACHE) < 400:
        _WCACHE[key] = out
    return out


def _clock(hour, size):
    """Analog clock face (RGBA) showing a fractional hour (e.g. 14.5 = 2:30)."""
    S = size * 3
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((6, 14, S - 6, S + 2), fill=(0, 0, 0, 110))
    d.ellipse((6, 6, S - 6, S - 6), fill=(255, 255, 255, 255), outline=YELLOW + (255,), width=S // 18)
    c = S / 2
    for k in range(12):
        a = math.radians(k * 30)
        r0, r1 = S * (0.36 if k % 3 else 0.32), S * 0.40
        d.line((c + r0 * math.sin(a), c - r0 * math.cos(a), c + r1 * math.sin(a), c - r1 * math.cos(a)),
               fill=(40, 30, 20, 255), width=S // 40)
    ah = math.radians((hour % 12) * 30)
    am = math.radians((hour % 1) * 360)
    d.line((c, c, c + S * 0.22 * math.sin(ah), c - S * 0.22 * math.cos(ah)), fill=(20, 16, 10, 255), width=S // 16)
    d.line((c, c, c + S * 0.33 * math.sin(am), c - S * 0.33 * math.cos(am)), fill=(220, 40, 40, 255), width=S // 26)
    d.ellipse((c - S / 22, c - S / 22, c + S / 22, c + S / 22), fill=(20, 16, 10, 255))
    return im.resize((size, size), Image.LANCZOS)


def _day_bar(frac, W):
    """Morning → night progress bar with a sun/moon marker at frac (0..1)."""
    w, h = int(W * 0.56), int(W * 0.022)
    im = Image.new("RGBA", (w + 60, h + 60), (0, 0, 0, 0))
    grad = np.zeros((h, w, 4), np.uint8)
    stops = [(0.0, (255, 214, 120)), (0.45, (120, 200, 255)), (0.75, (255, 130, 60)), (1.0, (60, 50, 140))]
    xs = np.linspace(0, 1, w)
    for ch in range(3):
        grad[..., ch] = np.interp(xs, [s for s, _ in stops], [c[ch] for _, c in stops])[None, :]
    grad[..., 3] = 255
    g = Image.fromarray(grad, "RGBA")
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, w - 1, h - 1), radius=h // 2, fill=255)
    g.putalpha(m)
    ImageDraw.Draw(im).rounded_rectangle((26, 32, 34 + w, 32 + h + 8), radius=h, fill=(0, 0, 0, 90))
    im.alpha_composite(g, (30, 30))
    x = 30 + int(frac * w)
    r = int(h * 1.25)
    col = (255, 196, 30) if frac < 0.8 else (235, 235, 255)
    d = ImageDraw.Draw(im)
    d.ellipse((x - r, 30 + h // 2 - r, x + r, 30 + h // 2 + r), fill=col + (255,), outline=(255, 255, 255, 255), width=4)
    return im


# ------------------------------------------------------------------ timeline
class Story:
    def __init__(self, ep, W, H):
        self.ep, self.W, self.H = ep, W, H
        self.scenes, self.voice, self.sfx, self.captions = [], [], [], []
        s = W / 1080
        self.s = s
        from . import gemini_tts
        pre = gemini_tts.narrate(ep)
        t = 0.0
        gap = ep.get("gap", 0.05)
        spent = 0
        for si, seg in enumerate(ep["segments"]):
            wav, dur, words = pre[si]
            self.voice.append((t, wav))
            self.captions.append((t, t + dur, seg["text"]))
            sc = {"seg": seg, "t0": t, "t1": t + dur + gap, "spent_before": spent}
            if seg.get("cost"):
                spent += seg["cost"]
            sc["spent_after"] = spent
            box = (int(W * 0.90), int(H * 0.50))
            if seg.get("photo"):
                sc["bg"], sc["card"] = _scene_layers(os.path.join(PHOTOS, seg["photo"]), W, H, box)
            if seg.get("place"):
                sc["title"] = graphics.title_text(seg["place"], int(96 * s), fill=YELLOW)
            if seg.get("time"):
                sc["time"] = graphics.label_pill(seg["time"], size=int(50 * s), fill=(255, 255, 255))
            if "cost" in seg:
                txt = seg.get("cost_label") or (f"₹{seg['cost']}" if seg["cost"] else "फ़्री")
                sc["cost"] = graphics.icon_pill(seg.get("cost_icon", "🎟️"), txt, size=int(50 * s))
            if seg.get("fact"):
                sc["fact"] = graphics.icon_pill("💡", seg["fact"], size=int(44 * s), fill=YELLOW,
                                                outline=(255, 255, 255))
            if seg.get("hook") and seg["hook"].get("full", True) and seg.get("photo"):
                im = grade(Image.open(os.path.join(PHOTOS, seg["photo"])).convert("RGB"))
                k = max(W * 1.15 / im.width, H * 1.15 / im.height)
                im = im.resize((int(im.width * k), int(im.height * k)), Image.LANCZOS)
                fx = seg["hook"].get("focus_x", 0.5)
                x0 = int(min(max(fx * im.width - W * 1.15 / 2, 0), im.width - W * 1.15))
                y0 = (im.height - int(H * 1.15)) // 2
                sc["full"] = im.crop((x0, y0, x0 + int(W * 1.15), y0 + int(H * 1.15))).convert("RGBA")
                g = np.zeros((H, 1), np.float32)
                ys = np.linspace(0, 1, H)[:, None]
                g = np.clip((ys - 0.5) / 0.5, 0, 1) ** 1.3 * 215 + np.clip((0.22 - ys) / 0.22, 0, 1) * 120
                sc["shade"] = Image.fromarray(np.dstack([np.zeros((H, W, 3), np.uint8),
                                                         np.repeat(g, W, 1).astype(np.uint8)]), "RGBA")
                if seg["hook"].get("badge"):
                    b = graphics.icon_pill(seg["hook"].get("badge_icon", "🔥"), seg["hook"]["badge"], size=int(64 * s),
                                           fill=(235, 45, 45), fg=(255, 255, 255), outline=(255, 255, 255))
                    sc["badge"] = b.rotate(6, resample=Image.BICUBIC, expand=True)
            if seg.get("hook"):
                sc["hook"] = [graphics.title_text(l, int(c * s), fill=YELLOW if k % 2 else (255, 255, 255))
                              for k, (l, c) in enumerate(zip(seg["hook"]["lines"], seg["hook"].get("sizes", [110, 170])))]
                if seg["hook"].get("pill"):
                    sc["hook_pill"] = graphics.icon_pill(seg["hook"].get("pill_icon", "⏰"), seg["hook"]["pill"], size=int(50 * s))
            if seg.get("recap"):
                sc["recap"] = self._recap_rows(si)
                sc["recap_head"] = graphics.title_text(seg["recap"].get("title", "पूरा प्लान"), int(92 * s), fill=YELLOW)
                sc["recap_total"] = graphics.icon_pill("💰", seg["recap"]["total"], size=int(56 * s), fill=YELLOW,
                                                       outline=(255, 255, 255))
            self.sfx.append((t, "whoosh" if si else "pop"))
            if seg.get("cost"):
                self.sfx.append((t + 0.6, "pop"))
            self.scenes.append(sc)
            t += dur + gap
        self.duration = t + ep.get("tail", 0.6)
        self.scenes[-1]["t1"] = self.duration
        self.hours = [sc["seg"].get("clock") for sc in self.scenes]
        self._init_endcard()
        lg = Image.open(os.path.join(ROOT, ep["logo"])).convert("RGBA")
        self.logo_src = lg
        sz = int(ep.get("logo_size", 150) * s)
        self.logo = lg.resize((sz, sz), Image.LANCZOS)

    def _recap_rows(self, upto):
        rows = []
        for seg in self.ep["segments"][:upto]:
            if not seg.get("place"):
                continue
            txt = f"{seg.get('time', '')}  •  {seg['place']}"
            cost = seg.get("recap_cost") or (seg.get("cost_label") if not self.ep.get("budget") else None) \
                or (f"₹{seg['cost']}" if seg.get("cost") else "फ़्री")
            left = graphics.label_pill(txt, size=int(44 * self.s), fill=(255, 255, 255))
            right = graphics.label_pill(cost, size=int(44 * self.s))
            if left.width + right.width > self.W * 0.86:     # too long -> short cost so the pills never overlap
                right = graphics.label_pill(f"₹{seg['cost']}" if seg.get("cost") else "फ़्री", size=int(44 * self.s))
            rows.append((left, right))
        return rows

    def _init_endcard(self):
        ec, s = self.ep["endcard"], self.s
        self.ec = {
            "title": graphics.title_text(ec.get("title", "वीडियो पसंद आया?"), int(80 * s), fill=YELLOW),
            "buttons": [graphics.icon_pill(e, t, size=int(56 * s)) for e, t in
                        ec.get("buttons", [["👍", "लाइक"], ["🔁", "शेयर"], ["🔔", "सब्सक्राइब"]])],
            "next_head": graphics.title_text("अगली वीडियो 👉".replace(" 👉", ""), int(58 * s)),
            "next": graphics.icon_pill("🎬", ec["next"], size=int(54 * s), fill=YELLOW, outline=(255, 255, 255)),
            "ask": graphics.icon_pill("💬", ec.get("ask", "अगली वीडियो किस पर बनाएँ?"), size=int(46 * s)),
            "ask2": graphics.title_text(ec.get("ask2", "कमेंट करके बताओ"), int(56 * s)),
        }

    def scene_at(self, t):
        for k, sc in enumerate(self.scenes):
            if t < sc["t1"]:
                return k
        return len(self.scenes) - 1

    def hour_at(self, t):
        """Clock hour, sweeping between stops during the first 0.8 s of a scene."""
        k = self.scene_at(t)
        cur = self.hours[k]
        if cur is None:
            return None
        prev = next((h for h in reversed(self.hours[:k]) if h is not None), None)
        if prev is None:
            return cur
        p = smooth((t - self.scenes[k]["t0"]) / 0.8)
        return prev + (cur - prev) * p


# ------------------------------------------------------------------ frames
G = {}


def _photo_layer(sc, t, W, H):
    frame = Image.new("RGBA", (W, H), (20, 16, 30, 255))
    if "bg" not in sc:
        return frame
    u = (t - sc["t0"]) / max(1.0, sc["t1"] - sc["t0"])
    bz = 1.0 + 0.06 * u
    bg = sc["bg"]
    cw, ch = int(bg.width / bz * 1.0 / 1.0), int(bg.height / bz)
    x0, y0 = (bg.width - cw) // 2, (bg.height - ch) // 2
    frame.alpha_composite(bg.crop((x0, y0, x0 + cw, y0 + ch)).resize((W, H), Image.BILINEAR))
    if "full" in sc:                      # hook: sharp full-screen photo, fast punch-out zoom 1.15 -> 1.0
        f = sc["full"]
        z = 1.0 + 0.15 * (1 - min(1, (t - sc["t0"]) / 2.2)) ** 2
        cw, ch = int(W * z), int(H * z)
        x0, y0 = (f.width - cw) // 2, (f.height - ch) // 2
        frame.alpha_composite(f.crop((x0, y0, x0 + cw, y0 + ch)).resize((W, H), Image.BILINEAR))
        frame.alpha_composite(sc["shade"])
        return frame
    if sc["seg"].get("endcard"):
        return frame                      # end card: blurred photo only, no card behind the buttons
    card = sc["card"]
    z = 0.95 + 0.05 * smooth(u)          # whole photo always stays inside the frame
    cy = H * sc["seg"].get("photo_y", 0.47)
    im = card.resize((int(card.width * z), int(card.height * z)), Image.BILINEAR)
    _paste(frame, im, (W - im.width) // 2, int(cy - im.height / 2))
    return frame


def render_frame(i):
    st, W, H, fps = G["st"], G["W"], G["H"], G["fps"]
    t = i / fps
    k = st.scene_at(t)
    sc = st.scenes[k]
    frame = _photo_layer(sc, t, W, H)
    if k > 0 and t - sc["t0"] < XF and "bg" in sc:
        prev = _photo_layer(st.scenes[k - 1], t, W, H)
        a = smooth((t - sc["t0"]) / XF)
        frame = Image.blend(prev, frame, a)
    dt = t - sc["t0"]
    s = st.s
    seg = sc["seg"]

    if seg.get("endcard"):
        _endcard(st, frame, dt, W, H)
        return frame.convert("RGB").tobytes()

    # top bar: logo + clock + day progress
    frame.alpha_composite(st.logo, (int(24 * s), int(40 * s)))
    budget = st.ep.get("budget")
    if budget and not seg.get("recap"):
        cost = seg.get("cost") or 0
        left = budget - sc["spent_before"] - cost * smooth((dt - 0.6) / 0.9)
        wl = _wallet(left, budget, W)
        frame.alpha_composite(wl, (W - wl.width - int(26 * s), int(44 * s)))
        if "time" in sc:
            _pop(frame, sc["time"], W - wl.width / 2 - 26 * s, 44 * s + wl.height + 14 * s + sc["time"].height / 2, dt, 0.35)
    series = st.ep.get("series")
    if series and not seg.get("recap"):
        if "series_badge" not in G:
            G["series_badge"] = graphics.icon_pill(series.get("icon", "📅"), f"भाग {series['part']}/{series['of']}",
                                                  size=int(46 * s), fill=(235, 45, 45), fg=(255, 255, 255),
                                                  outline=(255, 255, 255))
        sb = G["series_badge"]
        frame.alpha_composite(sb, (W - sb.width - int(22 * s), int(44 * s)))
        if "time" in sc:
            _pop(frame, sc["time"], min(W - sb.width / 2 - 22 * s, W - sc["time"].width / 2 - 22 * s), 44 * s + sb.height + 14 * s + sc["time"].height / 2, dt, 0.35)
    hr = None if (budget or series) else st.hour_at(t)
    if hr is not None and not seg.get("recap"):
        csz = int(150 * s)
        frame.alpha_composite(_clock(hr, csz), (W - csz - int(30 * s), int(40 * s)))
        h0, h1 = st.ep.get("day_hours", [6, 20])
        bar = _day_bar(min(1, max(0, (hr - h0) / (h1 - h0))), W)
        frame.alpha_composite(bar, (int(W * 0.5 - bar.width / 2 + 0 * s), int(100 * s)))
        if "time" in sc:
            _pop(frame, sc["time"], W / 2, 175 * s + sc["time"].height / 2, dt, 0.35)

    if "hook" in sc:
        # visible on the very first frame (the frame Shorts viewers decide on), with a quick punch
        punch = 1.0 + 0.10 * (1 - smooth(dt / 0.35))
        y = H * (0.70 if "full" in sc else 0.76)
        for k2, im in enumerate(sc["hook"]):
            img = im if punch == 1.0 else im.resize((int(im.width * punch), int(im.height * punch)), Image.BILINEAR)
            _paste(frame, img, int(W / 2 - img.width / 2), int(y - img.height / 2))
            y += im.height * 0.95
        if "badge" in sc:
            b = sc["badge"]
            wob = 1.0 + 0.05 * math.sin(dt * 7)
            img = b.resize((int(b.width * wob), int(b.height * wob)), Image.BILINEAR)
            _paste(frame, img, int(W / 2 - img.width / 2), int(H * 0.53 - img.height / 2))
        if "hook_pill" in sc:
            _paste(frame, sc["hook_pill"], int(W / 2 - sc["hook_pill"].width / 2), int(H * 0.17))

    if "title" in sc:
        _pop(frame, sc["title"], W / 2, H * 0.775, dt - 0.1, 0.4)
    if "cost" in sc and "fact" in sc:
        _pop(frame, sc["cost"], W / 2, H * 0.85, dt - 0.6, 0.35)
        _pop(frame, sc["fact"], W / 2, H * 0.925, dt - 1.1, 0.35)
    elif "cost" in sc:
        _pop(frame, sc["cost"], W / 2, H * 0.865, dt - 0.6, 0.35)
    elif "fact" in sc:
        _pop(frame, sc["fact"], W / 2, H * 0.865, dt - 0.6, 0.35)

    if "recap" in sc:
        dim = Image.new("RGBA", (W, H), (10, 8, 24, int(170 * smooth(dt / 0.3))))
        frame.alpha_composite(dim)
        _pop(frame, sc["recap_head"], W / 2, H * 0.17, dt, 0.4)
        n = len(sc["recap"])
        step = min(H * 0.075, H * 0.56 / max(1, n))
        for r, (left, right) in enumerate(sc["recap"]):
            y = H * 0.27 + r * step
            x_l = W * 0.06 + left.width / 2
            _pop(frame, left, x_l, y, dt - 0.25 - 0.12 * r, 0.3)
            _pop(frame, right, W * 0.94 - right.width / 2, y, dt - 0.35 - 0.12 * r, 0.3)
        _pop(frame, sc["recap_total"], W / 2, H * 0.27 + n * step + H * 0.04, dt - 0.4 - 0.12 * n, 0.45)
    return frame.convert("RGB").tobytes()


def _endcard(st, frame, dt, W, H):
    ec = st.ec
    frame.alpha_composite(Image.new("RGBA", (W, H), (8, 6, 20, int(185 * smooth(dt / 0.4)))))
    sz = int(W * 0.36)
    _pop(frame, st.logo_src.resize((sz, sz), Image.LANCZOS), W / 2, H * 0.17, dt, 0.5)
    _pop(frame, ec["title"], W / 2, H * 0.31, dt - 0.3)
    for k, b in enumerate(ec["buttons"]):
        pulse = 1.0 + 0.04 * math.sin((dt - 0.6 - 0.15 * k) * 6) if dt > 1.2 else 1.0
        img = b if pulse == 1.0 else b.resize((int(b.width * pulse), int(b.height * pulse)), Image.BILINEAR)
        _pop(frame, img, W / 2, H * (0.395 + 0.068 * k), dt - 0.5 - 0.15 * k)
    _pop(frame, ec["next_head"], W / 2, H * 0.62, dt - 1.0)
    pulse = 1.0 + 0.05 * math.sin((dt - 1.6) * 5) if dt > 1.6 else 1.0
    nx = ec["next"] if pulse == 1.0 else ec["next"].resize((int(ec["next"].width * pulse), int(ec["next"].height * pulse)))
    _pop(frame, nx, W / 2, H * 0.685, dt - 1.15)
    _pop(frame, ec["ask"], W / 2, H * 0.81, dt - 1.5)
    _pop(frame, ec["ask2"], W / 2, H * 0.875, dt - 1.7)


# ------------------------------------------------------------------ thumbnail
def thumbnail(ep, st, out):
    W, H = 1080, 1920
    th = ep["thumbnail"]
    bg, card = _scene_layers(os.path.join(PHOTOS, th["photo"]), W, H, (int(W * 0.92), int(H * 0.52)))
    frame = bg.copy()
    _paste(frame, card, (W - card.width) // 2, int(H * 0.50 - card.height / 2))
    y = 70
    for line, col in zip(th["lines"], th.get("colors", ["white", "yellow"])):
        im = graphics.title_text(line, th.get("size", 130), fill=YELLOW if col == "yellow" else (255, 255, 255))
        frame.alpha_composite(im, ((W - im.width) // 2, y))
        y += im.height - 10
    if th.get("clock") is not None:
        c = _clock(th["clock"], 220)
        frame.alpha_composite(c, (W - 250, int(H * 0.50 + card.height / 2 - 150)))
    if th.get("pill"):
        p = graphics.icon_pill(th.get("pill_icon", "💰"), th["pill"], size=66, fill=YELLOW, outline=(255, 255, 255))
        frame.alpha_composite(p, ((W - p.width) // 2, int(H * 0.50 + card.height / 2 + 60)))
    lg = st.logo_src.resize((210, 210), Image.LANCZOS)
    frame.alpha_composite(lg, (30, H - 250))
    frame.convert("RGB").save(out, quality=92)


def _ts(s):
    h, m = int(s // 3600), int(s % 3600 // 60)
    return f"{h:02d}:{m:02d}:{s % 60:06.3f}".replace(".", ",")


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
    st = Story(ep, W, H)
    G.update(st=st, W=W, H=H, fps=fps)
    print(f"duration {st.duration:.1f}s, scenes at " + ", ".join(f"{sc['t0']:.1f}" for sc in st.scenes))
    if args.stills:
        for x in args.stills.split(","):
            Image.frombytes("RGB", (W, H), render_frame(int(float(x) * fps))).save(
                os.path.join(outdir, f"still_{float(x):05.1f}.png"))
        print("stills ->", outdir)
        return
    clips = [(t, audio.read_wav(p)) for t, p in st.voice]
    lib = {"whoosh": audio.whoosh(), "pop": audio.pop()}
    music = audio.music_bed(st.duration, bpm=ep.get("bpm", 104), seed=ep.get("music_seed", 2))
    wav = audio.mix(st.duration, clips, [(t, lib[k]) for t, k in st.sfx], music, ep.get("music_gain_db", -21),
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
