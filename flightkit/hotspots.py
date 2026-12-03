"""Build 35 m AGL hotspot sweeps from a metric Phase 1 canopy grid."""
from dataclasses import dataclass
from itertools import combinations
from math import dist
from typing import Optional

import numpy as np
from shapely import line_merge
from shapely.geometry import LineString
from sklearn.cluster import HDBSCAN


LANE_SPACING_M = 24.0
BAND_HALF_M = LANE_SPACING_M / 2.0
END_PAD_M = 5.0
MIN_CLUSTER_CELLS = 10
MERGE_DISTANCE_M = 150.0
TURN_COST_M_PER_RAD = 30.0


@dataclass
class HotspotPlan:
    mask: np.ndarray
    clusters: list
    lanes: list
    fallback: Optional[str] = None


def _line_parts(geometry):
    """Yield positive-length segments; a tangent can also return a Point."""
    if geometry.geom_type == "LineString" and geometry.length > 0:
        yield geometry
    elif hasattr(geometry, "geoms"):
        for piece in geometry.geoms:
            yield from _line_parts(piece)


def _sweep(grid, rows, columns):
    norths = grid.yc[rows]
    lower, upper = norths.min(), norths.max()
    bands = list(np.arange(lower, upper + 1e-6, LANE_SPACING_M))
    if bands[-1] < upper - BAND_HALF_M:
        bands.append(upper)
    lanes = []
    reverse = False
    for north in bands:
        in_band = columns[np.abs(norths - north) <= BAND_HALF_M + 1e-6]
        if not in_band.size:
            continue
        west = grid.xc[in_band.min()] - END_PAD_M
        east = grid.xc[in_band.max()] + END_PAD_M
        line = LineString([(west, north), (east, north)])
        clipped = line_merge(grid.field.intersection(line))
        pieces = sorted((p.bounds[0], p.bounds[2]) for p in _line_parts(clipped))
        if not pieces:
            continue
        if reverse:
            pieces = [(hi, lo) for lo, hi in reversed(pieces)]
        lanes.extend(((start, float(north)), (end, float(north))) for start, end in pieces)
        reverse = not reverse
    return lanes


@dataclass
class _Region:
    rows: np.ndarray
    columns: np.ndarray
    centroid: tuple
    lanes: list
    points: np.ndarray
    length: float
    cost: float


def _region(grid, rows, columns):
    centroid = (float(grid.xc[columns].mean()), float(grid.yc[rows].mean()))
    lanes = _sweep(grid, rows, columns)
    points = np.asarray(lanes, dtype=float).reshape(-1, 2)
    delta = np.diff(points, axis=0)
    length = float(np.linalg.norm(delta, axis=1).sum())
    # Heading measured from north, as in the original length-plus-turn metric.
    headings = np.arctan2(delta[:, 0], delta[:, 1])
    turns = np.abs((np.diff(headings) + np.pi) % (2 * np.pi) - np.pi).sum()
    return _Region(rows, columns, centroid, lanes, points, length,
                   length + TURN_COST_M_PER_RAD * turns)


def _merge_regions(grid, regions):
    """Take the first cost-reducing merge and restart, in density-label order."""
    while True:
        for a, b in combinations(range(len(regions)), 2):
            left, right = regions[a], regions[b]
            if dist(left.centroid, right.centroid) > MERGE_DISTANCE_M:
                continue
            transit = min(dist(p, q) for p in left.points[[0, -1]]
                          for q in right.points[[0, -1]])
            merged = _region(grid, np.concatenate((left.rows, right.rows)),
                             np.concatenate((left.columns, right.columns)))
            if merged.lanes and merged.cost < left.cost + right.cost + transit:
                regions[a] = merged
                del regions[b]
                break
        else:
            return sorted(regions, key=lambda region: region.centroid[1])


