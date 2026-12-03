"""Verify that the native city preserves v34 triangle positions and winding per material."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image

from atlas import LENINA_GROUP
from cook import INSTANCE, VERTEX, Source


def geometry_moments(points, triangles):
    p = points.astype(np.float64)
    tr = triangles.reshape(-1, 3)
    counts = np.bincount(tr.ravel(), minlength=len(p))
    homogeneous = np.column_stack((p, np.ones(len(p))))
    sums = homogeneous.T @ (homogeneous * counts[:, None])
    area = np.cross(p[tr[:, 1]] - p[tr[:, 0]], p[tr[:, 2]] - p[tr[:, 0]]).sum(axis=0)
    return sums, area


def add(result, material, transforms, stats):
    linear = transforms[:, :3, :3]
    sums, areas = stats
    result[material, :16] += np.einsum("nik,kl,njl->ij", transforms, sums, transforms, optimize=True).reshape(16)
    cofactor = np.stack([np.cross(linear[:, :, (i+1) % 3], linear[:, :, (i+2) % 3]) for i in range(3)], axis=2)
    result[material, 16:] += np.sum(cofactor @ areas, axis=0)


def verify_street_tiles(source, scene, city, manifest):
    """Resolve each new material exactly as the renderer does, including alpha and gutters."""
    street = {i for i, t in enumerate(scene["textures"]) if t.get("detailGroup") == LENINA_GROUP}
    if not street:
        return
    rects = {}
    for src, dst in zip(scene["materials"], manifest["materials"], strict=True):
        i = src.get("texture")
        if i in street:
            mapping = (dst["page"], tuple(dst["rect"]))
            assert rects.setdefault(i, mapping) == mapping, f"Inconsistent atlas mapping for texture {i}"
    assert street == rects.keys(), "Street includes unreferenced texture(s)"
    signs = 0
    for page in sorted({p for p, _ in rects.values()}):
        with Image.open(city / manifest["atlases"][page]) as atlas:
            for i, (p, rect) in rects.items():
                if p != page:
                    continue
                x, y, w, h = [round(v * atlas.width) for v in rect]
                with Image.open(source / scene["textures"][i]["file"]) as image:
                    ow, oh = image.size
                    if ow >= 2 * oh and ow <= 768 and oh <= 160:
                        assert (ow, oh) == (w, h), f"Reduced sign {i}: {(ow, oh)} -> {(w, h)}"
                        signs += 1
                    tile = np.asarray(image.convert("RGBA").resize((w, h), Image.Resampling.LANCZOS))
                expected = np.pad(tile, ((8, 8), (8, 8), (0, 0)), mode="edge")
                stored = np.asarray(atlas.crop((x - 8, y - 8, x + w + 8, y + h + 8)))
                assert np.array_equal(stored, expected), f"Wrong pixels or atlas border for texture {i}"
    print(f"Verified {len(rects)} street tiles in RGBA, including 8 px borders and {signs} unscaled signs.")


def verify(source, city):
    scene = Source(source)
    original = np.zeros((len(scene.data["materials"]), 19), dtype=np.float64)
    cooked = np.zeros_like(original)
    original_prototypes = []
    for geom in scene.data["geometries"]:
        p = scene.read(geom["position"])
        indices = scene.read(geom.get("index"))
        if indices is None:
            indices = np.arange(len(p), dtype="<u4")
        # Fixed axis map converts Three metres directly to Unreal metres.
        original_prototypes.append(geometry_moments(p[:, [0, 2, 1]], indices))
    for b in scene.data["batches"]:
        transforms = scene.read(b["matrices"]).reshape(-1, 4, 4).transpose(0, 2, 1)
        transforms = transforms[:, [0, 2, 1, 3], :][:, :, [0, 2, 1, 3]].astype(np.float64)
        add(original, b["material"], transforms, original_prototypes[b["geometry"]])

    manifest = json.loads((city / "city.json").read_bytes())
    assert manifest["version"] == 1
    for page in manifest["atlases"]:
        with Image.open(city / page) as im:
            assert im.mode == "RGBA" and im.width == im.height and im.width <= 2048
    for m in manifest["materials"]:
        x, y, w, h = m["rect"]
        assert 0 < w <= 1 and 0 < h <= 1 and 0 <= x < x+w <= 1 and 0 <= y < y+h <= 1
        assert 0 <= m["page"] < len(manifest["atlases"])
    verify_street_tiles(source, scene.data, city, manifest)
    files = {}
    native_prototypes = []
    lod_indices = {g["lod"] for g in manifest["geometries"] if "lod" in g}
    for g in manifest["geometries"]:
        if g["file"] not in files:
            files[g["file"]] = (city / g["file"]).read_bytes()
        data = files[g["file"]]
        v = np.frombuffer(data, dtype=VERTEX, count=g["vertices"], offset=g["offset"])
        indices = np.frombuffer(data, dtype="<u4", count=g["indices"], offset=g["offset"] + v.nbytes)
        assert len(indices) % 3 == 0 and indices.max() < len(v)
        assert np.isfinite(v["p"]).all() and np.isfinite(v["uv"]).all()
        if len(native_prototypes) in lod_indices:
            p = v["p"][indices.reshape(-1, 3)]
            normal = np.cross(p[:, 2] - p[:, 0], p[:, 1] - p[:, 0])
            assert np.all(np.sum(normal * p.mean(axis=1), axis=1) > 0), "LOD sphere winding"
        if "lod" in g:
            assert manifest["geometries"][g["lod"]]["indices"] < g["indices"]
        native_prototypes.append(geometry_moments(v["p"].astype(np.float64) / 100, indices))
    mesh_uses = np.zeros(len(native_prototypes), dtype=np.int64)
    total_triangles = 0
    for c in manifest["cells"]:
        rows = np.frombuffer((city / c["file"]).read_bytes(), dtype=INSTANCE)
        assert c["instances"] == len(rows)
        tri_count = 0
        for g in np.unique(rows["g"]):
            batch = rows[rows["g"] == g]
            mesh_uses[g] += len(batch)
            tri_count += len(batch) * (manifest["geometries"][g]["indices"] // 3)
            for m in np.unique(batch["m"]):
                group = batch[batch["m"] == m]
                mat = np.zeros((len(group), 4, 4), dtype=np.float64)
                mat[:, :3, :] = group["matrix"]
                mat[:, :3, 3] /= 100
                mat[:, 3, 3] = 1
                add(cooked, m, mat, native_prototypes[g])
        assert tri_count == c["triangles"]
        total_triangles += tri_count
    assert mesh_uses.tolist() == [g["uses"] for g in manifest["geometries"]]
    assert total_triangles == manifest["sourceTriangles"] == scene.data["report"]["triangles"]
    # Original data and native floats in cm differ slightly after conversion to metres.
    # Account for near-zero signed sums on broad planar surfaces as well.
    scale = np.maximum(1, original[:, 15])[:, None]
    np.testing.assert_allclose(cooked[:, :16] / scale, original[:, :16] / scale, rtol=2e-6, atol=4e-4)
    np.testing.assert_allclose(cooked[:, 16:] / scale, original[:, 16:] / scale, rtol=1e-5, atol=5e-5)
    print(f"Verified {total_triangles:,} triangles in {len(manifest['cells'])} cells: indices, uses, "
          "texture bounds, original spatial moments and orientation.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("city", type=Path)
    opts = cli.parse_args()
    verify(opts.source, opts.city)
