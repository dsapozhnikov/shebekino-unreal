"""Prepare and check native arrival positions against FCityWalk, preserving v34 source views."""
import argparse
import filecmp
import json
import math
import shutil
import struct
from collections import defaultdict
from pathlib import Path


FILES = {"navigation.json", "navigation-grid.json", "navigation-grid.bin"}
PLAYER_RADIUS = 0.25
ARRIVAL_RADIUS = PLAYER_RADIUS + 0.40


def contains(solid, x, z, radius):
    dx, dz = x - solid["x"], z - solid["z"]
    if abs(dx) > solid["w"] + radius or abs(dz) > solid["d"] + radius:
        return False
    ring = solid.get("outline", [])
    if len(ring) < 3:
        c, s = solid.get("plotCos", 1), solid.get("plotSin", 0)
        return (abs(dx*c-dz*s) < solid.get("localWidth", solid["w"]) + radius and
                abs(dx*s+dz*c) < solid.get("localDepth", solid["d"]) + radius)
    inside = False
    a = ring[-1]
    for b in ring:
        ex, ez = b[0]-a[0], b[1]-a[1]
        t = min(1, max(0, ((x-a[0])*ex + (z-a[1])*ez) / max(ex*ex+ez*ez, 1.e-12)))
        if (x-a[0]-ex*t)**2 + (z-a[1]-ez*t)**2 < radius*radius:
            return True
        if (a[1] > z) != (b[1] > z) and x < ex*(z-a[1]) / ez + a[0]:
            inside = not inside
        a = b
    return inside


class Walk:
    def __init__(self, source, nav):
        grid = json.loads((source / "navigation-grid.json").read_bytes())
        self.samples = (source / grid["file"]).read_bytes()
        self.tiles = {(t["x"], t["z"]): t for t in grid["tiles"]}
        self.blocks = defaultdict(list)
        for b in nav["solids"]:
            # A larger index envelope lets the native radius and optional arrival-clearance
            # checks use the same candidates at cell boundaries.
            for i in range(math.floor((b["x"]-b["w"]-ARRIVAL_RADIUS)/8), math.floor((b["x"]+b["w"]+ARRIVAL_RADIUS)/8)+1):
                for j in range(math.floor((b["z"]-b["d"]-ARRIVAL_RADIUS)/8), math.floor((b["z"]+b["d"]+ARRIVAL_RADIUS)/8)+1):
                    self.blocks[i, j].append(b)

    def ground(self, x, z):
        ox, oz = 48*math.floor(x/48), 48*math.floor(z/48)
        t = self.tiles.get((ox, oz))
        if not t:
            return None
        u, v = (x-ox)/t["step"], (z-oz)/t["step"]
        n = t["resolution"]
        i, j = min(math.floor(u), n-2), min(math.floor(v), n-2)
        def sample(a, b):
            return struct.unpack_from("<h", self.samples, t["offset"]+2*(a+n*b))[0]
        if sample(math.floor(u+.5), math.floor(v+.5)) == -32768:
            return None
        weighted = weight = 0
        for a in range(2):
            for b in range(2):
                h = sample(i+a, j+b)
                if h == -32768:
                    continue
                w = (u-i if a else 1-u+i)*(v-j if b else 1-v+j)
                weight += w
                weighted += h*w
        return weighted / (weight*100) if weight > 0 else None

    def clear(self, x, z, radius=PLAYER_RADIUS):
        return self.ground(x,z) is not None and not any(
            contains(b,x,z,radius) for b in self.blocks[math.floor(x/8),math.floor(z/8)])

    def directions(self, x, z):
        # A metre-long walk, sampled at the engine's maximum single movement step.
        directions = 0
        for k in range(16):
            angle = k*math.tau/16
            if all(self.clear(x+distance*math.cos(angle), z+distance*math.sin(angle))
                   for distance in (0.12*i for i in range(1,11))):
                directions += 1
        return directions

    def relocate(self, stop):
        x, z = stop["x"], stop["z"]
        # Search in concentric 5 cm rings; for equal distances favour exits with
        # the most walking directions, then the original camera-facing direction.
        facing = -math.pi/2 - stop.get("yaw", 0)
        for ring in range(1, 401):
            distance = ring*.05
            samples = max(16, math.ceil(math.tau*distance/.045))
            choices = []
            for k in range(samples):
                angle = facing + (k-(samples//2))*math.tau/samples
                xx, zz = x + distance*math.cos(angle), z + distance*math.sin(angle)
                if self.clear(xx,zz,ARRIVAL_RADIUS):
                    directions = self.directions(xx,zz)
                    if directions >= 5:
                        choices.append((directions, math.cos(angle-facing), xx, zz))
            if choices:
                _, _, xx, zz = max(choices)
                return {"x":xx,"z":zz,"y":self.ground(xx,zz)}
        raise ValueError(f"No reachable native arrival near {stop['id']}")


def landings(nav):
    for key,room in nav["buildings"].items():
        for leaving in (False,True):
            to = room["outer" if leaving else "inner"]
            if key=="service":
                distance = 3.65 if leaving else -1.68
            else:
                distance = 2.30 if leaving else (-4.80 if key=="office" else -4.50)
            a = to.get("angle",0)
            yield (key,"out" if leaving else "in", to["x"]+math.sin(a)*distance,to["z"]+math.cos(a)*distance)
    portals = dict(nav["stationDoors"],grocer=nav["grocer"],cafe=nav["cafeDoors"])
    for key,room in portals.items():
        for leaving in (False,True):
            to = room.get("exitAt" if leaving else "enterAt") or room["outer" if leaving else "inner"]
            yield key,"out" if leaving else "in",to["x"],to["z"]


def prepare(source, destination):
    nav = json.loads((source / "navigation.json").read_bytes())
    walk = Walk(source,nav)
    fixed = {}
    for stop in nav["stops"]:
        if walk.clear(stop["x"],stop["z"]):
            continue
        original = {k:stop[k] for k in ("x","y","z")}
        stop["sourceView"] = original
        stop.update(walk.relocate(stop))
        fixed[stop["id"]] = round(math.hypot(stop["x"]-original["x"],stop["z"]-original["z"]),3)
    for stop in nav["stops"]:
        if not walk.clear(stop["x"],stop["z"]) or not walk.directions(stop["x"],stop["z"]):
            raise ValueError(f"Unreachable arrival at {stop['id']}")
    doors = list(landings(nav))
    for key,direction,x,z in doors:
        if not walk.clear(x,z) or not walk.directions(x,z):
            raise ValueError(f"Blocked {key} {direction} landing at {x},{z}")
    for filename in ("navigation-grid.bin","navigation-grid.json"):
        dest = destination / filename
        if not dest.is_file() or not filecmp.cmp(source / filename,dest,shallow=False):
            shutil.copyfile(source / filename,dest)
    dest = destination / "navigation.json"
    tmp = dest.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(nav, ensure_ascii=False, separators=(",",":"),allow_nan=False),encoding="utf-8")
    tmp.replace(dest)
    print(f"Native arrivals: {len(nav['stops'])} stops, {len(doors)} door landings; displacements (metres): {fixed}",flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("destination",type=Path)
    args = cli.parse_args()
    if args.source.resolve() == args.destination.resolve():
        raise ValueError("Keep the intermediate source separate from native content")
    args.destination.mkdir(parents=True,exist_ok=True)
    prepare(args.source,args.destination)