def _oriented_tour(regions, home):
    """Solve the closed GTSP with a forward/reverse sweep node per region."""
    from ortools.constraint_solver import pywrapcp, routing_enums_pb2

    endpoints = [(home, home)]
    lengths = [0.]
    for region in regions:
        start, end = region.points[[0, -1]]
        endpoints.extend([(start, end), (end, start)])
        lengths.extend([region.length, region.length])

    # The reference objective truncates each transition-plus-destination sweep
    # to centimetres and charges the final transition back to home.
    distances = [[0 if i == j else int((dist(exit_i, entry_j) + lengths[j]) * 100)
                  for j, (entry_j, _) in enumerate(endpoints)]
                 for i, (_, exit_i) in enumerate(endpoints)]
    manager = pywrapcp.RoutingIndexManager(len(endpoints), 1, 0)
    routing = pywrapcp.RoutingModel(manager)
    travel = routing.RegisterTransitCallback(
        lambda a, b: distances[manager.IndexToNode(a)][manager.IndexToNode(b)])
    routing.SetArcCostEvaluatorOfAllVehicles(travel)
    # Preserve the reference penalty on ordinary fields. On larger fields,
    # skipping a region must still cost more than a complete feasible tour.
    penalty = max(10_000_000, (len(regions) + 1) * max(map(max, distances)) + 1)
    for k in range(len(regions)):
        choices = [manager.NodeToIndex(2 * k + 1), manager.NodeToIndex(2 * k + 2)]
        routing.AddDisjunction(choices, penalty, 1)
    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    params.time_limit.seconds = 1
    solution = routing.SolveWithParameters(params)
    if solution is None:
        raise ValueError("OR-Tools could not find a hotspot tour.")
    visited = []
    idx = routing.Start(0)
    while not routing.IsEnd(idx):
        node = manager.IndexToNode(idx)
        if node:
            visited.append(((node - 1) // 2, (node - 1) % 2 == 1))
        idx = solution.Value(routing.NextVar(idx))
    if len(visited) != len(regions):
        raise ValueError("OR-Tools could not route every hotspot region.")
    return visited


def plan_hotspots(grid, cover, home_xy):
    """Return a priority mask, retained region masks, and ordered (east, north) lanes.

    Under the coniferous-forest / grassland-pasture hypothesis, Table 1 roe-deer
    habitat ranks are 0.90 for the forest proxy and 0.75/0.70/0.65 for pasture
    in successive distance bands (Balciauskas et al., 2020, doi:10.3390/ani10081345).
    A rank threshold of 0.80 therefore selects exactly the canopy fractions >=0.50
    in every distance band. Unknown cells and centres outside the field are excluded.

    If density clustering finds only noise, the sweep is empty unless the whole
    field is selected. In that uniform case the field is one sweep region.
    """
    cover = np.asarray(cover, dtype=float)
    if cover.shape != grid.inside.shape:
        raise ValueError("Canopy array shape must match the field grid.")
    known = grid.inside & np.isfinite(cover)
    if np.any(known & ((cover < 0) | (cover > 1))):
        raise ValueError("Canopy fractions must lie between zero and one.")
    home = np.asarray(home_xy, dtype=float)
    if home.shape != (2,) or not np.isfinite(home).all():
        raise ValueError("Home must be a finite (east, north) point in metres.")
    mask = known & (cover >= 0.5)
    rows, columns = np.where(mask)
    regions = []
    if len(rows) >= MIN_CLUSTER_CELLS:
        # North first, east second reproduces the reference HDBSCAN tie order.
        coords = np.column_stack((grid.yc[rows], grid.xc[columns]))
        labels = HDBSCAN(min_cluster_size=MIN_CLUSTER_CELLS, min_samples=3,
                         cluster_selection_epsilon=5.0).fit_predict(coords)
        for label in np.unique(labels[labels >= 0]):
            keep = labels == label
            region = _region(grid, rows[keep], columns[keep])
            if region.lanes:
                regions.append(region)
    fallback = None
    if not regions and len(rows) and np.array_equal(mask, grid.inside):
        region = _region(grid, rows, columns)
        if region.lanes:
            regions.append(region)
            fallback = "full_field_single_scan_region"
    if not regions:
        return HotspotPlan(mask, [], [])

    regions = _merge_regions(grid, regions)
    clusters = []
    for region in regions:
        cells = np.zeros_like(mask)
        cells[region.rows, region.columns] = True
        clusters.append(cells)
    lanes = []
    for index, reverse in _oriented_tour(regions, home):
        sweep = regions[index].lanes
        if reverse:
            lanes.extend((end, start) for start, end in reversed(sweep))
        else:
            lanes.extend(sweep)
    return HotspotPlan(mask, clusters, lanes, fallback)
