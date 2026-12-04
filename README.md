# Drone Waypoint Planner

<a name="drone-flight"></a>

This English desktop tool prepares two missions for a camera-equipped drone. Enter your own field and HOME, fly the **100 m mapping mission**, then use its canopy map to plan a **35 m search mission**. The operator reviews the proposed search regions before the software exports the second set of waypoints.

[Vendor operating guide (PDF)](example.pdf) · Field setup, mapping flight, photo handoff and search waypoint import.

![Two-flight survey workflow](docs/flight-workflow.png)

## Open the planner

Use Python 3.11 with Tk on a desktop. From the extracted project folder, install the dependencies into your active Python environment once, then open Phase 1.

```sh
python -m pip install -r requirements-phase2.txt
python phase1.py
```

The first use of the Restor TCD model downloads its weights. An offline installation can use a cached model or a local model directory.

## Phase 1 · Confirm the field and map it

1. Enter the WGS84 field boundary as two opposite corners or as corners in perimeter order. You can also enter a centre, width and height. Enter the **takeoff and return point (HOME)** separately. Use `latitude, longitude` in decimal degrees. HOME must lie inside the survey perimeter or on its boundary.
2. Preview the field and HOME. Confirm to generate the first flight. **Load example** fills in a practice site of approximately 500 × 500 m.
3. Use `phase1/waypoints.csv` and `phase1/route.geojson` from the survey folder. Fly the numbered legs at 100 m AGL and 6 m/s with the camera pointing straight down. Take RGB images throughout the flight, including connections. Log the actual camera pose at each exposure. The navigation waypoints mark route changes.
4. Add one row per image to `captures.csv`. In Phase 1 choose **Build cover map from captures** and open the completed CSV. The result folder under `phase1/maps/` contains `heatmap.png`, `grid.npz` and `survey.json`. Phase 2 opens this map.

The mapping transects run north–south, starting with the easternmost transect. At 100 m and 70.5° horizontal field of view, the image footprint is about 141 m wide. The 25 m gap between image strips gives approximately 166 m between adjacent flight lines. Field width determines the number of transects.

## Phase 2 · Review search regions and release the route

```sh
python phase2.py
```

Open **survey.json from the Phase 1 map folder**. The planner displays the canopy heatmap, HOME and the proposed search regions. Confirm the regions to export `confirmed/waypoints.csv`, `confirmed/route.geojson` and `confirmed/search-area.geojson`. The window then shows the flight route. The CSV gives WGS84 latitude and longitude, altitude above ground, speed, camera direction and mission stage.

The planner finds high-priority canopy cells, clusters them with HDBSCAN and lays out back-and-forth sweeps in each region. An oriented travelling-salesperson solver chooses the region order and entry direction. The planner extends productive lanes and calculates conditional sweeps of remaining gaps. The final waypoint returns to HOME. [Search method and waypoint handoff](PHASE2.md)

To practise immediately using an included synthetic canopy map, run the command below. Copy the demo folder first if you want a fresh approval for each operator. [Preview the example search regions](examples/review-demo/search-preview.png)

```sh
python phase2.py review examples/review-demo
```

## Terminal workflow

These example coordinates are for practice. Use the surveyed field and HOME for a new mission.

```sh
python phase1.py --folder field-a area --name "Field A" --corner "24.0000,120.0000" --corner "24.0045,120.0049" --home "24.0009,120.0026" --confirm
python phase1.py --folder field-a map
```

After completing the capture log, the second command prints the map folder. Substitute that path for `MAP_FOLDER` below.

```sh
python phase2.py preview MAP_FOLDER
python phase2.py review MAP_FOLDER
```

`preview` saves an image of the proposed regions. `review` opens the confirmation window. Reopening an approved map displays its saved mission. To produce a new mission from different photos, build a new map. Run the automated tests with `python -m unittest discover -s tests -v`.
