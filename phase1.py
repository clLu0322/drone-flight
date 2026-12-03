"""Plan a Phase 1 survey and generate flight and camera instructions for each waypoint."""

import argparse
import csv
from datetime import datetime
from uuid import uuid4
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile

from flightkit import transects
from flightkit.capture_log import template
from flightkit.mapping import DEFAULT_MODEL
from flightkit.mission_format import mission_feature
from flightkit.transects import feature


def coordinates(lon, lat):
    try:
        lon, lat = float(lon), float(lat)
    except (TypeError, ValueError):
        raise ValueError("Enter coordinates in decimal degrees.") from None
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise ValueError("Latitude must be between -90 and 90 degrees and longitude between -180 and 180 degrees.")
    return [lon, lat]


def parse_location(value):
    parts = re.split(r"[\s,，]+", value.strip())
    if len(parts) != 2:
        raise ValueError("Enter latitude, longitude.")
    return coordinates(parts[1], parts[0])


def polygon_file(path):
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if isinstance(data, dict) and data.get("type") == "FeatureCollection":
        features = data.get("features", [])
        if not isinstance(features, list) or len(features) != 1:
            raise ValueError("The boundary file must contain exactly one study area.")
        data = features[0]
    if isinstance(data, dict) and data.get("type") == "Feature":
        data = data.get("geometry")
    if not isinstance(data, dict) or data.get("type") != "Polygon":
        raise ValueError("Select a WGS84 GeoJSON Polygon for the study area.")
    rings = data.get("coordinates")
    if not isinstance(rings, list) or len(rings) != 1 or not isinstance(rings[0], list):
        raise ValueError("Provide one polygon with an exterior ring and no holes.")
    result = []
    for pos in rings[0]:
        if not isinstance(pos, list) or len(pos) < 2:
            raise ValueError("GeoJSON positions must contain [longitude, latitude].")
        result.append(coordinates(*pos[:2]))
    return result


def cross(a, b, c):
    return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])


def intersect(a, b, c, d):
    def on_segment(p, q, r):
        return (cross(p, q, r) == 0
                and min(p[0],q[0]) <= r[0] <= max(p[0],q[0])
                and min(p[1],q[1]) <= r[1] <= max(p[1],q[1]))

    return ((cross(a,b,c)*cross(a,b,d) < 0 and cross(c,d,a)*cross(c,d,b) < 0)
            or on_segment(a,b,c) or on_segment(a,b,d)
            or on_segment(c,d,a) or on_segment(c,d,b))


def close_boundary(corners):
    if len(corners) > 1 and corners[0] == corners[-1]:
        corners = corners[:-1]
    if len(corners) < 3 or len(set(map(tuple, corners))) != len(corners):
        raise ValueError("Enter at least three distinct corners in boundary order.")
    edges = list(zip(corners, corners[1:]+corners[:1]))
    for i, (a,b) in enumerate(edges):
        for j in range(i+2, len(edges)):
            if i == 0 and j == len(edges)-1:
                continue
            if intersect(a,b,*edges[j]):
                raise ValueError("The boundary crosses itself. Enter the corners in perimeter order.")
    signed_area = math.fsum(cross(corners[0], a, b) for a,b in edges)
    if signed_area == 0:
        raise ValueError("The corners are collinear. Select corners that enclose an area.")
    if signed_area < 0:
        corners = corners[:1] + corners[:0:-1]
    return corners + corners[:1]


def input_boundary(points):
    """Two opposite corners define a rectangle. Three or more define a perimeter."""
    if len(points) == 2:
        (west, east), (south, north) = [sorted(axis) for axis in zip(*points)]
        if west == east or south == north:
            raise ValueError("Opposite corners must differ in both latitude and longitude.")
        if east - west >= 180:
            raise ValueError("Use a local rectangle on one side of the antimeridian.")
        points = [[west, south], [east, south], [east, north], [west, north]]
    return close_boundary(points)


