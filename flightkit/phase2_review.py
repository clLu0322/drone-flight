"""Local map display and capture of the operator's search-area decision."""
import json
from pathlib import Path

import numpy as np
from matplotlib.figure import Figure
from matplotlib.colors import LinearSegmentedColormap
from flightkit.mission_format import mission_feature, waypoint_rows
from flightkit.phase2_map import FieldGrid
from flightkit.search_area import coordinate_selection


def map_figure(grid, cover, counts):
    fig=Figure(figsize=(8,6.2),layout="constrained",facecolor="#fafbf9")
    ax=fig.add_subplot()
    palette=LinearSegmentedColormap.from_list("canopy",["#fff7dc","#bfd89d","#5aa477","#145646"])
    image=ax.pcolormesh(grid.x,grid.y,cover*100,cmap=palette,vmin=0,vmax=100,shading="flat")
    xs,ys=grid.field.exterior.xy
    ax.plot(xs,ys,color="#253f36",linewidth=1.5)
    y,x=np.where(counts>0)
    ax.scatter(grid.xc[x],grid.yc[y],s=3,c="#263e36",alpha=.49,label="Observed cell",zorder=3)
    ax.legend(loc="upper right",fontsize=8)
    ax.set(aspect="equal",xlabel="East (m)",ylabel="North (m)",title="Tree canopy cover")
    ax.margins(.04)
    fig.colorbar(image,ax=ax,shrink=.78,label="Canopy cover (%)")
    return fig,ax


def tk_root():
    import tkinter as tk
    try:
        return tk.Tk()
    except tk.TclError as e:
        raise RuntimeError("A desktop display is unavailable. Run prepare --no-window and open the run with review on a desktop.") from e


def choose_inputs():
    from tkinter import filedialog
    root=tk_root()
    root.withdraw()
    try:
        selected = filedialog.askopenfilename(
            parent=root, title="Open the completed captures.csv for your own survey",
            filetypes=[("Capture log CSV", "*.csv"), ("All files", "*")])
        if not selected:
            return None
        manifest = Path(selected)
        folder = manifest.parent
        if not ((folder/"000-area.geojson").is_file() and (folder/"phase1"/"waypoints.csv").is_file()):
            location = filedialog.askdirectory(
                parent=root, initialdir=folder, title="Locate the survey folder created by Phase 1 for this log")
            if not location:
                return None
            folder = Path(location)
        return folder, manifest
    finally:
        root.destroy()


