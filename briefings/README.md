# Survey folders

Run `python3 phase1.py` and enter the WGS84 coordinates of your field. Select **Preview route**, **Export waypoints**, then **Open survey folder**. Open its `phase1/route.svg` to review the field and follow `phase1/waypoints.csv` in sequence for photo and transit instructions. Record the actual photo paths and camera poses in the generated `captures.csv`.

After the first flight, run `python3 phase2.py` and open that survey's completed capture log. Review the resulting heatmap and confirm a search boundary to release the second flight's waypoints. [Operator guide](../README.md)
