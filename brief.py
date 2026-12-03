"""選定實驗區後生成 Phase 1 航線與逐航點拍照指示。"""

import argparse
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile

import phase1
from phase1 import feature


def coordinates(lon, lat):
    try:
        lon, lat = float(lon), float(lat)
    except (TypeError, ValueError):
        raise ValueError("座標必須是十進位數字。") from None
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise ValueError("緯度須介於 −90 至 90，經度須介於 −180 至 180。")
    return [lon, lat]


def parse_location(value):
    parts = re.split(r"[\s,，]+", value.strip())
    if len(parts) != 2:
        raise ValueError("請輸入「緯度, 經度」。")
    return coordinates(parts[1], parts[0])


def polygon_file(path):
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if isinstance(data, dict) and data.get("type") == "FeatureCollection":
        features = data.get("features", [])
        if not isinstance(features, list) or len(features) != 1:
            raise ValueError("選地用的 GeoJSON 應只包含一個實驗區。")
        data = features[0]
    if isinstance(data, dict) and data.get("type") == "Feature":
        data = data.get("geometry")
    if not isinstance(data, dict) or data.get("type") != "Polygon":
        raise ValueError("請選擇 WGS84 Polygon 格式的實驗區。")
    rings = data.get("coordinates")
    if not isinstance(rings, list) or len(rings) != 1 or not isinstance(rings[0], list):
        raise ValueError("請提供一個只有外邊界的實驗區。")
    result = []
    for pos in rings[0]:
        if not isinstance(pos, list) or len(pos) < 2:
            raise ValueError("GeoJSON 座標應為 [經度, 緯度]。")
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
        raise ValueError("請依邊界順序選至少三個不同角點。")
    edges = list(zip(corners, corners[1:]+corners[:1]))
    for i, (a,b) in enumerate(edges):
        for j in range(i+2, len(edges)):
            if i == 0 and j == len(edges)-1:
                continue
            if intersect(a,b,*edges[j]):
                raise ValueError("實驗區的邊界交叉，請依地圖上的順序輸入角點。")
    signed_area = math.fsum(cross(corners[0], a, b) for a,b in edges)
    if signed_area == 0:
        raise ValueError("角點在同一直線上，請重新確認範圍。")
    if signed_area < 0:
        corners = corners[:1] + corners[:0:-1]
    return corners + corners[:1]


def write_step(folder, number, features):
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
        raise ValueError("這一步已經存在，請重新查看目前進度。") from None
    finally:
        temp_path.unlink(missing_ok=True)
    print(f"已建立 {path}")


def snapshots(folder):
    sequence = {}
    for file in folder.glob("*.geojson"):
        match = re.fullmatch(r"(\d+)-(area|waypoint)\.geojson", file.name)
        if match:
            step = int(match[1])
            expected = "000-area.geojson" if step == 0 else f"{step:03d}-waypoint.geojson"
            if file.name != expected:
                raise ValueError(f"步驟檔名應為 {expected}，請檢查 {file.name}。")
            sequence[step] = file
    if sorted(sequence) != list(range(len(sequence))):
        raise ValueError("步驟編號不連續，請先找回缺少的地圖檔。")
    return sequence


def read_step(path, step):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("type") != "FeatureCollection":
        raise ValueError(f"{path.name} 不是步驟地圖。")
    features = data.get("features")
    types = ["Polygon"] + ["Point"] * step + (["LineString"] if step >= 2 else [])
    if not isinstance(features, list) or len(features) != len(types):
        raise ValueError(f"{path.name} 的航點數與檔名不符。")
    for item, kind in zip(features, types):
        if not isinstance(item, dict) or item.get("geometry", {}).get("type") != kind:
            raise ValueError(f"{path.name} 的實驗區或航點格式不符。")
    return features


