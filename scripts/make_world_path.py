"""Turn a TopoJSON land file (world-atlas land-110m.json) into one SVG path for the dashboard map.
Usage: python3 -I make_world_path.py land-110m.json > ../site/world.path.txt

Reads the file as plain data (no third-party code is run). Equirectangular projection, 1000 x 500 units:
  x = (lon + 180) * 1000/360,   y = (90 - lat) * 1000/360
which is exactly what the dashboard's JavaScript uses to place the institution dots.
"""
import json, sys

topo = json.load(open(sys.argv[1], encoding="utf-8"))
sx, sy = topo["transform"]["scale"]
tx, ty = topo["transform"]["translate"]

arcs = []
for arc in topo["arcs"]:
    x = y = 0
    pts = []
    for dx, dy in arc:          # quantized, delta-encoded
        x += dx; y += dy
        pts.append((x * sx + tx, y * sy + ty))
    arcs.append(pts)

def ring(indexes):
    pts = []
    for i in indexes:
        a = arcs[i] if i >= 0 else arcs[~i][::-1]
        pts.extend(a if not pts else a[1:])   # shared end points are not repeated
    return pts

def polygons(geom):
    t = geom["type"]
    if t == "Polygon":
        yield geom["arcs"]
    elif t == "MultiPolygon":
        yield from geom["arcs"]
    elif t == "GeometryCollection":
        for g in geom["geometries"]:
            yield from polygons(g)

def project(lon, lat):
    return (lon + 180) * 1000 / 360, (90 - lat) * 1000 / 360

parts = []
for poly in polygons(topo["objects"]["land"]):
    for r in poly:
        pts = ring(r)
        # Polygons that cross the date line (Fiji, far-east Russia) would be drawn as a line across the whole
        # map: start a new sub-path wherever the longitude jumps by more than half the world.
        out, prev = [], None
        for lon, lat in pts:
            x, y = project(lon, lat)
            jump = prev is not None and abs(lon - prev) > 180
            out.append(("M" if (prev is None or jump) else "L") + f"{x:.1f},{y:.1f}")
            prev = lon
        parts.append("".join(out) + "Z")
sys.stdout.write("".join(parts))
