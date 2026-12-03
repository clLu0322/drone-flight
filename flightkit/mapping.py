"""Build the Phase 1 canopy map from the confirmed site and actual capture poses."""
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

DEFAULT_MODEL = "restor/tcd-segformer-mit-b2"


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
                    encoding="utf-8")


def prepare_map(folder, captures, cell_m=10, model_name=DEFAULT_MODEL):
    import numpy as np
    from phase1 import read_step
    from flightkit.capture_log import photo_points, read_captures
    from flightkit.phase2_map import FieldGrid, infer
    from flightkit.phase2_review import map_figure

    folder = Path(folder)
    polygon = read_step(folder / "000-area.geojson", 0)[0]
    records = read_captures(captures, set(photo_points(folder)))
    grid = FieldGrid.from_area(polygon, cell_m)
    cover, std, counts, stats = infer(grid, records, model_name)
    info = {"format_version": 2, "area": polygon, "cell_m": cell_m, "model": model_name,
            "photos": stats, "observed_cells": int((counts > 0).sum()),
            "field_cells": int(grid.inside.sum())}
    parent = folder / "phase1" / "maps"
    parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = parent / f"run-{stamp}-{uuid4().hex[:8]}"
    with TemporaryDirectory(dir=parent, prefix=".map-") as temp:
        stage = Path(temp) / "map"
        stage.mkdir()
        np.savez_compressed(stage / "grid.npz", cover=cover, std=std, counts=counts)
        write_json(stage / "survey.json", info)
        figure, _ = map_figure(grid, cover, counts)
        figure.savefig(stage / "heatmap.png", dpi=160)
        figure.clear()
        stage.rename(dest)
    print(f"Phase 1 canopy map: {dest}", flush=True)
    return dest
