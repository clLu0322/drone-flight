"""Read mission data written before the English waypoint format was introduced."""
import csv
import json
import re

LEGACY_KEYS = {
    "實驗地區": "site_name", "順序": "sequence", "航點": "waypoint_id",
    "緯度": "latitude", "經度": "longitude", "航帶": "transect",
    "動作": "action", "鏡頭": "camera", "張數": "photo_count",
    "名稱": "name", "方向": "direction",
}
LEGACY_ACTIONS = {"拍照": "take_photo", "通過": "transit", "搜索觀察": "search_observe"}
LEGACY_NAMES = {"Phase 1 航點順序": "Phase 1 flight order", "第二趟搜索順序": "Phase 2 search sequence",
                "人工確認的搜索區": "Approved search area"}


def mission_fields(raw):
    result = {LEGACY_KEYS.get(key, key): value for key, value in raw.items()}
    if "航點" in raw and "動作" in raw:
        result["action"] = LEGACY_ACTIONS.get(raw["動作"], raw["動作"])
    if raw.get("鏡頭") == "垂直向下":
        result["camera"] = "nadir"
    if "名稱" in raw:
        name = raw["名稱"]
        if "順序" in raw and name == f"航點 {raw['順序']}":
            result["name"] = f"Waypoint {raw['順序']}"
        elif name in LEGACY_NAMES:
            result["name"] = LEGACY_NAMES[name]
    if "方向" in raw:
        match = re.fullmatch(r"航點 1 → 航點 (\d+)（依編號）", raw["方向"])
        if match:
            result["direction"] = f"Waypoint 1 to waypoint {match[1]}, in sequence"
    return result


def mission_feature(item):
    return {**item, "properties": mission_fields(item["properties"])}


def waypoint_rows(stream):
    return (mission_fields(row) for row in csv.DictReader(stream))


def same_saved_file(existing, proposed):
    if not existing.is_file():
        return False
    if existing.read_bytes() == proposed.read_bytes():
        return True
    try:
        if existing.suffix == ".csv":
            with existing.open(encoding="utf-8-sig", newline="") as old, proposed.open(encoding="utf-8-sig", newline="") as new:
                return list(waypoint_rows(old)) == list(waypoint_rows(new))
        saved = json.loads(existing.read_text(encoding="utf-8"))
        saved["features"] = [mission_feature(f) for f in saved["features"]]
        return saved == json.loads(proposed.read_text(encoding="utf-8"))
    except (KeyError, TypeError, ValueError, csv.Error):
        return False
