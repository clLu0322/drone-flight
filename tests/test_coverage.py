import math
import unittest
from types import SimpleNamespace

import numpy as np
from shapely import intersects_xy
from shapely.geometry import LineString, Polygon, box


def grid_for(field, spacing=10.0):
    west, south, east, north = field.bounds
    x = np.linspace(west, east, 1 + math.ceil((east-west)/spacing))
    y = np.linspace(south, north, 1 + math.ceil((north-south)/spacing))
    xc, yc = (x[:-1]+x[1:])/2, (y[:-1]+y[1:])/2
    return SimpleNamespace(field=field, x=x, y=y, xc=xc, yc=yc,
                           inside=intersects_xy(field, xc[None, :], yc[:, None]))


class CoverageTests(unittest.TestCase):
    def test_closes_a_covered_strip_without_cleanup(self):
        from flightkit.coverage import plan_coverage
        grid = grid_for(box(0, 0, 100, 16))
        home = (2., 2.)
        route = plan_coverage(grid, [((0, 8), (100, 8))], home)
        self.assertEqual([route[0].xy, route[-1].xy], [home, home])
        self.assertEqual((route[0].stage, route[-1].stage), ('home', 'home'))
        self.assertNotIn('cleanup', [p.stage for p in route])
        main = [p.xy for p in route if p.stage == 'hotspot']
        self.assertEqual(main, [(0.,8.), (100.,8.)])

    def test_caps_extension_and_marks_optional_sweeps(self):
        from flightkit.coverage import plan_coverage
        grid = grid_for(box(0, 0, 210, 105))
        lanes = [((85, 20), (125, 20))]
        route = plan_coverage(grid, lanes, (80, 10))
        a, b = [p.xy for p in route if p.stage == 'hotspot']
        self.assertTrue(a[0]<85 or b[0]>125)
        self.assertGreaterEqual(a[0], 35 - 1e-7)
        self.assertLessEqual(b[0], 175 + 1e-7)
        self.assertEqual((a[1], b[1]), (20, 20))
        stages = [p.stage for p in route]
        self.assertIn('cleanup', stages)
        self.assertGreater(stages.index('cleanup'), max(i for i,s in enumerate(stages) if s=='hotspot'))
        # Audit far cells directly. The final HOME leg never earns search coverage.
        search = [p.xy for p in route[:max(i for i,s in enumerate(stages) if s=='cleanup')+1]]
        for x in (0, 100, 210):
            for y in (0, 90, 105):
                self.assertGreaterEqual(sampled_visible_metres(search, [x,y]), 5)

    def test_distinguishes_lanes_from_connecting_legs(self):
        from flightkit.coverage import plan_coverage
        grid = grid_for(box(0, 0, 90, 60))
        route = plan_coverage(grid, [((0, 12), (90, 12)), ((90, 48), (0, 48))], (20, 5))
        main = [p for p in route if p.stage == 'hotspot']
        self.assertEqual([p.incoming_leg for p in main],
                         ['transit', 'hotspot_sweep', 'transit', 'hotspot_sweep'])
        self.assertEqual(route[0].incoming_leg, 'departure')
        self.assertEqual(route[-1].incoming_leg, 'return')
        self.assertTrue(all(p.incoming_leg == 'cleanup' for p in route if p.stage == 'cleanup'))

    def test_routes_around_a_concave_field_notch(self):
        from flightkit.coverage import path_inside, plan_coverage
        field = Polygon([(0,0),(120,0),(120,120),(85,120),(85,35),(35,35),(35,120),(0,120)])
        self.assertGreater(len(path_inside(field, (10,110), (110,110))), 2)
        route = plan_coverage(grid_for(field), [((10,95),(10,45)),((110,45),(110,95))], (10,110))
        for a, b in zip(route,route[1:]):
            self.assertTrue(field.buffer(1e-7).covers(LineString((a.xy,b.xy))), (a,b))
        self.assertEqual(route[-1].xy, (10,110))

    def test_rejects_an_empty_or_out_of_field_search(self):
        from flightkit.coverage import plan_coverage
        grid = grid_for(box(0,0,80,80))
        with self.assertRaisesRegex(ValueError, 'hotspot'):
            plan_coverage(grid, [], (0,0))
        with self.assertRaisesRegex(ValueError, 'inside'):
            plan_coverage(grid, [((3,3),(20,30))], (-10,0))


def sampled_visible_metres(points, xy):
    """Direct check of both ends of each <=5 m interval at a single ground point."""
    total = 0.
    for a,b in zip(np.array(points)[:-1], np.array(points)[1:]):
        distance = math.dist(a,b)
        if distance == 0:
            continue
        n = math.ceil(distance / 5.)
        uv = (b-a)/distance
        pose = np.linspace(a,b,n+1)
        delta = xy-pose
        ok = np.abs(delta@uv) <= 35*math.tan(math.radians(55.8/2))
        ok &= np.abs(delta@[-uv[1],uv[0]]) <= 35*math.tan(math.radians(70.5/2))
        radius = min(1352/(2*math.tan(math.radians(70.5/2))),
                     1014/(2*math.tan(math.radians(55.8/2))))*.75/16
        ok &= np.sum(delta**2,axis=1)+35**2 <= radius**2
        total += np.count_nonzero(ok[:-1]&ok[1:])*distance/n
    return total


if __name__ == '__main__':
    unittest.main()
