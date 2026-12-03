"""English desktop form for defining a Phase 1 survey from WGS84 coordinates."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import tkinter as tk
from tkinter import ttk

from flightkit.route_map import field_projection
from flightkit.transects import PHASE1_ALTITUDE_AGL_M
from phase1 import centered_boundary, input_boundary, new_survey_folder, parse_location, save_survey, survey_plan

EXAMPLE = "24.0000, 120.0000\n24.0010, 120.0020"
INK = "#193831"
MUTED = "#50665e"
PAPER = "#f6f8f4"
PHOTO = "#ad541b"
TRANSIT = "#626f71"


class SurveyWindow:
    def __init__(self, root, folder=None):
        self.root = root
        self.folder = folder
        self.plan = None
        self.preview_inputs = None
        self.saved = None
        if root.tk.call("tk", "windowingsystem") == "x11":
            style = ttk.Style(root)
            style.theme_use("clam")
            style.configure(".", background="#fbfcfa", foreground=INK)
            style.configure("TButton", background="#edf2ec", padding=(10, 5))
            style.configure("TNotebook.Tab", padding=(9, 4))
            style.configure("TEntry", fieldbackground="white", padding=3)
            style.configure("Export.TButton", background="#276149", foreground="white")
            style.map("Export.TButton",
                      background=[("disabled", "#e8ece7"), ("active", "#21563f")],
                      foreground=[("disabled", "#657269")])
        root.title("Phase 1 | Field survey")
        root.minsize(680, 460)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        panel = ttk.Frame(root, padding=18)
        panel.grid(sticky="nsew")
        panel.columnconfigure(1, weight=1)
        panel.rowconfigure(1, weight=1)
        header = ttk.Frame(panel)
        header.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 14))
        ttk.Label(header, text="Phase 1 · Field survey", font=("TkDefaultFont", 17, "bold")).pack(side="left")
        self.example_button = ttk.Button(header, text="Load example", command=self.load_example)
        self.example_button.pack(side="right")

        form = ttk.Frame(panel, padding=(0, 0, 16, 0))
        form.grid(row=1, column=0, sticky="nsw")
        self.name = tk.StringVar(root)
        self.centre = tk.StringVar(root)
        self.width = tk.StringVar(root)
        self.height = tk.StringVar(root)
        ttk.Label(form, text=f"Survey altitude: {PHASE1_ALTITUDE_AGL_M} m AGL (above ground)").pack(anchor="w", pady=(0, 6))
        self.entry(form, "Survey name (optional)", self.name)
        self.tabs = ttk.Notebook(form)
        self.tabs.pack(fill="x", pady=(4, 8))
        corners_tab = ttk.Frame(self.tabs, padding=9)
        centre_tab = ttk.Frame(self.tabs, padding=9)
        self.tabs.add(corners_tab, text="Corners")
        self.tabs.add(centre_tab, text="Centre + size")
        ttk.Label(corners_tab, text="Latitude, longitude · WGS84").pack(anchor="w")
        ttk.Label(corners_tab, text="Enter two opposite corners, or three or more\nin perimeter order. Use one pair per line.").pack(anchor="w", pady=(2, 6))
        self.corners = tk.Text(corners_tab, width=29, height=6, wrap="none", undo=True,
                               borderwidth=1, relief="solid", padx=5, pady=4)
        self.corners.pack(fill="both")
        self.entry(centre_tab, "Centre latitude, longitude · WGS84", self.centre)
        self.entry(centre_tab, "East–west width (m)", self.width)
        self.entry(centre_tab, "North–south height (m)", self.height)
        self.preview_button = ttk.Button(form, text="Preview route", command=self.preview)
        self.preview_button.pack(fill="x", pady=(3, 0))

        preview_panel = ttk.Frame(panel)
        preview_panel.grid(row=1, column=1, sticky="nsew")
        ttk.Label(preview_panel, text="Route preview", font=("TkDefaultFont", 12, "bold")).pack(anchor="w", pady=(0, 5))
        self.canvas = tk.Canvas(preview_panel, width=420, height=245, background=PAPER,
                                highlightbackground="#ced9d0", highlightthickness=1)
        self.canvas.pack(fill="both", expand=True)
        self.summary = tk.StringVar(root)
        ttk.Label(preview_panel, textvariable=self.summary).pack(anchor="w", pady=(6, 0))
        ttk.Separator(panel).grid(row=2, columnspan=2, sticky="ew", pady=12)
        footer = ttk.Frame(panel)
        footer.grid(row=3, columnspan=2, sticky="ew")
        self.export_button = ttk.Button(footer, text="Export waypoints", style="Export.TButton", command=self.export)
        self.export_button.pack(side="right")
        self.open_button = ttk.Button(footer, text="Open survey folder", command=self.open_folder)
        self.open_button.pack(side="right", padx=6)
        self.status = tk.StringVar(root)
        self.note = ttk.Label(panel, textvariable=self.status, wraplength=630, justify="left")
        self.note.grid(row=4, columnspan=2, sticky="w", pady=(6, 0))

        for value in (self.name, self.centre, self.width, self.height):
            value.trace_add("write", self.inputs_changed)
        self.tabs.bind("<<NotebookTabChanged>>", self.inputs_changed)
        self.corners.bind("<<Modified>>", self.text_changed)
        self.canvas.bind("<Configure>", self.draw)
        self.invalidate()

    @staticmethod
    def entry(frame, label, variable):
        ttk.Label(frame, text=label).pack(anchor="w")
        ttk.Entry(frame, textvariable=variable, width=26).pack(fill="x", pady=(2, 7))

    def inputs(self):
        if self.tabs.index("current") == 0:
            return (self.name.get(), "corners", self.corners.get("1.0", "end-1c"))
        return (self.name.get(), "centre", self.centre.get(), self.width.get(), self.height.get())

    def invalidate(self):
        self.plan = self.preview_inputs = self.saved = None
        self.export_button.state(["disabled"])
        self.open_button.state(["disabled"])
        self.summary.set("")
        if any(value.strip() for value in self.inputs()[2:]):
            self.status.set("Select Preview route to review these coordinates.")
        else:
            self.status.set("Enter your field coordinates or select Load example.")
        self.note.configure(foreground=MUTED)
        self.draw()

    def inputs_changed(self, *_):
        if self.preview_inputs != self.inputs():
            self.invalidate()

    def text_changed(self, _event):
        if self.corners.edit_modified():
            self.corners.edit_modified(False)
            self.inputs_changed()

    def load_example(self):
        self.tabs.select(0)
        self.corners.delete("1.0", "end")
        self.corners.insert("1.0", EXAMPLE)
        self.name.set("Practice field")
        self.invalidate()
        self.status.set("Practice coordinates loaded. Select Preview route.")

    def preview(self):
        if self.saved is not None and self.inputs() == self.preview_inputs:
            return
        self.invalidate()
        values = self.inputs()
        try:
            if values[1] == "corners":
                points = []
                for number, line in enumerate(values[2].splitlines(), 1):
                    if line.strip():
                        try:
                            points.append(parse_location(line))
                        except ValueError as exc:
                            raise ValueError(f"Line {number}: {exc}") from exc
                if len(points) < 2:
                    raise ValueError("Enter at least two boundary corners.")
                ring = input_boundary(points)
            else:
                try:
                    width, height = float(values[3]), float(values[4])
                except ValueError:
                    raise ValueError("Enter width and height in metres.") from None
                ring = centered_boundary(parse_location(values[2]), width, height)
            self.plan = survey_plan(values[0].strip() or "Field survey", ring)
        except ValueError as exc:
            self.error(str(exc))
            return
        self.preview_inputs = values
        rows = self.plan[1]
        self.summary.set(f"{len(rows)} waypoints   ·   {sum(r['photo_count'] for r in rows)} photos   ·   {PHASE1_ALTITUDE_AGL_M} m AGL")
        self.export_button.state(["!disabled"])
        self.status.set("Check the route, then export the waypoints and camera instructions.")
        self.draw()

    def error(self, message):
        self.status.set(message)
        self.note.configure(foreground="#9c351d")

    def draw(self, _event=None):
        canvas = self.canvas
        canvas.delete("all")
        w, h = canvas.winfo_width(), canvas.winfo_height()
        if min(w, h) < 64:
            return
        if self.plan is None:
            canvas.create_text(w/2, h/2, text="Your field and numbered route will appear here.",
                               width=w-36, justify="center", fill=MUTED)
            return
        collection, rows = self.plan
        ring = collection["features"][0]["geometry"]["coordinates"][0]
        project, _ = field_projection(ring, w/2, h/2, max(w-80, 1), max(h-80, 1))
        canvas.create_polygon([project(*p) for p in ring], fill="#e1ecdf", outline="#517d69", width=2)
        stops = [project(r["longitude"], r["latitude"]) for r in rows]
        if len(stops) > 1:
            canvas.create_line(stops, fill="#365eb7", width=2, tags="route")
        for row, (x, y) in zip(rows, stops):
            color = PHOTO if row["photo_count"] else TRANSIT
            canvas.create_oval(x-3.5, y-3.5, x+3.5, y+3.5, fill=color, outline="")
            canvas.create_text(x+5, y-4, text=str(row["sequence"]), anchor="sw", fill=INK)
        canvas.create_text(w-10, 10, text="↑ North", anchor="ne", fill=MUTED)
        canvas.create_text(10, h-8, text="Orange · photo     Grey · transit", anchor="sw", fill=MUTED)

    def export(self):
        if self.saved is not None:
            return
        if self.plan is None or self.inputs() != self.preview_inputs:
            self.invalidate()
            return
        destination = self.folder or new_survey_folder()
        try:
            if destination.exists():
                raise ValueError(f"Survey folder already exists. Choose a new folder: {destination}")
            destination.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=destination.parent, prefix=".survey-") as tmp:
                pending = Path(tmp) / "field"
                save_survey(pending, *self.plan, announce=False)
                pending.rename(destination)
        except (OSError, ValueError) as exc:
            self.error(str(exc))
            return
        self.saved = destination
        self.export_button.state(["disabled"])
        self.open_button.state(["!disabled"])
        self.status.set(f"Survey saved to {destination}")

    def open_folder(self):
        if self.saved is None:
            return
        try:
            if sys.platform == "win32":
                os.startfile(str(self.saved))
            else:
                command = "open" if sys.platform == "darwin" else "xdg-open"
                subprocess.Popen([command, str(self.saved)])
        except OSError as exc:
            self.error(f"Open this folder manually: {self.saved} ({exc})")


def open_window(folder=None):
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        raise ValueError("The survey window needs a desktop display. Use --cli for terminal entry.") from exc
    root.geometry("860x490")
    SurveyWindow(root, folder)
    root.mainloop()
