# Drone survey and search kit

Run the two scripts in order. Plan the first flight at **100 m above ground level (AGL)**. Each survey starts with the WGS84 coordinates you enter. The examples included with this kit use fictional coordinates.

| Script | Operator input | Result |
| --- | --- | --- |
| `phase1.py` | Your field boundary | A map, ordered survey waypoints with photo instructions, and a capture log to fill in during the flight. |
| `phase2.py` | The completed capture log and photos from the same field | A canopy heatmap for review. Confirm your search boundary to export the second flight's waypoints. |

![Two-flight workflow from entering field coordinates to approving the second flight](docs/flight-workflow.png)

## Phase 1 — Enter your field coordinates

Extract the kit and run the following command from the project directory with Python 3.8 or later and Tk installed. On Windows, use `py -3` in place of `python3`.

```sh
python3 phase1.py
```

The desktop planner opens with a blank field. Select **Load example** to practise, or enter your own field. The survey name is optional. Use **latitude, longitude** in WGS84 decimal degrees. South and west use negative values.

- **Corners** — enter two opposite corners for a rectangle, or three or more corners in perimeter order for a polygon. Use one pair per line.
- **Centre + size** — enter one coordinate pair, the east–west width and the north–south height in metres.

These are the two opposite corners loaded by **Load example**.

```text
24.0000, 120.0000
24.0010, 120.0020
```

Select **Preview route** to see the field outline, waypoint order and photo stops. Edit and preview again as needed. Select **Export waypoints** to write the survey, then choose **Open survey folder** to find the route map, waypoint CSV and blank photo log. Each new survey gets its own folder under `briefings/`.

| File in the survey folder | Use |
| --- | --- |
| `000-area.geojson` | Field boundary and site name. |
| `phase1/route.svg` | North-up map with numbered photo and transit stops. |
| `phase1/route.geojson` | Field, route and waypoint actions for GIS or integration. |
| `phase1/waypoints.csv` | Ordered flight and camera instructions for conversion into the aircraft's mission format. |
| `captures.csv` | Log to complete with the actual photo path and camera pose at exposure. |

At a waypoint marked `take_photo`, `nadir`, `1`, point the camera straight down and take one photo on arrival. At a `transit` waypoint, continue to the next waypoint with no camera trigger. [Example map](examples/format-only/phase1/route.svg) · [Example waypoint table](examples/format-only/phase1/waypoints.csv)

The default plan starts on the easternmost transect and alternates north and south. Each continuous survey segment has three evenly spaced photo stops. Additional transit points can keep connections inside an irregular field. The Phase 1 target is 100 m AGL on each survey leg, including transit connections. The operator sets the appropriate terrain reference, speed, takeoff and landing for the aircraft and site.

### Waypoint table

| Column | Meaning |
| --- | --- |
| `sequence`, `waypoint_id` | Flight order and stable identifier, such as `P1-01` or `P2-01`. |
| `latitude`, `longitude` | WGS84 decimal degrees in separate columns. GeoJSON uses `[longitude, latitude]`. |
| `altitude_agl_m` | Phase 1 planned flight height in metres above local ground. Every survey waypoint specifies 100. |
| `transect` | Survey line number. A blank value indicates a connecting transit point. |
| `action` | `take_photo` for Phase 1 capture, `search_observe` for Phase 2 observation, or `transit` for a connecting waypoint. |
| `camera`, `photo_count` | Phase 1 camera orientation and number of exposures. `nadir` means straight down. |

## Phase 2 — Review the heatmap and approve the search area

Keep `captures.csv` in its survey folder. Fill it in with the RGB photo paths and actual camera poses, then run the following commands in the Phase 2 Python environment. [Installation and capture log guide](PHASE2.md)

```sh
python3 -m pip install -r requirements-phase2.txt
python3 phase2.py
```

Open the completed capture log when prompted. Phase 2 uses the boundary from that survey, runs TCD canopy segmentation and Gaussian process interpolation, and displays the heatmap. Choose **Enter search coordinates…** to type two opposite corners or a polygon, then select **Preview boundary**. You can also click corners on the heatmap. Check the outline and choose **Confirm area and generate waypoints** to write the second route and waypoint table.

## Command-line options

Use `python3 phase1.py --cli` for the original terminal prompts. For a repeatable setup, supply your own coordinates and folder directly. The values below are examples.

```sh
python3 phase1.py --folder field-a area --name "Field A" --center "24.0000,120.0000" --width-m 200 --height-m 100
python3 phase1.py --folder field-a show phase1
python3 phase2.py prepare --folder field-a
```

To use a perimeter from GIS, supply `--polygon boundary.geojson` in place of the centre and dimensions. It must contain one WGS84 Polygon with a single exterior ring. You can also pass repeated `--corner "latitude,longitude"` arguments. Use `--lanes` and `--photos` on the `area` command to change the number of transects and stops per segment. Use a separate folder for each survey.

For a field created with an earlier version, `python3 phase1.py --folder field-a phase1` generates the plan from its saved boundary. The `add` and `show STEP` commands support manual briefing steps. Run the tests with `python3 -m unittest discover -s tests -v`.
