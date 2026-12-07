#!/usr/bin/env python3
"""Find wallpapers on Wallhaven, review them, and add the approved ones to your collection.

The collection is $WALLSCOUT_ROOT, else walltag's wallpaper_root, else ~/Pictures/Wallpapers.
Your preferences and rejections live in <collection>/.wallscout, not in this project.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path


def collection_root():
    if os.environ.get("WALLSCOUT_ROOT"):
        return Path(os.environ["WALLSCOUT_ROOT"]).expanduser()
    config = Path(os.environ.get("XDG_CONFIG_HOME") or "~/.config").expanduser() / "walltag" / "config.json"
    if config.exists():
        configured = json.loads(config.read_text()).get("wallpaper_root")
        if configured:
            return Path(configured).expanduser()
    return Path("~/Pictures/Wallpapers").expanduser()


ROOT = collection_root()
DATA = ROOT / ".wallscout"
PREFERENCES = DATA / "preferences.json"
REJECTED = DATA / "rejected.txt"  # Wallhaven ids never to fetch again
REVIEW = os.environ.get("WALLSCOUT_REVIEW", "~/Pictures/wallpaper-review")
API = "https://wallhaven.cc/api/v1/search?"
RATIOS = {"horizontal": ["16x9", "16x10"], "vertical": ["9x16", "10x16"]}
SIZES = {"horizontal": [2560, 1440], "vertical": [1440, 2560]}  # width, height
EXT = {"image/jpeg": "jpg", "image/png": "png"}
DEFAULTS = {
    "likes": [],
    "dislikes": [],
    # null: not asked yet; false: not wanted; else {"min_resolution": [w, h], "ratios": [...]}
    "horizontal": None,
    "vertical": None,
    "tone": {"min_luma": 0.0, "max_luma": 1.0, "max_contrast": 1.0},
}


def write_atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    tmp.replace(path)


def preferences():
    saved = json.loads(PREFERENCES.read_text()) if PREFERENCES.exists() else {}
    merged = {**DEFAULTS, **saved}
    merged["tone"] = {**DEFAULTS["tone"], **saved.get("tone", {})}
    return merged


def save_preferences(prefs):
    write_atomic(PREFERENCES, json.dumps(prefs, indent=2, ensure_ascii=False) + "\n")


def screen_settings(orientation):
    """What was saved for this orientation, else the defaults."""
    prefs = preferences()
    if prefs[orientation]:
        return prefs[orientation]
    size = SIZES[orientation]
    if "min_resolution" in prefs:  # saved by an earlier version: long side, short side
        size = sorted(prefs["min_resolution"], reverse=orientation == "horizontal")
    return {"min_resolution": size, "ratios": RATIOS[orientation]}


def resolution(text):
    if text == "none":
        return False
    match = re.fullmatch(r"([1-9]\d*)x([1-9]\d*)", text)
    if not match:
        raise argparse.ArgumentTypeError(f"expected WIDTHxHEIGHT or none, got {text!r}")
    return [int(match[1]), int(match[2])]


def ratio_list(text):
    ratios = text.split(",")
    if not all(re.fullmatch(r"[1-9]\d*x[1-9]\d*", r) for r in ratios):
        raise argparse.ArgumentTypeError(f"expected ratios like 16x9,21x9, got {text!r}")
    return ratios


def wall_id(name):
    return re.match(r"wallhaven-([a-z0-9]{6})", name).group(1)


def rejected_ids():
    return set(REJECTED.read_text().split()) if REJECTED.exists() else set()


def set_rejected(ids, rejected=True):
    current = rejected_ids()
    updated = current | set(ids) if rejected else current - set(ids)
    if updated != current:
        DATA.mkdir(parents=True, exist_ok=True)
        REJECTED.write_text("".join(f"{i}\n" for i in sorted(updated)))


def sync_rejected(review):
    """Record rejections from the review folder, including files deleted by hand."""
    path = review / "manifest.json"
    if not path.exists():
        return
    set_rejected(
        wall_id(name) for name, c in json.loads(path.read_text()).items()
        if c.get("status") == "rejected" or not (review / c["orientation"] / name).exists()
    )


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "wallpaper-fetch"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                return r.read()
        except OSError:
            if attempt == 3:
                raise
            time.sleep(5 * (attempt + 1))


def owned_ids():
    return set(re.findall(r"wallhaven-([a-z0-9]{6})", " ".join(p.name for p in ROOT.rglob("wallhaven-*"))))


def tone(path):
    out = subprocess.run(
        ["magick", f"jpg:{path}", "-colorspace", "gray", "-format", "%[fx:mean] %[fx:standard_deviation]", "info:"],
        capture_output=True, text=True, check=True,
    ).stdout.split()
    return float(out[0]), float(out[1])


def search(args):
    themes = json.loads(Path(args.themes).read_text())
    work = Path(args.work)
    thumbs = work / "thumbs"
    thumbs.mkdir(parents=True, exist_ok=True)
    review = Path(args.review).expanduser()
    sync_rejected(review)
    pending = review / "manifest.json"
    queued = {wall_id(n) for n in json.loads(pending.read_text())} if pending.exists() else set()
    seen = owned_ids() | rejected_ids() | queued
    prefs = preferences()
    # Wallhaven can exclude single words; longer dislikes are judged by eye.
    excluded = "".join(f" -{d}" for d in prefs["dislikes"] if " " not in d)
    for key, value in prefs["tone"].items():
        if getattr(args, key) is None:
            setattr(args, key, value)
    found = {}
    orientations = args.orientation or [o for o in RATIOS if prefs[o] is not False]
    if not orientations:
        sys.exit("both orientations are turned off; see: wallscout screen --help")
    for orient in orientations:
        settings = screen_settings(orient)
        w, h = settings["min_resolution"]
        for theme in themes:
            query = urllib.parse.urlencode({
                "q": theme["query"] + excluded, "categories": theme.get("categories", "110"), "purity": "100",
                "atleast": f"{w}x{h}", "ratios": ",".join(settings["ratios"]), "sorting": "favorites",
            })
            data = json.loads(get(API + query))["data"]
            time.sleep(1.5)  # API limit is 45 requests per minute
            kept = []
            for item in data:
                if len(kept) >= args.per_theme:
                    break
                wid = item["id"]
                if not re.fullmatch(r"[a-z0-9]{6}", wid) or wid in seen or item["file_type"] not in EXT:
                    continue
                thumb = thumbs / f"{wid}.jpg"
                thumb.write_bytes(get(item["thumbs"]["original"]))
                mean, std = tone(thumb)
                if not (args.min_luma <= mean <= args.max_luma and std <= args.max_contrast):
                    continue
                seen.add(wid)
                kept.append(wid)
                found[wid] = {
                    "theme": theme["name"], "tags": theme["tags"], "orientation": orient,
                    "width": item["dimension_x"], "height": item["dimension_y"],
                    "url": item["path"], "type": item["file_type"], "page": item["url"],
                    "luma": round(mean, 2), "contrast": round(std, 2),
                }
            if kept:
                sheet = work / f"sheet-{orient}-{theme['name']}.jpg"
                cmd = ["magick", "montage"]
                for wid in kept:
                    cmd += ["-label", wid, f"jpg:{thumbs / (wid + '.jpg')}"]
                cmd += ["-tile", "4x", "-geometry", "300x300+6+6", "-pointsize", "18",
                        "-background", "#222", "-fill", "#ddd", str(sheet)]
                subprocess.run(cmd, check=True)
            print(f"{orient:10} {theme['name']:20} {len(kept)} candidates")
    (work / "candidates.json").write_text(json.dumps(found, indent=2))


def download(args):
    found = json.loads((Path(args.work) / "candidates.json").read_text())
    review = Path(args.review).expanduser()
    manifest_path = review / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    sync_rejected(review)
    blocked = rejected_ids()
    for wid in args.ids:
        if wid in blocked:
            print(f"skipped {wid}: rejected before")
            continue
        c = found[wid]
        name = f"wallhaven-{wid}_{c['width']}x{c['height']}_{c['theme']}.{EXT[c['type']]}"
        dest = review / c["orientation"] / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not c["url"].startswith("https://w.wallhaven.cc/"):
            sys.exit(f"unexpected download host: {c['url']}")
        dest.write_bytes(get(c["url"]))
        kind = "jpg" if dest.suffix == ".jpg" else "png"
        size = subprocess.run(["magick", "identify", "-format", "%w %h", f"{kind}:{dest}"],
                              capture_output=True, text=True, check=True).stdout.split()
        w, h = int(size[0]), int(size[1])
        min_w, min_h = screen_settings(c["orientation"])["min_resolution"]
        if w < min_w or h < min_h:
            dest.unlink()
            print(f"rejected {name}: only {w}x{h}")
            continue
        manifest[name] = c
        manifest_path.write_text(json.dumps(manifest, indent=2))
        print(f"{c['orientation']}/{name}")
        time.sleep(1)


def install_approved(review, dry_run=False):
    """Move approved wallpapers into the collection and tag them in walltag's metadata."""
    manifest_path = review / "manifest.json"
    if not manifest_path.exists():
        print(f"Nothing to install from {review}")
        return
    manifest = json.loads(manifest_path.read_text())
    meta_path = ROOT / ".walltag" / "metadata.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {"version": 1, "wallpapers": {}}
    if not dry_run:
        sync_rejected(review)
    moves = []
    undecided = 0
    for name, c in manifest.items():
        src = review / c["orientation"] / name
        if not src.exists():
            continue  # rejected, or deleted by hand
        if c.get("status") != "approved":
            undecided += 1
            continue
        if (ROOT / name).exists():
            print(f"skipped {name}: already in {ROOT}")
            continue
        tags = sorted(set(c["tags"]) | ({"vertical"} if c["orientation"] == "vertical" else set()))
        moves.append((src, name, tags))
    for src, name, tags in moves:
        print(f"{name}: {', '.join(tags)}")
        if not dry_run:
            ROOT.mkdir(parents=True, exist_ok=True)
            shutil.move(src, ROOT / name)
            meta["wallpapers"][name] = {"tags": tags, "favorite": False}
            del manifest[name]  # installed, so its absence is not a rejection
            # Saved per file, so an interrupted run never loses track of one.
            meta["wallpapers"] = dict(sorted(meta["wallpapers"].items()))
            write_atomic(meta_path, json.dumps(meta, indent=2, ensure_ascii=False))
            write_atomic(manifest_path, json.dumps(manifest, indent=2))
    print(f"{len(moves)} wallpapers {'would be ' if dry_run else ''}installed into {ROOT}")
    if undecided:
        print(f"{undecided} not yet approved or rejected; left in {review}")
    if moves and not dry_run and subprocess.run(["pgrep", "-x", "walltag"], capture_output=True).returncode == 0:
        print("walltag is running: restart it, and check the new tags are still there")


