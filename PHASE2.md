# Mapping and search handoff

## Record the first flight

Use one CSV row per RGB exposure, including images taken between waypoints. The planned mapping settings are 100 m AGL, 6 m/s, 70.5° horizontal camera field of view and nadir view. Use the actual measured values in the log.

| Column | What to enter |
| --- | --- |
| `photo` | Image path, relative to the CSV or absolute. |
| `waypoint_id` | Optional navigation waypoint associated with an exposure. Continuous captures can leave this blank. |
| `latitude`, `longitude` | WGS84 camera position in decimal degrees at exposure. |
| `altitude_agl_m` | Measured camera height above the local ground in metres. |
| `yaw_deg` | Camera heading clockwise from true north. For a nadir view use the heading of the top of the displayed image. |
| `pitch_deg` | Camera pitch in degrees. Straight down is −90°. |
| `roll_deg` | Optical roll in degrees. Positive roll moves camera-right toward the bottom of the zero-roll image. |
| `hfov_deg` | Horizontal field of view after applying EXIF display orientation. |

Projection assumes a locally level ground surface and corrected camera optics. For a moving gimbal, record camera orientation relative to the ground. The aircraft integration supplies terrain handling, takeoff, landing and the trigger schedule for continuous photos.

## Build the Phase 1 canopy map

Select the completed capture log in the Phase 1 window or use the following command.

```sh
python phase1.py --folder field-a map --captures field-a/captures.csv
```

TCD segments tree canopy in each RGB frame. In each of 12 × 16 image blocks, the fraction of tree pixels becomes one observation. The camera pose projects that observation to a ground cell. The map uses 10 m cells by default and averages repeat observations within each cell. A fitted Matérn Gaussian process predicts mean canopy cover and uncertainty throughout the field. Each new map has its own folder. [Restor TCD model card](https://huggingface.co/restor/tcd-segformer-mit-b2)

| Map artifact | Contents |
| --- | --- |
| `heatmap.png` | Estimated canopy cover. Dots identify cells with direct observations. |
| `grid.npz` | Mean cover (`cover`), GP standard deviation (`std`), and projected observation counts (`counts`), indexed by north then east. |
| `survey.json` | Field polygon, HOME, cell size, model and capture summary. |

Use `--cell-m` to change resolution and `--model` for local model weights. A new site uses the local WGS84 metric projection centred on its field. The synthetic review example supplies a canopy raster directly.

## Plan and approve the 35 m search

1. Open the mapping run in `phase2.py`. Numbered orange outlines show the proposed search regions. The default roe-deer habitat assumption treats forest as coniferous and open land as grassland. At the search priority threshold of 0.80, the selected cells for this assumption are those with canopy cover of at least 0.50. This layer represents search priority.
2. HDBSCAN groups the selected cell centres. The method uses a minimum cluster size of 10 cells and 3 samples, with a 5 m cluster selection epsilon. Groups within 150 m can merge when this reduces travel and turn cost. Each group receives alternating east–west sweeps spaced 24 m apart. Each initial endpoint extends 5 m past the outermost selected cell centre, clipped to the field.
3. Oriented GTSP selects which group to visit next and which end to enter. The total includes travel from and back to HOME. After you choose **Confirm search regions and export waypoints**, the planner extends useful lane ends by up to 50 m, checks remaining gaps and constructs the conditional cleanup route. Transfers around concave boundaries stay inside the confirmed field.
4. Inspect the route in the window or open the files in `confirmed/`. If the map yields no eligible search lanes, the window explains the result and leaves export disabled.

## Read the released mission

| File | Use |
| --- | --- |
| `search-area.geojson` | Approved hotspot regions clipped to the surveyed field. |
| `waypoints.csv` | Ordered complete flight, from HOME through hotspot sweeps, conditional cleanup when present, and return to HOME. |
| `route.geojson` | The same route with waypoint properties for GIS and integration. |
| `return-after-hotspots.csv` | Return leg from the end of hotspot search when cleanup can be skipped. Produced for plans that include cleanup. |

The second-flight target is 35 m AGL at 5 m/s with the camera at nadir. CSV coordinates are `latitude,longitude` in separate columns. GeoJSON uses `[longitude,latitude]`. The `stage` column identifies `home`, `hotspot`, `transit` or `cleanup`. The `incoming_leg` column identifies the leg flown to reach each waypoint. A `hotspot_sweep` row ends a search pass. The first waypoint ID in the return file matches its departure point in the main file. Follow the main file for the complete survey. When the operator's search objective is already met at the end of the hotspot sweeps, follow the separate return leg. The desktop tool exports planning data. The vendor handles flight-control commands, obstacle clearance and target identification.

An older map without HOME prompts for the takeoff coordinates. The command-line form is `python phase2.py review MAP_FOLDER --home="latitude,longitude"`. Existing approved runs reopen with their recorded waypoints.
