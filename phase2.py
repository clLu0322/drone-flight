"""Process Phase 1 photos, review canopy cover, and approve the search area for Phase 2."""
import argparse
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

from capture_log import photo_points, read_captures, template
from brief import close_boundary, coordinates, read_step
from mission_format import mission_feature
from phase1 import feature, transect_stops

DEFAULT_FOLDER = Path(__file__).resolve().parent / "briefings"
DEFAULT_MODEL = "restor/tcd-segformer-mit-b2"


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2)+"\n",
                    encoding="utf-8")


def prepare(folder, manifest, cell_m, model):
    import numpy as np
    from phase2_map import FieldGrid, infer
    from phase2_review import map_figure
    polygon = read_step(folder/"000-area.geojson", 0)[0]
    captures = read_captures(manifest, set(photo_points(folder)))
    grid = FieldGrid(polygon["geometry"]["coordinates"][0], cell_m)
    cover, counts, stats = infer(grid, captures, model)
    info = {"area": polygon, "cell_m":cell_m, "model":model, "photos":stats,
            "observed_cells":int((counts>0).sum()), "field_cells":int(grid.inside.sum())}
    parent = folder / "phase2"
    parent.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = parent / f"run-{stamp}-{uuid4().hex[:8]}"
    with TemporaryDirectory(dir=parent,prefix=".heatmap-") as temp:
        pending = Path(temp)/"run"
        pending.mkdir()
        np.savez_compressed(pending/"grid.npz",cover=cover,counts=counts)
        write_json(pending/"survey.json",info)
        fig, _ = map_figure(grid, cover, counts)
        fig.savefig(pending/"heatmap.png", dpi=160)
        fig.clear()
        pending.rename(dest)
    print(f"Heatmap: {dest/'heatmap.png'}",flush=True)
    return dest


def confirm(run, corners, lanes, observations):
    from shapely.geometry import Polygon
    info = json.loads((run/"survey.json").read_text(encoding="utf-8"))
    if not (run/"heatmap.png").is_file() or not (run/"grid.npz").is_file():
        raise ValueError("Generate the heatmap before reviewing the search area.")
    output = run/"confirmed"
    if output.exists():
        raise ValueError(f"This heatmap already has an approved mission at {output}")
    ring = close_boundary([coordinates(*p) for p in corners])
    area = mission_feature(info["area"])
    selection = Polygon(ring)
    if not selection.is_valid:
        raise ValueError("The search boundary is invalid. Select the corners in perimeter order.")
    if not Polygon(area["geometry"]["coordinates"][0]).covers(selection):
        raise ValueError("The entire search boundary must lie inside the study area. Adjust the corners.")
    selected = feature("Polygon",[ring],{"name":"Approved search area","site_name":area["properties"]["site_name"],
                                        "stroke":"#1e6754","fill":"#68bfa0","fill-opacity":0.15})
    features = [selected]
    rows = []
    for order,(lon,lat,lane) in enumerate(transect_stops(selected,lanes,observations),1):
        row = {"sequence":order, "waypoint_id":f"P2-{order:02d}", "latitude":lat, "longitude":lon,
               "transect":lane or "", "action":"search_observe" if lane else "transit"}
        rows.append(row)
        features.append(feature("Point",[lon,lat],dict(row,**{"marker-color":"#bf6437" if lane else "#727877"})))
    if len(rows)>1:
        features.append(feature("LineString",[[r["longitude"],r["latitude"]] for r in rows],
                                {"name":"Phase 2 search sequence","stroke":"#254fb9"}))
    with TemporaryDirectory(dir=run,prefix=".confirm-") as temp:
        stage=Path(temp)/"confirmed"
        stage.mkdir()
        write_json(stage/"search-area.geojson",selected)
        write_json(stage/"route.geojson",{"type":"FeatureCollection","features":features})
        with (stage/"waypoints.csv").open("w",encoding="utf-8-sig",newline="") as stream:
            writer=csv.DictWriter(stream,fieldnames=list(rows[0]),lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        try:
            stage.rename(output)
        except OSError:
            if output.exists():
                raise ValueError("Another window has already approved this search area. Open the saved mission to review it.") from None
            raise
    return output


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest="command")
    form=commands.add_parser("template",help="create a capture log template from the Phase 1 photo stops")
    form.add_argument("--folder",type=Path,default=DEFAULT_FOLDER)
    mapping=commands.add_parser("prepare",help="run tree canopy segmentation and GP interpolation, then review the heatmap")
    mapping.add_argument("--folder",type=Path,default=DEFAULT_FOLDER)
    mapping.add_argument("--captures",type=Path,help="capture log (default: captures.csv in the survey folder)")
    mapping.add_argument("--cell-m",type=float,default=10,help="target grid cell size in metres")
    mapping.add_argument("--model",default=DEFAULT_MODEL,help="local TCD model directory or Hugging Face model ID")
    mapping.add_argument("--no-window",action="store_true",help="save the heatmap and open it later with review")
    review=commands.add_parser("review",help="open an existing heatmap for review")
    review.add_argument("run",type=Path)
    args=parser.parse_args()
    if args.command=="template":
        print(template(args.folder))
        return
    from phase2_review import open_review, choose_inputs
    if args.command=="review":
        open_review(args.run)
        return
    if args.command=="prepare":
        run=prepare(args.folder,args.captures or args.folder/"captures.csv",args.cell_m,args.model)
        if args.no_window:
            return
    else:
        inputs=choose_inputs()
        if not inputs:
            return
        folder, manifest=inputs
        run=prepare(folder,manifest,10,DEFAULT_MODEL)
    open_review(run)


if __name__=="__main__":
    try:
        main()
    except ImportError as e:
        sys.exit(f"A Phase 2 dependency or GUI component is unavailable ({e}). See PHASE2.md.")
    except (OSError,ValueError,KeyError,RuntimeError) as e:
        sys.exit(f"Operation stopped: {e}")