def install(args):
    install_approved(Path(args.review).expanduser(), args.dry_run)


def opinion(args):
    """like, dislike and forget: one entry per phrase, never in both lists."""
    prefs = preferences()
    for raw in args.items:
        item = " ".join(raw.lower().split()).lstrip("-")
        if not item:
            continue
        for key in ("likes", "dislikes"):
            prefs[key] = [x for x in prefs[key] if x != item]
        if args.list:
            prefs[args.list].append(item)
    save_preferences(prefs)
    show(args)


def set_tone(args):
    prefs = preferences()
    for key in prefs["tone"]:
        if getattr(args, key) is not None:
            prefs["tone"][key] = getattr(args, key)
    save_preferences(prefs)
    show(args)


def set_screen(args):
    prefs = preferences()
    for orient, size, ratios in (("horizontal", args.horizontal, args.ratios),
                                 ("vertical", args.vertical, args.vertical_ratios)):
        if size is False:
            prefs[orient] = False
        elif size or ratios:
            current = screen_settings(orient)
            prefs[orient] = {"min_resolution": size or current["min_resolution"],
                             "ratios": ratios or current["ratios"]}
    if prefs["horizontal"] is not None and prefs["vertical"] is not None:
        prefs.pop("min_resolution", None)  # replaced by the per-orientation settings
    save_preferences(prefs)
    show(args)


