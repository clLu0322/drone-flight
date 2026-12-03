"""English desktop review of the search regions found in a Phase 1 canopy map."""
import csv
import json
from pathlib import Path

import numpy as np
from matplotlib.colors import LinearSegmentedColormap, ListedColormap
from matplotlib.figure import Figure
from matplotlib.patches import Patch


def map_figure(grid, cover, counts):
    fig = Figure(figsize=(7.5, 5), layout="constrained", facecolor="#fafbf9")
    ax = fig.add_subplot()
    palette = LinearSegmentedColormap.from_list("canopy", ["#fff7dc", "#bfd89d", "#5aa477", "#145646"])
    image = ax.pcolormesh(grid.x, grid.y, cover * 100, cmap=palette, vmin=0, vmax=100, shading="flat")
    from matplotlib.path import Path as PlotPath
    image.set_clip_path(PlotPath(np.asarray(grid.field.exterior.coords)), ax.transData)
    ax.plot(*grid.field.exterior.xy, color="#253f36", linewidth=1.5)
    y, x = np.where(counts > 0)
    if y.size:
        ax.scatter(grid.xc[x], grid.yc[y], s=2, c="#263e36", alpha=.35, label="Photo observation")
    ax.set(aspect="equal", xlabel="East (m)", ylabel="North (m)", title="Tree canopy cover")
    fig.colorbar(image, ax=ax, shrink=.78, label="Canopy cover (%)")
    return fig, ax


def plot_regions(ax, grid, features):
    from shapely.geometry import shape
    for region in features:
        geom = shape(region["geometry"])
        polygons = [geom] if geom.geom_type == "Polygon" else getattr(geom, "geoms", [])
        for polygon in polygons:
            if polygon.geom_type == "Polygon":
                for ring in (polygon.exterior, *polygon.interiors):
                    east, north = grid.forward.transform(*ring.xy)
                    ax.plot(east, north, color="#ab4b09", linewidth=1.1)
        label = region.get("properties", {}).get("region_id")
        if label is not None:
            center = geom.representative_point()
            ax.annotate(str(label), grid.forward.transform(center.x, center.y),
                        ha="center", va="center", color="white", fontsize=8,
                        bbox={"boxstyle": "circle,pad=.24", "facecolor": "#8a410f", "edgecolor": "none"})


def proposal_figure(plan):
    from phase2 import cluster_features
    fig, ax = map_figure(plan.grid, plan.cover, plan.counts)
    if plan.hotspots.clusters:
        selected = np.logical_or.reduce(plan.hotspots.clusters)
        overlay = ax.pcolormesh(plan.grid.x, plan.grid.y, np.ma.masked_where(~selected, selected),
                      cmap=ListedColormap(["#f29f39"]), alpha=.22, shading="flat")
        from matplotlib.path import Path as PlotPath
        overlay.set_clip_path(PlotPath(np.asarray(plan.grid.field.exterior.coords)), ax.transData)
        plot_regions(ax, plan.grid, cluster_features(plan))
    ax.scatter(*plan.home, label="HOME", marker="D", color="#203059", s=32)
    handles, labels = ax.get_legend_handles_labels()
    handles.append(Patch(facecolor="#f4d5ad", edgecolor="#ab4b09"))
    ax.legend(handles, labels + ["Proposed search regions"], loc="best", fontsize=8)
    ax.set_title("Phase 2 search regions")
    return fig, ax


def tk_root():
    import tkinter as tk
    try:
        return tk.Tk()
    except tk.TclError as exc:
        raise RuntimeError("Desktop review requires a display. Use phase2.py preview RUN for a PNG.") from exc


def choose_map():
    from tkinter import filedialog
    root = tk_root()
    root.withdraw()
    try:
        selected = filedialog.askopenfilename(parent=root, title="Open survey.json from the Phase 1 canopy map",
                                              filetypes=[("Phase 1 map", "survey.json")])
        return Path(selected).parent if selected else None
    finally:
        root.destroy()


