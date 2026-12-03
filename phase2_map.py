"""Convert capture-aligned RGB photos to a metric canopy grid."""
import math

import numpy as np
from PIL import Image, ImageOps
from pyproj import CRS, Transformer
from shapely import intersects_xy
from shapely.geometry import Polygon

class FieldGrid:
    def __init__(self, ring, cell_m):
        geo = Polygon(ring)
        if not geo.is_valid or geo.is_empty or geo.area == 0:
            raise ValueError("The study area boundary is invalid.")
        if not math.isfinite(cell_m) or cell_m <= 0:
            raise ValueError("Grid cell size must be a positive distance in metres.")
        center = geo.centroid
        crs = CRS.from_proj4(f"+proj=aeqd +lon_0={center.x} +lat_0={center.y} +datum=WGS84 +units=m")
        self.forward = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        self.inverse = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
        self.field = Polygon(zip(*self.forward.transform(*zip(*ring))))
        left, bottom, right, top = self.field.bounds
        nx, ny = math.ceil((right-left)/cell_m), math.ceil((top-bottom)/cell_m)
        if nx * ny > 2_000_000:
            raise ValueError("The grid exceeds two million cells. Increase --cell-m or select a smaller study area.")
        self.x = np.linspace(left, right, nx+1)
        self.y = np.linspace(bottom, top, ny+1)
        self.xc = (self.x[:-1] + self.x[1:]) / 2
        self.yc = (self.y[:-1] + self.y[1:]) / 2
        self.inside = intersects_xy(self.field, self.xc[None, :], self.yc[:, None])
        if not self.inside.any():
            raise ValueError("No cell centres fall inside the study area. Decrease --cell-m.")

    def accumulate(self, en, fractions, sums, counts):
        x, y = en.T
        ix = np.searchsorted(self.x, x, side="right") - 1
        iy = np.searchsorted(self.y, y, side="right") - 1
        valid = (np.isfinite(x) & np.isfinite(y) & (ix >= 0) & (ix < len(self.xc))
                 & (iy >= 0) & (iy < len(self.yc)))
        ix, iy = ix[valid], iy[valid]
        inside = self.inside[iy, ix] & intersects_xy(self.field, x[valid], y[valid])
        np.add.at(sums, (iy[inside], ix[inside]), fractions[valid][inside])
        np.add.at(counts, (iy[inside], ix[inside]), 1)
        return int(inside.sum())


def project_image(mask, cap):
    """Project 12x16 image-block centres onto a level plane; return (east, north) offsets."""
    height, width = mask.shape
    if height < 12 or width < 16:
        raise ValueError("Each photo must be at least 16 by 12 pixels.")
    ys, xs = np.linspace(0,height,13,dtype=int), np.linspace(0,width,17,dtype=int)
    pixels = np.add.reduceat(np.add.reduceat(mask, ys[:-1], axis=0, dtype=np.int64),
                             xs[:-1], axis=1)
    fractions = pixels / np.outer(np.diff(ys), np.diff(xs))
    focal = width / (2 * math.tan(math.radians(cap.hfov_deg)/2))
    u, v = np.meshgrid(((xs[:-1]+xs[1:])/2-width/2)/focal,
                       ((ys[:-1]+ys[1:])/2-height/2)/focal)
    pitch, yaw, roll = np.deg2rad([cap.pitch_deg, cap.yaw_deg, cap.roll_deg])
    # Positive optical roll turns camera-right toward image-down in the zero-roll frame.
    right = u*np.cos(roll) - v*np.sin(roll)
    down_image = u*np.sin(roll) + v*np.cos(roll)
    forward = np.cos(pitch) + down_image*np.sin(pitch)
    down = -np.sin(pitch) + down_image*np.cos(pitch)
    valid = down > 1e-6
    distance = cap.altitude_agl_m / down[valid]
    east = (forward[valid]*np.sin(yaw) + right[valid]*np.cos(yaw))*distance
    north = (forward[valid]*np.cos(yaw) - right[valid]*np.sin(yaw))*distance
    return np.column_stack((east, north)), fractions[valid]


