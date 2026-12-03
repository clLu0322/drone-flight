import csv
import json
import unittest

from test_brief import BriefCLI


class VendorLanguageTest(BriefCLI, unittest.TestCase):
    def test_legacy_manual_steps_preserve_free_text_and_use_english_for_new_maps(self):
        boundary = {"type":"Feature","properties":{"實驗地區":"自訂場地"},
                    "geometry":{"type":"Polygon","coordinates":[[[0,0],[1,0],[0,1],[0,0]]]}}
        waypoint = {"type":"Feature","properties":{"順序":1,"名稱":"航點 1","動作":"現場備註"},
                    "geometry":{"type":"Point","coordinates":[0.1,0.1]}}
        for name, features in [("000-area.geojson",[boundary]), ("001-waypoint.geojson",[boundary,waypoint])]:
            (self.folder/name).write_text(json.dumps({"type":"FeatureCollection","features":features}))
        self.run_tool("add","--at","0.2,0.2","--action","Inspect the field edge")
        features=json.loads((self.folder/"002-waypoint.geojson").read_text())["features"]
        self.assertEqual(features[0]["properties"]["site_name"],"自訂場地")
        self.assertEqual(features[1]["properties"]["name"],"Waypoint 1")
        self.assertEqual(features[1]["properties"]["action"],"現場備註")

    def test_phase1_cli_and_waypoints_are_english(self):
        output = self.run_tool("area",data="Vendor field\n0,0\n0,0.0045\n0.0045,0\n\n0.0005,0.0005\nyes\n")
        self.assertIn("Site name",output)
        with (self.folder/"phase1"/"waypoints.csv").open(encoding="utf-8-sig") as f:
            table=csv.DictReader(f)
            self.assertEqual(table.fieldnames,["sequence","waypoint_id","latitude","longitude","transect","action","camera","capture_mode","altitude_agl_m","speed_m_s","hfov_deg"])
            first=next(table)
        self.assertEqual((first["action"],first["camera"],first["capture_mode"]),("home_depart","nadir","continuous"))
        self.assertNotRegex(self.run_tool("show","phase1"), r"[\u3400-\u9fff]")

    def test_read_legacy_capture_sheet_in_english(self):
        self.run_tool("area","--name","Example","--corner","0,0","--corner","0,0.0045","--corner","0.0045,0","--home","0,0","--confirm")
        path=self.folder/"phase1"/"waypoints.csv"
        path.write_text("順序,航點,緯度,經度,航帶,動作,鏡頭,張數\n1,P1-01,0.2,0.1,1,拍照,垂直向下,1\n")
        self.assertIn("Take 1 photo",self.run_tool("show","phase1"))

    def test_repeating_a_legacy_phase1_plan_preserves_existing_files(self):
        from flightkit import transects
        area=self.folder/"000-area.geojson"
        polygon = transects.feature("Polygon", [[[0,0],[0.006,0],[0.006,0.006],[0,0.006],[0,0]]],
                                   {"site_name":"Field"})
        archive, rows = transects.plan(polygon, 1, 1, include_altitude=False)
        transects.save(self.folder, archive, rows, announce=False)
        old_area={"type":"FeatureCollection","features":[polygon]}
        props=old_area["features"][0]["properties"]
        props["實驗地區"]=props.pop("site_name")
        area.write_text(json.dumps(old_area))
        csv_path=self.folder/"phase1"/"waypoints.csv"
        csv_path.write_text("順序,航點,緯度,經度,航帶,動作,鏡頭,張數\n1,P1-01,0.003,0.003,1,拍照,垂直向下,1\n")
        map_path=self.folder/"phase1"/"route.geojson"
        route=json.loads(map_path.read_text())
        route["features"][0]=old_area["features"][0]
        point=route["features"][1]
        point["properties"]={"順序":1,"航點":"P1-01","緯度":0.003,"經度":0.003,"航帶":1,"動作":"拍照",
                             "鏡頭":"垂直向下","張數":1,"marker-color":"#b2570c","marker-symbol":"camera"}
        map_path.write_text(json.dumps(route))
        before=[p.read_bytes() for p in [area,map_path,csv_path]]
        self.run_tool("phase1","--lanes","1","--photos","1")
        self.assertEqual(before,[p.read_bytes() for p in [area,map_path,csv_path]])
