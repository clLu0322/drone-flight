"""Local map display and capture of the operator's search-area decision."""
import csv
import json
from pathlib import Path

import numpy as np
from matplotlib.figure import Figure
from matplotlib.colors import LinearSegmentedColormap
from phase2_map import FieldGrid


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
        raise RuntimeError("無法開啟桌面視窗。可先用 prepare --no-window，回到桌面後再用 review。") from e


def choose_inputs():
    from tkinter import filedialog
    root=tk_root()
    root.withdraw()
    try:
        folder=filedialog.askdirectory(parent=root,title="選擇包含 000-area.geojson 與 phase1 的場次資料夾")
        if not folder:
            return None
        manifest=filedialog.askopenfilename(parent=root,initialdir=folder,title="選擇實際拍攝紀錄 CSV",
                                            filetypes=[("CSV","*.csv"),("所有檔案","*")])
        return (Path(folder),Path(manifest)) if manifest else None
    finally:
        root.destroy()


class Review:
    def __init__(self, root, run):
        import tkinter as tk
        from tkinter import ttk
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
        self.root,self.run=root,run
        info=json.loads((run/"survey.json").read_text(encoding="utf-8"))
        polygon=info["area"]
        self.grid=FieldGrid(polygon["geometry"]["coordinates"][0],info["cell_m"])
        with np.load(run/"grid.npz",allow_pickle=False) as data:
            self.figure,self.ax=map_figure(self.grid,data["cover"],data["counts"])
        root.title("Phase 2 熱圖與搜索區域")
        top=ttk.Frame(root,padding=(12,8))
        top.pack(fill="x")
        ttk.Label(top,text=polygon["properties"]["實驗地區"],font=("TkDefaultFont",15,"bold")).pack(anchor="w")
        ttk.Label(top,text="深綠表示樹冠覆蓋率高，黑點為照片直接觀測的網格。沿搜索區邊界依序點選角點。").pack(anchor="w")
        self.canvas=FigureCanvasTkAgg(self.figure,master=root)
        self.canvas.get_tk_widget().pack(fill="both",expand=True)
        self.toolbar=NavigationToolbar2Tk(self.canvas,root,pack_toolbar=False)
        self.toolbar.pack(fill="x")
        controls=ttk.Frame(root,padding=(10,3))
        controls.pack(fill="x")
        self.lanes=tk.StringVar(value="3")
        self.stops=tk.StringVar(value="3")
        for label,value in (("南北航帶數",self.lanes),("每段觀察點數",self.stops)):
            ttk.Label(controls,text=label).pack(side="left",padx=3)
            ttk.Entry(controls,textvariable=value,width=4).pack(side="left",padx=(0,8))
        self.undo_button=ttk.Button(controls,text="撤回角點",command=self.undo)
        self.undo_button.pack(side="left")
        self.clear_button=ttk.Button(controls,text="重新圈選",command=self.clear)
        self.clear_button.pack(side="left",padx=4)
        self.confirm_button=ttk.Button(controls,text="確認搜索區域並產生航點",command=self.submit)
        self.confirm_button.pack(side="right")
        self.message=tk.StringVar()
        ttk.Label(root,textvariable=self.message,wraplength=720,padding=(10,5)).pack(fill="x")
        self.vertices=[]
        self.line,=self.ax.plot([],[],color="#c54b22",marker="o",markersize=5,linewidth=2,zorder=5)
        self.locked=(run/"confirmed").exists()
        if self.locked:
            data=json.loads((run/"confirmed"/"search-area.geojson").read_text(encoding="utf-8"))
            self.vertices=[self.grid.forward.transform(*p) for p in data["geometry"]["coordinates"][0][:-1]]
        self.canvas.mpl_connect("button_press_event",self.click)
        self.redraw()
        if self.locked:
            self.display_route()
            self.message.set(f"已確認。航點表位於 {run/'confirmed'/'waypoints.csv'}")

    def redraw(self):
        points=self.vertices+([self.vertices[0]] if len(self.vertices)>=3 else [])
        self.line.set_data([p[0] for p in points],[p[1] for p in points])
        self.canvas.draw_idle()
        can_edit=not self.locked
        for button,enabled in [(self.undo_button,can_edit and self.vertices),
                               (self.clear_button,can_edit and self.vertices),
                               (self.confirm_button,can_edit and len(self.vertices)>=3)]:
            button.state(["!disabled" if enabled else "disabled"])
        self.message.set(f"已選 {len(self.vertices)} 個角點。確認前可撤回或重畫。")

    def display_route(self):
        with (self.run/"confirmed"/"waypoints.csv").open(encoding="utf-8-sig",newline="") as stream:
            rows = list(csv.DictReader(stream))
        coords = [self.grid.forward.transform(float(row["經度"]),float(row["緯度"])) for row in rows]
        x,y = zip(*coords)
        self.ax.plot(x,y,color="#224bb6",marker="o",markersize=4,linewidth=1.5,zorder=6)
        for row,xy in zip(rows,coords):
            self.ax.annotate(row["航點"],xy,xytext=(3,4),textcoords="offset points",
                             color="#173877",fontsize=8,zorder=7)
        self.canvas.draw_idle()

    def click(self,event):
        from shapely.geometry import Point
        if self.locked or self.toolbar.mode or event.button!=1 or event.inaxes is not self.ax:
            return
        p=(event.xdata,event.ydata)
        if not self.grid.field.covers(Point(*p)):
            self.message.set("請點在實驗區邊界內。")
            return
        if not self.vertices or self.vertices[-1]!=p:
            self.vertices.append(p)
        self.redraw()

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
            corners=[self.grid.inverse.transform(*p) for p in self.vertices]
            dest=confirm(self.run,corners,int(self.lanes.get()),int(self.stops.get()))
        except (ValueError,OSError) as e:
            self.message.set(f"尚未確認：{e}")
            return
        self.locked=True
        self.redraw()
        self.display_route()
        self.message.set(f"已確認。航線與航點表已存到 {dest}")


def open_review(run):
    import tkinter as tk
    root = tk_root()
    try:
        view = Review(root, run)  # Keep the Matplotlib event callbacks alive.
        root.mainloop()
    finally:
        try:
            root.destroy()
        except tk.TclError:
            pass  # Window-manager close has already destroyed the root.
