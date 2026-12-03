"""Footprint of the Lenina location update and native navigation splicing."""
import json
import math
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import substring


def load(path):
    return json.loads(Path(path).read_bytes())


def write(path, value):
    path.write_text(json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False), encoding="utf-8")


def line(points):
    return LineString([(p["x"], p["z"]) if isinstance(p, dict) else p for p in points])


def plot(site):
    if not site or not all(k in site for k in ("w", "d", "x", "z")):
        return None
    c, s = math.cos(site.get("angle", 0)), math.sin(site.get("angle", 0))
    w, d = site["w"] * site.get("scaleX", 1) / 2, site["d"] * site.get("scaleZ", 1)
    return Polygon([(site["x"]+c*x+s*z,site["z"]-s*x+c*z) for x,z in [(-w,1),(w,1),(w,-d),(-w,-d)]])


def envelope(route, world_js):
    street = line(route["axis"])
    shapes = [street.buffer(9.0, quad_segs=3), line(route["museum"]["all"]).buffer(2.4),
              line(route["iceberg"]["path"]).buffer(3.0),
              LineString([(-109,1),(-80,1)]).buffer(5.2,cap_style="flat")]
    for branch in route["branches"]:
        points = branch.get("line", branch.get("points", []))
        if len(points) < 2:
            continue
        route_line = line(points)
        length = 22 if str(branch.get("way"))=="154319935" and branch.get("side")==-1 else 12
        shapes.append(substring(route_line, 0, min(route_line.length, length)).buffer(3.3))
    text = world_js.read_text(encoding="utf-8")
    survey = json.JSONDecoder().raw_decode(text.split("const leninSurvey = ", 1)[1])[0]
    for record in route["addresses"]:
        if record["number"]=="ДК":
            continue  # This is the palace on Moskovskaya, outside the street frontage update.
        footprint = plot(record.get("site"))
        if footprint is not None:
            shapes.append(footprint.buffer(1.35, quad_segs=2))
        ring = survey["addresses"].get(record["number"], {}).get("outline", [])
        if len(ring) >= 3:
            shapes.append(Polygon(ring).buffer(1.6, quad_segs=2))
    # Include the complete named supermarket on Lugovaya and the landing at its main entrance.
    for text_line in text.splitlines():
        if '"id":"201776890","outline"' in text_line:
            house, _ = json.JSONDecoder().raw_decode(text_line.lstrip())
            shapes.append(Polygon(house["outline"]).buffer(2.5,quad_segs=3))
            break
    else:
        raise ValueError("Missing referenced Lugovaya supermarket")
    for name, points in survey["end"].items():
        if name in {"museum_approach_west", "museum_ring", "museum_access_west_out"}:
            shapes.append(line(points).buffer(2.5, quad_segs=2))
    area = shapely.union_all(shapes).buffer(0.45, quad_segs=2).simplify(.08,preserve_topology=True)
    shapely.prepare(area)
    return area


def stop_key(stop):
    return stop["name"] if stop["id"].startswith("v34-stop-") else stop["id"]


