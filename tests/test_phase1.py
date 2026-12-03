import csv
import json
from shutil import rmtree
import unittest

from test_brief import BriefCLI


class PhaseOneTest(BriefCLI, unittest.TestCase):
    def select(self, ring):
        args = [v for latlon in ring for v in ("--corner", latlon)]
        return self.run_tool("area", "--name", "Field A", *args, "--home", ring[0], "--confirm")

    def result(self):
        folder = self.folder / "phase1"
        features = json.loads((folder/"route.geojson").read_text(encoding="utf-8"))["features"]
        with (folder/"waypoints.csv").open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        return features, rows

    def test_flight_height_and_coordinates_agree_across_outputs(self):
        self.select(["0,0", "0,0.0045", "0.0045,0.0045", "0.0045,0"])
        features, rows = self.result()
        points = [f for f in features if f["geometry"]["type"] == "Point"]
        self.assertEqual(len(rows), 8)
        self.assertEqual(len(points), 8)
        self.assertEqual([int(r["sequence"]) for r in rows],list(range(1,9)))
        self.assertEqual(features[-1]["geometry"]["coordinates"], [p["geometry"]["coordinates"] for p in points])
        for row, point in zip(rows,points):
            self.assertEqual((row["altitude_agl_m"], point["properties"]["altitude_agl_m"]), ("100",100))
            self.assertEqual([float(row["longitude"]),float(row["latitude"])],point["geometry"]["coordinates"])
        self.assertIn("100 m AGL", self.run_tool("show", "phase1"))
        self.assertIn("100 m AGL", (self.folder / "phase1" / "route.svg").read_text())

    def test_concave_boundary_routes_capturing_transfers_inside_field(self):
        # U-shaped site. Its excluded notch is .002 < x < .004, y > .002.
        self.select(["0,0","0,0.006","0.006,0.006","0.006,0.004",
                     "0.002,0.004","0.002,0.002","0.006,0.002","0.006,0"])
        features, rows = self.result()
        route = features[-1]["geometry"]["coordinates"]
        self.assertTrue(any(r["action"] == "transfer" and r["capture_mode"] == "continuous" for r in rows))
        for a,b in zip(route,route[1:]):
            for i in range(101):
                x,y=(a[k]+(b[k]-a[k])*i/100 for k in (0,1))
                self.assertFalse(.002000001<x<.003999999 and y>.002000001)

    def test_repeat_preserves_confirmed_plan_and_preexisting_area(self):
        self.select(["1,1","1.005,1.004"])
        original = (self.folder/"000-area.geojson").read_bytes()
        before = (self.folder/"phase1"/"route.geojson").read_bytes()
        rmtree(self.folder/"phase1")
        self.run_tool("phase1")
        self.run_tool("phase1")
        self.assertEqual((self.folder/"000-area.geojson").read_bytes(),original)
        self.assertEqual((self.folder/"phase1"/"route.geojson").read_bytes(),before)

    def test_show_after_area_displays_phase1_instructions(self):
        self.select(["24,120","24,120.005","24.005,120.005","24.005,120"])
        text = self.run_tool("show")
        self.assertIn("P1-03", text)
        self.assertIn("continuous nadir", text)
        self.assertNotIn("P1-01", self.run_tool("show","0"))
        self.run_tool("add","--at","24.003,120.004","--action","補充說明")
        self.assertIn("補充說明",self.run_tool("show"))
        self.assertIn("P1-03",self.run_tool("show","phase1"))

    def test_slim_field_has_one_transect_and_returns_to_operator_home(self):
        self.select(["-35,-120", "-34.999,-119.999"])
        _, rows = self.result()
        self.assertEqual(len(rows), 4)
        self.assertEqual(float(rows[1]["longitude"]),float(rows[2]["longitude"]))
        self.assertEqual(rows[-1]["longitude"], "-120.0")

    def test_invalid_home_does_not_create_area(self):
        self.run_tool("area","--name","x","--corner","1,1","--corner","1,1.005","--corner","1.005,1",
                      "--home","1.004,1.004","--confirm",ok=False)
        self.assertFalse((self.folder/"000-area.geojson").exists())
