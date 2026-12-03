import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOL = Path(__file__).resolve().parents[1] / "phase1.py"


class BriefCLI:
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)

    def run_tool(self, *args, data=None, ok=True):
        run = subprocess.run([sys.executable, str(TOOL), "--folder", str(self.folder), *args],
                             input=data, capture_output=True, text=True)
        if ok:
            self.assertEqual(run.returncode, 0, run.stderr)
        else:
            self.assertNotEqual(run.returncode, 0)
        return run.stdout + run.stderr


class VendorBriefTest(BriefCLI, unittest.TestCase):
    def area(self):
        self.run_tool("area", "--name", "測試區", "--corner", "24,120",
                      "--corner", "24,120.01", "--corner", "24.01,120", "--home", "24,120", "--confirm")

    def maps(self):
        return sorted(self.folder.glob("*.geojson"))

    def read(self, path):
        return json.loads(path.read_text(encoding="utf-8"))["features"]

    def test_progressive_snapshots_and_order(self):
        self.area()
        first, = self.maps()
        self.assertEqual(self.read(first)[0]["geometry"]["coordinates"][0],
                         [[120,24], [120.01,24], [120,24.01], [120,24]])
        old = first.read_bytes()
        self.run_tool("add", "--at", "24.001,120.001", "--action", "停留觀察")
        second = self.maps()[1]
        before = second.read_bytes()
        self.run_tool("add", "--at", "24.002,120.003", "--action", "朝中央拍攝")
        self.assertEqual(first.read_bytes(), old)
        self.assertEqual(second.read_bytes(), before)
        latest = self.read(self.maps()[2])
        self.assertEqual([f["geometry"]["type"] for f in latest], ["Polygon","Point","Point","LineString"])
        self.assertEqual(latest[2]["properties"]["action"], "朝中央拍攝")
        self.assertEqual(latest[-1]["geometry"]["coordinates"], [[120.001,24.001],[120.003,24.002]])
        self.assertEqual(self.read(second)[1]["properties"]["sequence"], 1)
        self.assertIn("停留觀察", self.run_tool("show","1"))
        self.assertNotIn("朝中央拍攝", self.run_tool("show","1"))

    def test_cannot_add_before_area_or_replace_area(self):
        self.run_tool("add","--at","24,120","--action","等待",ok=False)
        self.assertFalse(self.maps())
        self.area()
        self.run_tool("area","--name","另一區","--corner","25,121","--corner","25,122",
                      "--corner","26,121",ok=False)
        self.assertEqual(len(self.maps()),1)

    def test_bad_area_and_waypoint_cannot_change_brief(self):
        for corners in (["24,120","24,121","24,122"],
                        ["24,120","25,121","25,120","24,121"]):
            self.run_tool("area","--name","測試區",*[arg for p in corners for arg in ("--corner",p)],ok=False)
            self.assertFalse(self.maps())
        self.area()
        for p in ["nan,121","24,181","x,120","24"]:
            self.run_tool("add","--at",p,"--action","",ok=False)
        self.assertEqual(len(self.maps()),1)

    def test_interactive_data_entry_and_negative_longitude(self):
        self.run_tool("area", data="測試區\n-10,-30\n-10,-29.996\n-9.996,-30\n\n-10,-30\nyes\n")
        self.run_tool("add", data="-9.8,-29.7\n記錄地面\n")
        self.assertIn("記錄地面",self.run_tool("show"))

    def test_show_keeps_field_coordinate_precision(self):
        self.area()
        self.run_tool("add","--at","24.12345678,120.12345678","--action","take_photo")
        self.assertIn("24.12345678, 120.12345678", self.run_tool("show"))

    def test_can_import_area_polygon(self):
        f = self.folder/"boundary.json"
        f.write_text(json.dumps({"type":"Polygon","coordinates":[[[120,24],[120.005,24],[120,24.005],[120,24]]]}))
        self.run_tool("area","--name","測試區","--polygon",str(f),"--home","24,120","--confirm")
        self.assertEqual(self.read(self.maps()[0])[0]["geometry"]["coordinates"][0][1], [120.005,24])


if __name__ == "__main__":
    unittest.main()
