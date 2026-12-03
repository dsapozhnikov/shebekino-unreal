"""Verify an exported v34 scene and optionally compare its coverage to the exact release."""
import argparse
import hashlib
import json
import math
import struct
from collections import Counter
from pathlib import Path


def load(root, stem):
    return json.loads((root / (stem + ".json")).read_bytes())


def fingerprints(root):
    scene = load(root, "scene")
    binary = memoryview((root / "scene.bin").read_bytes())

    def data(descriptor):
        begin = descriptor["offset"]
        end = begin + descriptor["count"] * descriptor["itemSize"] * 4
        if not (0 <= begin <= end <= len(binary)) or begin % 4:
            raise ValueError(f"Invalid buffer range {begin}:{end}")
        return binary[begin:end]

    prototypes = []
    for geometry in scene["geometries"]:
        digest = hashlib.sha256()
        for key in ("position", "normal", "uv", "color", "index"):
            field = geometry.get(key)
            if field:
                digest.update(key.encode())
                digest.update(data(field))
        indices = data(geometry["index"]).cast("I")
        if len(indices) % 3 or max(indices) >= geometry["position"]["count"]:
            raise ValueError("Invalid triangle indices")
        prototypes.append(digest.digest())

    instances = Counter()
    for batch in scene["batches"]:
        matrices = data(batch["matrices"])
        if len(matrices) != batch["count"] * 64:
            raise ValueError("Unexpected instance count")
        for i in range(batch["count"]):
            pose = bytes(matrices[64*i:64*(i+1)])
            instances[prototypes[batch["geometry"]] + pose] += 1
    for texture in scene["textures"]:
        with (root / texture["file"]).open("rb") as stream:
            header = stream.read(24)
        if header[:8] != b"\x89PNG\r\n\x1a\n" or struct.unpack(">II", header[16:24]) != (texture["width"], texture["height"]):
            raise ValueError(f"Invalid texture {texture['file']}")
    navigation = load(root, "navigation")
    stops = Counter((s["id"], s["name"], s["x"], s["z"]) for s in navigation["stops"])
    solids = Counter(json.dumps(s, sort_keys=True) for s in navigation["solids"])
    return {"instances": instances, "stops": stops, "solids": solids}


def inspect_stops(root):
    grid = load(root, "navigation-grid")
    binary = (root / grid["file"]).read_bytes()
    tiles = {(t["x"], t["z"]): t for t in grid["tiles"]}
    span = grid["tileSize"]
    for stop in load(root, "navigation")["stops"]:
        x, z = stop["x"], stop["z"]
        origin = span * math.floor(x / span), span * math.floor(z / span)
        tile = tiles.get(origin)
        if not tile:
            raise ValueError(f"No ground for {stop['id']}")
        u, v = (x - origin[0]) / tile["step"], (z - origin[1]) / tile["step"]
        neighbours = []
        for i in {math.floor(u), math.ceil(u)}:
            for j in {math.floor(v), math.ceil(v)}:
                offset = tile["offset"] + 2 * (j * tile["resolution"] + i)
                height, = struct.unpack_from("<h", binary, offset)
                if height != grid["noData"]:
                    neighbours.append(height / 100)
        if not neighbours or min(abs(y - stop["y"]) for y in neighbours) > 0.30:
            raise ValueError(f"Stop differs from v34 ground at {stop['id']}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("export", type=Path)
    cli.add_argument("--baseline", type=Path)
    args = cli.parse_args()
    newer = fingerprints(args.export)
    inspect_stops(args.export)
    original = fingerprints(args.baseline) if args.baseline else newer
    for key in newer:
        missing = (original[key] - newer[key]).total()
        print(f"{key}: {original[key].total()} original, {missing} missing, {(newer[key] - original[key]).total()} added")
        if missing:
            raise ValueError("The newer location is missing original v34 data")
