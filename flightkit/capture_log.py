"""Phase 1 photo log exchanged between the operator and the analyst."""
import csv
from dataclasses import dataclass
import math
from pathlib import Path

from flightkit.mission_format import waypoint_rows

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
            raise ValueError("Missing capture log columns: " + ", ".join(sorted(missing)))
        for line, row in enumerate(reader, 2):
            try:
                if None in row:
                    raise ValueError("Unexpected extra CSV fields. Check for unquoted commas.")
                values = [(row[k] or "").strip() for k in FIELDS]
                photo, waypoint = values[:2]
                if not photo and not any(values[2:]):
                    continue  # Blank rows in the template represent unflown captures.
                if waypoint not in planned:
                    raise ValueError(f"{waypoint} is not a Phase 1 photo stop for this survey")
                file = (Path(path).parent / photo).resolve()
                if not photo or not file.is_file():
                    raise ValueError(f"Photo not found: {photo!r}")
                if file in seen:
                    raise ValueError(f"Duplicate photo: {photo}")
                numbers = list(map(float, values[2:]))
                if not all(map(math.isfinite, numbers)):
                    raise ValueError("Capture coordinates, angles and height must be finite numbers")
                cap = Capture(file, waypoint, *numbers)
                if not (-90 <= cap.latitude <= 90 and -180 <= cap.longitude <= 180
                        and cap.altitude_agl_m > 0 and -90 <= cap.pitch_deg <= 90
                        and 0 < cap.hfov_deg < 180):
                    raise ValueError("Check latitude, longitude, height above ground, camera pitch and horizontal field of view")
                records.append(cap)
                seen.add(file)
            except (ValueError, TypeError) as e:
                raise ValueError(f"{path}, line {line}: {e}") from e
    if not records:
        raise ValueError("The capture log has no completed photo records.")
    return records


def photo_points(folder):
    path = folder / "phase1" / "waypoints.csv"
    with path.open(encoding="utf-8-sig", newline="") as stream:
        planned = [row["waypoint_id"] for row in waypoint_rows(stream) if row["action"] == "take_photo"]
    if not planned:
        raise ValueError("This survey contains no Phase 1 photo stops.")
    return planned


def template(folder):
    path = folder / "captures.csv"
    rows = []
    for waypoint in photo_points(folder):
        row = dict.fromkeys(FIELDS, "")
        row["waypoint_id"] = waypoint
        rows.append(row)
    try:
        with path.open("x", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)
    except FileExistsError:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            existing = csv.DictReader(stream)
            if existing.fieldnames == list(FIELDS) and list(existing) == rows:
                return path
        raise ValueError(f"A capture log already exists at {path}.") from None
    return path
