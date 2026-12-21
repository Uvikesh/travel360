"""Pre-render voice check: no two narration clips may play at the same time ("double voice").

    python -m engine.voicecheck episodes/<name>.json      (uses the TTS cache; exits 1 on any overlap)
"""
import json
import sys

from . import audio
from .longform import build_voice


def overlaps(ep):
    clips, _ = build_voice(ep, gap_line=0.0, gap_block=0.0, lead=0.1, gap_part=0.8)
    cl = sorted(clips, key=lambda c: c[0])
    bad = []
    for a, b in zip(cl, cl[1:]):
        end = a[0] + len(a[1]) / audio.SR
        if end > b[0] + 0.02:
            bad.append((round(a[0], 2), round(end - b[0], 2)))
    return bad


if __name__ == "__main__":
    bad = overlaps(json.load(open(sys.argv[1], encoding="utf-8")))
    print("OVERLAPS (start, seconds):", bad if bad else "none")
    sys.exit(1 if bad else 0)
