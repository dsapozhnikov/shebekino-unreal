"""Split mismatching street surfaces at the corridor boundary, retaining original shading/UVs."""
import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon


def parts(geometry, kind):
    if geometry.is_empty:
        return
    if geometry.geom_type == kind:
        yield geometry
    elif hasattr(geometry, "geoms"):
        for g in geometry.geoms:
            yield from parts(g, kind)


def halfplane(weights, values, threshold, sign):
    if not len(weights):
        return []
    out = []
    prev = weights[-1]
    d0 = sign * (prev @ values - threshold)
    for w in weights:
        d1 = sign * (w @ values - threshold)
        if (d0 < 0) != (d1 < 0):
            out.append(prev + (w - prev) * (d0 / (d0 - d1)))
        if d1 >= 0:
            out.append(w)
        prev, d0 = w, d1
    return out


def cut_weights(points, area, keep_inside):
    """Return original barycentric coordinates, even for vertical walls projected to a line."""
    origin = points[0]
    basis = (points[1:] - origin).T
    determinant = np.linalg.det(basis)
    corners = np.eye(3)
    operation = shapely.intersection if keep_inside else shapely.difference
    if abs(determinant) < 1e-10:
        edges = ((0, 1), (0, 2), (1, 2))
        a, b = max(edges, key=lambda e: np.linalg.norm(points[e[1]] - points[e[0]]))
        v = points[b] - points[a]
        norm = v @ v
        if norm < 1e-14:
            return [corners] if bool(area.covers(Point(origin))) == keep_inside else []
        t = (points - points[a]) @ v / norm
        result = []
        for line in parts(operation(LineString([points[a], points[b]]), area), "LineString"):
            spans = (np.array(line.coords) - points[a]) @ v / norm
            ring = halfplane(corners, t, min(spans), 1)
            ring = halfplane(ring, t, max(spans), -1)
            result.extend(np.array([ring[0], ring[i], ring[i+1]]) for i in range(1, len(ring)-1))
        return result
    clipped = operation(Polygon(points), area)
    result = []
    inverse = np.linalg.inv(basis)
    for polygon in parts(clipped, "Polygon"):
        for triangle in parts(shapely.constrained_delaunay_triangles(polygon), "Polygon"):
            xy = np.array(triangle.exterior.coords[:3])
            coordinates = (xy - origin) @ inverse.T
            bary = np.column_stack((1 - coordinates.sum(axis=1), coordinates))
            if np.linalg.det(bary) < 0:
                bary = bary[[0, 2, 1]]
            result.append(bary)
    return result


def cut_geometry(attributes, index, matrix, area, keep_inside):
    world = attributes["position"] @ matrix[:3, :3].T + matrix[:3, 3]
    points = world[:, (0, 2)].astype(np.float64)
    triangles = index.reshape(-1, 3)
    projected = points[triangles]
    lo, hi = projected.min(axis=1), projected.max(axis=1)
    boxes = shapely.box(lo[:, 0]-1e-8, lo[:, 1]-1e-8, hi[:, 0]+1e-8, hi[:, 1]+1e-8)
    within, outside = shapely.covers(area, boxes), shapely.disjoint(area, boxes)
    keep = within if keep_inside else outside
    if keep.all():
        return "all"
    tri_out = [triangles[keep]]
    extra = {key: [] for key in attributes}
    count = len(points)
    eye = np.eye(3)
    for i in np.flatnonzero(~(within | outside)):
        original = triangles[i]
        for bary in cut_weights(projected[i], area, keep_inside):
            if abs(np.linalg.det(bary)) <= 1e-10:
                continue
            nearest = np.argmax(bary, axis=1)
            if np.max(np.abs(bary - eye[nearest])) < 2e-7:
                tri_out.append(original[nearest][None, :])
                continue
            for name, a in attributes.items():
                values = bary @ a[original]
                if name == "normal":
                    values /= np.maximum(1e-12, np.linalg.norm(values, axis=1, keepdims=True))
                extra[name].append(values.astype("<f4"))
            tri_out.append(np.arange(count, count+3, dtype="<u4")[None, :])
            count += 3
    ix = np.concatenate(tri_out).ravel()
    if not len(ix):
        return None
    referenced, mapped = np.unique(ix, return_inverse=True)
    return ({key: np.concatenate([a, *extra[key]], axis=0)[referenced] for key, a in attributes.items()},
            mapped.astype("<u4").reshape(-1, 1))