def setup_area(args, existing):
    if existing:
        raise ValueError("這個資料夾已有實驗區。如需另一場測試，請指定不同的 --folder。")
    name = (args.name if args.name is not None else input("實驗地區名稱：")).strip()
    if not name:
        raise ValueError("請填寫實驗地區名稱。")
    if args.polygon:
        corners = polygon_file(args.polygon)
    elif args.corner:
        corners = [parse_location(text) for text in args.corner]
    else:
        corners = []
        print("依邊界順序逐點填寫緯度、經度。輸入完畢後按空白 Enter。")
        while True:
            value = input(f"角點 {len(corners)+1}：").strip()
            if not value:
                break
            corners.append(parse_location(value))
    polygon = feature("Polygon", [close_boundary(corners)],
                      {"實驗地區":name, "stroke":"#327364", "fill":"#86c9b8", "fill-opacity":0.18})
    collection, rows = phase1.plan(polygon, args.lanes, args.photos)
    write_step(args.folder, 0, [polygon])
    phase1.save(args.folder, collection, rows)


def add_waypoint(args, sequence):
    index = len(sequence)
    previous = read_step(sequence[index-1], index-1)
    xy = parse_location(args.at if args.at is not None else input(f"航點 {index} 緯度、經度："))
    action = args.action
    if action is None:
        action = input("到此要做的動作（可留白）：") if args.at is None else ""
    waypoint = feature("Point", xy, {"順序":index, "名稱":f"航點 {index}", "動作":action.strip(),
                                     "marker-color":"#cb751e", "marker-symbol":str(index) if index<10 else ""})
    features = previous[:index] + [waypoint]
    if index >= 2:
        positions = [f["geometry"]["coordinates"] for f in features[1:]]
        features.append(feature("LineString", positions, {"方向":f"航點 1 → 航點 {index}（依編號）",
                                                           "stroke":"#bc5b16","stroke-width":4}))
    write_step(args.folder, index, features)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=Path(__file__).resolve().parent/"briefings",
                        help="這場測試的步驟資料夾")
    sub = parser.add_subparsers(dest="command")
    area = sub.add_parser("area", help="選擇實驗區")
    area.add_argument("--name", help="實驗區名稱")
    bounds = area.add_mutually_exclusive_group()
    bounds.add_argument("--corner", action="append", help="緯度,經度，可重複指定")
    bounds.add_argument("--polygon", type=Path, help="從 WGS84 GeoJSON 匯入實驗區")
    survey = sub.add_parser("phase1", help="由已存實驗區產生 Phase 1 航線與拍照表")
    for command in (area, survey):
        command.add_argument("--lanes", type=int, default=3, help="南北向航帶數（預設 3）")
        command.add_argument("--photos", type=int, default=3, help="每段航帶的拍攝點數（預設 3）")
    add = sub.add_parser("add", help="新增一個航點")
    add.add_argument("--at", help="緯度,經度")
    add.add_argument("--action", help="此點要做的動作")
    show = sub.add_parser("show", help="查看指定步驟，預設為最新一步")
    show.add_argument("step", nargs="?", help="phase1 或手動步驟編號")
    args = parser.parse_args()
    if args.command is None:
        parser.print_help()
        return
    sequence = snapshots(args.folder)
    if args.command == "area":
        return setup_area(args, sequence)
    if not sequence:
        raise ValueError("請先使用 area 選擇實驗地區。")
    if args.command == "phase1":
        polygon = read_step(sequence[0], 0)[0]
        return phase1.save(args.folder, *phase1.plan(polygon, args.lanes, args.photos))
    if args.command == "add":
        return add_waypoint(args, sequence)
    if args.step == "phase1" or (args.step is None and len(sequence) == 1
                                 and (args.folder / "phase1").is_dir()):
        return phase1.show(args.folder)
    step = max(sequence) if args.step is None else int(args.step)
    if step not in sequence:
        raise ValueError(f"請選擇 0 至 {max(sequence)} 的步驟。")
    features = read_step(sequence[step], step)
    print(f"實驗區：{features[0]['properties']['實驗地區']}　步驟 {step}")
    print(sequence[step])
    for f in features[1:step+1]:
        lon, lat = f["geometry"]["coordinates"]
        prop = f["properties"]
        print(f"{prop['名稱']}　{lat}, {lon}　{prop['動作']}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, EOFError, KeyboardInterrupt) as exc:
        print(f"未完成操作：{exc or '輸入已結束'}", file=sys.stderr)
        sys.exit(1)
