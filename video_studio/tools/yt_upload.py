"""Upload the planned long videos to YouTube as scheduled (private + publishAt) via the YouTube Data API.
The OAuth bearer token is never in this file: the session's network proxy adds it for www.googleapis.com.
    python3 tools/yt_upload.py [--only <ep>] [--dry]
Writes tools/yt_uploaded.json (episode -> video id) so a re-run skips finished uploads."""
import argparse, datetime as dt, json, os, re, urllib.request, urllib.error
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
API = "https://www.googleapis.com"
HDR = {"Authorization": "Bearer proxy-injects-real-token"}


def req(method, url, data=None, headers=None, raw=False):
    h = dict(HDR, **(headers or {}))
    r = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(r, timeout=600) as resp:
            body = resp.read()
            return resp, (body if raw else (json.loads(body) if body else {}))
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{method} {url.split('?')[0]} -> {e.code}: {e.read().decode()[:600]}")


def meta(item):
    out = os.path.join(ROOT, "output", item["ep"])
    txt = open(os.path.join(out, "youtube.txt"), encoding="utf-8").read()
    desc = re.search(r"DESCRIPTION:\n(.*?)\n\nTAGS:", txt, re.S).group(1).strip()
    full = item["lead"] + "\n\n" + desc
    # compact: lead + chapters + credits/licences + hashtags (attribution is always kept, never truncated)
    keep = [b for b in desc.split("\n\n") if b.startswith(("CHAPTERS", "फ़ोटो क्रेडिट", "नक्शा", "आवाज़", "🔔", "#"))
            or "Wikimedia Commons" in b or "commons.wikimedia" in b]
    compact = item["lead"] + "\n\n" + "\n\n".join(keep)
    desc = full if len(full) <= 4900 else compact
    t = dt.datetime.strptime(item["publish_ist"], "%Y-%m-%d %H:%M") - dt.timedelta(hours=5, minutes=30)
    item["_compact"] = compact
    return out, {
        "snippet": {"title": item["title"][:100], "description": desc, "tags": item["tags"],
                    "categoryId": "19", "defaultLanguage": "hi", "defaultAudioLanguage": "hi"},
        "status": {"privacyStatus": "private", "publishAt": t.strftime("%Y-%m-%dT%H:%M:%SZ"),
                   "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True, "embeddable": True},
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    plan = json.load(open(os.path.join(ROOT, "tools", "yt_plan.json"), encoding="utf-8"))
    donef = os.path.join(ROOT, "tools", "yt_uploaded.json")
    done = json.load(open(donef)) if os.path.exists(donef) else {}
    for item in plan:
        ep = item["ep"]
        if (a.only and ep != a.only) or ep in done:
            continue
        out, body = meta(item)
        mp4 = os.path.join(out, ep + ".mp4")
        print(f"{ep}: '{body['snippet']['title']}' publishAt {body['status']['publishAt']} "
              f"({os.path.getsize(mp4) / 1e6:.0f} MB, desc {len(body['snippet']['description'])})", flush=True)
        if a.dry:
            continue
        hdr = {"Content-Type": "application/json; charset=UTF-8", "X-Upload-Content-Type": "video/mp4",
               "X-Upload-Content-Length": str(os.path.getsize(mp4))}
        url = API + "/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status"
        try:
            resp, _ = req("POST", url, json.dumps(body).encode(), hdr)
        except SystemExit as e:
            if "escription" not in str(e) or body["snippet"]["description"] == item["_compact"]:
                raise
            print("  description refused, using the compact one:", str(e)[:160])
            body["snippet"]["description"] = item["_compact"]
            resp, _ = req("POST", url, json.dumps(body).encode(), hdr)
        loc = resp.headers["Location"]
        with open(mp4, "rb") as f:
            _, v = req("PUT", loc, f.read(), {"Content-Type": "video/mp4"})
        vid = v["id"]
        print("  uploaded", vid, flush=True)
        done[ep] = vid
        json.dump(done, open(donef, "w"), indent=1)
        th = os.path.join(out, ep + "_thumbnail.jpg")
        with open(th, "rb") as f:
            req("POST", API + f"/upload/youtube/v3/thumbnails/set?videoId={vid}", f.read(), {"Content-Type": "image/jpeg"})
        print("  thumbnail set", flush=True)
        srt = os.path.join(out, "captions.srt")
        if os.path.exists(srt):
            bnd = "storysparkbnd"
            cm = json.dumps({"snippet": {"videoId": vid, "language": "hi", "name": "हिन्दी"}})
            data = (f"--{bnd}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{cm}\r\n--{bnd}\r\n"
                    f"Content-Type: application/octet-stream\r\n\r\n").encode() + open(srt, "rb").read() + f"\r\n--{bnd}--".encode()
            try:
                req("POST", API + "/upload/youtube/v3/captions?uploadType=multipart&part=snippet", data,
                    {"Content-Type": f"multipart/related; boundary={bnd}"})
                print("  captions added", flush=True)
            except SystemExit as e:
                print("  captions skipped:", e)
    print("done:", done)


if __name__ == "__main__":
    main()