def centered_boundary(center, width, height):
    if width is None or height is None or not all(math.isfinite(v) and v > 0 for v in (width, height)):
        raise ValueError("A centred field requires positive finite width and height in metres.")
    lon, lat = center
    # WGS84 radii of curvature convert local east/north metres to angular offsets.
    angle = math.radians(lat)
    eccentricity2 = 6.6943799901413165e-3
    denom = 1 - eccentricity2 * math.sin(angle) ** 2
    east_radius = 6378137 / math.sqrt(denom) * math.cos(angle)
    north_radius = 6378137 * (1 - eccentricity2) / denom ** 1.5
    dlat = math.degrees(height / (2 * north_radius))
    if abs(lat) + dlat >= 90:
        raise ValueError("The rectangle must stay between the poles.")
    dlon = math.degrees(width / (2 * east_radius))
    if abs(lon) + dlon > 180:
        raise ValueError("Use a local rectangle on one side of the antimeridian.")
    return input_boundary([[lon-dlon, lat-dlat], [lon+dlon, lat+dlat]])


def prompt_boundary():
    print("Enter WGS84 latitude, longitude. Use two opposite corners for a rectangle "
          "or three or more corners in perimeter order for a polygon.")
    first = input("First corner (or type center to use a centre point and dimensions): ").strip()
    if first.lower() in ("center", "centre"):
        center = parse_location(input("Centre latitude, longitude: "))
        width = float(input("East-west width in metres: "))
        height = float(input("North-south height in metres: "))
        return centered_boundary(center, width, height)
    points = [parse_location(first)]
    while True:
        value = input(f"Corner {len(points)+1} (Enter to finish): ").strip()
        if not value:
            return input_boundary(points)
        points.append(parse_location(value))