def load_tcd(model_name):
    import torch
    from transformers import SegformerForSemanticSegmentation, SegformerImageProcessor
    def load(local):
        processor = SegformerImageProcessor.from_pretrained(model_name, local_files_only=local)
        model = SegformerForSemanticSegmentation.from_pretrained(
            model_name, local_files_only=local, use_safetensors=True)
        return processor, model
    try:
        processor, model = load(True)
    except OSError:
        processor, model = load(False)
    tree_ids = [int(i) for i, label in model.config.id2label.items() if label.lower() == "tree"]
    if len(tree_ids) != 1:
        raise ValueError("The TCD model must have a canopy class named tree.")
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model.eval().to(device)
    print(f"TCD model: {model_name} ({device})", flush=True)

    @torch.inference_mode()
    def segment(image):
        # Keep native pixel scale and give tile edges neighbouring context.
        w,h = image.size
        result = np.empty((h,w), dtype=bool)
        core, halo = 768, 64
        for top in range(0,h,core):
            for left in range(0,w,core):
                right,bottom = min(left+core,w), min(top+core,h)
                x,y = max(0,left-halo), max(0,top-halo)
                tile = image.crop((x,y,min(w,right+halo),min(h,bottom+halo)))
                tw,th = tile.size
                if min(tw,th) < 32:
                    tile = ImageOps.expand(tile,(0,0,max(0,32-tw),max(0,32-th)))
                inputs = processor(images=tile, do_resize=False, return_tensors="pt").to(device)
                logits = model(**inputs).logits
                logits = torch.nn.functional.interpolate(logits, size=(tile.height,tile.width),
                                                         mode="bilinear", align_corners=False)
                tree = logits[0].argmax(dim=0).eq(tree_ids[0]).cpu().numpy()
                result[top:bottom,left:right] = tree[top-y:bottom-y,left-x:right-x]
        return result
    return segment


def infer(grid, captures, model_name):
    from sklearn.gaussian_process import GaussianProcessRegressor
    from sklearn.gaussian_process.kernels import Matern, WhiteKernel
    from threadpoolctl import threadpool_limits
    sums = np.zeros(grid.inside.shape)
    counts = np.zeros(grid.inside.shape, dtype=np.int32)
    segment = load_tcd(model_name)
    stats = []
    for index, cap in enumerate(captures, 1):
        print(f"Processing {index}/{len(captures)}: {cap.photo.name}", flush=True)
        with Image.open(cap.photo) as image:
            mask = segment(ImageOps.exif_transpose(image).convert("RGB"))
        en, fractions = project_image(mask, cap)
        center = grid.forward.transform(cap.longitude, cap.latitude)
        used = grid.accumulate(en + center, fractions, sums, counts)
        stats.append({"photo":cap.photo.name,"waypoint_id":cap.waypoint_id,"observations":used})
    known = counts > 0
    if not known.any():
        raise ValueError("No usable photo observations fall inside the study area. Check the location, camera orientation, height above ground and site boundary.")
    if known.sum() > 4000:
        raise ValueError("More than 4,000 cells contain observations. Increase --cell-m to reduce memory use for the exact GP.")
    yy,xx = np.where(known)
    values = sums[known]/counts[known]
    model = GaussianProcessRegressor(kernel=Matern(20.0,nu=1.5)+WhiteKernel(.01),
                                     optimizer=None, normalize_y=True)
    cover = np.full(counts.shape,np.nan)
    cover[known] = values
    yy_m, xx_m = np.where(grid.inside & ~known)
    with threadpool_limits(limits=4):
        model.fit(np.column_stack((grid.xc[xx],grid.yc[yy])), values)
        for start in range(0,len(yy_m),256):
            y,x = yy_m[start:start+256],xx_m[start:start+256]
            pred = model.predict(np.column_stack((grid.xc[x],grid.yc[y])))
            cover[y,x] = np.clip(pred,0,1)
    return cover, counts, stats
