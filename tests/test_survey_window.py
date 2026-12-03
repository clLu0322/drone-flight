import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class SurveyWindowTest(unittest.TestCase):
    def setUp(self):
        try:
            import tkinter as tk
        except ImportError:
            self.skipTest("Tk is unavailable")
        from flightkit.survey_window import SurveyWindow
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest("Tk display unavailable")
        self.addCleanup(self.root.destroy)
        self.root.geometry("840x520+8000+8000")
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name) / "vendor-test"
        self.form = SurveyWindow(self.root, self.folder)
        self.root.update()

    def test_example_preview_edit_and_export(self):
        view = self.form
        self.assertTrue(view.export_button.instate(["disabled"]))
        view.example_button.invoke()
        self.root.update()
        view.preview_button.invoke()
        self.root.update()
        self.assertIn("HOME", view.summary.get())
        self.assertIn("100 m AGL", view.summary.get())
        self.assertFalse(view.canvas.find_withtag("route"))
        self.assertTrue(view.canvas.find_withtag("home"))
        self.assertFalse(self.folder.exists())
        view.corners.insert("end", "\ninvalid")
        self.root.update()
        self.assertTrue(view.export_button.instate(["disabled"]))
        view.preview_button.invoke()
        self.assertIn("3", view.status.get())
        self.assertFalse(self.folder.exists())
        view.example_button.invoke()
        self.root.update()
        view.preview_button.invoke()
        view.export_button.invoke()
        self.assertTrue(view.export_button.instate(["disabled"]))
        self.assertTrue(view.canvas.find_withtag("route"))
        self.assertIn("continuous", view.summary.get().lower())
        view.preview_button.invoke()
        self.assertTrue(view.export_button.instate(["disabled"]))
        with (self.folder / "phase1" / "waypoints.csv").open(encoding="utf-8-sig") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 8)
        self.assertEqual(rows[0]["action"], "home_depart")
        self.assertTrue((self.folder / "captures.csv").is_file())
        self.assertTrue((self.folder / "phase1" / "route.svg").is_file())

    def test_center_mode_and_default_gui_launch(self):
        view = self.form
        view.tabs.select(1)
        view.centre.set("-34.0000, 151.0000")
        view.width.set("200")
        view.height.set("100")
        self.root.update()
        view.preview_button.invoke()
        self.assertTrue(view.export_button.instate(["disabled"]))
        view.home.set("-34.0001,151.0001")
        view.preview_button.invoke()
        self.assertFalse(view.export_button.instate(["disabled"]))
        view.export_button.invoke()
        import json
        data = json.loads((self.folder/"000-area.geojson").read_text())
        self.assertEqual(data["features"][0]["properties"]["home"], [151.0001,-34.0001])
        a, _, c, _, _ = data["features"][0]["geometry"]["coordinates"][0]
        self.assertAlmostEqual((a[0]+c[0])/2,151)
        self.assertAlmostEqual((a[1]+c[1])/2,-34)
        import phase1
        with patch("sys.argv", ["phase1.py"]), patch("flightkit.survey_window.open_window") as launch:
            phase1.main()
            launch.assert_called_once()

    def test_build_map_from_completed_log_and_open_its_folder(self):
        import time
        try:
            import numpy as np
            from PIL import Image
            from flightkit import phase2_map
        except ImportError:
            self.skipTest("Mapping dependencies are unavailable")
        from phase1 import centered_boundary, save_survey, survey_plan
        from flightkit.capture_log import FIELDS
        ring = centered_boundary([120,24], 100, 120)
        save_survey(self.folder, *survey_plan("Field", ring, [120,24]), announce=False)
        manifest = self.folder / "captures.csv"
        Image.new("RGB", (64,48), "white").save(self.folder / "frame.png")
        with manifest.open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(FIELDS)
            writer.writerow(["frame.png","",24,120,100,0,-90,0,70.5])

        with patch("flightkit.survey_window.filedialog.askopenfilename", return_value=str(manifest)), \
             patch.object(phase2_map, "load_tcd", return_value=lambda im: np.asarray(im)[:,:,0]>127):
            self.form.map_button.invoke()
            deadline = time.monotonic() + 25
            while self.form.map_button.instate(["disabled"]) and time.monotonic() < deadline:
                self.root.update()
                time.sleep(.02)
        self.assertEqual(self.form.open_button.cget("text"), "Open map folder", self.form.status.get())
        self.assertTrue((self.form.open_target / "heatmap.png").is_file())
        self.assertTrue((self.form.open_target / "survey.json").is_file())
