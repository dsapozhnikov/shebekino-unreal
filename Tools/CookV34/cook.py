"""Convert the exported v34 scene into spatially indexed native Unreal geometry."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

import numpy as np

from atlas import build_atlases, material_table, srgb
import native_navigation


VERTEX = np.dtype([("p", "<f4", 3), ("n", "i1", 4), ("uv", "<f4", 2), ("c", "u1", 4)])
INSTANCE = np.dtype([("g", "<u4"), ("m", "<u4"), ("matrix", "<f4", (3, 4)), ("tint", "u1", 4)])
assert (VERTEX.itemsize, INSTANCE.itemsize) == (28, 60)
PAGE_BYTES = 8 * 1024 * 1024
YUP_TO_ZUP = [0, 2, 1]


class Source:
    def __init__(self, path):
        self.root = path
        self.data = json.loads((path / "scene.json").read_bytes())
        if self.data["version"] != 1:
            raise ValueError("Unsupported export version")
        self.binary = np.memmap(path / "scene.bin", dtype="u1", mode="r")

    def read(self, descriptor):
        if not descriptor:
            return None
        dtype = {"f32": "<f4", "u32": "<u4"}[descriptor["type"]]
        shape = (descriptor["count"], descriptor["itemSize"])
        return np.ndarray(shape, dtype=dtype, buffer=self.binary, offset=descriptor["offset"])

    def geometry(self, g):
        position = self.read(g["position"])
        ix = self.read(g.get("index"))
        index = ix.flatten() if ix is not None else np.arange(len(position), dtype="<u4")
        if len(index) % 3 or (len(index) and index.max() >= len(position)):
            raise ValueError("Invalid v34 triangle index")
        uv = self.read(g.get("uv"))
        normal = self.read(g.get("normal"))
        col = self.read(g.get("color"))
        if normal is None:
            normal = np.zeros_like(position)
            tri = position[index.reshape(-1, 3)]
            faces = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
            for corner in range(3):
                np.add.at(normal, index[corner::3], faces)
        normal = normal / np.maximum(1e-12, np.linalg.norm(normal, axis=1, keepdims=True))
        vertices = np.zeros(len(position), dtype=VERTEX)
        vertices["p"] = position[:, YUP_TO_ZUP] * 100
        vertices["n"][:, :3] = np.rint(normal[:, YUP_TO_ZUP] * 127).clip(-127, 127)
        if uv is not None:
            vertices["uv"] = uv
        vertices["c"] = 255
        if col is not None:
            vertices["c"][:, :3] = srgb(col[:, :3])
            if col.shape[1] > 3:
                vertices["c"][:, 3] = np.rint(col[:, 3].clip(0, 1) * 255)
        if not np.all(np.isfinite(vertices["p"])) or not np.all(np.isfinite(vertices["uv"])):
            raise ValueError("Non-finite mesh attributes")
        return vertices, index.reshape(-1, 3)

    def instances(self, batch):
        matrix = self.read(batch["matrices"]).reshape(-1, 4, 4).transpose(0, 2, 1)
        n = len(matrix)
        if batch["count"] != n or not np.isfinite(matrix).all():
            raise ValueError("Invalid instance matrix")
        instances = np.zeros(n, dtype=INSTANCE)
        instances["m"] = batch["material"]
        instances["matrix"][:, :, :3] = matrix[:, YUP_TO_ZUP, :][:, :, YUP_TO_ZUP]
        instances["matrix"][:, :, 3] = matrix[:, YUP_TO_ZUP, 3] * 100
        instances["tint"] = 255
        colors = self.read(batch.get("colors"))
        if colors is not None:
            instances["tint"][:, :3] = srgb(colors[:, :3])
        return instances


class Library:
    def __init__(self, destination):
        self.destination = destination
        self.files = []
        self.geometries = []
        self.hashes = {}
        self.stream = None

    def add(self, vertices, triangles):
        vertex_bytes = vertices.tobytes()
        index_bytes = np.asarray(triangles, dtype="<u4").tobytes()
        length = len(vertex_bytes) + len(index_bytes)
        if length > PAGE_BYTES:
            raise ValueError(f"Oversized unsplit geometry ({length} bytes)")
        h = hashlib.sha256()
        h.update(vertex_bytes)
        h.update(index_bytes)
        key = (len(vertices), h.digest())
        if key in self.hashes:
            return self.hashes[key]
        if self.stream is None or self.stream.tell() + length > PAGE_BYTES:
            if self.stream:
                self.stream.close()
            name = f"g{len(self.files):03d}.bin"
            self.files.append(name)
            self.stream = (self.destination / name).open("wb")
        offset = self.stream.tell()
        self.stream.write(vertex_bytes)
        self.stream.write(index_bytes)
        p = vertices["p"]
        lo, hi = p.min(axis=0), p.max(axis=0)
        center = (lo + hi) / 2
        radius = np.sqrt(np.einsum("ij,ij->i", p, p).max()) * .01
        radius_center = np.linalg.norm(p - center, axis=1).max() * .01
        self.geometries.append({
            "file": self.files[-1], "offset": offset, "vertices": len(p), "indices": int(triangles.size),
            "uses": 0, "radius": float(radius), "center": (center * .01).tolist(),
            "boundsRadius": float(radius_center),
        })
        identifier = len(self.geometries) - 1
        self.hashes[key] = identifier
        return identifier

    def close(self):
        if self.stream:
            self.stream.close()


def groups(keys):
    """Return original row indices grouped by integer coordinates with one sort."""
    if not len(keys):
        return
    order = np.lexsort(keys.T[::-1])
    sorted_keys = keys[order]
    cuts = np.nonzero(np.any(sorted_keys[:-1] != sorted_keys[1:], axis=1))[0] + 1
    for group in np.split(order, cuts):
        yield tuple(int(v) for v in keys[group[0]]), group


class Grid:
    def __init__(self, step, library):
        self.step = step
        self.library = library
        self.cells = {}

    def append(self, key, records, lo, hi, geometry):
        if key not in self.cells:
            self.cells[key] = [bytearray(), np.full(2, np.inf), np.full(2, -np.inf), 0, 0]
        cell = self.cells[key]
        records["g"] = geometry
        cell[0].extend(records.tobytes())
        np.minimum(cell[1], lo, out=cell[1])
        np.maximum(cell[2], hi, out=cell[2])
        info = self.library.geometries[geometry]
        info["uses"] += len(records)
        cell[3] += len(records) * info["vertices"]
        cell[4] += len(records) * (info["indices"] // 3)

    def add_batch(self, vertices, triangles, records):
        if not len(triangles) or not len(records):
            return
        pos = vertices["p"]
        lower, upper = pos.min(axis=0), pos.max(axis=0)
        center, half = (upper + lower) * .5, (upper - lower) * .5
        matrices = records["matrix"]
        rotations, shifts = matrices[:, :2, :3], matrices[:, :2, 3]
        centers = (rotations @ center + shifts) * .01
        sizes = np.abs(rotations) @ half * .01
        big = (sizes.max(axis=1) > self.step * .59) | (vertices.nbytes + triangles.nbytes > PAGE_BYTES)
        small_ids = np.flatnonzero(~big)
        if len(small_ids):
            mesh = self.library.add(vertices, triangles)
            for cell, indices in groups(np.floor(centers[small_ids] / self.step).astype(np.int32)):
                ids = small_ids[indices]
                self.append(cell, records[ids], (centers[ids] - sizes[ids]).min(axis=0),
                            (centers[ids] + sizes[ids]).max(axis=0), mesh)
        for i in np.flatnonzero(big):
            self.partition(vertices, triangles, records[i:i+1])

    def partition(self, vertices, triangles, record):
        # Split aggregate landscapes by the actual world position of each triangle.
        # Long triangles retain their real bounding rectangle, so they remain visible
        # and collision-loadable on both sides of any cell boundary.
        matrix = record["matrix"][0, :2]
        positions = (vertices["p"] @ matrix[:, :3].T + matrix[:, 3]) * .01
        corners = positions[triangles]
        minima, maxima = corners.min(axis=1), corners.max(axis=1)
        centers = np.floor((maxima + minima) / (2 * self.step)).astype(np.int32)
        broad = ((maxima - minima).max(axis=1) > 2 * self.step)
        # Keep exceptional large triangles in their own records, separate from a dense
        # nearby city block that otherwise would remain loaded far outside that block.
        keys = np.column_stack((centers, np.where(broad[:, None], np.floor(minima / self.step), 0),
                                np.where(broad[:, None], np.floor(maxima / self.step), 0))).astype(np.int32)
        for tag, ids in groups(keys):
            cell = tag if any(tag[2:]) else tag[:2]
            for start in range(0, len(ids), 65_000):
                part = ids[start:start + 65_000]
                referenced, compact = np.unique(triangles[part], return_inverse=True)
                mesh = self.library.add(vertices[referenced], compact.reshape(-1, 3))
                self.append(cell, record, minima[part].min(axis=0), maxima[part].max(axis=0), mesh)

    def save(self, destination):
        target = destination / "cells"
        target.mkdir()
        result = []
        for i, (key, (data, lo, hi, nv, nt)) in enumerate(sorted(self.cells.items())):
            name = f"cells/c{i:05d}.bin"
            (destination / name).write_bytes(data)
            result.append({"x": key[0], "y": key[1], "file": name, "bounds": [*lo.tolist(), *hi.tolist()],
                           "instances": len(data) // INSTANCE.itemsize, "vertices": nv, "triangles": nt})
        return result


def add_sphere_lod(folder, geometries):
    """Keep the original sphere nearby, with a UV- and normal-preserving alternative for distance."""
    for original in list(geometries):
        if original["uses"] < 1000 or (original["vertices"], original["indices"]) != (165, 756):
            continue
        with (folder / original["file"]).open("rb") as stream:
            stream.seek(original["offset"])
            verts = np.frombuffer(stream.read(original["vertices"] * VERTEX.itemsize), dtype=VERTEX)
            ix = np.frombuffer(stream.read(original["indices"] * 4), dtype="<u4")
        if not np.array_equal(ix[:6], [0, 15, 16, 1, 16, 17]) or not np.allclose(
                np.linalg.norm(verts["p"], axis=1), 100, atol=.01):
            continue
        reduced = verts.reshape(11, 15)[::2, ::2].copy()
        reduced["uv"][0, :, 0] += 1 / 28
        reduced["uv"][-1, :, 0] -= 1 / 28
        tri = []
        for y in range(5):
            for x in range(7):
                b = y * 8 + x
                a, c, d = b + 1, b + 8, b + 9
                if y:
                    tri.extend((a, b, d))
                if y < 4:
                    tri.extend((b, c, d))
        index = np.array(tri, dtype="<u4")
        name = f"lod{len(geometries)}.bin"
        (folder / name).write_bytes(reduced.tobytes() + index.tobytes())
        original["lod"] = len(geometries)
        geometries.append({"file": name, "offset": 0, "vertices": reduced.size, "indices": int(index.size),
                           "uses": 0, "radius": original["radius"], "center": original["center"],
                           "boundsRadius": original["boundsRadius"]})


def cook(source, folder, step):
    scene = Source(source)
    if not 8 <= step <= 256:
        raise ValueError("Cell width outside supported range")
    pages, rects = build_atlases(source, folder, scene.data["textures"])
    materials = material_table(scene.data, rects)
    library = Library(folder)
    grid = Grid(step, library)
    batch_by_geometry = {}
    for b in scene.data["batches"]:
        batch_by_geometry.setdefault(b["geometry"], []).append(b)
    source_triangles = source_objects = 0
    try:
        for i, batches in batch_by_geometry.items():
            verts, tris = scene.geometry(scene.data["geometries"][i])
            for b in batches:
                records = scene.instances(b)
                source_triangles += len(tris) * len(records)
                source_objects += len(records)
                grid.add_batch(verts, tris, records)
    finally:
        library.close()
    add_sphere_lod(folder, library.geometries)
    cells = grid.save(folder)
    if not cells or source_triangles != sum(c["triangles"] for c in cells):
        raise ValueError("Missing or duplicated source triangles")
    manifest = {"version": 1, "cellSize": step, "atlases": pages, "materials": materials,
                "geometries": library.geometries, "cells": cells,
                "sourceInstances": source_objects, "sourceTriangles": source_triangles}
    (folder / "city.json").write_text(json.dumps(manifest, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    print(f"{source_objects:,} original instances; {source_triangles:,} triangles; "
          f"{len(cells):,} cells; {len(library.geometries):,} prototypes; {len(pages)} texture atlases", flush=True)


def carry_other_files(previous, prepared):
    # Preserve separately managed files when doing a geometry-only cook.
    owned = {"city.json"}
    if all((prepared / name).is_file() for name in native_navigation.FILES):
        owned.update(native_navigation.FILES)
    if (prepared / "lenina-route.json").is_file():
        owned.add("lenina-route.json")
    manifest = previous / "city.json"
    if manifest.exists():
        old = json.loads(manifest.read_bytes())
        owned.update(old["atlases"])
        owned.update(record["file"] for record in old["geometries"] + old["cells"])
    for path in previous.rglob("*"):
        if not path.is_file():
            continue
        key = path.relative_to(previous).as_posix()
        if key in owned:
            continue
        dest = prepared / key
        if dest.exists():
            raise FileExistsError(f"Geometry output would replace a separately owned file: {key}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--cell-size", type=int, default=48)
    args = parser.parse_args()
    target = args.destination.resolve()
    if target.exists() and not (target / "city.json").is_file() and any(
        p.name not in native_navigation.FILES for p in target.iterdir()
    ):
        raise ValueError("Refusing to overwrite an unrelated directory")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="v34-cook-", dir=target.parent) as temp:
        prepared = Path(temp) / "City"
        prepared.mkdir()
        source = args.source.resolve()
        cook(source, prepared, args.cell_size)
        if all((source / name).is_file() for name in native_navigation.FILES):
            native_navigation.prepare(source, prepared)
        if (source / "lenina-route.json").is_file():
            shutil.copyfile(source / "lenina-route.json", prepared / "lenina-route.json")
        backup = Path(temp) / "previous"
        if target.exists():
            target.rename(backup)
        try:
            if backup.exists():
                carry_other_files(backup, prepared)
            prepared.rename(target)
        except BaseException:
            if backup.exists():
                backup.rename(target)
            raise


if __name__ == "__main__":
    main()
