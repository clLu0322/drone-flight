"""Plan a briefing on parallel north/south transects within a simple field polygon."""

import csv
import heapq
import json
import math
import os
from flightkit.route_map import write_map
from pathlib import Path
from tempfile import TemporaryDirectory

from flightkit.mission_format import same_saved_file, waypoint_rows

PHASE1_ALTITUDE_AGL_M = 100
PHASE1_SPEED_M_S = 6
PHASE1_HFOV_DEG = 70.5
FOOTPRINT_M = 2 * PHASE1_ALTITUDE_AGL_M * math.tan(math.radians(PHASE1_HFOV_DEG / 2))
LANE_SPACING_M = FOOTPRINT_M + 25
# The reference sweep inset both ends by 77.04 m on a 499.64 m long field.
END_INSET_FRACTION = 77.04080224593564 / (345.5590635088136 + 2 * 77.04080224593564)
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
        raise ValueError("Use at least one transect and one stop per segment.")
    raw = polygon["geometry"]["coordinates"][0][:-1]
    west, east = min(p[0] for p in raw), max(p[0] for p in raw)
    south, north = min(p[1] for p in raw), max(p[1] for p in raw)
    width, height = east - west, north - south
    if width == 0 or height == 0:
        raise ValueError("The study area must have a nonzero area.")
    if any(abs(a[0]-b[0]) > 180 for a, b in zip(raw, raw[1:]+raw[:1])):
        raise ValueError("Split the field at the antimeridian and plan each part separately.")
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


def plan(polygon, lanes, photos, *, include_altitude=True):
    features = [polygon]
    rows = []
    for order, (lon, lat, lane) in enumerate(transect_stops(polygon, lanes, photos), start=1):
        row = {"sequence": order, "waypoint_id": f"P1-{order:02d}", "latitude": lat, "longitude": lon,
               "transect": lane or "", "action": "take_photo" if lane else "transit",
               "camera": "nadir" if lane else "", "photo_count": 1 if lane else 0}
        if include_altitude:
            row["altitude_agl_m"] = PHASE1_ALTITUDE_AGL_M
        rows.append(row)
        features.append(feature("Point", [lon, lat], dict(row, **{
            "marker-color": "#b2570c" if lane else "#66707a",
            "marker-symbol": "camera" if lane else "circle",
        })))
    if len(rows) > 1:
        features.append(feature("LineString", [[r["longitude"], r["latitude"]] for r in rows],
                                {"name": "Phase 1 flight order", "stroke": "#254fb9", "stroke-width": 3}))
    return {"type": "FeatureCollection", "features": features}, rows


def interior_connection(start, end, ring, edges, width_m, height_m):
    """Find intermediate vertices for a shortest in-field connection around a concavity."""
    if segment_in_field(start, end, edges):
        return []
    nodes = [start, end, *ring]
    parents = {}
    distances = {0: 0.0}
    queue = [(0.0, 0)]
    while queue:
        distance, i = heapq.heappop(queue)
        if distance != distances[i]:
            continue
        if i == 1:
            path = []
            while parents[i] != 0:
                i = parents[i]
                path.append(nodes[i])
            return path[::-1]
        a = nodes[i]
        for j, b in enumerate(nodes):
            candidate = distance + math.hypot((b[0]-a[0])*width_m, (b[1]-a[1])*height_m)
            if candidate < distances.get(j, math.inf) and segment_in_field(a, b, edges):
                distances[j] = candidate
                parents[j] = i
                heapq.heappush(queue, (candidate, j))
    raise ValueError("No in-field connection between these route points. Check the perimeter.")