def splice_navigation(old, new, output, area, route):
    base = load(old / "navigation.json")
    revised = load(new / "navigation.json")
    def inside(p):
        return bool(shapely.intersects_xy(area, p["x"], p["z"]))
    base["solids"] = [s for s in base["solids"] if not inside(s)] + [s for s in revised["solids"] if inside(s)]
    fresh = {stop_key(s): s for s in revised["stops"] if inside(s)}
    stops = []
    for s in base["stops"]:
        key = stop_key(s)
        if key in fresh:
            item = dict(fresh.pop(key))
            item["id"] = s["id"]
            stops.append(item)
        elif not inside(s):
            stops.append(s)
    used = {s["id"] for s in stops}
    for item in fresh.values():
        item = item.copy()
        if item["id"] in used:
            import hashlib
            item["id"] = "lenina-" + hashlib.sha1(item["name"].encode()).hexdigest()[:10]
        used.add(item["id"])
        stops.append(item)
    guide=[("leninWalkStart","Московская — начало Ленина","Начало прогулки по улице Ленина",route["axis"][0],0.0),
           ("leninWalkEnd","Ленина — подход к музею","У музейного кольца, на дорожке к музею",route["museum"]["extension"][-1],.47234215129427715)]
    for key,title,address,p,yaw in guide:
        if key in used:
            raise ValueError(f"Guide stop ID already in use: {key}")
        stops.append({"id":key,"name":title,"address":address,"x":p["x"],"z":p["z"],"y":p["y"],
                      "yaw":yaw,"pitch":.035,"zoom":3.2})
    base["stops"] = stops
    for group in ("buildings", "stationDoors"):
        for key,room in revised[group].items():
            if inside(room["outer"]):
                base[group][key]=room
    for key in ("grocer", "cafeDoors"):
        if inside(revised[key]["outer"]):
            base[key]=revised[key]
    write(output / "navigation.json", base)
    old_meta,new_meta=[load(path/"navigation-grid.json") for path in (old,new)]
    old_buf,new_buf=[(path/"navigation-grid.bin").read_bytes() for path in (old,new)]
    tables=[{(t["x"],t["z"]):t for t in m["tiles"]} for m in (old_meta,new_meta)]
    blob = bytearray()
    tiles = []
    for coord in sorted(tables[0].keys() | tables[1].keys()):
        x,z=coord
        records=[table.get(coord) for table in tables]
        bounds=shapely.box(x,z,x+48,z+48)
        if area.disjoint(bounds):
            selected=0
        elif area.covers(bounds):
            selected=1
        else:
            selected=None
        if selected is not None:
            t=records[selected]
            if not t:
                continue
            src=(old_buf,new_buf)[selected]
            data=src[t["offset"]:t["offset"]+2*t["resolution"]**2]
            n=t["resolution"]
        else:
            n=max(t["resolution"] for t in records if t)
            step=48/(n-1)
            row=np.arange(n)*step
            gx,gz=np.meshgrid(x+row,z+row)
            mask=shapely.intersects_xy(area,gx,gz)
            layers=[]
            for t,src in zip(records,(old_buf,new_buf)):
                if t is None:
                    layers.append(np.full((n,n),-32768,dtype="<i2"))
                    continue
                size=t["resolution"]
                tile=np.frombuffer(src,dtype="<i2",count=size*size,offset=t["offset"]).reshape(size,size)
                if n!=size:
                    # Preserve the old quantized values at their lattice nodes. Interpolate
                    # finer nodes with precisely the missing-neighbour rule in FCityWalk.
                    uv=row/t["step"]; i=np.minimum(uv.astype(int),size-2); f=uv-i
                    total=np.zeros((n,n)); weight=np.zeros((n,n))
                    for a in range(2):
                        for b in range(2):
                            vals=tile[np.ix_(i+b,i+a)]
                            w=np.outer(f if b else 1-f,f if a else 1-f)*(vals!=-32768)
                            total+=w*vals; weight+=w
                    q=np.minimum(np.floor(uv+.5).astype(int),size-1)
                    tile=np.where((weight>0)&(tile[np.ix_(q,q)]!=-32768),np.rint(total/np.maximum(weight,1e-12)),-32768).astype("<i2")
                layers.append(tile)
            result=np.where(mask,layers[1],layers[0]).astype("<i2")
            if (result==-32768).all():
                continue
            data=result.tobytes()
        tiles.append({"x":x,"z":z,"step":48/(n-1),"resolution":n,"offset":len(blob)})
        blob.extend(data)
    info={**old_meta,"tiles":tiles}
    samples=np.frombuffer(blob,dtype="<i2")
    info["report"]={"tiles":len(tiles),"samples":len(samples),"walkable":int(np.sum(samples!=-32768)),"bytes":len(blob)}
    (output/"navigation-grid.bin").write_bytes(blob)
    write(output/"navigation-grid.json",info)
