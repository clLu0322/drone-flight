import csv
import json
import math
import unittest

from test_brief import BriefCLI
from flightkit.capture_log import photo_points, read_captures


class SparseMissionTest(BriefCLI, unittest.TestCase):
    args = ("area", "--name", "Field", "--center", "48.9,14.3",
            "--width-m", "500", "--height-m", "500", "--home", "48.8985,14.3")

    def test_route_matches_sparse_three_lane_survey(self):
        self.run_tool(*self.args, "--confirm")
        site = json.loads((self.folder / "000-area.geojson").read_text())["features"][0]
        self.assertEqual(site["properties"]["home"], [14.3, 48.8985])
        with (self.folder / "phase1" / "waypoints.csv").open(encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual([r["action"] for r in rows],
                         ["home_depart", "transect_start", "transect_end", "transect_start",
                          "transect_end", "transect_start", "transect_end", "home_return"])
        for r in (rows[0], rows[-1]):
            self.assertEqual([float(r["longitude"]), float(r["latitude"])], [14.3,48.8985])
        east, middle, west = [float(rows[i]["longitude"]) for i in (1,3,5)]
        for gap in (east - middle, middle - west):
            self.assertAlmostEqual(gap * 111320 * math.cos(math.radians(48.8985)),
                                   166.3460254, delta=0.6)
        for i, sign in ((1,1),(3,-1),(5,1)):
            length = sign * (float(rows[i+1]["latitude"]) - float(rows[i]["latitude"])) * 111200
            self.assertAlmostEqual(length, 345.7, delta=1)
        for r in rows:
            self.assertEqual((r["camera"],r["capture_mode"],float(r["altitude_agl_m"]),
                              float(r["hfov_deg"]),float(r["speed_m_s"])),
                             ("nadir","continuous",100,70.5,6))

    def test_declining_confirmation_does_not_publish(self):
        self.run_tool(*self.args, data="no\n", ok=False)
        self.assertFalse((self.folder / "000-area.geojson").exists())

    def test_completed_stream_allows_multiple_exposures_on_same_leg_and_no_waypoint_column(self):
        self.run_tool(*self.args, "--confirm")
        planned = photo_points(self.folder)
        manifest = self.folder / "captures.csv"
        for i in range(4):
            (self.folder / f"{i}.png").touch()
        with manifest.open(encoding="utf-8-sig") as f:
            rows = csv.DictReader(f)
            self.assertEqual(list(rows), [])
        fields = ["photo","latitude","longitude","altitude_agl_m","yaw_deg","pitch_deg","roll_deg","hfov_deg"]
        for include_id in (False, True):
            with manifest.open("w", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=fields + (["waypoint_id"] if include_id else []))
                writer.writeheader()
                for i in range(4):
                    row = dict(zip(fields,[f"{i}.png",48.9,14.3,99.5,1,-89,0,70.5]))
                    if include_id and i > 1:
                        row["waypoint_id"] = planned[1]
                    writer.writerow(row)
            captures = read_captures(manifest, planned)
            self.assertEqual(len(captures),4)
            self.assertEqual(captures[0].waypoint_id,"")
            self.assertEqual(captures[-1].altitude_agl_m,99.5)
