# Drone survey and search briefing

**First flight:** the research team selects the study area. The tool generates an ordered waypoint table and a route map for the aircraft operator. **Second flight:** the team reviews canopy cover from the returned photos, selects a search area and confirms it. The tool then generates the search waypoints.

![Workflow from study area selection to approval of the second flight](docs/flight-workflow.png)

## What the aircraft vendor receives

| File | Use |
| --- | --- |
| `000-area.geojson` | Check the site name and boundary. |
| `phase1/route.geojson` | Review the entire first flight. Select a point to see its sequence and camera instruction. |
| `phase1/waypoints.csv` | Read the rows in sequence when integrating the flight and camera actions into your aircraft's mission format. |
| `captures.csv` | Return one completed row per photo with its Phase 1 waypoint ID and the camera pose at exposure. |

For example, at **P1-01**, an action of `take_photo`, a camera value of `nadir` and a photo count of `1` mean **point the camera straight down and take one photo on arrival**. At a `transit` waypoint, continue to the next waypoint with no camera trigger. The coordinates in the following example are fictional. [Example waypoint table](examples/format-only/phase1/waypoints.csv) · [Example flight map](examples/format-only/phase1/route.geojson)

## Generate a Phase 1 plan

From the project directory, run the command below with Python 3.8 or later. On Windows, use `py -3` in place of `python3`.

```sh
python3 brief.py --folder field-a area
```

Enter the site name and at least three boundary corners in perimeter order. Type each corner as **latitude, longitude** in WGS84 decimal degrees, then press Enter on a blank line to finish. To use a boundary drawn in GIS, import a WGS84 GeoJSON Polygon with a single exterior ring.

```sh
python3 brief.py --folder field-a area --name "Field A" --polygon boundary.geojson
```

The default plan flies north on the easternmost transect, then alternates south and north on successive transects. Within each continuous survey segment it spaces three photo stops evenly, centred in three equal subdivisions. Around an indentation in the boundary, extra transit points can keep the connecting flight path inside the field. Set `--lanes` and `--photos` on the `area` command to change the counts. The operator and research team agree on altitude, speed, image overlap, takeoff and landing for the aircraft and site.

### Waypoint table

| Column | Meaning |
| --- | --- |
| `sequence`, `waypoint_id` | Flight order and stable identifier, such as `P1-01` or `P2-01`. |
| `latitude`, `longitude` | WGS84 decimal degrees in separate columns. GeoJSON uses `[longitude, latitude]`. |
| `transect` | Survey line number. A blank value indicates a connecting transit point. |
| `action` | `take_photo` for Phase 1 capture, `search_observe` for Phase 2 observation, or `transit` for a connecting waypoint. |
| `camera`, `photo_count` | Phase 1 camera orientation and number of exposures. `nadir` means straight down. |

## Return the photos and review Phase 2

Generate the log template, then return the RGB photos and completed log to the research team. The team runs the canopy analysis and selects the second-flight search boundary on the heatmap. The operator receives the second route and waypoint table after the team approves the area. [Capture log, installation and review instructions](PHASE2.md)

```sh
python3 phase2.py template --folder field-a
```

To try the approval step with a precomputed heatmap from nine simulated flight images, install the Phase 2 dependencies and run:

```sh
python3 phase2.py review examples/review-demo
```

## Review and handoff

Open the CSV in a spreadsheet and the GeoJSON in a GIS viewer. Both formats also support preview inside a GitHub repository. When sharing a private repository, grant the vendor read access. [Briefing folder](briefings/)

`python3 brief.py --folder field-a show phase1` prints the first flight in order. For a field created with an earlier version, `phase1` generates the plan from its saved boundary. The `add` and `show STEP` commands support additional manual briefing steps. Use a separate survey folder for each field or configuration. Run the tests with `python3 -m unittest discover -s tests -v`.
