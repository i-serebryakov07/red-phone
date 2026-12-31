# /// script
# requires-python = ">=3.12"
# dependencies = ["trimesh==4.*", "shapely==2.*", "networkx", "scipy", "rtree"]
# ///
"""List the print areas without support below them. Give STL files in the print orientation."""

import sys
from pathlib import Path

import trimesh
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

layer = .2
reach = .25  # A 50 degree slope advances by this distance per layer.
longest_bridge = 12
longest_ledge = 2.0


def polygons(shape):
    return [p for p in getattr(shape, "geoms", [shape]) if p.geom_type == "Polygon" and p.area > 1]


def section(mesh, z):
    cut = mesh.section([0, 0, 1], [0, 0, z])
    if cut is None:
        return None
    flat, matrix = cut.to_2D(to_2D=trimesh.geometry.plane_transform([0, 0, z], [0, 0, 1]))
    return unary_union(flat.polygons_full)


def bridge(area, below):
    """Return the shortest span with support at both ends."""
    area = Polygon(area.exterior)
    x, y = area.representative_point().coords[0]
    best = None
    for dx, dy in ((1, 0), (0, 1), (.7071, .7071), (.7071, -.7071)):
        line = LineString([(x-300*dx, y-300*dy), (x+300*dx, y+300*dy)]).intersection(area.buffer(.02))
        for part in getattr(line, "geoms", [line]):
            if part.length and part.distance(area.representative_point()) < .1:
                ends = [part.interpolate(0), part.interpolate(part.length)]
                if all(end.distance(below) < reach+.1 for end in ends):
                    best = min(best or 999, part.length)
    return best


def check(path):
    mesh = trimesh.load(path)
    low, high = mesh.bounds[:, 2]
    found, below, z = [], None, low+layer/2
    while z < high:
        now = section(mesh, z)
        if now is None:
            break
        if below is not None:
            # An island starts in the air. A ledge has support on one side only.
            for part in polygons(now):
                if not part.intersects(below):
                    found.append((z, "ISLAND", part))
            for area in polygons(now.difference(below.buffer(reach)).buffer(-.05).buffer(.05)):
                depth = max(below.distance(Point(c)) for c in area.segmentize(1).exterior.coords)
                span = bridge(area, below)
                if span and span <= longest_bridge:
                    continue
                if depth > longest_ledge:
                    found.append((z, "BRIDGE" if span else "LEDGE", area))
        below, z = now, z+layer
    for z, kind, area in found:
        x0, y0, x1, y1 = area.bounds
        print(f"{Path(path).stem:18} {kind:7} z {z:5.1f}  x {x0:6.1f}..{x1:6.1f}  y {y0:6.1f}..{y1:6.1f}  {area.area:6.1f} mm2")
    return len(found)


if __name__ == "__main__":
    bad = {p: check(p) for p in sys.argv[1:]}
    print({Path(p).stem: n for p, n in bad.items()})
    sys.exit(any(bad.values()))
