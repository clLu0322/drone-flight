import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

try:
    import numpy as np
    from PIL import Image
    import pyproj
    import shapely
except ImportError:
    np = None


@unittest.skipIf(np is None, "Install the Phase 2 dependencies to run mapping tests")
class Phase2Test(unittest.TestCase):
    def setUp(self):
        import phase2
        from flightkit import phase2_map
        self.app, self.mapping = phase2, phase2_map
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.site = Path(self.temp.name)
        self.ring = [[120,24],[120.002,24],[120.002,24.002],[120,24.002],[120,24]]
        field = {"type":"Feature","geometry":{"type":"Polygon","coordinates":[self.ring]},
                 "properties":{"實驗地區":"測試"}}
        (self.site/"000-area.geojson").write_text(json.dumps({"type":"FeatureCollection","features":[field]}))
        (self.site/"phase1").mkdir()
        (self.site/"phase1"/"waypoints.csv").write_text("航點,動作\nP1-01,拍照\nP1-02,通過\n",encoding="utf-8")
        pic = np.zeros((120,160,3),dtype=np.uint8)
        pic[:,:80] = 255
        Image.fromarray(pic).save(self.site/"frame.png")
        self.csv = self.site/"captures.csv"
        self.csv.write_text("photo,waypoint_id,latitude,longitude,altitude_agl_m,yaw_deg,pitch_deg,roll_deg,hfov_deg\n"
                            "frame.png,P1-01,24.001,120.001,35,0,-90,0,90\n",encoding="utf-8")

    def prepare(self):
        # Deterministic mask fixture isolates projection, GP and the approval workflow.
        with patch.object(self.mapping,"load_tcd",return_value=lambda im: np.asarray(im)[:,:,0]>127):
            return self.app.prepare(self.site,self.csv,10,"fixture")

    def test_prepare_creates_heatmap_and_stops_without_waypoints(self):
        run=self.prepare()
        self.assertTrue((run/"heatmap.png").is_file())
        self.assertFalse((run/"confirmed").exists())
        with np.load(run/"grid.npz") as data:
            mean, counts = data["cover"], data["counts"]
            self.assertTrue(np.any(counts>0) and np.any((counts==0)&np.isfinite(mean)))
            self.assertEqual(float(np.nanmin(mean)),0.0)
            self.assertEqual(float(np.nanmax(mean)),1.0)
            self.assertGreater(np.mean(mean[counts>0]),0)
        self.assertEqual(list(run.rglob("waypoints.csv")),[])
        self.assertEqual(list(run.rglob("route.geojson")),[])

    def test_confirm_checks_whole_selection_then_publishes_phase2_outputs(self):
        run=self.prepare()
        with self.assertRaises(ValueError):
            self.app.confirm(run,[[119.9,24],[120.001,24],[120.001,24.001]],2,2)
        self.assertFalse((run/"confirmed").exists())
        selected=[[120.0004,24.0004],[120.0015,24.0004],[120.0015,24.0016],[120.0004,24.0016]]
        out=self.app.confirm(run,selected,2,2)
        with (out/"waypoints.csv").open(encoding="utf-8-sig") as f:
            rows=list(csv.DictReader(f))
        self.assertEqual([r["waypoint_id"] for r in rows],["P2-01","P2-02","P2-03","P2-04"])
        self.assertTrue(all(r["action"]=="search_observe" for r in rows))
        self.assertTrue((out/"route.geojson").is_file())
        self.assertTrue((out/"search-area.geojson").is_file())
        with self.assertRaises(ValueError):
            self.app.confirm(run,selected,1,1)
        self.assertEqual(len(list(out.glob("*.csv"))),1)

    def test_projection_orientation_at_nadir_and_yaw(self):
        cap=self.app.read_captures(self.csv,{"P1-01"})[0]
        mask=np.zeros((120,160),dtype=bool)
        xyz, fr=self.mapping.project_image(mask,cap)
        self.assertLess(xyz[0,0],0)  # top left is west of camera
        self.assertGreater(xyz[0,1],0)  # and north of camera
        from dataclasses import replace
        turned,_=self.mapping.project_image(mask,replace(cap,yaw_deg=90))
        np.testing.assert_allclose(turned[:,0],xyz[:,1],atol=1e-10)
        np.testing.assert_allclose(turned[:,1],-xyz[:,0],atol=1e-10)
        self.assertEqual(len(fr),192)

    def test_invalid_capture_fails_before_publication(self):
        self.csv.write_text(self.csv.read_text().replace("P1-01","P1-02"))
        with self.assertRaisesRegex(ValueError,"P1-02"):
            self.prepare()
        self.assertFalse(list(self.site.glob("phase2/run-*")))

    def test_review_confirmation_stays_visible_in_short_windows(self):
        try:
            import tkinter as tk
        except ImportError:
            self.skipTest("Tk is unavailable")
        from flightkit.phase2_review import Review
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("Tk display unavailable")
        self.addCleanup(root.destroy)
        demo = Path(__file__).resolve().parents[1] / "examples" / "review-demo"
        view = Review(root, demo)
        for size in ("800x600", "920x740"):
            with self.subTest(size=size):
                root.geometry(size)
                root.update()
                for widget in (view.confirm_button, view.coords_button, view.canvas.get_tk_widget()):
                    self.assertTrue(widget.winfo_ismapped(), str(widget))
                    x = widget.winfo_rootx() - root.winfo_rootx()
                    y = widget.winfo_rooty() - root.winfo_rooty()
                    self.assertGreaterEqual(min(x, y), 0)
                    self.assertLessEqual(x + widget.winfo_width(), root.winfo_width())
                    self.assertLessEqual(y + widget.winfo_height(), root.winfo_height())

    def test_template_keeps_real_pose_blank_and_preserves_filled_manifest(self):
        self.csv.unlink()
        path=self.app.template(self.site)
        with path.open(encoding="utf-8-sig") as f:
            rows=list(csv.DictReader(f))
        self.assertEqual([r["waypoint_id"] for r in rows],["P1-01"])
        self.assertEqual(rows[0]["latitude"],"")
        blank = path.read_bytes()
        self.assertEqual(self.app.template(self.site), path)
        self.assertEqual(path.read_bytes(), blank)
        rows[0]["photo"] = "photos/flight.jpg"
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        original = path.read_bytes()
        with self.assertRaises(ValueError):
            self.app.template(self.site)
        self.assertEqual(path.read_bytes(),original)

    def test_inference_error_does_not_leave_a_published_run(self):
        with patch.object(self.mapping,"load_tcd",side_effect=OSError("model unavailable")):
            with self.assertRaisesRegex(OSError,"model unavailable"):
                self.app.prepare(self.site,self.csv,10,"fixture")
        self.assertFalse((self.site/"phase2").exists())

    def test_visible_corners_cannot_bridge_a_concavity(self):
        data=json.loads((self.site/"000-area.geojson").read_text())
        ring=[[120,24],[120.002,24],[120.002,24.002],[120.0014,24.002],
              [120.0014,24.0008],[120.0006,24.0008],[120.0006,24.002],[120,24.002],[120,24]]
        self.csv.write_text(self.csv.read_text().replace("24.001,120.001","24.0004,120.001"))
        data["features"][0]["geometry"]["coordinates"]=[ring]
        (self.site/"000-area.geojson").write_text(json.dumps(data))
        run=self.prepare()
        with self.assertRaisesRegex(ValueError,"inside the study area"):
            self.app.confirm(run,[[120.0003,24.0018],[120.0017,24.0018],[120.001,24.0003]],2,2)
        self.assertFalse((run/"confirmed").exists())

    def test_coordinate_preview_uses_the_run_site_and_does_not_release_a_route(self):
        from flightkit.phase2_review import coordinate_selection
        run = self.prepare()
        site = json.loads((run/"survey.json").read_text())["area"]
        # Typed coordinates may touch the exact study boundary.
        corners = coordinate_selection(site, "24,120\n24.001,120.001")
        self.assertEqual(corners, [[120,24],[120.001,24],[120.001,24.001],[120,24.001]])
        with self.assertRaisesRegex(ValueError,"inside the study area"):
            coordinate_selection(site, "23,119\n24.001,120.001")
        self.assertFalse((run/"confirmed").exists())
        out = self.app.confirm(run,corners,1,2)
        approved = json.loads((out/"search-area.geojson").read_text())["geometry"]["coordinates"][0]
        self.assertEqual(approved, corners + corners[:1])
