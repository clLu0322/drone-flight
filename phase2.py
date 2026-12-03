"""Review the Phase 1 canopy map and approve a clustered 35 m search mission."""
import argparse
import csv
from dataclasses import dataclass
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from flightkit.capture_log import template
from flightkit.mapping import DEFAULT_MODEL, prepare_map, write_json
from flightkit.mission_format import mission_feature
from flightkit.transects import feature


@dataclass
class Proposal:
    run: Path
    info: dict
    grid: object
    cover: object
    counts: object
    home: tuple
    home_wgs84: tuple
    hotspots: object


def load_map(run):
    import numpy as np
    from flightkit.phase2_map import FieldGrid

    run = Path(run)
    info = json.loads((run / "survey.json").read_text(encoding="utf-8"))
    area = mission_feature(info["area"])
    info["area"] = area
    version = info.get("format_version", 1)
    if version not in (1, 2):
        raise ValueError("Unsupported Phase 1 map format.")
    grid = FieldGrid.from_area(area, info["cell_m"], legacy=version == 1)
    with np.load(run / "grid.npz", allow_pickle=False) as data:
        cover, counts = data["cover"], data["counts"]
    if cover.shape != grid.inside.shape or counts.shape != cover.shape:
        raise ValueError("The saved grid dimensions do not match the study area.")
    if not np.issubdtype(counts.dtype, np.integer) or np.any(counts < 0):
        raise ValueError("The map contains invalid observation counts.")
    if not np.any(counts[grid.inside]) and info.get("source_kind") != "synthetic":
        raise ValueError("The saved field has no photo observations.")
    if not np.isfinite(cover[grid.inside]).all():
        raise ValueError("The saved canopy map is incomplete inside the study field.")
    return info, grid, cover, counts


def preview(run, home=None):
    from shapely.geometry import Point, Polygon
    from shapely.ops import nearest_points
    from flightkit.hotspots import plan_hotspots

    info, grid, cover, counts = load_map(run)
    saved = info["area"]["properties"].get("home")
    if saved is not None:
        if home is not None and list(home) != list(saved):
            raise ValueError("Use the HOME confirmed with the Phase 1 site.")
        home = saved
    if home is None:
        raise ValueError("This older map has no HOME. Enter the takeoff latitude and longitude.")
    from phase1 import coordinates
    if not isinstance(home, (list, tuple)) or len(home) != 2:
        raise ValueError("HOME must contain one longitude and latitude.")
    home = tuple(coordinates(*home))
    ring = info["area"]["geometry"]["coordinates"][0]
    if not Polygon(ring).buffer(1e-12).covers(Point(home)):
        raise ValueError("HOME must be inside the confirmed field or on its boundary.")
    projected = Point(grid.forward.transform(*home))
    # A straight WGS84 edge projects as a slight curve. Use the closest point
    # on the map polygon for routing, and retain the operator's GPS for export.
    xy = nearest_points(grid.field, projected)[0].coords[0]
    hotspots = plan_hotspots(grid, cover, xy)
    return Proposal(Path(run), info, grid, cover, counts, xy, home, hotspots)


def cluster_features(plan):
    """Polygonize contiguous runs of selected cells, retaining gaps and cutouts."""
    import numpy as np
    from shapely.geometry import box, mapping
    from shapely.ops import transform, unary_union

    features = []
    grid = plan.grid
    for index, mask in enumerate(plan.hotspots.clusters, 1):
        strips = []
        for y in np.flatnonzero(mask.any(axis=1)):
            edges = np.flatnonzero(np.diff(np.r_[False, mask[y], False]))
            for start, stop in edges.reshape(-1, 2):
                strips.append(box(grid.x[start], grid.y[y], grid.x[stop], grid.y[y+1]))
        outline = unary_union(strips).intersection(grid.field)
        geom = transform(grid.inverse.transform, outline)
        features.append({"type": "Feature", "geometry": mapping(geom),
                         "properties": {"region_id": index, "cells": int(mask.sum())}})
    return features


def waypoint_table(plan, steps):
    rows = []
    for index, point in enumerate(steps, 1):
        lon, lat = (plan.home_wgs84 if point.stage == "home"
                    else plan.grid.inverse.transform(*point.xy))
        rows.append({"sequence": index, "waypoint_id": f"P2-{index:02d}",
                     "latitude": lat, "longitude": lon, "altitude_agl_m": 35,
                     "speed_m_s": 5, "camera": "nadir", "stage": point.stage,
                     "incoming_leg": point.incoming_leg})
    return rows


