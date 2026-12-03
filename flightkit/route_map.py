"""Draw an offline, north-up field map from the vendor's WGS84 mission data."""
import math
from xml.etree import ElementTree as ET


def field_projection(ring, centre_x, centre_y, available_width, available_height):
    west, east = min(p[0] for p in ring), max(p[0] for p in ring)
    south, north = min(p[1] for p in ring), max(p[1] for p in ring)
    lon_scale = math.cos(math.radians((south + north) / 2))
    width, height = (east - west) * lon_scale, north - south
    scale = min(available_width / width, available_height / height)

    def position(lon, lat):
        return (centre_x + ((lon-west)*lon_scale-width/2)*scale,
                centre_y + (height/2-(lat-south))*scale)

    return position, (west, south, east, north)


def write_map(path, collection, rows):
    area = collection["features"][0]
    ring = area["geometry"]["coordinates"][0]
    position, (west, south, east, north) = field_projection(ring, 460, 316, 790, 445)
    root = ET.Element("svg", xmlns="http://www.w3.org/2000/svg", viewBox="0 0 920 620",
                      width="920", height="620", role="img")
    name = area["properties"]["site_name"]
    ET.SubElement(root, "title").text = f"Phase 1 survey route: {name}"
    ET.SubElement(root, "rect", width="920", height="620", fill="#fafcf9")
    def label(x, y, text, size, **attrs):
        ET.SubElement(root, "text", x=str(x), y=str(y), fill="#193831",
                      **{"font-family":"sans-serif","font-size":str(size),**attrs}).text = text
    label(28,35,"Phase 1 field map",25,**{"font-weight":"bold"})
    label(28,61,name,16)
    if rows[0].get("altitude_agl_m") is not None:
        label(680,47,f"{rows[0]['altitude_agl_m']} m AGL",16)
    label(835,47,"↑ North",16)
    outline = " ".join(f"{x:.4f},{y:.4f}" for x,y in (position(*p) for p in ring))
    ET.SubElement(root,"polygon",points=outline,fill="#e4efe3",stroke="#518573",
                  **{"stroke-width":"2"})
    stops = [position(r["longitude"], r["latitude"]) for r in rows]
    ET.SubElement(root,"polyline",points=" ".join(f"{x:.4f},{y:.4f}" for x,y in stops),
                  fill="none",stroke="#365eb7",**{"stroke-width":"2"})
    continuous = rows[0].get("capture_mode") == "continuous"
    for row,(x,y) in zip(rows,stops):
        if continuous and row["action"] == "home_return":
            continue
        color = "#b6591b" if row["transect"] else "#59656c"
        ET.SubElement(root,"circle",cx=f"{x:.4f}",cy=f"{y:.4f}",r="4.4",fill=color)
        name = "HOME" if row["action"] == "home_depart" else row["waypoint_id"]
        label(round(x+6,2),round(y-6,2),name,12)
    legend = ("Continuous nadir photos on all flight legs, including transfers · 6 m/s"
              if continuous else "Orange: photo stop     Grey: transit     Blue: route in waypoint order")
    label(28,574,legend,15)
    label(28,600,f"WGS84 bounds (latitude, longitude):   SW {south:.6f}, {west:.6f}    NE {north:.6f}, {east:.6f}",14)
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
