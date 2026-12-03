"""Metric Phase 2 search geometry. Coordinates are (east, north), in metres."""
from dataclasses import dataclass
from functools import lru_cache
import heapq
import math

import numpy as np
import shapely
from shapely.geometry import LineString, Point
from scipy.ndimage import label

HEIGHT = 35.
HALF_WIDTH = HEIGHT * math.tan(math.radians(70.5 / 2))
HALF_LENGTH = HEIGHT * math.tan(math.radians(55.8 / 2))
FOCAL_PX = min(1352 * HEIGHT / (2 * HALF_WIDTH), 1014 * HEIGHT / (2 * HALF_LENGTH))
GROUND_RADIUS = math.sqrt((FOCAL_PX * .75 / 16) ** 2 - HEIGHT ** 2)
TARGET = -5 * math.log(.05) / math.log(2)
LANE_SPACING = 2 * HALF_WIDTH * .75
AREA_TARGET = 5. + 1e-8
EPS = 1e-8


@dataclass(frozen=True)
class RoutePoint:
    xy: tuple
    stage: str
    incoming_leg: str = "transit"


def _xy(point):
    point = np.asarray(point, dtype=float)
    if point.shape != (2,) or not np.isfinite(point).all():
        raise ValueError("A waypoint must have two finite metric coordinates.")
    return tuple(point)


def _length(points):
    return sum(math.dist(a, b) for a, b in zip(points, points[1:]))


class _Field:
    """Visibility graph for shortest in-field transfers around bends in the boundary."""

    def __init__(self, polygon):
        if polygon.geom_type != 'Polygon' or polygon.is_empty or not polygon.is_valid:
            raise ValueError("Provide a valid continuous field polygon.")
        self.polygon = polygon
        # GEOS interpolation of sloping boundaries can differ by a few nanometres.
        self.test = polygon.buffer(EPS)
        self.vertices = list(polygon.exterior.coords)[:-1]
        for ring in polygon.interiors:
            self.vertices.extend(list(ring.coords)[:-1])
        self.edges = None
        self.path = lru_cache(maxsize=4096)(self._path)

    def visible(self, a, b):
        return self.test.covers(LineString((a, b)))

    def _path(self, a, b):
        if self.visible(a, b):
            return (a, b)
        if not all(self.test.covers(Point(p)) for p in (a, b)):
            raise ValueError("HOME and search waypoints must be inside the field.")
        verts = self.vertices
        if self.edges is None:
            self.edges = [[] for _ in verts]
            for j, v in enumerate(verts):
                for i in range(j):
                    if self.visible(v, verts[i]):
                        dist = math.dist(v, verts[i])
                        self.edges[j].append((i, dist))
                        self.edges[i].append((j, dist))
        finish = {i: math.dist(v, b) for i, v in enumerate(verts) if self.visible(v, b)}
        seen = {}
        queue = []
        previous = {}
        for i, v in enumerate(verts):
            if self.visible(a, v):
                seen[i] = math.dist(a, v)
                heapq.heappush(queue, (seen[i], i))
        target = len(verts)
        while queue:
            dist, i = heapq.heappop(queue)
            if i == target:
                path = [b]
                while i in previous:
                    i = previous[i]
                    path.append(verts[i])
                path.append(a)
                return tuple(dict.fromkeys(reversed(path)))
            if dist > seen[i]:
                continue
            neighbors = self.edges[i]
            if i in finish:
                neighbors = [*neighbors, (target, finish[i])]
            for j, cost in neighbors:
                if dist + cost < seen.get(j, math.inf):
                    seen[j] = dist + cost
                    previous[j] = i
                    heapq.heappush(queue, (dist + cost, j))
        raise ValueError("Could not connect the waypoints inside the field.")


def path_inside(field, start, end):
    """Return the endpoints and intervening bends of an in-field transfer."""
    return _Field(field).path(_xy(start), _xy(end))


