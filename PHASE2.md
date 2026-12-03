# Phase 2 operator guide

After the first flight, the aircraft operator returns the RGB photos and a capture log. The analyst generates a tree canopy cover map. The person responsible for the experiment enters coordinates or draws the search boundary on the map and chooses **Confirm area and generate waypoints** to release the second-flight plan.

## Record the actual capture pose

Phase 1 creates `captures.csv` in the same survey folder as `000-area.geojson` and `phase1/waypoints.csv`. To create a missing blank form for an older survey, run the following command from the project directory. Replace `field-a` with that survey folder.

```sh
python3 phase2.py template --folder field-a
```

The resulting `captures.csv` lists the planned photo stops. Fill in one row per exposure. Several photos can reference the same waypoint. For a stop with no image, leave the prefilled waypoint ID and leave the other columns blank.

| Column | Value at exposure |
| --- | --- |
| `photo` | Image path relative to the capture log, for example `photos/IMG_001.jpg`. |
| `waypoint_id` | Phase 1 photo stop ID, for example `P1-01`. |
| `latitude`, `longitude` | Actual WGS84 camera position in decimal degrees. |
| `altitude_agl_m` | Measured camera height in metres above local ground at exposure. Enter the recorded value even when it differs from the Phase 1 target of 100 m AGL. |
| `yaw_deg` | Camera heading clockwise from true north. For a nadir image, use the heading of the top of the displayed image. |
| `pitch_deg` | Camera pitch in degrees. Horizontal is 0°, straight down is −90°. |
| `roll_deg` | Optical roll in degrees. Positive roll rotates the camera's right axis toward the bottom of the zero-roll image. |
| `hfov_deg` | Horizontal field of view in degrees for the image after applying EXIF display orientation. |

For an independently moving gimbal, supply the camera orientation relative to the ground. Projection assumes a locally level surface, square pixels and a corrected lens. Sites with large elevation differences need terrain information for accurate ground positions.

## Generate the canopy map

Phase 2 was tested with Python 3.11. Install the required packages in a dedicated Python environment. Interactive review also requires Tk and a desktop display. On Windows, `python` can be used for the active environment.

```sh
python3 -m pip install -r requirements-phase2.txt
python3 phase2.py prepare --folder field-a
```

By default the command reads `field-a/captures.csv`. Use `--captures PATH` for a different log. Running `python3 phase2.py` without arguments prompts you to open your completed capture log and uses the field boundary in its folder. If the log was moved, the tool also asks for its original Phase 1 survey folder. The first model load needs internet access unless the weights are cached or supplied using `--model MODEL_DIRECTORY`.

## Select and approve the search area

1. Read the map with north at the top. Dark green indicates higher canopy cover. Dots mark cells containing photo observations. The axes show metres east and north.
2. Choose **Enter search coordinates…**. Enter WGS84 latitude and longitude, one pair per line. Use two opposite corners for a rectangle, or at least three corners in perimeter order for a polygon. Select **Preview boundary** to see the outline. Alternatively, turn off pan and zoom and click the corners on the heatmap. Keep the entire selection inside the original study boundary. Use **Undo corner** or **Clear selection** to revise it.
3. Set **Transects** and **Stops per segment**. Both default to three. These values control the north–south search lines and the observation points in each continuous line segment.
4. Choose **Confirm area and generate waypoints**. The window displays the P2 waypoints and their connecting line. The status message gives the output folder.

To practise the review step, run `python3 phase2.py review examples/review-demo`. This optional demo uses a precomputed map from nine selected simulator images and a fictional geographic origin. Reproducing a previous flight requires matching its full photo set, capture poses, field boundary, grid and reconstruction settings. It starts with no approved area. Copy the demo folder before confirming if several people need independent practice runs. [Preview the example heatmap](examples/review-demo/heatmap.png)

## Pause, reopen and deliver

To compute a heatmap on a machine without a display, save the map first. Later, run `review` with the actual run directory printed by `prepare`.

```sh
python3 phase2.py prepare --folder field-a --no-window
python3 phase2.py review "field-a/phase2/run-REPLACE-WITH-YOUR-RUN"
```

| When available | Files inside the run directory |
| --- | --- |
| After analysis | `heatmap.png` for visual review, plus `grid.npz` and `survey.json` to reopen the same map and study boundary. |
| After approval | `confirmed/search-area.geojson` records the selected boundary. `confirmed/route.geojson` and `confirmed/waypoints.csv` contain the flight sequence, WGS84 coordinates and the `search_observe` or `transit` action at each stop. |

Reopening an approved run displays the saved selection and route. A fresh analysis creates a separate run. The operator and the research team agree on altitude, speed, observation procedure, and takeoff and landing positions before aircraft integration.

## How canopy cover is estimated

The Restor SegFormer-B2 TCD model classifies tree canopy in RGB imagery. Large photos are processed in tiles with surrounding context at the original pixel scale. The model was trained on aerial imagery at approximately 10 cm per pixel. Ground resolution affects segmentation quality. [Restor TCD model card](https://huggingface.co/restor/tcd-segformer-mit-b2)

Each photo is divided into 12 rows and 16 columns. The fraction of canopy pixels in each block is projected onto a local metric grid using the capture pose and horizontal field of view. Observed cells use the mean of their observations. A Gaussian process with a Matérn kernel estimates canopy cover in the remaining cells. It uses a fixed 20 m length scale, normalized observations and a white-noise variance of 0.01. The default target cell size is 10 m and can be changed with `--cell-m`. Areas outside the study boundary are blank.