def sparse_plan(polygon):
    raw = polygon["geometry"]["coordinates"][0][:-1]
    home = polygon["properties"]["home"]
    west, east = min(p[0] for p in raw), max(p[0] for p in raw)
    south, north = min(p[1] for p in raw), max(p[1] for p in raw)
    width, height = east - west, north - south
    if width >= 180:
        raise ValueError("Use a local field on one side of the antimeridian.")
    if width <= 0 or height <= 0:
        raise ValueError("The study area must have a nonzero area.")
    ring = [((x-west)/width, (y-south)/height) for x,y in raw]
    edges = list(zip(ring, ring[1:]+ring[:1]))
    origin = ((home[0]-west)/width, (home[1]-south)/height)
    if not in_field(origin, edges):
        raise ValueError("HOME must lie inside or on the field perimeter.")
    # Use the survey's local east/north metric, as in the reference flight.
    width_m = width * 111320 * math.cos(math.radians(home[1]))
    height_m = height * 111229
    lanes = max(1, math.floor(width_m / LANE_SPACING_M + 0.5))
    route = [(origin, "", "home_depart")]

    def connect(point, lane, action):
        for via in interior_connection(route[-1][0], point, ring, edges, width_m, height_m):
            route.append((via, "", "transfer"))
        route.append((point, lane, action))

    for lane in range(1, lanes + 1):
        x = 0.5 + ((lanes+1)/2 - lane) * (LANE_SPACING_M/width_m)
        spans = transect_spans(x, edges)
        if lane % 2 == 0:
            spans = [(hi, lo) for lo, hi in reversed(spans)]
        for (entry, _), (exit_y, _) in spans:
            inset = (exit_y - entry) * END_INSET_FRACTION
            connect((x, entry + inset), lane, "transect_start")
            route.append(((x, exit_y - inset), lane, "transect_end"))
    connect(origin, "", "home_return")
    features = [polygon]
    rows = []
    for seq, ((x, y), lane, action) in enumerate(route, 1):
        lon, lat = home if action.startswith("home_") else (west+x*width, south+y*height)
        row = {"sequence": seq, "waypoint_id": f"P1-{seq:02d}", "latitude": lat, "longitude": lon,
               "transect": lane, "action": action, "camera": "nadir", "capture_mode": "continuous",
               "altitude_agl_m": PHASE1_ALTITUDE_AGL_M, "speed_m_s": PHASE1_SPEED_M_S,
               "hfov_deg": PHASE1_HFOV_DEG}
        rows.append(row)
        features.append(feature("Point", [lon, lat], dict(row)))
    features.append(feature("LineString", [[r["longitude"],r["latitude"]] for r in rows],
                            {"name":"Phase 1 flight order", "stroke":"#254fb9", "stroke-width":3}))
    return {"type": "FeatureCollection", "features": features}, rows


def save(folder, collection, rows, announce=True):
    """Publish the plan and map together; a repeat with identical content is harmless."""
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
        write_map(staging/"route.svg", collection, rows)
        try:
            staging.rename(destination)
        except OSError:
            if not destination.is_dir():
                raise
            for file in (staging/"route.geojson", staging/"waypoints.csv"):
                existing = destination / file.name
                if not same_saved_file(existing, file):
                    raise ValueError("A different Phase 1 plan is already saved. Use a new survey folder for a different plan.") from None
            try:
                os.link(staging/"route.svg", destination/"route.svg")
            except FileExistsError:
                pass
    if not announce:
        return
    if rows[0].get("capture_mode") == "continuous":
        print(f"Phase 1 has {len(rows)} waypoints. Take continuous nadir photos on all legs, including transfers.")
    else:
        count = sum(row["photo_count"] for row in rows)
        print(f"Phase 1 has {len(rows)} waypoints and {count} planned photos.")
    if "altitude_agl_m" in rows[0]:
        print(f"Planned survey altitude: {rows[0]['altitude_agl_m']} m AGL (above ground level).")
    print(f"Field map: {destination / 'route.svg'}")
    print(destination/"route.geojson")
    print(destination/"waypoints.csv")

def show(folder):
    path = folder / "phase1" / "waypoints.csv"
    if not path.is_file():
        raise ValueError("No Phase 1 plan exists for this survey. Run phase1 first.")
    print("Phase 1 waypoints and camera instructions")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in waypoint_rows(stream):
            if row.get("capture_mode") == "continuous":
                instruction = f"{row['action'].replace('_', ' ')} · {row['speed_m_s']} m/s · continuous nadir photos"
            elif row["action"] == "take_photo":
                unit = "photo" if row["photo_count"] == "1" else "photos"
                orientation = "pointing straight down (nadir)" if row["camera"] == "nadir" else row["camera"]
                instruction = f"Take {row['photo_count']} {unit} with the camera {orientation}."
            else:
                instruction = "Transit. No photo."
            height = f"  {row['altitude_agl_m']} m AGL" if row.get("altitude_agl_m") else ""
            print(f"{row['waypoint_id']}  {row['latitude']}, {row['longitude']}{height}  {instruction}")