def show(_args):
    print(json.dumps(preferences(), indent=2, ensure_ascii=False))


def tags(_args):
    path = ROOT / ".walltag" / "metadata.json"
    entries = json.loads(path.read_text())["wallpapers"].values() if path.exists() else []
    print("\n".join(sorted({t for e in entries for t in e["tags"]})))


def main():
    p = argparse.ArgumentParser(prog="wallscout", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(required=True)
    for name, target, text in (("like", "likes", "remember something you like"),
                               ("dislike", "dislikes", "remember something to avoid"),
                               ("forget", None, "remove from both lists")):
        o = sub.add_parser(name, help=text)
        o.add_argument("items", nargs="+")
        o.set_defaults(func=opinion, list=target)
    sub.add_parser("prefs", help="show preferences").set_defaults(func=show)
    sub.add_parser("tags", help="list tags already in the collection").set_defaults(func=tags)
    m = sub.add_parser("screen", help="set minimum resolution and ratios per orientation")
    m.add_argument("--horizontal", type=resolution, help="minimum WIDTHxHEIGHT, or none")
    m.add_argument("--ratios", type=ratio_list, help="horizontal ratios, such as 16x9,21x9")
    m.add_argument("--vertical", type=resolution, help="minimum WIDTHxHEIGHT, or none")
    m.add_argument("--vertical-ratios", type=ratio_list, help="such as 9x16,10x16")
    m.set_defaults(func=set_screen)
    t = sub.add_parser("tone", help="set brightness and contrast limits, 0 to 1")
    s = sub.add_parser("search", help="find candidates and build contact sheets")
    for parser in (t, s):
        for flag in ("--min-luma", "--max-luma", "--max-contrast"):
            parser.add_argument(flag, type=float)
    t.set_defaults(func=set_tone)
    s.add_argument("themes")
    s.add_argument("--work", required=True)
    s.add_argument("--per-theme", type=int, default=8)
    s.add_argument("--orientation", action="append", choices=list(RATIOS))
    s.add_argument("--review", default=REVIEW)
    s.set_defaults(func=search)
    d = sub.add_parser("download", help="download chosen candidates for review")
    d.add_argument("ids", nargs="+")
    d.add_argument("--work", required=True)
    d.add_argument("--review", default=REVIEW)
    d.set_defaults(func=download)
    sub.add_parser("review", help="open the window, then install what you approved")
    i = sub.add_parser("install", help="install approved wallpapers without the window")
    i.add_argument("--review", default=REVIEW)
    i.add_argument("--dry-run", action="store_true")
    i.set_defaults(func=install)
    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
