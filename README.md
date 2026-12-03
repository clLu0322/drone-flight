# Drone survey and search kit

Run the two scripts in order. Each survey starts with the WGS84 coordinates you enter. The examples included with this kit use fictional coordinates.

| Script | Operator input | Result |
| --- | --- | --- |
| `phase1.py` | Your field boundary | A map, ordered survey waypoints with photo instructions, and a capture log to fill in during the flight. |
| `phase2.py` | The completed capture log and photos from the same field | A canopy heatmap for review. Confirm your search boundary to export the second flight's waypoints. |

![Two-flight workflow from entering field coordinates to approving the second flight](docs/flight-workflow.png)

## Phase 1 — Enter your field coordinates

Extract the kit and run the following command from the project directory with Python 3.8 or later. On Windows, use `py -3` in place of `python3`.

```sh
python3 phase1.py
```

Enter the site name, then use one of these methods. Type each coordinate pair as **latitude, longitude** in WGS84 decimal degrees. South and west use negative values.

- **Rectangle** — enter two opposite corners, one pair per line. Press Enter on an empty line to finish.
- **Polygon** — enter three or more corners in order around the perimeter. Press Enter on an empty line to finish.
- **Centre and size** — type `center` at the first corner prompt. Enter the centre coordinates, the east–west width and the north–south height in metres.

For example, the following two lines define opposite corners of a fictional rectangle.

```text
24.0000, 120.0000
24.0010, 120.0020
```

Phase 1 prints the path to a new survey folder under `briefings/`. Open `phase1/route.svg` to see the field you entered and the numbered route. The map is generated locally from your coordinates.

| File in the survey folder | Use |
| --- | --- |
| `000-area.geojson` | Field boundary and site name. |
| `phase1/route.svg` | North-up map with numbered photo and transit stops. |
| `phase1/route.geojson` | Field, route and waypoint actions for GIS or integration. |
| `phase1/waypoints.csv` | Ordered flight and camera instructions for conversion into the aircraft's mission format. |
| `captures.csv` | Log to complete with the actual photo path and camera pose at exposure. |

At a waypoint marked `take_photo`, `nadir`, `1`, point the camera straight down and take one photo on arrival. At a `transit` waypoint, continue to the next waypoint with no camera trigger. [Example map](examples/format-only/phase1/route.svg) · [Example waypoint table](examples/format-only/phase1/waypoints.csv)

The default plan starts on the easternmost transect and alternates north and south. Each continuous survey segment has three evenly spaced photo stops. Additional transit points can keep connections inside an irregular field. The aircraft operator and research team agree on altitude, speed, image overlap, takeoff and landing for the site.

### Waypoint table

| Column | Meaning |
| --- | --- |
| `sequence`, `waypoint_id` | Flight order and stable identifier, such as `P1-01` or `P2-01`. |
| `latitude`, `longitude` | WGS84 decimal degrees in separate columns. GeoJSON uses `[longitude, latitude]`. |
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

For a repeatable setup, supply your own coordinates and folder directly. The values below are examples.

```sh
python3 phase1.py --folder field-a area --name "Field A" --center "24.0000,120.0000" --width-m 200 --height-m 100
python3 phase1.py --folder field-a show phase1
python3 phase2.py prepare --folder field-a
```

To use a perimeter from GIS, supply `--polygon boundary.geojson` in place of the centre and dimensions. It must contain one WGS84 Polygon with a single exterior ring. You can also pass repeated `--corner "latitude,longitude"` arguments. Use `--lanes` and `--photos` on the `area` command to change the number of transects and stops per segment. Use a separate folder for each survey.

For a field created with an earlier version, `python3 phase1.py --folder field-a phase1` generates the plan from its saved boundary. The `add` and `show STEP` commands support manual briefing steps. Run the tests with `python3 -m unittest discover -s tests -v`.
