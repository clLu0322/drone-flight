"""Phase 1 photo log exchanged between the operator and the analyst."""
import csv
from dataclasses import dataclass
import math
from pathlib import Path

FIELDS = ("photo", "waypoint_id", "latitude", "longitude", "altitude_agl_m",
          "yaw_deg", "pitch_deg", "roll_deg", "hfov_deg")


@dataclass(frozen=True)
class Capture:
    photo: Path
    waypoint_id: str
    latitude: float
    longitude: float
    altitude_agl_m: float
    yaw_deg: float
    pitch_deg: float
    roll_deg: float
    hfov_deg: float


def read_captures(path, planned):
    records, seen = [], set()
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        missing = set(FIELDS) - set(reader.fieldnames or ())
        if missing:
            raise ValueError("拍攝紀錄缺少欄位：" + ", ".join(sorted(missing)))
        for line, row in enumerate(reader, 2):
            try:
                if None in row:
                    raise ValueError("額外欄位可能來自未用引號包住的逗號")
                values = [(row[k] or "").strip() for k in FIELDS]
                photo, waypoint = values[:2]
                if not photo and not any(values[2:]):
                    continue  # Blank rows in the template represent unflown captures.
                if waypoint not in planned:
                    raise ValueError(f"{waypoint} 不是此場次的 Phase 1 拍照點")
                file = (Path(path).parent / photo).resolve()
                if not photo or not file.is_file():
                    raise ValueError(f"找不到照片 {photo!r}")
                if file in seen:
                    raise ValueError(f"照片重複：{photo}")
                numbers = list(map(float, values[2:]))
                if not all(map(math.isfinite, numbers)):
                    raise ValueError("拍攝位置、角度和高度都必須是有限數值")
                cap = Capture(file, waypoint, *numbers)
                if not (-90 <= cap.latitude <= 90 and -180 <= cap.longitude <= 180
                        and cap.altitude_agl_m > 0 and -90 <= cap.pitch_deg <= 90
                        and 0 < cap.hfov_deg < 180):
                    raise ValueError("請核對緯經度、離地高度、鏡頭俯仰及水平視角")
                records.append(cap)
                seen.add(file)
            except (ValueError, TypeError) as e:
                raise ValueError(f"{path} 第 {line} 行：{e}") from e
    if not records:
        raise ValueError("拍攝紀錄沒有已填寫的照片。")
    return records


def photo_points(folder):
    path = folder / "phase1" / "waypoints.csv"
    with path.open(encoding="utf-8-sig", newline="") as stream:
        planned = [row["航點"] for row in csv.DictReader(stream) if row["動作"] == "拍照"]
    if not planned:
        raise ValueError("這個場次沒有 Phase 1 拍照航點。")
    return planned


def template(folder):
    path = folder / "captures.csv"
    ids = photo_points(folder)
    try:
        with path.open("x", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows({"waypoint_id":wp} for wp in ids)
    except FileExistsError:
        raise ValueError(f"{path} 已存在，保留現有拍攝紀錄。") from None
    return path