class _Exposure:
    """Raster exposure from 5 m camera samples, with local segment updates.

    A point uses the interval midpoint, as in the planning proxy. A ground
    tile earns an interval only when both poses cover all four tile corners.
    Intersect the allowable distance intervals analytically, then count samples.
    """

    def __init__(self, x, y, inside, tile=False):
        self.x, self.y = np.asarray(x), np.asarray(y)
        self.inside = np.asarray(inside, bool)
        self.tile = tile
        # Even a diagonal spanning the entire raster has a bounded cache cost.
        cache_size = min(128 if tile else 512, max(2, 12_000_000 // self.inside.size))
        self.segment = lru_cache(maxsize=cache_size)(self._segment)

    def _segment(self, a, b):
        distance = math.dist(a, b)
        xmin, ymin = np.minimum(a, b) - GROUND_RADIUS - 1
        xmax, ymax = np.maximum(a, b) + GROUND_RADIUS + 1
        cols = slice(*self.x.searchsorted([xmin, xmax]))
        rows = slice(*self.y.searchsorted([ymin, ymax]))
        dx = self.x[None, cols] - a[0]
        dy = self.y[rows, None] - a[1]
        shape = (dy.size, dx.size)
        if distance < 1e-12:
            return (rows, cols), np.zeros(shape)
        ux, uy = (np.asarray(b) - a) / distance
        along, across = ux*dx + uy*dy, ux*dy - uy*dx
        lo, hi = np.zeros(shape), np.full(shape, distance)
        ok = np.ones(shape, bool)
        corners = ((-.5,-.5),(-.5,.5),(.5,-.5),(.5,.5)) if self.tile else ((0.,0.),)
        # A half-metre margin on shortened edge tiles is conservative.
        tol = -1e-8 if self.tile else 1e-9
        for ex, ey in corners:
            cross = across + ux*ey - uy*ex
            center = along + ux*ex + uy*ey
            radial = GROUND_RADIUS**2 - cross**2
            ok &= (abs(cross) <= HALF_WIDTH+tol) & (radial >= 0.)
            reach = np.minimum(HALF_LENGTH + tol, np.sqrt(np.maximum(0., radial + tol)))
            lo = np.maximum(lo, center-reach)
            hi = np.minimum(hi, center+reach)
        step = distance / math.ceil(distance / 5.)
        if self.tile:
            count = np.floor(hi/step + 1e-10) - np.ceil(lo/step - 1e-10)
        else:
            count = np.floor(hi/step-.5+1e-10) - np.ceil(lo/step-.5-1e-10) + 1
        return (rows, cols), step*np.maximum(count, 0.)*ok

    def add(self, total, points, sign=1):
        for a, b in zip(points, points[1:]):
            index, delta = self.segment(tuple(a), tuple(b))
            total[index] += sign*delta

    def path(self, points):
        total = np.zeros(self.inside.shape)
        self.add(total, points)
        return total


def _raster(field, step, tile=False):
    west, south, east, north = field.polygon.bounds
    def centers(lo, hi):
        edges = np.r_[np.arange(lo, hi, step), hi]
        return (edges[1:] + edges[:-1])/2
    x, y = centers(west,east), centers(south,north)
    inside = shapely.intersects_xy(field.polygon, x[None,:], y[:,None])
    if tile:
        # Include every tile touching the polygon, including narrow wedges
        # whose tile centre lies outside. Conservative for partial edge tiles.
        near = shapely.intersects_xy(field.polygon.boundary.buffer(1.),
                                     x[None,:], y[:,None]) & ~inside
        r, c = np.nonzero(near)
        boxes = shapely.box(x[c]-.5, y[r]-.5, x[c]+.5, y[r]+.5)
        inside[r,c] = shapely.intersects(field.polygon, boxes)
    return _Exposure(x, y, inside, tile)


def _segments(shape):
    if shape.geom_type == 'LineString' and shape.length > EPS:
        yield shape
    elif hasattr(shape, 'geoms'):
        for part in shape.geoms:
            yield from _segments(part)


def _make_main(field, lanes, home):
    points, stages, pairs = [home], ['home'], []
    for a, b in lanes:
        a, b = _xy(a), _xy(b)
        if math.dist(a,b) < EPS or not field.visible(a,b):
            raise ValueError("Each hotspot lane must be a nonzero segment inside the field.")
        for pt in field.path(points[-1], a)[1:-1]:
            points.append(pt)
            stages.append('transit')
        i = len(points)
        points.extend([a,b])
        stages.extend(['hotspot','hotspot'])
        pairs.append((i,i+1))
    for pt in field.path(points[-1],home)[1:]:
        points.append(pt)
        stages.append('transit')
    stages[-1] = 'home'
    return np.array(points), stages, pairs


def _reversals(points):
    d = np.diff(points, axis=0)
    a, b = d[:-1], d[1:]
    return ((abs(a[:,0]*b[:,1]-a[:,1]*b[:,0])<EPS) & (np.sum(a*b, axis=1)<-EPS))


def _guards(field, base):
    n = len(base)-1
    edges = shapely.linestrings(np.stack((base[:-1],base[1:]), axis=1))
    floor = np.minimum(5., shapely.distance(edges[:,None], edges[None,:]))
    allow_reverse = _reversals(base)
    def allowed(points,k):
        if np.any(_reversals(points) & ~allow_reverse):
            return False
        lines = shapely.linestrings(np.stack((points[:-1],points[1:]), axis=1))
        for i in (k-1,k):
            if not field.test.covers(lines[i]):
                return False
            others = abs(np.arange(n)-i)>1
            if i in (0,n-1):
                others[[0,-1]] = False  # Shared departure/return HOME.
            if np.any(shapely.distance(lines[i],lines[others]) < floor[i,others]-1e-7):
                return False
        return True
    return allowed


def _grow_main(field, base, pairs, engine):
    allow = _guards(field, base)
    points = base.copy()
    for i,j in pairs:
        for k,mate in ((i,j),(j,i)):
            start = base[k]
            direction = (start-base[mate])/np.linalg.norm(start-base[mate])
            ray = LineString([start,start+50.*direction])
            lengths = [g.length for g in _segments(field.polygon.intersection(ray))
                       if g.distance(Point(start)) < EPS]
            limit = min(50., max(lengths,default=0.))
            for step in np.r_[np.arange(5.,limit,5.), limit]:
                if step <= EPS:
                    continue
                trial = points.copy()
                trial[k] = start+step*direction
                if not allow(trial,k):
                    break
                points = trial
    limits = {k: base[k] for pair in pairs for k in pair}
    _trim(points, limits, [engine], allow, (5.,), len(points)-1)
    return points


def _trim(points, targets, engines, allowed, steps, search_end):
    """Shorten added tails while preserving capped exposure on every guard raster."""
    exposure = [e.path(points[:search_end+1]) for e in engines]
    floors = [np.minimum(v,TARGET) for v in exposure]
    def update(e, values, k, candidate):
        start, stop = k-1, min(k+1,search_end)
        before = points[start:stop+1]
        after = before.copy()
        after[k-start] = candidate
        e.add(values, before, -1)
        e.add(values, after)
        return before, after

    for step in steps:
        while True:
            best = None
            for k, target in targets.items():
                # Main endpoints are limited to their original core. Cleanup
                # endpoints may approach their mate, leaving a positive lane.
                moving_target = isinstance(target,int)
                dest = points[target] if moving_target else target
                v = dest - points[k]
                dist = np.linalg.norm(v)
                move = min(step, dist - (1. if moving_target else 0.))
                if move <= EPS:
                    continue
                candidate = points[k] + v*move/dist
                old = points[k-1:k+2]
                new = old.copy()
                new[1] = candidate
                saving = _length(old)-_length(new)
                if saving <= EPS or (best is not None and saving <= best[0]+1e-9):
                    continue
                trial = points.copy()
                trial[k] = candidate
                if not allowed(trial,k):
                    continue
                valid = True
                for e, values, floor in zip(engines,exposure,floors):
                    before, after = update(e,values,k,candidate)
                    valid = not np.any((values < floor-1e-7) & e.inside)
                    e.add(values, after, -1)
                    e.add(values, before)
                    if not valid:
                        break
                if valid:
                    best = (saving,k,candidate)
            if best is None:
                break
            _, k, candidate = best
            for e, values in zip(engines,exposure):
                update(e,values,k,candidate)
            points[k] = candidate


def _regions(mask, axis):
    """A split or merge in adjacent scanline runs starts a new raster cell."""
    frame = mask if axis == 0 else mask.T
    active = []
    groups = []
    for row, values in enumerate(frame):
        ids = np.flatnonzero(values)
        runs = [r for r in np.split(ids,np.flatnonzero(np.diff(ids)>1)+1) if len(r)]
        links = [[i for i,(a,b,_) in enumerate(active) if r[0]<=b and a<=r[-1]] for r in runs]
        degrees = np.bincount([i for ll in links for i in ll],minlength=len(active))
        next_active, continued = [], set()
        for r, ll in zip(runs,links):
            members = []
            if len(ll)==1 and degrees[ll[0]]==1:
                continued.add(ll[0])
                members = active[ll[0]][2]
            rr = np.full(len(r), row, int)
            members.append(np.column_stack((rr,r) if axis==0 else (r,rr)))
            next_active.append((r[0],r[-1],members))
        groups.extend(np.vstack(m) for i,(_,_,m) in enumerate(active) if i not in continued)
        active = next_active
    groups.extend(np.vstack(m) for _,_,m in active)
    return groups


def _sweep_variants(field, grid, ids, axis):
    vertices = np.column_stack((grid.xc[ids[:,1]], grid.yc[ids[:,0]]))
    low = np.array(field.polygon.bounds[:2])
    high = np.array(field.polygon.bounds[2:])
    cross = 1-axis
    count = math.ceil((high[cross]-low[cross])/LANE_SPACING)
    first = (high[cross]+low[cross]-(count-1)*LANE_SPACING)/2
    bands = np.clip(np.rint((vertices[:,cross]-first)/LANE_SPACING),0,count-1)
    rows = []
    for band in np.unique(bands):
        part = vertices[bands==band,axis]
        a,b = low.copy(),high.copy()
        a[cross] = b[cross] = first + band*LANE_SPACING
        a[axis] = max(low[axis],part.min()-22.)
        b[axis] = min(high[axis],part.max()+22.)
        line = field.polygon.intersection(LineString((a,b)))
        spans = []
        for piece in _segments(line):
            endpoints = sorted((piece.coords[0],piece.coords[-1]),key=lambda p:p[axis])
            spans.append(tuple(endpoints))
        if spans:
            rows.append(sorted(spans,key=lambda s:s[0][axis]))
    variants = []
    for order in (rows,rows[::-1]):
        for flip in (0,1):
            lines = []
            for i,row in enumerate(order):
                lines.extend([(b,a) for a,b in reversed(row)] if (i+flip)%2 else row)
            if lines and lines not in variants:
                variants.append(lines)
    return variants


def _walk_lanes(field, start, lanes):
    points, pairs = [start], []
    for a,b in lanes:
        points.extend(field.path(tuple(points[-1]),tuple(a))[1:-1])
        pairs.append((len(points),len(points)+1))
        points.extend((a,b))
    return points,pairs


def _route_regions(field, blocks, start, home):
    """Minimize total route length over region order and four sweep directions."""
    @lru_cache(None)
    def transfer(a,b):
        return _length(field.path(a,b))
    options = []
    for block in blocks:
        opts = []
        for lanes in block:
            a,b = lanes[0][0],lanes[-1][-1]
            cost = _length(_walk_lanes(field,a,lanes)[0])
            opts.append((a,b,cost,lanes))
        options.append(opts)
    if not options:
        return []
    if len(options) <= 8:
        @lru_cache(None)
        def solve(position, remaining):
            if not remaining:
                return transfer(position,home), ()
            best = (math.inf,())
            for i, group in enumerate(options):
                if not remaining & (1<<i):
                    continue
                for j,(a,b,cost,_) in enumerate(group):
                    after, path = solve(b, remaining ^ (1<<i))
                    best = min(best,(transfer(position,a)+cost+after,((i,j),)+path))
            return best
        _, order = solve(start,(1<<len(options))-1)
    else:
        # Use the benchmark's mandatory one-variant-per-region routing model.
        from ortools.constraint_solver import pywrapcp, routing_enums_pb2
        nodes = [(start,start,0,None),(home,home,0,None)]
        groups, lookup = [], {}
        for i,group in enumerate(options):
            indices = []
            for j,option in enumerate(group):
                indices.append(len(nodes))
                lookup[len(nodes)] = i,j
                nodes.append(option)
            groups.append(indices)
        mgr = pywrapcp.RoutingIndexManager(len(nodes),1,[0],[1])
        router = pywrapcp.RoutingModel(mgr)
        def cost(a,b):
            first,second = nodes[mgr.IndexToNode(a)],nodes[mgr.IndexToNode(b)]
            return round(1000*(transfer(first[1],second[0])+second[2]))
        router.SetArcCostEvaluatorOfAllVehicles(router.RegisterTransitCallback(cost))
        for group in groups:
            ids = [mgr.NodeToIndex(k) for k in group]
            router.AddDisjunction(ids,0,1)
            router.solver().Add(router.solver().Sum([router.ActiveVar(i) for i in ids])==1)
        settings = pywrapcp.DefaultRoutingSearchParameters()
        settings.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
        settings.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
        settings.time_limit.seconds = 2
        settings.solution_limit = 100
        solution = router.SolveWithParameters(settings)
        if solution is None:
            # Preserve every required region if the bounded heuristic times out.
            remaining, order, position = set(range(len(options))), [], start
            while remaining:
                _,i,j = min((transfer(position,a)+cost,i,j) for i in remaining
                            for j,(a,b,cost,_) in enumerate(options[i]))
                order.append((i,j))
                remaining.remove(i)
                position = options[i][j][1]
        else:
            order, k = [], router.Start(0)
            while not router.IsEnd(k):
                node = mgr.IndexToNode(k)
                if node in lookup:
                    order.append(lookup[node])
                k = solution.Value(router.NextVar(k))
    return [lane for i,j in order for lane in options[i][j][3]]


def _cleanup_sweep(field, grid, engine, dense, main):
    prefix = engine.path(main)
    mask = engine.inside & (prefix < TARGET-1e-7)
    best = None
    start,home = tuple(main[-1]),tuple(main[0])
    for axis in (0,1):
        blocks = []
        for ids in _regions(mask,axis):
            variants = _sweep_variants(field,grid,ids,axis)
            if not variants:
                continue
            retained = []
            for v in variants:
                pts,_ = _walk_lanes(field,v[0][0],v)
                seen = prefix[ids[:,0],ids[:,1]] + engine.path(pts)[ids[:,0],ids[:,1]]
                if np.all(seen>=TARGET-1e-7):
                    retained.append(v)
            # Clipping at a concavity can leave deficits for every variant.
            # Keep the region and let measured residuals drive later infill.
            blocks.append(retained or variants)
        lanes = _route_regions(field,blocks,start,home)
        tail,pairs = _walk_lanes(field,start,lanes)
        points = np.vstack([main, *tail[1:]]) if len(tail)>1 else main.copy()
        search_end = len(points)-1
        points = np.vstack([points, *field.path(tuple(points[-1]),home)[1:]])
        offset = len(main)-1
        targets = {i+offset:j+offset for a,b in pairs for i,j in ((a,b),(b,a))}
        def inside(p,k):
            return field.visible(p[k-1],p[k]) and field.visible(p[k],p[k+1])
        _trim(points,targets,[engine,dense],inside,(5.,1.),search_end)
        short = points[:search_end+1]
        remaining = np.count_nonzero(engine.inside & (engine.path(short)<TARGET-1e-7))
        key = remaining, _length(points), axis
        if best is None or key < best[0]:
            best = key, short
    return best[1]


def _components(mask, raster):
    regions,n = label(mask,structure=np.ones((3,3)))
    if not n:
        return []
    r,c = np.nonzero(mask)
    ids = regions[r,c]
    count = np.bincount(ids,minlength=n+1)
    xs = np.bincount(ids,weights=raster.x[c],minlength=n+1)
    ys = np.bincount(ids,weights=raster.y[r],minlength=n+1)
    return [(xs[i]/count[i],ys[i]/count[i]) for i in np.argsort(-count) if count[i]]


def _local_delta(engine, before, after):
    changes = []
    for sign, path in ((-1,before),(1,after)):
        for a,b in zip(path,path[1:]):
            region, value = engine.segment(tuple(a),tuple(b))
            changes.append((sign,region,value))
    r0 = min(r.start for _,(r,c),v in changes)
    r1 = max(r.stop for _,(r,c),v in changes)
    c0 = min(c.start for _,(r,c),v in changes)
    c1 = max(c.stop for _,(r,c),v in changes)
    delta = np.zeros((r1-r0,c1-c0))
    for sign,(r,c),value in changes:
        delta[r.start-r0:r.stop-r0,c.start-c0:c.stop-c0] += sign*value
    return (slice(r0,r1),slice(c0,c1)),delta


def _repair_turns(field, points, main_end, area, coarse):
    """Adjust nearby cleanup turns, then try a shallow bend in a cleanup leg."""
    area_total = area.path(points)
    guard_total = coarse.path(points)
    guard_floor = np.minimum(guard_total,TARGET)
    amounts = (2.5,5.,7.5,10.,15.,20.)
    while True:
        bad = area.inside & (area_total<AREA_TARGET)
        centres = _components(bad,area)
        if not centres:
            break
        best = None
        def consider(i, count, change):
            nonlocal best
            old = points[i:i+count]
            if not all(field.visible(a,b) for a,b in zip(change,change[1:])):
                return
            roi,delta = _local_delta(area,old,change)
            old_bad = bad[roi]
            new_bad = (area_total[roi]+delta<AREA_TARGET) & area.inside[roi]
            fixed = np.count_nonzero(old_bad)-np.count_nonzero(new_bad)
            if fixed<=0 or np.any(new_bad & ~old_bad):
                return
            key = -fixed, _length(change)-_length(old), i
            if best is not None and key>=best[0]:
                return
            guard_roi, guard_delta = _local_delta(coarse,old,change)
            if np.any((guard_total[guard_roi]+guard_delta < guard_floor[guard_roi]-1e-7)
                      & coarse.inside[guard_roi]):
                return
            best = (key,i,count,change,roi,delta,guard_roi,guard_delta)
        nearby = set()
        for centre in centres:
            near = np.linalg.norm(points-np.array(centre),axis=1) < 45.
            nearby.update(i for i in np.flatnonzero(near) if main_end < i < len(points)-1)
        for i in sorted(nearby):
            old = points[i-1:i+2]
            for neighbor in (old[0],old[2]):
                direction = old[1]-neighbor
                norm = np.linalg.norm(direction)
                if norm>EPS:
                    for amount in amounts:
                        consider(i-1,3,[old[0],old[1]+amount*direction/norm,old[2]])
        if best is None:
            for centre in centres:
                for i in range(main_end,len(points)-1):
                    a,b = points[i:i+2]
                    direction = b-a
                    length2 = direction@direction
                    if length2<EPS:
                        continue
                    t = (centre-a)@direction/length2
                    if not .05<=t<=.95:
                        continue
                    foot = a+t*direction
                    v = centre-foot
                    norm = np.linalg.norm(v)
                    if EPS<norm<=45.:
                        for amount in amounts:
                            consider(i,2,[a,foot+min(amount,norm)*v/norm,b])
        if best is None:
            break
        _,i,count,change,roi,delta,guard_roi,guard_delta = best
        points = np.vstack((points[:i],change,points[i+count:]))
        area_total[roi] += delta
        guard_total[guard_roi] += guard_delta
    return points


def _infill(field, points, raster, threshold):
    """Cover remaining cells using clipped local out-and-back passes if needed."""
    from shapely.ops import nearest_points
    values = raster.path(points)
    path = list(map(tuple,points))
    while True:
        bad = raster.inside & (values<threshold)
        if not bad.any():
            break
        # Use an actual deficient tile in the largest connected component.
        centre = _components(bad,raster)[0]
        rr,cc = np.nonzero(bad)
        k = np.argmin((raster.x[cc]-centre[0])**2+(raster.y[rr]-centre[1])**2)
        r,c = rr[k],cc[k]
        aim = Point(raster.x[c],raster.y[r])
        site = np.array(nearest_points(field.polygon,aim)[0].coords[0])
        interior = np.array(field.polygon.representative_point().coords[0])
        # If the nearest point is an acute boundary vertex, an inward line to
        # an adjacent vertex also supplies a feasible observation segment.
        directions = [np.array([1.,0.]),np.array([0.,1.]), interior-site]
        directions.extend(np.array(p)-site for p in sorted(field.vertices,key=lambda p:math.dist(p,site))[:4])
        best = None
        for d in directions:
            norm = np.linalg.norm(d)
            if norm<EPS:
                continue
            v = d/norm*30.
            for piece in _segments(field.polygon.intersection(LineString((site-v,site+v)))):
                if piece.distance(Point(site))>EPS:
                    continue
                a,b = piece.coords[0],piece.coords[-1]
                for u,w in ((a,b),(b,a)):
                    trial = [*field.path(path[-1],u),w]
                    before = values[r,c]
                    gain = 0.
                    for aa,bb in zip(trial,trial[1:]):
                        (rows,cols),val = raster.segment(aa,bb)
                        if rows.start<=r<rows.stop and cols.start<=c<cols.stop:
                            gain += val[r-rows.start,c-cols.start]
                    if gain<=EPS:
                        continue
                    cost = _length(trial)/min(gain,threshold-before)
                    if best is None or cost<best[0]:
                        best = cost,trial
        if best is None:
            raise ValueError("Cannot cover a boundary tile from inside this field at the planned height.")
        _,trial = best
        path.extend(trial[1:])
        raster.add(values,trial)
    return np.array(path)


def plan_coverage(grid, lanes, home_xy):
    """Plan the continuous hotspot prefix, conditional residual search, and return.

    Stage 'cleanup' starts on the connector from the final hotspot endpoint.
    All return-only bends use 'transit'. HOME returns earn no search exposure.
    """
    lanes = list(lanes)
    if not lanes:
        raise ValueError("No hotspot lanes are available for a Phase 2 search.")
    field = _Field(grid.field)
    home = _xy(home_xy)
    if not field.test.covers(Point(home)):
        raise ValueError("HOME must be inside the field.")
    west,south,east,north = field.polygon.bounds
    if math.ceil(east-west)*math.ceil(north-south)>4_000_000:
        raise ValueError("The one-metre coverage audit exceeds four million tiles. Plan smaller field sections.")
    engine = _Exposure(grid.xc,grid.yc,grid.inside)
    base, stages, pairs = _make_main(field,lanes,home)
    main_end = pairs[-1][1]
    main = _grow_main(field,base,pairs,engine)[:main_end+1]
    points = main
    area = _raster(field,1.,tile=True)
    residual = np.any((engine.path(main)<TARGET-1e-7) & engine.inside)
    if residual:
        dense = _raster(field,5.)
        points = _cleanup_sweep(field,grid,engine,dense,main)
        points = _infill(field,points,engine,TARGET-1e-7)
    if np.any((area.path(points)<AREA_TARGET) & area.inside):
        points = _repair_turns(field,points,main_end,area,engine)
        points = _infill(field,points,area,AREA_TARGET)
    if (np.any((area.path(points)<AREA_TARGET-1e-7) & area.inside)
            or np.any((engine.path(points)<TARGET-1e-7) & engine.inside)):
        raise ValueError("The geometry audit found incomplete ground coverage before HOME.")
    points = list(map(tuple,points))
    cleanup_count = len(points)-main_end-1
    stages = stages[:main_end+1] + ['cleanup']*cleanup_count
    # A hotspot endpoint can be reached by a transfer or by flying the lane.
    # Only the second endpoint in the original ordered pair completes a sweep.
    lane_ends = {b for a,b in pairs}
    incoming = ['departure', *('hotspot_sweep' if i in lane_ends else 'transit'
                                for i in range(1,main_end+1)), *(['cleanup']*cleanup_count)]
    back = field.path(points[-1],home)
    points.extend(back[1:])
    stages += ['transit']*(len(back)-2) + ['home']
    incoming.extend(['return']*(len(back)-1))
    route = []
    for xy,stage,leg in zip(points,stages,incoming):
        if route and math.dist(xy,route[-1].xy)<EPS and stage!='home':
            continue
        route.append(RoutePoint(xy,stage,leg))
    return route
