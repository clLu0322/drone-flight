"""Validate a Phase 2 selection against the recorded WGS84 study boundary."""
from shapely.geometry import Polygon
from phase1 import close_boundary, coordinates, input_boundary, parse_location


def search_boundary(area, corners):
    ring = close_boundary([coordinates(*point) for point in corners])
    selection = Polygon(ring)
    if not selection.is_valid:
        raise ValueError("The search boundary is invalid. Select the corners in perimeter order.")
    if not Polygon(area["geometry"]["coordinates"][0]).covers(selection):
        raise ValueError("The entire search boundary must lie inside the study area. Adjust the corners.")
    return ring


def coordinate_selection(area, text):
    points = []
    for number, line in enumerate(text.splitlines(), 1):
        if line.strip():
            try:
                points.append(parse_location(line))
            except ValueError as exc:
                raise ValueError(f"Line {number}: {exc}") from exc
    return search_boundary(area, input_boundary(points))[:-1]
