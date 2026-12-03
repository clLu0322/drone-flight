import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from xml.etree import ElementTree

SCRIPT = Path(__file__).resolve().parents[1] / "phase1.py"


class CustomSiteTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.site = Path(temp.name) / 'new-site'

    def phase1(self, *args, data=None, ok=True):
        r = subprocess.run([sys.executable, str(SCRIPT), "--folder", str(self.site), *args],
                           input=data, text=True, capture_output=True)
        self.assertEqual(r.returncode == 0, ok, r.stderr)
        return r.stdout

    def ring(self):
        return json.loads((self.site/'000-area.geojson').read_text())['features'][0]['geometry']['coordinates'][0]

    def test_interactive_two_corners_build_own_map(self):
        self.phase1(data='North & West\n-35.001,-70.003\n-35.004,-70.007\n\n-35.003,-70.006\nyes\n')
        self.assertEqual(self.ring(), [[-70.007,-35.004],[-70.003,-35.004],[-70.003,-35.001],
                                       [-70.007,-35.001],[-70.007,-35.004]])
        chart=ElementTree.parse(self.site/'phase1'/'route.svg').getroot()
        self.assertIn('North & West', ''.join(chart.itertext()))
        self.assertIn('HOME', ''.join(chart.itertext()))
        with (self.site/'captures.csv').open(encoding='utf-8-sig') as f:
            rows=list(csv.DictReader(f))
        self.assertEqual(len(rows),0)
        self.assertTrue(all(not r['latitude'] and not r['photo'] for r in rows))

    def test_custom_center_and_metric_dimensions(self):
        self.phase1('area','--name','Field','--center','24,120','--width-m','200','--height-m','100','--home','24,120','--confirm')
        a,_,c,_,_=self.ring()
        self.assertAlmostEqual((a[0]+c[0])/2,120)
        self.assertAlmostEqual((a[1]+c[1])/2,24)
        self.assertAlmostEqual((c[0]-a[0])*101751,200,delta=1)
        self.assertAlmostEqual((c[1]-a[1])*110759,100,delta=1)

    def test_invalid_coordinates_publish_nothing(self):
        for args in [('--center','24,120','--width-m','200'),('--center','24,120','--width-m','nan','--height-m','50'),
                     ('--corner','24,120','--corner','24,121')]:
            self.phase1('area','--name','Field',*args,ok=False)
            self.assertFalse(self.site.exists())

    def test_three_input_corners_keep_original_polygon(self):
        self.phase1('area','--name','Triangle','--corner','24,120','--corner','24,120.01','--corner','24.01,120','--home','24,120','--confirm')
        self.assertEqual(len(self.ring()),4)