def write_step(folder, number, features, announce=True):
    """Make the new file visible only when complete; never replace a shared step."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / ("000-area.geojson" if number == 0 else f"{number:03d}-waypoint.geojson")
    collection = {"type":"FeatureCollection", "features":features}
    with tempfile.NamedTemporaryFile(dir=folder, prefix=".brief-", suffix=".tmp", delete=False,
                                     mode="w", encoding="utf-8") as tmp:
        temp_path = Path(tmp.name)
        try:
            json.dump(collection, tmp, ensure_ascii=False, indent=2, allow_nan=False)
            tmp.write("\n")
        except BaseException:
            tmp.close()
            temp_path.unlink(missing_ok=True)
            raise
    try:
        os.link(temp_path, path)
    except FileExistsError:
        raise ValueError("This step already exists. Check the current briefing before adding another.") from None
    finally:
        temp_path.unlink(missing_ok=True)
    if announce:
        print(f"Created {path}")


def snapshots(folder):
    sequence = {}
    for file in folder.glob("*.geojson"):
        match = re.fullmatch(r"(\d+)-(area|waypoint)\.geojson", file.name)
        if match:
            step = int(match[1])
            expected = "000-area.geojson" if step == 0 else f"{step:03d}-waypoint.geojson"
            if file.name != expected:
                raise ValueError(f"Unexpected step file {file.name}. The expected name is {expected}.")
            sequence[step] = file
    if sorted(sequence) != list(range(len(sequence))):
        raise ValueError("The step numbers have gaps. Restore the missing map before continuing.")
    return sequence


def read_step(path, step):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("type") != "FeatureCollection":
        raise ValueError(f"{path.name} must be a GeoJSON FeatureCollection.")
    features = data.get("features")
    types = ["Polygon"] + ["Point"] * step + (["LineString"] if step >= 2 else [])
    if not isinstance(features, list) or len(features) != len(types):
        raise ValueError(f"The waypoint count in {path.name} does not match its step number.")
    for item, kind in zip(features, types):
        if not isinstance(item, dict) or item.get("geometry", {}).get("type") != kind:
            raise ValueError(f"Invalid boundary or waypoint geometry in {path.name}.")
    return [mission_feature(item) for item in features]


def setup_area(args, existing):
    if existing:
        raise ValueError("This folder already contains a study area. Use --folder to start another survey.")
    name = (args.name if args.name is not None else input("Site name: ")).strip()
    if not name:
        raise ValueError("Enter a site name.")
    if args.center is not None:
        ring = centered_boundary(parse_location(args.center), args.width_m, args.height_m)
    elif args.width_m is not None or args.height_m is not None:
        raise ValueError("Use --center with --width-m and --height-m.")
    elif args.polygon:
        ring = close_boundary(polygon_file(args.polygon))
    elif args.corner:
        ring = input_boundary([parse_location(text) for text in args.corner])
    else:
        ring = prompt_boundary()
    home = parse_location(args.home if args.home is not None else input("HOME latitude, longitude: "))
    check_home(ring, home)
    print(f"{name} · WGS84 boundary (latitude, longitude)")
    for lon, lat in ring[:-1]:
        print(f"  {lat}, {lon}")
    print(f"HOME: {home[1]}, {home[0]}")
    if not args.confirm and input("Confirm this field and HOME and issue the route? [yes/no] ").strip().lower() != "yes":
        raise ValueError("Field and HOME confirmation is required to issue a route.")
    save_survey(args.folder, *survey_plan(name, ring, home))


def check_home(ring, home):
    if max(p[0] for p in ring) - min(p[0] for p in ring) >= 180:
        raise ValueError("Use a local field on one side of the antimeridian.")
    if not transects.in_field(home, list(zip(ring, ring[1:]))):
        raise ValueError("HOME must lie inside or on the field perimeter.")


def survey_plan(name, ring, home):
    polygon = feature("Polygon", [ring],
                      {"site_name": name, "home": home, "stroke": "#327364", "fill": "#86c9b8", "fill-opacity": 0.18})
    return transects.sparse_plan(polygon)


def save_survey(folder, collection, rows, announce=True):
    write_step(folder, 0, [collection["features"][0]], announce)
    transects.save(folder, collection, rows, announce)
    if not (folder / "captures.csv").exists():
        log = template(folder)
        if announce:
            print(f"Capture log: {log}")


def new_survey_folder():
    base = Path(__file__).resolve().parent / "briefings"
    return base / (datetime.now().strftime("survey-%Y%m%d-%H%M%S") + "-" + uuid4().hex[:6])


def add_waypoint(args, sequence):
    index = len(sequence)
    previous = read_step(sequence[index-1], index-1)
    xy = parse_location(args.at if args.at is not None else input(f"Waypoint {index} latitude, longitude: "))
    action = args.action
    if action is None:
        action = input("Action on arrival (optional): ") if args.at is None else ""
    waypoint = feature("Point", xy, {"sequence":index, "name":f"Waypoint {index}", "action":action.strip(),
                                     "marker-color":"#cb751e", "marker-symbol":str(index) if index<10 else ""})
    features = previous[:index] + [waypoint]
    if index >= 2:
        positions = [f["geometry"]["coordinates"] for f in features[1:]]
        features.append(feature("LineString", positions, {"direction":f"Waypoint 1 to waypoint {index}, in sequence",
                                                           "stroke":"#bc5b16","stroke-width":4}))
    write_step(args.folder, index, features)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=None,
                        help="survey folder")
    interface = parser.add_mutually_exclusive_group()
    interface.add_argument("--gui", action="store_true", help="open the desktop survey planner")
    interface.add_argument("--cli", action="store_true", help="enter the site in the terminal")
    sub = parser.add_subparsers(dest="command")
    area = sub.add_parser("area", help="select the study area and create a Phase 1 mission")
    area.add_argument("--name", help="site name")
    bounds = area.add_mutually_exclusive_group()
    bounds.add_argument("--corner", action="append", help="latitude,longitude of a boundary corner (repeat in perimeter order)")
    bounds.add_argument("--center", help="WGS84 latitude,longitude at the centre of a rectangle")
    area.add_argument("--width-m", type=float, help="east-west width for --center, in metres")
    area.add_argument("--height-m", type=float, help="north-south height for --center, in metres")
    bounds.add_argument("--polygon", type=Path, help="import a WGS84 GeoJSON boundary")
    survey = sub.add_parser("phase1", help="generate a Phase 1 route and camera instructions for an existing area")
    area.add_argument("--home", help="WGS84 latitude,longitude of the takeoff and return point")
    area.add_argument("--confirm", action="store_true", help="confirm the supplied field and HOME and issue the route")
    survey.add_argument("--lanes", type=int, help=argparse.SUPPRESS)
    survey.add_argument("--photos", type=int, help=argparse.SUPPRESS)
    mapping = sub.add_parser("map", help="build the canopy-density map from actual Phase 1 captures")
    mapping.add_argument("--captures", type=Path, help="completed capture log (default: survey folder/captures.csv)")
    mapping.add_argument("--cell-m", type=float, default=10, help="grid cell size in metres")
    mapping.add_argument("--model", default=DEFAULT_MODEL, help="canopy segmentation model or local model directory")
    add = sub.add_parser("add", help="add a manual waypoint")
    add.add_argument("--at", help="latitude,longitude")
    add.add_argument("--action", help="action on arrival")
    show = sub.add_parser("show", help="show Phase 1 or a numbered manual step")
    show.add_argument("step", nargs="?", help="phase1 or a manual step number")
    # argparse otherwise mistakes a negative latitude followed by a comma for a flag.
    argv = list(sys.argv[1:])
    for i in reversed(range(len(argv) - 1)):
        if argv[i] in {"--home", "--corner", "--at", "--center"} and re.match(r"^-\d", argv[i+1]):
            argv[i:i+2] = [argv[i] + "=" + argv[i+1]]
    args = parser.parse_args(argv)
    default_folder = Path(__file__).resolve().parent / "briefings"
    if args.command and (args.gui or args.cli):
        parser.error("Use --gui or --cli without a subcommand.")
    if args.command is None and (args.gui or (not args.cli and args.folder is None)):
        try:
            from flightkit.survey_window import open_window
        except ImportError as exc:
            raise ValueError("The desktop planner requires Python with Tk. Use --cli for terminal entry.") from exc
        return open_window(args.folder)
    if args.command is None:
        folder = args.folder or new_survey_folder()
        args = area.parse_args([])
        args.command = "area"
        args.folder = folder
    elif args.folder is None:
        args.folder = default_folder
    sequence = snapshots(args.folder)
    if args.command == "area":
        return setup_area(args, sequence)
    if not sequence:
        raise ValueError("Run the area command to select a study area first.")
    if args.command == "map":
        from flightkit.mapping import prepare_map
        output = prepare_map(args.folder, args.captures or args.folder / "captures.csv", args.cell_m, args.model)
        print(output)
        return output
    if args.command == "phase1":
        polygon = read_step(sequence[0], 0)[0]
        saved_table = args.folder / "phase1" / "waypoints.csv"
        if "home" in polygon["properties"]:
            if args.lanes is not None or args.photos is not None:
                raise ValueError("This survey uses footprint-based spacing and continuous photos on all legs.")
            return transects.save(args.folder, *transects.sparse_plan(polygon))
        if not saved_table.is_file():
            raise ValueError("This archived field has no confirmed HOME. Import its perimeter into a new survey with area --polygon and --home.")
        with saved_table.open(encoding="utf-8-sig", newline="") as stream:
            include_altitude = "altitude_agl_m" in (csv.DictReader(stream).fieldnames or [])
        if not include_altitude:
            print("This archived plan has no recorded flight height. Export a new survey for the 100 m AGL brief.")
        lanes = 3 if args.lanes is None else args.lanes
        photos = 3 if args.photos is None else args.photos
        return transects.save(args.folder, *transects.plan(polygon, lanes, photos, include_altitude=include_altitude))
    if args.command == "add":
        return add_waypoint(args, sequence)
    if args.step == "phase1" or (args.step is None and len(sequence) == 1
                                 and (args.folder / "phase1").is_dir()):
        return transects.show(args.folder)
    step = max(sequence) if args.step is None else int(args.step)
    if step not in sequence:
        raise ValueError(f"Choose a step from 0 to {max(sequence)}.")
    features = read_step(sequence[step], step)
    print(f"Site: {features[0]['properties']['site_name']} | step {step}")
    print(sequence[step])
    for f in features[1:step+1]:
        lon, lat = f["geometry"]["coordinates"]
        prop = f["properties"]
        print(f"{prop['name']}  {lat}, {lon}  {prop['action']}")


def cli():
    try:
        main()
    except (OSError, ValueError, RuntimeError, ImportError, KeyError, EOFError, KeyboardInterrupt) as exc:
        print(f"Operation stopped: {exc or 'input ended'}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    cli()
