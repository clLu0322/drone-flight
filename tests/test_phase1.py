import csv
import json
from shutil import rmtree
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from test_brief import BriefCLI

class PhaseOneTest(BriefCLI, unittest.TestCase):

    def select(self, ring, *options):
        args = [v for latlon in ring for v in ("--corner", latlon)]
        return self.run_tool("area","--name","場地 A",*args,*options)

    def result(self):
        folder = self.folder / "phase1"
        geo = json.loads((folder/"route.geojson").read_text(encoding="utf-8"))
        with (folder/"waypoints.csv").open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        return geo["features"], rows

    def test_area_immediately_supplies_entire_camera_brief(self):
        self.select(["0,0", "0,0.006", "0.006,0.006", "0.006,0"])
        features, rows = self.result()
        pts = [f for f in features if f["geometry"]["type"] == "Point"]
        self.assertEqual(len(pts),9)
        xy = [p["geometry"]["coordinates"] for p in pts]
        for pos, (lon,lat) in zip(xy,[(5,1),(5,3),(5,5),(3,5),(3,3),(3,1),(1,1),(1,3),(1,5)]):
            self.assertAlmostEqual(pos[0],lon/1000)
            self.assertAlmostEqual(pos[1],lat/1000)
        self.assertEqual(features[-1]["geometry"]["coordinates"], xy)
        self.assertEqual([int(r["sequence"]) for r in rows],list(range(1,10)))
        for point,row in zip(pts,rows):
            self.assertEqual(point["properties"]["action"],"take_photo")
            self.assertEqual(point["properties"]["photo_count"],1)
            self.assertEqual(row["camera"],"nadir")
            self.assertEqual([float(row["longitude"]),float(row["latitude"])],point["geometry"]["coordinates"])

    def test_flight_height_in_plan_and_measured_height_left_blank(self):
        self.select(["0,0","0,0.006","0.006,0.006","0.006,0.004",
                     "0.002,0.004","0.002,0.002","0.006,0.002","0.006,0"])
        features, rows = self.result()
        self.assertEqual({row.get("altitude_agl_m") for row in rows}, {"100"})
        self.assertEqual({row["action"] for row in rows}, {"transit", "take_photo"})
        points = [f for f in features if f["geometry"]["type"] == "Point"]
        self.assertTrue(all(f["properties"].get("altitude_agl_m") == 100 for f in points))
        self.assertTrue(all(len(f["geometry"]["coordinates"]) == 2 for f in points))
        self.assertIn("100 m AGL", self.run_tool("show", "phase1"))
        self.assertIn("100 m AGL", (self.folder / "phase1" / "route.svg").read_text())
        with (self.folder / "captures.csv").open(encoding="utf-8-sig") as stream:
            self.assertTrue(all(row["altitude_agl_m"] == "" for row in csv.DictReader(stream)))

    def test_concave_site_uses_transit_only_when_a_leg_would_leave_site(self):
        # U-shaped area. The void is 2 < x < 4, y > 2.
        self.select(["0,0","0,0.006","0.006,0.006","0.006,0.004",
                     "0.002,0.004","0.002,0.002","0.006,0.002","0.006,0"])
        features, rows = self.result()
        route = features[-1]["geometry"]["coordinates"]
        self.assertTrue(any(r["action"]=="transit" and r["photo_count"]=="0" for r in rows))
        for a,b in zip(route,route[1:]):
            for i in range(101):
                x,y=(a[k]+(b[k]-a[k])*i/100 for k in (0,1))
                self.assertFalse(.002000001<x<.003999999 and y>.002000001)

    def test_repeat_and_preexisting_area(self):
        with TemporaryDirectory() as src:
            fixture = Path(src)/"input.json"
            fixture.write_text(json.dumps({"type":"Polygon","coordinates":[[[1,1],[2,1],[1,2],[1,1]]]}))
            self.run_tool("area","--name","舊場地","--polygon",str(fixture))
        # Reproduce a directory created by the previous release.
        original = (self.folder/"000-area.geojson").read_bytes()
        rmtree(self.folder/"phase1")
        self.run_tool("phase1","--lanes","1","--photos","1")
        features,rows=self.result()
        self.assertEqual(len(rows),1)
        self.assertEqual([f["geometry"]["type"] for f in features],["Polygon","Point"])
        self.run_tool("phase1","--lanes","1","--photos","1")
        self.assertEqual((self.folder/"000-area.geojson").read_bytes(),original)
        before=(self.folder/"phase1"/"route.geojson").read_bytes()
        self.run_tool("phase1","--lanes","2",ok=False)
        self.assertEqual(before,(self.folder/"phase1"/"route.geojson").read_bytes())

    def test_show_after_area_displays_phase1_instructions(self):
        self.select(["24,120","24,120.01","24.01,120.01","24.01,120"],"--photos","1")
        text = self.run_tool("show")
        self.assertIn("P1-03", text)
        self.assertIn("nadir", text)
        self.assertIn("Take 1 photo", text)
        self.assertNotIn("P1-01", self.run_tool("show","0"))
        self.run_tool("add","--at","24.003,120.004","--action","補充說明")
        self.assertIn("補充說明",self.run_tool("show"))
        self.assertIn("P1-03",self.run_tool("show","phase1"))

    def test_tangent_vertex_does_not_split_a_continuous_lane(self):
        # At the tip of a notch the north/south lane can run through uninterrupted.
        self.select(["0,0","0,6","2,6","3,3","4,6","6,6","6,0"],
                    "--lanes","1","--photos","3")
        _, rows = self.result()
        self.assertEqual([float(r["latitude"]) for r in rows],[1,3,5])

    def test_vendor_table_uses_readable_decimal_coordinates(self):
        self.select(["0,0","0,0.0012","0.0018,0.0012","0.0018,0"])
        _, rows = self.result()
        self.assertEqual(rows[-1]["longitude"],"0.0002")
        self.assertEqual(rows[5]["latitude"],"0.0003")

    def test_invalid_layout_does_not_create_area(self):
        self.run_tool("area","--name","x","--corner","1,1","--corner","1,2","--corner","2,1",
                      "--photos","0",ok=False)
        self.assertFalse((self.folder/"000-area.geojson").exists())