def write_table(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def confirm(plan):
    from flightkit.coverage import plan_coverage, path_inside

    destination = plan.run / "confirmed"
    if destination.exists():
        raise ValueError(f"This map already has an approved mission at {destination}.")
    if not plan.hotspots.lanes:
        raise ValueError("No search lanes were found. Review the field and canopy map.")
    route = list(plan_coverage(plan.grid, plan.hotspots.lanes, plan.home))
    if len(route) < 2:
        raise ValueError("The planner could not produce a search route.")
    rows = waypoint_table(plan, route)
    regions = cluster_features(plan)
    # Generate all files together. Concurrent review windows can publish only once.
    with TemporaryDirectory(dir=plan.run, prefix=".approve-") as temp:
        stage = Path(temp) / "confirmed"
        stage.mkdir()
        write_json(stage / "search-area.geojson", {"type": "FeatureCollection", "features": regions})
        positions = [[row["longitude"], row["latitude"]] for row in rows]
        points = [feature("Point", pos, row) for pos, row in zip(positions, rows)]
        points.append(feature("LineString", positions, {"name": "Phase 2 full search and return"}))
        write_json(stage / "route.geojson", {"type": "FeatureCollection", "features": points})
        write_table(stage / "waypoints.csv", rows)
        if any(step.stage == "cleanup" for step in route):
            from flightkit.coverage import RoutePoint
            first_cleanup = next(i for i, step in enumerate(route) if step.stage == "cleanup")
            departure = route[first_cleanup - 1]
            xy = list(path_inside(plan.grid.field, departure.xy, plan.home))
            if not xy or tuple(xy[0]) != tuple(departure.xy):
                xy.insert(0, departure.xy)
            short_return = [RoutePoint(tuple(p), "transit", "return") for p in xy]
            short_return[-1] = RoutePoint(plan.home, "home", "return")
            return_rows = waypoint_table(plan, short_return)
            for i, row in enumerate(return_rows):
                row["waypoint_id"] = f"P2-R{i:02d}" if i else rows[first_cleanup - 1]["waypoint_id"]
            return_rows[0]["incoming_leg"] = "departure"
            write_table(stage / "return-after-hotspots.csv", return_rows)
        try:
            stage.rename(destination)
        except OSError:
            if destination.exists():
                raise ValueError("Another window already approved this mission.") from None
            raise
    return destination


def main():
    from flightkit.phase2_review import choose_map, open_review, proposal_figure
    from phase1 import parse_location

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command")
    for name, help_text in (("review", "open the map and approve the proposed search regions"),
                            ("preview", "save a picture of the proposed regions for review")):
        cmd = commands.add_parser(name, help=help_text)
        cmd.add_argument("run", type=Path, help="Phase 1 map folder containing survey.json and grid.npz")
        cmd.add_argument("--home", type=parse_location, help="latitude,longitude for an older map without HOME")
    # Keep previously distributed batch commands usable.
    form = commands.add_parser("template", help="create a missing Phase 1 capture log")
    form.add_argument("--folder", type=Path, required=True)
    mapping = commands.add_parser("prepare", help="build the Phase 1 map from a completed capture log")
    mapping.add_argument("--folder", type=Path, required=True)
    mapping.add_argument("--captures", type=Path)
    mapping.add_argument("--cell-m", type=float, default=10)
    mapping.add_argument("--model", default=DEFAULT_MODEL)
    mapping.add_argument("--no-window", action="store_true")
    args = parser.parse_args()
    if args.command == "template":
        print(template(args.folder))
        return
    if args.command == "prepare":
        run = prepare_map(args.folder, args.captures or args.folder / "captures.csv",
                          args.cell_m, args.model)
        if args.no_window:
            return
    elif args.command == "preview":
        plan = preview(args.run, args.home)
        fig, _ = proposal_figure(plan)
        output = args.run / "search-preview.png"
        fig.savefig(output, dpi=160)
        print(f"{len(plan.hotspots.clusters)} search regions, {len(plan.hotspots.lanes)} base lanes. {output}")
        return
    elif args.command == "review":
        run = args.run
    else:
        run = choose_map()
        if run is None:
            return
    open_review(run, getattr(args, "home", None))


if __name__ == "__main__":
    try:
        main()
    except ImportError as exc:
        sys.exit(f"Missing a mapping or planning dependency ({exc}). See README.md.")
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        sys.exit(f"Operation stopped: {exc}")
