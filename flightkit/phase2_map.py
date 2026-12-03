"""Convert capture-aligned RGB photos to a metric canopy grid."""
import math

import numpy as np
from PIL import Image, ImageOps
from pyproj import CRS, Transformer
from shapely import intersects_xy
from shapely.geometry import Polygon

class FieldGrid:
    def __init__(self, ring, cell_m, *, legacy=False):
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
        if legacy:
            self.x = np.linspace(left, right, nx + 1)
            self.y = np.linspace(bottom, top, ny + 1)
        else:
            # Anchor fixed-width metric cells at the actual field bounds.
            self.x = left + np.arange(nx + 1) * cell_m
            self.y = bottom + np.arange(ny + 1) * cell_m
        self.xc = (self.x[:-1] + self.x[1:]) / 2
        self.yc = (self.y[:-1] + self.y[1:]) / 2
        self.inside = intersects_xy(self.field, self.xc[None, :], self.yc[:, None])
        if not self.inside.any():
            raise ValueError("No cell centres fall inside the study area. Decrease --cell-m.")

    @classmethod
    def from_area(cls, area, cell_m, *, legacy=False):
        geometry = area["geometry"]
        rings = geometry.get("coordinates", [])
        if geometry.get("type") != "Polygon" or len(rings) != 1:
            raise ValueError("Use a single survey polygon without holes.")
        return cls(rings[0], cell_m, legacy=legacy)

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
    u, v = np.meshgrid(((np.arange(16) + .5) * width / 16 - width / 2) / focal,
                       ((np.arange(12) + .5) * height / 12 - height / 2) / focal)
    pitch, yaw, roll = np.deg2rad([cap.pitch_deg, cap.yaw_deg, cap.roll_deg])
    # Positive optical roll turns camera-right toward image-down in the zero-roll frame.
    right = u*np.cos(roll) - v*np.sin(roll)
    down_image = u*np.sin(roll) + v*np.cos(roll)
    forward = np.cos(pitch) + down_image*np.sin(pitch)
    down = -np.sin(pitch) + down_image*np.cos(pitch)
    valid = down >= max(1e-3, cap.altitude_agl_m / 400.0)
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
        # The reference flight used full RGB frames. Large field photos use tiles
        # at native pixel scale to bound model memory.
        if image.width * image.height <= 1600 * 1200:
            inputs = processor(images=image, return_tensors="pt").to(device)
            logits = model(**inputs).logits
            scaled = torch.nn.functional.interpolate(logits, size=(image.height, image.width),
                                                      mode="bilinear", align_corners=False)
            return scaled[0].argmax(dim=0).eq(tree_ids[0]).cpu().numpy()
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
    cover, std = predict_canopy(grid, yy, xx, values)
    return cover, std, counts, stats


def predict_canopy(grid, rows, cols, observed_means):
    from sklearn.gaussian_process import GaussianProcessRegressor
    from sklearn.gaussian_process.kernels import ConstantKernel, Matern, WhiteKernel
    from threadpoolctl import threadpool_limits

    kernel = (ConstantKernel(1.0, (1e-2, 1e2)) * Matern(20.0, (5.0, 200.0), nu=1.5)
              + WhiteKernel(1e-2, (1e-5, 0.08)))
    gp = GaussianProcessRegressor(kernel=kernel, normalize_y=True,
                                   n_restarts_optimizer=3, random_state=1)
    cover = np.full(grid.inside.shape, np.nan)
    std = np.full(grid.inside.shape, np.nan)
    yy, xx = np.where(grid.inside)
    with threadpool_limits(limits=2):
        gp.fit(np.column_stack((grid.yc[rows], grid.xc[cols])), observed_means)
        for start in range(0, len(yy), 256):
            y, x = yy[start:start+256], xx[start:start+256]
            mean, deviation = gp.predict(np.column_stack((grid.yc[y], grid.xc[x])), return_std=True)
            cover[y, x] = np.clip(mean, 0, 1)
            std[y, x] = deviation
    return cover, std
