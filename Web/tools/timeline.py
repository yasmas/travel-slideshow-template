#!/usr/bin/env python3
"""Trip settings (trip.json) and the chronological order of every source file.

Every capture time is converted to the trip's time zone ("utcOffset"). Videos
often lose their capture time on export, so each one follows the photo from the
same camera with the nearest lower file number, or the file named in
trip.json: "videos": {"CLIP": {"after": "PHOTO"}}.

Optional trip.json keys used here:
  "aliases"        {"long file name without extension": "short_name"}
  "times"          {"stem": "2025:12:24 15:00:00"}   trip time, for files without one
  "offsets"        {"stem": "-08:00"}   zone of a file whose recorded zone is missing or wrong
  "cameraOffsets"  {"X-T5": "-07:00"}   the same for every photo from a camera model
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TRIP = json.loads((ROOT / "trip.json").read_text(encoding="utf-8"))
SOURCE = ROOT / "Source"
# Until your own photos are ingested, the metadata of the sample show is used.
DATA = SOURCE if (SOURCE / "metadata.json").exists() else ROOT / "sample"
VIDEO_SUFFIXES = (".mp4", ".mov")
VIDEO_DEFAULT_RATING = 2


def file_stem(name: str) -> str:
    stem = Path(name).stem
    return TRIP.get("aliases", {}).get(stem, stem)


def zone(offset: str) -> timezone:
    if not re.fullmatch(r"[+-]\d\d:\d\d", offset):
        raise SystemExit(f"Not a UTC offset like +08:00: {offset!r}")
    delta = timedelta(hours=int(offset[1:3]), minutes=int(offset[4:6]))
    return timezone(-delta if offset[0] == "-" else delta)


def local_time(item: dict) -> str:
    """Capture time in the trip's zone as 'YYYY:MM:DD HH:MM:SS' ('' if unknown)."""
    stem = file_stem(item["FileName"])
    if stem in TRIP.get("times", {}):
        return TRIP["times"][stem]
    raw = item.get("DateTimeOriginal")
    if not isinstance(raw, str) or not raw:
        return ""
    stamp = datetime.strptime(raw[:19], "%Y:%m:%d %H:%M:%S")
    offset = (TRIP.get("offsets", {}).get(stem) or TRIP.get("cameraOffsets", {}).get(item.get("Model"))
              or item.get("OffsetTimeOriginal"))
    if isinstance(offset, str) and re.fullmatch(r"[+-]\d\d:\d\d", offset):
        stamp = stamp.replace(tzinfo=zone(offset)).astimezone(zone(TRIP["utcOffset"])).replace(tzinfo=None)
    return stamp.strftime("%Y:%m:%d %H:%M:%S")


def load() -> list[dict]:
    items = json.loads((DATA / "metadata.json").read_text())
    is_video = lambda name: name.lower().endswith(VIDEO_SUFFIXES)
    photo_stems = {file_stem(x["FileName"]) for x in items if not is_video(x["FileName"])}
    for item in items:
        stem = file_stem(item["FileName"])
        item["kind"] = "video" if is_video(item["FileName"]) else "photo"
        # A clip sharing a photo's name (a Live Photo's movie) is stored as stem_v.
        item["stem"] = stem + "_v" if item["kind"] == "video" and stem in photo_stems else stem
        if item["kind"] == "video":
            item["rating"] = TRIP.get("videos", {}).get(item["stem"], {}).get("rating", VIDEO_DEFAULT_RATING)
            item["date"] = ""
        else:
            rating = item.get("Rating")
            item["rating"] = rating if rating in (1, 2, 3, 4, 5) else 3  # unrated counts as 3
            item["date"] = local_time(item)
    return items


def sequence(stem: str) -> tuple[str, int] | None:
    match = re.fullmatch(r"(.*?)(\d+)(?:_v)?", stem)
    return (match.group(1), int(match.group(2))) if match else None


def ordered(items: list[dict]) -> list[dict]:
    undated = [x["stem"] for x in items if x["kind"] == "photo" and not x["date"]]
    if undated:
        print(f'note: photos without a capture time are left out (add them to "times"): {undated}')
    order = sorted((x for x in items if x["kind"] == "photo" and x["date"]), key=lambda x: (x["date"], x["stem"]))
    videos = TRIP.get("videos", {})
    clips = sorted((x for x in items if x["kind"] == "video"), key=lambda x: x["stem"])
    pending = [x for x in clips if "after" not in videos.get(x["stem"], {})]
    # Clips placed by hand go last, in trip.json order, so one may follow another.
    pending += sorted((x for x in clips if x not in pending), key=lambda x: list(videos).index(x["stem"]))
    for clip in pending:
        after = videos.get(clip["stem"], {}).get("after")
        if after:
            anchor = next((x for x in order if x["stem"] == after), None)
            if anchor is None:
                raise SystemExit(f'{clip["stem"]}: "after" names {after}, which is not in the sequence yet')
        else:
            mine = sequence(clip["stem"])
            earlier = [x for x in order if mine and (s := sequence(x["stem"])) and s[0] == mine[0] and s[1] <= mine[1]]
            if not earlier:
                print(f'note: {clip["stem"]} is not placed yet (give it "after" in trip.json "videos")')
                continue
            anchor = max(earlier, key=lambda x: sequence(x["stem"])[1])
        clip["date"] = anchor["date"]
        order.insert(order.index(anchor) + 1, clip)
    return order


if __name__ == "__main__":
    for i, x in enumerate(ordered(load())):
        print(i, x["date"], x["FileName"], x["rating"])