class Review:
    def __init__(self, root, run, home=None):
        import tkinter as tk
        from tkinter import simpledialog, ttk
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
        from phase1 import parse_location
        from phase2 import load_map, preview

        self.root, self.run = root, Path(run)
        self.plan = None
        approved = self.run / "confirmed"
        if approved.exists():
            info, self.grid, cover, counts = load_map(self.run)
            self.figure, self.ax = map_figure(self.grid, cover, counts)
            msg = self.plot_approved(approved)
        else:
            info = json.loads((self.run / "survey.json").read_text(encoding="utf-8"))
            if home is None and info["area"]["properties"].get("home") is None:
                reply = simpledialog.askstring("Takeoff and return location",
                                               "Enter HOME for this older map (latitude, longitude).", parent=root)
                if reply is None:
                    raise ValueError("A HOME location is needed to plan this search.")
                home = parse_location(reply)
            self.plan = preview(self.run, home)
            self.grid = self.plan.grid
            self.figure, self.ax = proposal_figure(self.plan)
            n, lanes = len(self.plan.hotspots.clusters), len(self.plan.hotspots.lanes)
            msg = f"{n} search regions · {lanes} initial sweep lanes · 35 m AGL"
            if not lanes:
                msg = "No search regions met the habitat and clustering criteria. No flight plan is available."

        root.title("Phase 2 | Review search regions")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)
        top = ttk.Frame(root, padding=(12, 6))
        top.grid(row=0, column=0, sticky="ew")
        ttk.Label(top, text=info["area"]["properties"].get("site_name", "Survey"),
                  font=("TkDefaultFont", 15, "bold")).pack(anchor="w")
        self.message = tk.StringVar(value=msg)
        ttk.Label(top, textvariable=self.message, wraplength=650, justify="left").pack(anchor="w")
        self.canvas = FigureCanvasTkAgg(self.figure, master=root)
        self.canvas.get_tk_widget().grid(row=1, column=0, sticky="nsew")
        tools = ttk.Frame(root)
        tools.grid(row=2, column=0, sticky="ew")
        NavigationToolbar2Tk(self.canvas, tools, pack_toolbar=False).pack(side="left")
        self.confirm_button = ttk.Button(root, text="Confirm search regions and export waypoints",
                                         command=self.submit)
        self.confirm_button.grid(row=3, column=0, sticky="e", padx=12, pady=7)
        if self.plan is None or not self.plan.hotspots.lanes:
            self.confirm_button.state(["disabled"])
        self.canvas.draw_idle()

    def plot_approved(self, directory):
        from matplotlib.collections import LineCollection
        from matplotlib.lines import Line2D
        with (directory / "waypoints.csv").open(encoding="utf-8-sig", newline="") as stream:
            from flightkit.mission_format import waypoint_rows
            rows = list(waypoint_rows(stream))
        pos = [self.grid.forward.transform(float(r["longitude"]), float(r["latitude"])) for r in rows]
        colors = {"hotspot_sweep": "#1450a1", "transit": "#657a88", "cleanup": "#9a427d", "return": "#354253"}
        area_file = directory / "search-area.geojson"
        if self.plan is None and area_file.is_file():
            saved = json.loads(area_file.read_text(encoding="utf-8"))
            plot_regions(self.ax, self.grid, saved.get("features", [saved]))
        segments = list(zip(pos, pos[1:]))
        self.ax.add_collection(LineCollection(segments, colors=[colors.get(r.get("incoming_leg"), "#1450a1")
                                                               for r in rows[1:]], linewidths=1.5, zorder=6))
        self.ax.set_title("Approved Phase 2 route")
        if rows and rows[0].get("stage") == "home":
            self.ax.scatter(*pos[0], marker="D", color="#203059", s=28, zorder=7)
            labels = {"hotspot_sweep": "Hotspot search", "cleanup": "Conditional cleanup",
                      "transit": "Connection", "return": "Return to HOME"}
            handles = [Line2D([], [], color=colors[k], label=v) for k, v in labels.items()
                       if any(r.get("incoming_leg") == k for r in rows)]
            self.ax.legend(handles=handles, fontsize=8)
        return f"Approved mission · {len(rows)} waypoints · {directory / 'waypoints.csv'}"

    def submit(self):
        from concurrent.futures import ThreadPoolExecutor
        from phase2 import confirm
        if self.plan is None or self.confirm_button.instate(["disabled"]):
            return
        self.confirm_button.state(["disabled"])
        self.message.set("Planning extended lanes and conditional cleanup…")
        pool = ThreadPoolExecutor(max_workers=1)
        result = pool.submit(confirm, self.plan)
        pool.shutdown(wait=False)

        def complete():
            if not result.done():
                self.root.after(100, complete)
                return
            try:
                dest = result.result()
            except Exception as exc:
                self.message.set(f"Mission could not be exported. {exc}")
                self.confirm_button.state(["!disabled"])
                return
            self.message.set(self.plot_approved(dest))
            self.canvas.draw_idle()
        self.root.after(100, complete)


def open_review(run, home=None):
    import tkinter as tk
    root = tk_root()
    try:
        view = Review(root, run, home)
        root.update_idletasks()
        width = min(root.winfo_reqwidth(), max(1, root.winfo_screenwidth() - 36))
        height = min(root.winfo_reqheight(), max(1, root.winfo_screenheight() - 90))
        root.geometry(f"{width}x{height}")
        root.mainloop()
    finally:
        try:
            root.destroy()
        except tk.TclError:
            pass
