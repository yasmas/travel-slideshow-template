#!/usr/bin/env python3
"""Draw the route map's coastline and places from "map" in trip.json.

    curl -L -o Source/countries.geojson https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_admin_0_countries.geojson
    .venv/bin/python Web/tools/make_map.py Source/countries.geojson
Any part of the world works: set "box" (degrees; leave room on the left for the
legend), "places" and "legs" ("plane" or "road"). Outlines are Natural Earth's,
public domain. Writes Web/tools/route_map.json; then run build_manifest.py.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

from timeline import TRIP

OUT = Path(__file__).resolve().parent / "route_map.json"
MAP = TRIP["map"]
WEST, EAST, SOUTH, NORTH = (MAP["box"][k] for k in ("west", "east", "south", "north"))
COS = math.cos(math.radians((SOUTH + NORTH) / 2))
WIDTH = 1600
SCALE = WIDTH / ((EAST - WEST) * COS)
HEIGHT = round((NORTH - SOUTH) * SCALE)
MARGIN = 900  # land drawn beyond the box, for screens of another shape

Point = tuple[float, float]


def project(lon: float, lat: float) -> Point:
    return (lon - WEST) * COS * SCALE, (NORTH - lat) * SCALE


def clip(ring: list[Point]) -> list[Point]:
    """Sutherland-Hodgman against the box plus its margin."""
    for axis, limit, sign in ((0, -MARGIN, 1), (0, WIDTH + MARGIN, -1), (1, -MARGIN, 1), (1, HEIGHT + MARGIN, -1)):
        inside = lambda p: (p[axis] - limit) * sign >= 0
        result = []
        for a, b in zip(ring[-1:] + ring[:-1], ring):
            if inside(a) != inside(b):
                t = (limit - a[axis]) / (b[axis] - a[axis])
                result.append((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
            if inside(b):
                result.append(b)
        ring = result
        if not ring:
            break
    return ring


def simplify(points: list[Point], tolerance: float) -> list[Point]:
    """Douglas-Peucker in screen units (iterative: coastlines can be long)."""
    keep, stack = {0, len(points) - 1}, [(0, len(points) - 1)]
    while stack:
        first, last = stack.pop()
        (x1, y1), (x2, y2) = points[first], points[last]
        dx, dy = x2 - x1, y2 - y1
        norm = math.hypot(dx, dy)
        worst, index = 0.0, 0
        for i in range(first + 1, last):
            x, y = points[i]
            distance = abs(dy * (x - x1) - dx * (y - y1)) / norm if norm > 1e-9 else math.hypot(x - x1, y - y1)
            if distance > worst:
                worst, index = distance, i
        if worst > tolerance:
            keep.add(index)
            stack += [(first, index), (index, last)]
    return [points[i] for i in sorted(keep)]


def area(points: list[Point]) -> float:
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]))) / 2


def main() -> None:
    world = json.loads(Path(sys.argv[1]).read_text())
    paths = []
    for feature in world["features"]:
        shape = feature["geometry"]
        for polygon in [shape["coordinates"]] if shape["type"] == "Polygon" else shape["coordinates"]:
            ring = clip([project(p[0], p[1]) for p in polygon[0]])
            if len(ring) < 4 or area(ring) < 16:  # outside, or a speck of a few pixels
                continue
            ring = simplify(ring, 1.0)
            if len(ring) >= 4:
                paths.append("M" + "L".join(f"{x:.1f},{y:.1f}" for x, y in ring) + "Z")
    places = {key: {"name": p["name"], "xy": [round(v, 1) for v in project(p["lon"], p["lat"])], "label": p.get("label", "right")}
              for key, p in MAP["places"].items()}
    data = {"width": WIDTH, "height": HEIGHT, "land": "".join(paths), "places": places,
            "madeFrom": {"box": MAP["box"], "places": MAP["places"]}}
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(f"{WIDTH}x{HEIGHT}, {len(paths)} outlines, {len(data['land']) / 1024:.0f} KiB of path data")


if __name__ == "__main__":
    main()
