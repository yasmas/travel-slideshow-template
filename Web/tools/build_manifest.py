#!/usr/bin/env python3
"""Build the show: the photos' metadata plus every editorial choice in trip.json.

    .venv/bin/python Web/tools/build_manifest.py
Writes Web/manifest.json, Web/manifest.js and Web/site.webmanifest, and updates the
page title and the ?v= cache keys in Web/index.html.

Optional trip.json keys, besides those in the sample ("stem" = file name without extension):
  "omit"          [stem]             left out of the show
  "quickToo"      [stem]             low-rated, but kept in the Quick show
  "fullOnly"      [stem]             never in the Quick show
  "moveBefore"    [[stem, before]]   small reorderings
  "portraitPairs" [[left, right]]    two portraits that share the screen
  "hold"          {stem: seconds}    exact duration
  "extra"         {stem: seconds}    added to the computed duration
  "shorten"       [stem]             a quick series: 1.8 s each (4★ and 5★ keep their time)
  "still"         [stem]             no motion (an action series reads like a flip-book)
  "flyers"        {stem: text}       a line that slides in and stops mid-screen
  "names"         {stem: name}       a name tag inside the photo
Per clip, in "videos": "after", "rating", "trim" [start, end] in seconds, "volume" 0-1,
  "soundLeads" true (its own sound wins), "musicLevel" 0-1 (the music under it),
  "spoken" {"text", "local", "at"}.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
from pathlib import Path

import timeline
from timeline import TRIP

WEB = Path(__file__).resolve().parents[1]
TOOLS = WEB / "tools"


def read(path: Path, default):
    return json.loads(path.read_text()) if path.exists() else default


SIZES = read(timeline.DATA / "master_sizes.json", {})
MOTION = read(TOOLS / "motion_plan.json", {})
SOUNDS = read(TOOLS / "sound_labels.json", {})
BASE = {5: 5.5, 4: 4.5, 3: 3.2}  # seconds by star rating; anything lower: 2.8
OPENS_CHAPTER, PANORAMA, PAIR, SHORT = 5.5, 6.0, 5.0, 1.8
READ_TIME = 2.0  # added once to a photo with a caption or a name tag
VIDEO_CAP, VIDEO_CAP_RATED = 12.0, 15.0  # until a clip gets its own "trim"
SIDE_ART_PORTRAITS = 3  # on every portrait it would turn kitsch
# A clip "talks" when speech is confident in enough of its windows; wind and waves are turned down.
TALK_MUSIC, TALK_SHARE, NOISE_SHARE, ROAR_VOLUME = 0.33, 0.35, 0.5, 0.1
ROAR = {"wind", "wind_noise_microphone", "ocean", "sea_waves"}
NOISE = ROAR | {"water", "rain", "raindrop"}


def option(name: str, default):
    return TRIP.get(name, default)


def check_stems(stems: set[str]) -> None:
    """Every file named in trip.json must exist, or an edit would silently do nothing."""
    named = {c["first"] for c in TRIP["chapters"]} | set(TRIP["opening"]["photos"])
    for key in ("captions", "names", "hold", "extra", "flyers", "videos"):
        named |= set(option(key, {}))
    for key in ("quickToo", "fullOnly", "shorten", "still"):
        named |= set(option(key, []))
    for key in ("portraitPairs", "moveBefore"):
        named |= {stem for pair in option(key, []) for stem in pair}
    named |= {t[k] for t in option("tickers", []) for k in ("start", "end")}
    named |= {song["at"] for song in option("music", [])} - {"opening", "route-map", "credits", "closing"}
    if missing := sorted(named - stems):
        raise SystemExit(f"trip.json names files that are not in the show: {missing}")


def sound_mix(stem: str, start: float, duration: float) -> dict:
    windows = [w["c"] for w in SOUNDS.get(stem, []) if start - 0.5 <= w["t"] <= start + duration]
    if not windows:
        return {}
    share = lambda labels: sum(any(w.get(k, 0) > 0.5 for k in labels) for w in windows) / len(windows)
    mix = {}
    if share(ROAR) >= NOISE_SHARE:
        mix["clipVolume"] = ROAR_VOLUME
    if share({"speech"}) >= TALK_SHARE and share(NOISE) < NOISE_SHARE:
        mix |= {"soundLeads": True, "musicLevel": TALK_MUSIC}
    return mix


def media(x: dict) -> dict:
    stem, folder = x["stem"], "photos" if x["kind"] == "photo" else "video"
    entry = {"id": stem, "rating": max(x["rating"], 3) if stem in option("quickToo", []) else x["rating"],
             "w": x["w"], "h": x["h"], "thumb": f"assets/thumbs/{stem}.jpg", "date": x["date"][:10].replace(":", "-"),
             "src": f"assets/{folder}/{stem}.{'jpg' if folder == 'photos' else 'mp4'}"}
    if folder == "video":
        entry["poster"] = f"assets/posters/{stem}.jpg"
    if stem in option("names", {}):
        entry["name"] = TRIP["names"][stem]
    return entry


def video_slide(x: dict, trims: dict) -> dict:
    stem, length = x["stem"], float(x["Duration"])
    clip = option("videos", {}).get(stem, {})
    if "trim" in clip:
        start, end = clip["trim"]
    else:
        start, end = 0, max(0.0, round(length - (VIDEO_CAP_RATED if x["rating"] >= 3 else VIDEO_CAP), 2))
        if end:
            print(f"capped: {stem} loses its last {end:.1f} s (set a \"trim\" after watching it)")
    trims[stem] = [start, end]
    duration = round(length - start - end, 2)
    slide = {**media(x), "kind": "video", "duration": duration, "soundLeads": False, **sound_mix(stem, start, duration)}
    for key, target in (("volume", "clipVolume"), ("soundLeads", "soundLeads"), ("musicLevel", "musicLevel"), ("spoken", "spoken")):
        if key in clip:
            slide[target] = clip[key]
    return slide


def photo_slide(x: dict) -> dict:
    stem = x["stem"]
    slide = {**media(x), "kind": "photo"}
    slide["motion"] = {"mode": "hold"} if stem in option("still", []) else MOTION.get(stem)
    rating = slide["rating"]
    if stem in option("shorten", []) and rating < 4:
        slide.update(duration=SHORT, run=True)
    else:
        slide["duration"] = max(BASE.get(rating, 2.8), PANORAMA if x["w"] / x["h"] >= 2.2 else 0)
    return slide


def finish_duration(slide: dict, stem: str) -> None:
    if slide["kind"] == "video":
        return
    if stem in option("hold", {}):
        slide["duration"] = TRIP["hold"][stem]  # the owner's number is exact
        return
    if "stamp" in slide:
        slide["duration"] = max(slide["duration"], OPENS_CHAPTER)
    if slide["caption"] or any(item.get("name") for item in slide.get("items", [slide])):
        slide["duration"] += READ_TIME
    slide["duration"] = round(slide["duration"] + option("extra", {}).get(stem, 0), 2)


def sequence() -> list[dict]:
    order = [x for x in timeline.ordered(timeline.load()) if x["stem"] not in set(option("omit", []))]
    for stem, before in option("moveBefore", []):
        moving = next(x for x in order if x["stem"] == stem)
        order.remove(moving)
        order.insert(next(i for i, x in enumerate(order) if x["stem"] == before), moving)
    for x in order:
        x["w"], x["h"] = SIZES[x["stem"]] if x["kind"] == "photo" else (x["ImageWidth"], x["ImageHeight"])
        if x["kind"] == "video" and abs(x.get("Rotation") or 0) in (90, 270):  # filmed upright
            x["w"], x["h"] = x["h"], x["w"]
    return order


def write_page(data: dict) -> None:
    """The page title, the Home Screen manifest, and cache keys from the files' contents."""
    (WEB / "site.webmanifest").write_text(json.dumps({
        "name": TRIP["title"], "short_name": TRIP["shortName"], "description": TRIP["description"],
        "start_url": "./", "scope": "./", "display": "fullscreen", "background_color": "#000000", "theme_color": "#06303a",
        "icons": [{"src": f"assets/icon-{n}.png", "sizes": f"{n}x{n}", "type": "image/png"} for n in (192, 512)],
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    page = (WEB / "index.html").read_text(encoding="utf-8")
    text = lambda value: html.escape(value, quote=True)
    for pattern, value in ((r"(<title>).*?(</title>)", TRIP["title"]),
                           (r'(<meta name="description" content=").*?(">)', TRIP["description"]),
                           (r'(<meta name="apple-mobile-web-app-title" content=").*?(">)', TRIP["shortName"])):
        page = re.sub(pattern, lambda m: m[1] + text(value) + m[2], page, count=1)
    key = lambda m: f'"{m[1]}?v={hashlib.sha1((WEB / m[1]).read_bytes()).hexdigest()[:8]}"'
    page = re.sub(r'"([\w.]+\.(?:css|js))\?v=\w+"', key, page)
    (WEB / "index.html").write_text(page, encoding="utf-8")


def main() -> None:
    order = sequence()
    by_stem = {x["stem"]: x for x in order}
    check_stems(set(by_stem))
    opening = TRIP["opening"]
    front, back = (opening["photos"] * 2)[:2]
    slides: list[dict] = [
        {"id": "opening", "kind": "opening", "duration": opening.get("duration", 16), "rating": 5, "chapter": 0, "date": "",
         "src": f"assets/photos/{front}.jpg", "back": f"assets/photos/{back}.jpg",
         "lines": opening["lines"], "subtitle": opening["subtitle"], "year": opening["year"]}]
    route = read(TOOLS / "route_map.json", None) if option("map", None) else None
    if route:
        if route.pop("madeFrom") != {k: TRIP["map"][k] for k in ("box", "places")}:
            raise SystemExit('The map no longer matches "map" in trip.json: run make_map.py (or remove "map" to go without one)')
        route |= {k: TRIP["map"][k] for k in ("legs", "kicker", "title")}
        slides.append({"id": "route-map", "kind": "map", "duration": TRIP["map"].get("duration", 7), "rating": 5, "chapter": 0, "date": ""})
    chapters = [{"title": "The Route", "subtitle": TRIP["title"], "number": 0, "index": 0}]
    starts = {c["first"]: c for c in TRIP["chapters"]}
    if order[0]["stem"] not in starts:
        raise SystemExit(f'The first chapter must start at the first file, {order[0]["stem"]}')
    pairs = dict(option("portraitPairs", []))
    trims: dict = {}
    for x in order:
        stem = x["stem"]
        if stem in pairs.values():
            continue  # shown with its partner
        if stem in starts:
            chapter = starts[stem]
            chapters.append({"title": chapter["title"], "subtitle": chapter["subtitle"], "number": len(chapters), "index": len(slides)})
        if stem in pairs:
            items = [media(x), media(by_stem[pairs[stem]])]
            slide = {"id": f"pair-{stem}", "kind": "pair", "items": items, "date": items[0]["date"], "duration": PAIR,
                     "rating": max(item["rating"] for item in items)}
        else:
            slide = video_slide(x, trims) if x["kind"] == "video" else photo_slide(x)
        slide["chapter"] = len(chapters) - 1
        slide["caption"] = option("captions", {}).get(stem)
        if stem in starts:
            slide["stamp"] = {k: chapters[-1][k] for k in ("title", "subtitle", "number")}
        if stem in option("flyers", {}):
            slide["flyer"] = TRIP["flyers"][stem]
        if stem in option("fullOnly", []):
            slide["fullOnly"] = True
        finish_duration(slide, stem)
        slides.append(slide)
    last = len(chapters) - 1
    slides.append({"id": "credits", "kind": "credits", "duration": 9, "rating": 5, "chapter": last, "date": ""})
    slides.append({"id": "closing", "kind": "closing", "duration": 9, "rating": 5, "chapter": last, "date": ""})
    portraits = [s for s in slides if s["kind"] in ("photo", "video") and s["w"] / s["h"] < 1]
    for slide in portraits[:SIDE_ART_PORTRAITS]:
        slide["sideArt"] = True

    where = {item["id"]: i for i, s in enumerate(slides) for item in s.get("items", [s])}
    music = [{"file": f"assets/music/{s['file']}", "title": s["title"], "artist": s["artist"], "clip": s["clip"], "startAt": 0,
              "maxPlay": s["clip"][1] - s["clip"][0], "fadeIn": s.get("fadeIn", 0),
              # A new clip of the same song gets a new cache key.
              "cacheVersion": hashlib.sha1(json.dumps(s["clip"]).encode()).hexdigest()[:6]} for s in option("music", [])]
    cues = [{"track": i, "index": where[s["at"]], "fadeFrames": 2, **({"fullOnly": True} if s.get("fullOnly") else {})}
            for i, s in enumerate(option("music", []))]
    if cues and (cues[0]["index"] != 0 or [c["index"] for c in cues] != sorted(c["index"] for c in cues)):
        raise SystemExit('"music" must start at "opening" and follow the order of the show')
    data = {"title": TRIP["title"], "place": TRIP["place"], "when": TRIP["when"], "slides": slides, "chapters": chapters,
            "credits": TRIP["credits"]["sections"], "pass": TRIP["credits"]["pass"], "closing": TRIP["closing"],
            "music": music, "musicCues": cues, "videoTrim": trims, "route": route,
            "tickers": [{**t, "start": where[t["start"]], "end": where[t["end"]]} for t in option("tickers", [])]}
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    (WEB / "manifest.json").write_text(text + "\n", encoding="utf-8")
    (WEB / "manifest.js").write_text(f"window.TRIP_DATA = {text};\n", encoding="utf-8")
    write_page(data)
    counts = {kind: sum(s["kind"] == kind for s in slides) for kind in ("photo", "pair", "video")}
    print(f"{len(slides)} slides {counts} · {last} chapters · {sum(s['duration'] for s in slides) / 60:.1f} min")


if __name__ == "__main__":
    main()
