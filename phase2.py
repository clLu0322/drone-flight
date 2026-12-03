"""Phase 1 照片 → 樹冠覆蓋率熱圖 → 人工確認搜索區 → 第二趟航點。"""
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
    print(f"熱圖：{dest/'heatmap.png'}",flush=True)
    return dest


def confirm(run, corners, lanes, observations):
    from shapely.geometry import Polygon
    info = json.loads((run/"survey.json").read_text(encoding="utf-8"))
    if not (run/"heatmap.png").is_file() or not (run/"grid.npz").is_file():
        raise ValueError("請先完成熱圖分析。")
    output = run/"confirmed"
    if output.exists():
        raise ValueError(f"此熱圖已有經確認的任務：{output}")
    ring = close_boundary([coordinates(*p) for p in corners])
    area = info["area"]
    selection = Polygon(ring)
    if not selection.is_valid:
        raise ValueError("搜索邊界無效，請依序重選角點。")
    if not Polygon(area["geometry"]["coordinates"][0]).covers(selection):
        raise ValueError("搜索邊界必須完全在實驗區內，請調整角點。")
    selected = feature("Polygon",[ring],{"名稱":"人工確認的搜索區","實驗地區":area["properties"]["實驗地區"],
                                        "stroke":"#1e6754","fill":"#68bfa0","fill-opacity":0.15})
    features = [selected]
    rows = []
    for order,(lon,lat,lane) in enumerate(transect_stops(selected,lanes,observations),1):
        row = {"順序":order, "航點":f"P2-{order:02d}", "緯度":lat, "經度":lon,
               "航帶":lane or "", "動作":"搜索觀察" if lane else "通過"}
        rows.append(row)
        features.append(feature("Point",[lon,lat],dict(row,**{"marker-color":"#bf6437" if lane else "#727877"})))
    if len(rows)>1:
        features.append(feature("LineString",[[r["經度"],r["緯度"]] for r in rows],
                                {"名稱":"第二趟搜索順序","stroke":"#254fb9"}))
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
                raise ValueError("此熱圖已從另一個視窗確認，原任務已保留。") from None
            raise
    return output


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest="command")
    form=commands.add_parser("template",help="依 Phase 1 拍照點產生回傳紀錄空表")
    form.add_argument("--folder",type=Path,default=DEFAULT_FOLDER)
    mapping=commands.add_parser("prepare",help="執行 TCD 與 GP，顯示熱圖供圈選")
    mapping.add_argument("--folder",type=Path,default=DEFAULT_FOLDER)
    mapping.add_argument("--captures",type=Path,help="預設讀取場次資料夾的 captures.csv")
    mapping.add_argument("--cell-m",type=float,default=10,help="目標網格大小（公尺）")
    mapping.add_argument("--model",default=DEFAULT_MODEL,help="TCD 模型本機資料夾或 Hugging Face ID")
    mapping.add_argument("--no-window",action="store_true",help="只存熱圖，稍後使用 review 圈選")
    review=commands.add_parser("review",help="重開已產生的熱圖")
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
        sys.exit(f"缺少 Phase 2 所需套件或圖形支援：{e}。請參考 PHASE2.md。")
    except (OSError,ValueError,KeyError,RuntimeError) as e:
        sys.exit(f"未完成：{e}")
