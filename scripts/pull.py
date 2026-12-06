"""Stream Farm live stats puller. Runs in GitHub Actions every 30 minutes (and can run locally).
TikTok: every video's views/likes (yt-dlp --impersonate chrome) + followers from the public profile.
YouTube: each Short's views (yt-dlp) + subscribers from the channel page.
Instagram + campaign money: read from data/manual.json (IG needs a login; updated from the laptop).
Writes data/stats.json and appends a reading to data/history.json. A platform that fails keeps its last values."""
import json, os, re, subprocess, sys, statistics, datetime as dt, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
TT = "streamfarmhq"
YT_CHANNEL = "UCAzjez94kxPrUx-RelQ5hxw"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
NOW = dt.datetime.now(dt.timezone.utc)


def load(name, default):
    p = os.path.join(DATA, name)
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else default


def ytdlp(*args, timeout=300):
    r = subprocess.run([sys.executable, "-m", "yt_dlp", "--no-warnings", *args], capture_output=True, timeout=timeout)
    return r.stdout.decode("utf-8", "ignore")


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en"})
    return urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")


def tiktok():
    ents = []
    for _ in range(3):
        try:
            ents = [e for e in json.loads(ytdlp("--impersonate", "chrome", "--flat-playlist", "-J", f"https://www.tiktok.com/@{TT}")).get("entries") or [] if e]
        except ValueError:
            ents = []
        if ents:
            break
    if not ents:
        raise RuntimeError("no TikTok videos returned")
    vids = []
    for e in ents:
        ts = e.get("timestamp") or (int(e["id"]) >> 32)
        vids.append({"id": e["id"], "ts": ts, "views": int(e.get("view_count") or 0), "likes": int(e.get("like_count") or 0),
                     "caption": (e.get("title") or "").split(" #")[0].strip()[:90],
                     "url": f"https://www.tiktok.com/@{TT}/video/{e['id']}"})
    vids.sort(key=lambda v: v["ts"])
    prof = {}
    try:
        h = get(f"https://www.tiktok.com/@{TT}")
        for k, name in [("followerCount", "followers"), ("heartCount", "likes")]:
            m = re.search(r'"%s":(\d+)' % k, h)
            if m:
                prof[name] = int(m.group(1))
    except Exception as ex:
        print("tiktok profile:", ex)
    return vids, prof


def youtube():
    ids = []
    for line in ytdlp("--flat-playlist", "--print", "id", f"https://www.youtube.com/channel/{YT_CHANNEL}/shorts").split():
        if re.fullmatch(r"[\w-]{11}", line):
            ids.append(line)
    if not ids:
        raise RuntimeError("no YouTube Shorts listed")
    shorts = []
    for vid in ids:
        out = ytdlp("--skip-download", "--print", "%(view_count)s|%(timestamp)s|%(title)s", f"https://www.youtube.com/shorts/{vid}", timeout=90).strip()
        if not out or "|" not in out:
            continue
        v, ts, title = out.split("|", 2)
        shorts.append({"id": vid, "ts": int(ts) if ts.isdigit() else None, "views": int(v) if v.isdigit() else 0,
                       "caption": title.split(" #")[0].strip()[:90], "url": f"https://www.youtube.com/shorts/{vid}"})
    if not shorts:
        raise RuntimeError("YouTube blocked this server; numbers come from the laptop")
    subs = None
    try:
        h = get(f"https://www.youtube.com/channel/{YT_CHANNEL}")
        m = re.search(r'"(\d[\d.,]*[KM]?) subscribers?"', h)
        subs = m.group(1) if m else ("0" if "No subscribers" in h else None)
    except Exception as ex:
        print("youtube subs:", ex)
    return sorted(shorts, key=lambda s: s["ts"] or 0), subs


def summary(views):
    return {"posts": len(views), "views": sum(views), "median": int(statistics.median(views)) if views else 0,
            "best": max(views) if views else 0, "over_1k": sum(v >= 1000 for v in views), "over_10k": sum(v >= 10000 for v in views)}


def main():
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
    old = load("stats.json", {})
    manual = load("manual.json", {})
    if only == "youtube":
        out = {"updated_utc": old.get("updated_utc"), "errors": old.get("errors", [])}
    else:
        out = {"updated_utc": NOW.isoformat(timespec="seconds"), "errors": []}
    try:
        if only == "youtube":
            raise RuntimeError("skipped")
        vids, prof = tiktok()
        out["tiktok"] = {"followers": prof.get("followers", old.get("tiktok", {}).get("followers")),
                         "likes": prof.get("likes"), **summary([v["views"] for v in vids]), "videos": vids,
                         "checked_utc": out["updated_utc"]}
    except Exception as ex:
        if str(ex) != "skipped":
            out["errors"].append(f"TikTok: {ex}")
        out["tiktok"] = old.get("tiktok", {})
    try:
        if os.environ.get("GITHUB_ACTIONS"):
            raise RuntimeError("blocked: YouTube refuses cloud servers, the laptop updates it")
        shorts, subs = youtube()
        out["youtube"] = {"subscribers": subs, **summary([s["views"] for s in shorts]), "videos": shorts,
                          "checked_utc": NOW.isoformat(timespec="seconds")}
    except Exception as ex:
        if "blocked" not in str(ex):
            out["errors"].append(f"YouTube: {ex}")
        out["youtube"] = old.get("youtube", {})
    ig = manual.get("instagram", {})
    rv = ig.get("reel_views") or []
    out["instagram"] = {"followers": ig.get("followers"), **summary(rv), "posts": ig.get("posts"),
                        "window": f"latest {len(rv)} reels", "checked_utc": ig.get("checked_utc")}
    out["money"] = manual.get("money", {"approved_usd": 0})
    json.dump(out, open(os.path.join(DATA, "stats.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    hist = load("history.json", [])
    hist.append({"t": out["updated_utc"], "tt_followers": out["tiktok"].get("followers"), "tt_views": out["tiktok"].get("views"),
                 "tt_best": out["tiktok"].get("best"), "yt_views": out["youtube"].get("views"),
                 "ig_followers": out["instagram"].get("followers")})
    json.dump(hist[-3000:], open(os.path.join(DATA, "history.json"), "w", encoding="utf-8"))
    print(json.dumps({k: out[k].get("views") for k in ("tiktok", "youtube", "instagram")}), out["errors"])


if __name__ == "__main__":
    main()