class Review:
    def __init__(self, root, run):
        import tkinter as tk
        from tkinter import ttk
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
        self.root,self.run=root,run
        self.coordinate_dialog = None
        info=json.loads((run/"survey.json").read_text(encoding="utf-8"))
        polygon=mission_feature(info["area"])
        self.area = polygon
        self.grid=FieldGrid(polygon["geometry"]["coordinates"][0],info["cell_m"])
        with np.load(run/"grid.npz",allow_pickle=False) as data:
            self.figure,self.ax=map_figure(self.grid,data["cover"],data["counts"])
        root.title("Phase 2 | Canopy map and search area")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)
        top=ttk.Frame(root,padding=(12,8))
        top.grid(row=0, column=0, sticky="ew")
        ttk.Label(top,text=polygon["properties"]["site_name"],font=("TkDefaultFont",15,"bold")).pack(anchor="w")
        ttk.Label(top,text="Dark green indicates higher canopy cover. Dots mark observed cells. Enter boundary coordinates or click corners on the heatmap.",wraplength=680,justify="left").pack(anchor="w")
        bounds = polygon["geometry"]["coordinates"][0]
        lons, lats = zip(*bounds)
        ttk.Label(top, text=f"Study bounds (lat, lon): SW {min(lats):.6f}, {min(lons):.6f}   "
                            f"NE {max(lats):.6f}, {max(lons):.6f}").pack(anchor="w")
        self.coords_button = ttk.Button(top, text="Enter search coordinates…", command=self.enter_coordinates)
        self.coords_button.pack(anchor="w", pady=3)
        self.canvas=FigureCanvasTkAgg(self.figure,master=root)
        self.canvas.get_tk_widget().grid(row=1, column=0, sticky="nsew")
        self.toolbar=NavigationToolbar2Tk(self.canvas,root,pack_toolbar=False)
        self.toolbar.grid(row=2, column=0, sticky="ew")
        controls=ttk.Frame(root,padding=(10,3))
        controls.grid(row=3, column=0, sticky="ew")
        self.lanes=tk.StringVar(value="3")
        self.stops=tk.StringVar(value="3")
        for label,value in (("Transects",self.lanes),("Stops per segment",self.stops)):
            ttk.Label(controls,text=label).pack(side="left",padx=3)
            ttk.Entry(controls,textvariable=value,width=4).pack(side="left",padx=(0,8))
        self.undo_button=ttk.Button(controls,text="Undo corner",command=self.undo)
        self.undo_button.pack(side="left")
        self.clear_button=ttk.Button(controls,text="Clear selection",command=self.clear)
        self.clear_button.pack(side="left",padx=4)
        self.confirm_button=ttk.Button(controls,text="Confirm area and generate waypoints",command=self.submit)
        self.confirm_button.pack(side="right")
        self.message=tk.StringVar()
        ttk.Label(root,textvariable=self.message,wraplength=720,padding=(10,5)).grid(row=4, column=0, sticky="ew")
        self.vertices=[]
        self.line,=self.ax.plot([],[],color="#c54b22",marker="o",markersize=5,linewidth=2,zorder=5)
        self.locked=(run/"confirmed").exists()
        if self.locked:
            data=json.loads((run/"confirmed"/"search-area.geojson").read_text(encoding="utf-8"))
            self.vertices=data["geometry"]["coordinates"][0][:-1]
        self.canvas.mpl_connect("button_press_event",self.click)
        self.redraw()
        if self.locked:
            self.display_route()
            self.message.set(f"Approved. Waypoint table: {run/'confirmed'/'waypoints.csv'}")

    def redraw(self):
        points=self.vertices+([self.vertices[0]] if len(self.vertices)>=3 else [])
        display = [self.grid.forward.transform(*p) for p in points]
        self.line.set_data([p[0] for p in display],[p[1] for p in display])
        self.canvas.draw_idle()
        can_edit=not self.locked
        for button,enabled in [(self.coords_button,can_edit), (self.undo_button,can_edit and self.vertices),
                               (self.clear_button,can_edit and self.vertices),
                               (self.confirm_button,can_edit and len(self.vertices)>=3)]:
            button.state(["!disabled" if enabled else "disabled"])
        self.message.set(f"Corners selected: {len(self.vertices)}. Undo a corner or redraw before confirming.")

    def display_route(self):
        with (self.run/"confirmed"/"waypoints.csv").open(encoding="utf-8-sig",newline="") as stream:
            rows = list(waypoint_rows(stream))
        coords = [self.grid.forward.transform(float(row["longitude"]),float(row["latitude"])) for row in rows]
        x,y = zip(*coords)
        self.ax.plot(x,y,color="#224bb6",marker="o",markersize=4,linewidth=1.5,zorder=6)
        for row,xy in zip(rows,coords):
            self.ax.annotate(row["waypoint_id"],xy,xytext=(3,4),textcoords="offset points",
                             color="#173877",fontsize=8,zorder=7)
        self.canvas.draw_idle()

    def click(self,event):
        from shapely.geometry import Point
        if self.locked or self.toolbar.mode or event.button!=1 or event.inaxes is not self.ax:
            return
        p=(event.xdata,event.ydata)
        if not self.grid.field.covers(Point(*p)):
            self.message.set("Click inside the study area.")
            return
        point = list(self.grid.inverse.transform(*p))
        if not self.vertices or self.vertices[-1] != point:
            self.vertices.append(point)
        self.redraw()

    def enter_coordinates(self):
        import tkinter as tk
        from tkinter import ttk

        if self.locked:
            return
        if self.coordinate_dialog is not None and self.coordinate_dialog.winfo_exists():
            self.coordinate_dialog.lift()
            return
        dialog = tk.Toplevel(self.root)
        self.coordinate_dialog = dialog
        dialog.title("Search boundary coordinates")
        dialog.transient(self.root)
        frame = ttk.Frame(dialog, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="WGS84 latitude, longitude (one pair per line)").pack(anchor="w")
        ttk.Label(frame, text="Enter two opposite corners for a rectangle or at least three "
                              "corners in perimeter order for a polygon.", wraplength=420).pack(anchor="w")
        editor = tk.Text(frame, width=48, height=8)
        editor.pack(fill="both", expand=True, pady=7)
        editor.insert("1.0", "\n".join(f"{lat}, {lon}" for lon, lat in self.vertices))
        error = tk.StringVar()
        ttk.Label(frame, textvariable=error, wraplength=420).pack(anchor="w")

        def preview():
            try:
                points = coordinate_selection(self.area, editor.get("1.0", "end"))
            except ValueError as exc:
                error.set(str(exc))
                return
            self.vertices = points
            self.redraw()
            self.message.set("Boundary preview. Confirm the search area to generate flight waypoints.")
            dialog.destroy()

        ttk.Button(frame, text="Preview boundary", command=preview).pack(side="right")
        ttk.Button(frame, text="Cancel", command=dialog.destroy).pack(side="left")
        editor.focus_set()

    def undo(self):
        if self.vertices and not self.locked:
            self.vertices.pop()
            self.redraw()

    def clear(self):
        if not self.locked:
            self.vertices.clear()
            self.redraw()

    def submit(self):
        from phase2 import confirm
        if self.locked or len(self.vertices)<3:
            return
        try:
            dest=confirm(self.run,self.vertices,int(self.lanes.get()),int(self.stops.get()))
        except (ValueError,OSError) as e:
            self.message.set(f"Selection pending. {e}")
            return
        self.locked=True
        if self.coordinate_dialog is not None and self.coordinate_dialog.winfo_exists():
            self.coordinate_dialog.destroy()
        self.redraw()
        self.display_route()
        self.message.set(f"Approved. Route and waypoint table saved to {dest}")


def open_review(run):
    import tkinter as tk
    root = tk_root()
    try:
        view = Review(root, run)  # Keep the Matplotlib event callbacks alive.
        root.update_idletasks()
        width = min(root.winfo_reqwidth(), max(1, root.winfo_screenwidth() - 36))
        height = min(root.winfo_reqheight(), max(1, root.winfo_screenheight() - 90))
        root.geometry(f"{width}x{height}")
        root.mainloop()
    finally:
        try:
            root.destroy()
        except tk.TclError:
            pass  # Window-manager close has already destroyed the root.
