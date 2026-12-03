"""Plan a briefing on parallel north/south transects within a simple field polygon."""

import csv
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

EPS = 1e-11


def feature(kind, geometry, properties):
    return {"type": "Feature", "properties": properties,
            "geometry": {"type": kind, "coordinates": geometry}}


def mix(a, b, t):
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def det(x, y, u, v):
    return x * v - y * u


def in_field(p, edges):
    x, y = p
    inside = False
    for (ax, ay), (bx, by) in edges:
        dx, dy = bx - ax, by - ay
        if (abs(det(dx, dy, x - ax, y - ay)) <= EPS * math.hypot(dx, dy)
                and min(ax, bx) - EPS <= x <= max(ax, bx) + EPS
                and min(ay, by) - EPS <= y <= max(ay, by) + EPS):
            return True
        if (ay > y) != (by > y) and x < ax + (y - ay) * dx / dy:
            inside = not inside
    return inside


def segment_in_field(a, b, edges):
    """Split at boundary hits and check each open subsegment, including collinear edges."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy
    if length2 == 0:
        return True
    cuts = [0.0, 1.0]
    for c, d in edges:
        ex, ey = d[0] - c[0], d[1] - c[1]
        cx, cy = c[0] - a[0], c[1] - a[1]
        divisor = det(dx, dy, ex, ey)
        if divisor != 0:
            t, u = det(cx, cy, ex, ey) / divisor, det(cx, cy, dx, dy) / divisor
            if 0 < t < 1 and -EPS <= u <= 1 + EPS:
                cuts.append(t)
        elif abs(det(dx, dy, cx, cy)) <= EPS * math.sqrt(length2):
            for x, y in (c, d):
                t = ((x - a[0]) * dx + (y - a[1]) * dy) / length2
                if 0 < t < 1:
                    cuts.append(t)
    cuts.sort()
    return all(in_field(mix(a, b, (lo + hi) / 2), edges)
               for lo, hi in zip(cuts, cuts[1:]) if hi - lo > EPS)


def transect_spans(x, edges):
    # A half-open interval counts a vertex once when the scanline crosses it.
    hits = []
    for index, ((ax, ay), (bx, by)) in enumerate(edges):
        if min(ax, bx) <= x < max(ax, bx):
            t = (x - ax) / (bx - ax)
            hits.append((ay + (by - ay) * t, index + t))
    hits.sort()
    spans = []
    for lo, hi in zip(hits[::2], hits[1::2]):
        if hi[0] <= lo[0]:
            continue
        if spans and abs(spans[-1][1][0] - lo[0]) <= EPS:
            spans[-1] = (spans[-1][0], hi)
        else:
            spans.append((lo, hi))
    return spans


def boundary_arc(ring, start, end):
    """Positions are edge indices plus fractional progress along the edge."""
    n = len(ring)

    def boundary_point(position):
        edge = math.floor(position)
        return mix(ring[edge % n], ring[(edge + 1) % n], position - edge)

    if end < start:
        end += n
    return ([boundary_point(start)]
            + [ring[i % n] for i in range(math.floor(start) + 1, math.ceil(end))]
            + [boundary_point(end)])


def transect_stops(polygon, lanes, photos):
    if lanes < 1 or photos < 1:
        raise ValueError("航帶數和每段拍照點數都必須至少為 1。")
    raw = polygon["geometry"]["coordinates"][0][:-1]
    west, east = min(p[0] for p in raw), max(p[0] for p in raw)
    south, north = min(p[1] for p in raw), max(p[1] for p in raw)
    width, height = east - west, north - south
    if width == 0 or height == 0:
        raise ValueError("實驗區需具有面積。")
    if any(abs(a[0]-b[0]) > 180 for a, b in zip(raw, raw[1:]+raw[:1])):
        raise ValueError("這個場地跨越換日線，請沿換日線分區規劃。")
    ring = [((lon - west) / width, (lat - south) / height) for lon, lat in raw]
    edges = list(zip(ring, ring[1:] + ring[:1]))
    xscale = width * math.cos(math.radians((south + north) / 2))

    def arc_length(arc):
        return sum(math.hypot((b[0]-a[0]) * xscale, (b[1]-a[1]) * height)
                   for a, b in zip(arc, arc[1:]))

    stops = []
    previous_exit = None
    for lane in range(1, lanes + 1):
        x = 1 - (lane - 0.5) / lanes
        spans = transect_spans(x, edges)
        if lane % 2 == 0:
            spans = [(hi, lo) for lo, hi in reversed(spans)]
        for (start_y, entry), (end_y, exit_pos) in spans:
            captures = [(x, start_y + (end_y - start_y) * (i + 0.5) / photos)
                        for i in range(photos)]
            if stops and not segment_in_field(stops[-1][0], captures[0], edges):
                forward = boundary_arc(ring, previous_exit, entry)
                reverse = boundary_arc(ring, entry, previous_exit)[::-1]
                for xy in min((forward, reverse), key=arc_length):
                    if math.dist(stops[-1][0], xy) > EPS:
                        stops.append((xy, None))
            stops.extend((xy, lane) for xy in captures)
            previous_exit = exit_pos

    return [(float(format(west + x * width, ".15g")),
             float(format(south + y * height, ".15g")), lane)
            for (x, y), lane in stops]


def plan(polygon, lanes, photos):
    features = [polygon]
    rows = []
    for order, (lon, lat, lane) in enumerate(transect_stops(polygon, lanes, photos), start=1):
        row = {"順序": order, "航點": f"P1-{order:02d}", "緯度": lat, "經度": lon,
               "航帶": lane or "", "動作": "拍照" if lane else "通過",
               "鏡頭": "垂直向下" if lane else "", "張數": 1 if lane else 0}
        rows.append(row)
        features.append(feature("Point", [lon, lat], dict(row, **{
            "marker-color": "#b2570c" if lane else "#66707a",
            "marker-symbol": "camera" if lane else "circle",
        })))
    if len(rows) > 1:
        features.append(feature("LineString", [[r["經度"], r["緯度"]] for r in rows],
                                {"名稱": "Phase 1 航點順序", "stroke": "#254fb9", "stroke-width": 3}))
    return {"type": "FeatureCollection", "features": features}, rows


def save(folder, collection, rows):
    """Publish the two matching files together; a repeat with identical content is harmless."""
    destination = folder / "phase1"
    with TemporaryDirectory(dir=folder, prefix=".phase1-") as tmp:
        staging = Path(tmp) / "phase1"
        staging.mkdir()
        with (staging/"route.geojson").open("w", encoding="utf-8") as stream:
            json.dump(collection, stream, ensure_ascii=False, allow_nan=False, indent=2)
            stream.write("\n")
        with (staging/"waypoints.csv").open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        try:
            staging.rename(destination)
        except OSError:
            if not destination.is_dir():
                raise
            for file in staging.iterdir():
                existing = destination / file.name
                if not existing.is_file() or existing.read_bytes() != file.read_bytes():
                    raise ValueError("phase1 內已有不同版本。請另選場次資料夾產生新版本。") from None
    count = sum(row["張數"] for row in rows)
    print(f"Phase 1 共 {len(rows)} 個航點、{count} 張照片。")
    print(destination/"route.geojson")
    print(destination/"waypoints.csv")

def show(folder):
    path = folder / "phase1" / "waypoints.csv"
    if not path.is_file():
        raise ValueError("這個場次還沒有 Phase 1，請先執行 phase1。")
    print("Phase 1 航點與拍照指示")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            camera = f"{row['鏡頭']}，拍 {row['張數']} 張" if row["動作"] == "拍照" else "不拍照"
            print(f"{row['航點']}　{row['緯度']}, {row['經度']}　{row['動作']}　{camera}")
