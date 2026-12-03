"""Metric-grid tests for the habitat-priority sweep before route refinement."""
import itertools
import math
import unittest
from types import SimpleNamespace

try:
    import numpy as np
    from shapely import intersects_xy
    from shapely.geometry import LineString, Polygon, box
    from sklearn.cluster import HDBSCAN
    import ortools
except ImportError:
    np = None


def metric_grid(field, cell=10):
    left, bottom, right, top = field.bounds
    x = np.arange(left, right + cell, cell)
    y = np.arange(bottom, top + cell, cell)
    xc, yc = (x[:-1] + x[1:]) / 2, (y[:-1] + y[1:]) / 2
    inside = intersects_xy(field, xc[None, :], yc[:, None])
    return SimpleNamespace(field=field, x=x, y=y, xc=xc, yc=yc, inside=inside)


@unittest.skipIf(np is None, "Install Phase 2 dependencies for the hotspot tests")
class HotspotTest(unittest.TestCase):
    def setUp(self):
        from flightkit.hotspots import plan_hotspots
        self.plan = plan_hotspots

    def test_hot_cells_can_be_selected_without_a_density_cluster(self):
        grid = metric_grid(box(0, 0, 40, 20))
        cover = np.array([[.5, .49, np.nan, 0], [0, 0, 0, 0]])
        result = self.plan(grid, cover, (0, 0))
        np.testing.assert_array_equal(result.mask, [[1, 0, 0, 0], [0, 0, 0, 0]])
        self.assertEqual(result.clusters, [])
        self.assertEqual(result.lanes, [])

    def test_all_open_or_unknown_does_not_create_a_hotspot(self):
        grid = metric_grid(box(100, 20, 150, 130))
        for value in (0, np.nan):
            with self.subTest(value=value):
                result = self.plan(grid, np.full(grid.inside.shape, value), (105, 25))
                self.assertFalse(result.mask.any())
                self.assertEqual(result.lanes, [])

    def test_uniform_concave_field_splits_sweeps_at_both_walls(self):
        field = Polygon([(0, 0), (160, 0), (160, 100), (110, 100), (110, 30),
                         (50, 30), (50, 100), (0, 100)])
        grid = metric_grid(field)
        result = self.plan(grid, np.ones(grid.inside.shape), (0, 0))
        np.testing.assert_array_equal(result.mask, grid.inside)
        self.assertEqual(len(result.clusters), 1)
        np.testing.assert_array_equal(result.clusters[0], grid.inside)
        self.assertTrue(all(field.covers(LineString(lane)) for lane in result.lanes))
        at_53m = [sorted([start[0], end[0]]) for start, end in result.lanes
                  if start[1] == end[1] == 53]
        self.assertEqual(sorted(at_53m), [[0, 50], [110, 160]])

    def test_a_notch_touching_a_lane_at_one_point_keeps_the_sweep_continuous(self):
        field = Polygon([(0, 0), (160, 0), (160, 100), (100, 100), (80, 53),
                         (60, 100), (0, 100)])
        grid = metric_grid(field)
        result = self.plan(grid, np.ones(grid.inside.shape), (0, 0))
        at_53m = [sorted([start[0], end[0]]) for start, end in result.lanes
                  if start[1] == end[1] == 53]
        self.assertEqual(at_53m, [[0, 160]])

    def test_nearby_regions_merge_when_a_shared_sweep_saves_turns(self):
        grid = metric_grid(box(0, 0, 180, 90))
        cover = np.zeros(grid.inside.shape)
        cover[2:7, 2:7] = .7
        cover[2:7, 11:16] = .7
        result = self.plan(grid, cover, (5, 5))
        self.assertEqual(len(result.clusters), 1)
        np.testing.assert_array_equal(result.clusters[0], cover >= .5)
        self.assertEqual([sorted((p[0], q[0])) for p, q in result.lanes], [[20, 160]] * 3)

    def test_a_distant_hotspot_is_still_visited(self):
        grid = metric_grid(box(0, 0, 60000, 40))
        cover = np.zeros(grid.inside.shape)
        cover[:, :6] = .9
        cover[:, -6:] = .9
        result = self.plan(grid, cover, (5, 5))
        self.assertEqual(len(result.clusters), 2)
        self.assertTrue(any(start[0] > 59000 for start, _ in result.lanes))

    def test_two_clusters_keep_their_sweeps_and_choose_a_shortest_closed_tour(self):
        grid = metric_grid(box(0, 0, 300, 200))
        cover = np.zeros(grid.inside.shape)
        cover[1:6, 1:8] = .8
        cover[12:17, 22:29] = .9
        home = (290, 90)
        result = self.plan(grid, cover, home)
        self.assertEqual([int(c.sum()) for c in result.clusters], [35, 35])
        np.testing.assert_array_equal(result.clusters[0] | result.clusters[1], cover > 0)
        a = [(10, 15), (80, 15), (80, 39), (10, 39), (10, 55), (80, 55)]
        b = [(220, 125), (290, 125), (290, 149), (220, 149), (220, 165), (290, 165)]
        candidates = []
        for left, right in itertools.permutations((a, b)):
            for first in (left, left[::-1]):
                for second in (right, right[::-1]):
                    candidates.append([home, *first, *second, home])
        points = [home, *(pt for lane in result.lanes for pt in lane), home]
        self.assertIn(points, candidates)
        def closed_length(path):
            return sum(math.dist(start, end) for start, end in zip(path, path[1:]))
        self.assertAlmostEqual(closed_length(points), min(map(closed_length, candidates)))

    def test_malformed_cover_is_rejected(self):
        grid = metric_grid(box(0, 0, 70, 60))
        for cover in (np.ones((7, 6)), np.full((6, 7), -0.01), np.full((6, 7), 1.1)):
            with self.subTest(shape=cover.shape), self.assertRaises(ValueError):
                self.plan(grid, cover, (5, 5))
