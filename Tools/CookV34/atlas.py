"""Pack the original illustrations, signage, and generated v34 textures into mip-safe pages."""
import math

import numpy as np
from PIL import Image


PAGE = 2048
PAD = 5
PIXEL_BUDGET = 8_000_000
LENINA_GROUP = "lenina-iceberg"
STREET_PIXEL_BUDGET = 5_400_000


def srgb(values):
    a = np.clip(np.asarray(values), 0.0, 1.0)
    return np.rint(255 * np.where(a <= .0031308, 12.92 * a, 1.055 * a ** (1 / 2.4) - .055)).astype("u1")


def prepare_rectangles(source, textures, *, long_edge=960, short_edge=512, pixel_budget=PIXEL_BUDGET):
    sources = []
    for texture in textures:
        path = source / texture["file"]
        with Image.open(path) as image:
            w, h = image.size
        # A long street sign needs horizontal resolution much more than a patch of asphalt.
        cap = long_edge if max(w, h) >= 1.9 * min(w, h) else short_edge
        scale = min(1.0, cap / max(w, h))
        sources.append((path, max(1, round(w * scale)), max(1, round(h * scale))))
    shrink = min(1.0, math.sqrt(pixel_budget / max(1, sum(w * h for _, w, h in sources))))
    return [(p, max(1, round(w * shrink)), max(1, round(h * shrink))) for p, w, h in sources]


def street_rectangles(source, textures, ordinary):
    desired = prepare_rectangles(source, textures, long_edge=1536, short_edge=1024, pixel_budget=math.inf)
    minimum = []
    for (path, width, height), (_, original_w, original_h) in zip(desired, ordinary):
        # v34's lettering canvases are typically 512 x 66–140. Preserving these
        # at full size keeps the menu, bank, and social-services lettering legible.
        short_sign = width >= 2 * height and width <= 768 and height <= 160
        minimum.append((width, height) if short_sign else (original_w, original_h))

    def at_scale(scale):
        return [(p, max(min_w, round(w * scale)), max(min_h, round(h * scale)))
                for (p, w, h), (min_w, min_h) in zip(desired, minimum)]

    if sum(w * h for _, w, h in desired) <= STREET_PIXEL_BUDGET:
        return desired
    low, high = 0.0, 1.0
    for _ in range(20):
        mid = (low + high) / 2.0
        if sum(w * h for _, w, h in at_scale(mid)) <= STREET_PIXEL_BUDGET:
            low = mid
        else:
            high = mid
    return at_scale(low)


def layout(rectangles, pad):
    """Best-fit decreasing shelves keep atlas generation deterministic and dependency-free."""
    pages = []
    placements = [None] * len(rectangles)
    order = sorted(range(len(rectangles)), key=lambda i: (-rectangles[i][2], -rectangles[i][1], i))
    for i in order:
        _, width, height = rectangles[i]
        w, h = width + pad * 2, height + pad * 2
        fits = [(PAGE - shelf[1] - w, page_no, row)
                for page_no, shelves in enumerate(pages) for row, shelf in enumerate(shelves)
                if shelf[1] + w <= PAGE and h <= shelf[2]]
        if fits:
            _, page_no, row = min(fits)
        else:
            page_no = next((p for p, shelves in enumerate(pages) if shelves[-1][0] + shelves[-1][2] + h <= PAGE), len(pages))
            if page_no == len(pages):
                pages.append([])
            shelves = pages[page_no]
            row = len(shelves)
            y = shelves[-1][0] + shelves[-1][2] if row else 0
            shelves.append([y, 0, h])
        shelf = pages[page_no][row]
        placements[i] = (page_no, shelf[1] + pad, shelf[0] + pad, width, height)
        shelf[1] += w
    return placements, len(pages)


def write_pages(rectangles, output, *, first_page=0, pad=PAD, padding_mode="wrap"):
    placements, count = layout(rectangles, pad)
    pages = []
    for page_no in range(count):
        used = [(i, s) for i, s in enumerate(placements) if s[0] == page_no]
        edge = max(max(s[1] + s[3] + pad, s[2] + s[4] + pad) for _, s in used)
        size = min(PAGE, 2 ** math.ceil(math.log2(max(16, edge))))
        canvas = Image.new("RGBA", (size, size))
        for i, (_, x, y, w, h) in used:
            file = rectangles[i][0]
            if file is None:
                tile = Image.new("RGBA", (w, h), "white")
            else:
                with Image.open(file) as original:
                    tile = original.convert("RGBA").resize((w, h), Image.Resampling.LANCZOS)
            padded = np.pad(np.asarray(tile), ((pad, pad), (pad, pad), (0, 0)), mode=padding_mode)
            canvas.paste(Image.fromarray(padded), (x - pad, y - pad))
        name = f"atlas{first_page + page_no}.png"
        canvas.save(output / name, compress_level=6)
        pages.append(name)
        for i, (_, x, y, w, h) in used:
            placements[i] = (page_no, [x / size, y / size, w / size, h / size])
    return pages, [(first_page + p, rect) for p, rect in placements]


def build_atlases(source, output, textures):
    # Reserve the original city's budget and layout. Updating one street should
    # neither degrade its neighbours' textures nor invalidate their cached pages.
    street_ids = [i for i, t in enumerate(textures) if t.get("detailGroup") == LENINA_GROUP]
    street_set = set(street_ids)
    city_ids = [i for i in range(len(textures)) if i not in street_set]
    city = prepare_rectangles(source, [textures[i] for i in city_ids])
    pages, city_rects = write_pages([(None, 8, 8)] + city, output)
    placements = [None] * (len(textures) + 1)
    placements[0] = city_rects[0]
    for i, rect in zip(city_ids, city_rects[1:]):
        placements[i + 1] = rect
    if street_ids:
        # Street-side windows and shop lettering are painted directly on the
        # source canvas. Keep their extra texels even when the whole city is large.
        ordinary = prepare_rectangles(source, textures)
        street = street_rectangles(source, [textures[i] for i in street_ids], [ordinary[i] for i in street_ids])
        new_pages, street_rects = write_pages(street, output, first_page=len(pages),
                                              pad=8, padding_mode="edge")
        pages.extend(new_pages)
        for i, rect in zip(street_ids, street_rects):
            placements[i + 1] = rect
    return pages, placements


def material_table(source, placements):
    result = []
    for m in source["materials"]:
        tex = m.get("texture")
        t = source["textures"][tex] if tex is not None and tex >= 0 else {}
        page, rect = placements[tex + 1 if t else 0]
        rgb = srgb(m.get("color", [1, 1, 1])[:3]).tolist()
        alpha = float(m.get("opacity", 1))
        threshold = float(m.get("alphaTest", 0))
        blend = "masked" if threshold > 0 else "translucent" if m.get("transparent") else "opaque"
        wrap = m.get("wrap", t.get("wrap", [m.get("wrapS", t.get("wrapS", 1001)), m.get("wrapT", t.get("wrapT", 1001))]))
        def repeating(value):
            return value is True or value in (1000, 1002, "repeat", "mirror", "mirrored")
        result.append({
            "page": page, "rect": rect, "color": rgb + [round(255 * max(0, min(1, alpha)))],
            "repeat": m.get("repeat", [1, 1]), "offset": m.get("offset", [0, 0]),
            "wrap": [repeating(w) for w in wrap], "flipY": t.get("flipY", True),
            "side": int(m.get("side", 0)), "cutout": threshold > 0, "blend": blend,
            "water": bool(m.get("water", False)), "roughness": m.get("roughness", 1.0),
            "metalness": m.get("metalness", 0.0), "alphaTest": threshold,
            "emissive": [v * m.get("emissiveIntensity", 1.0) for v in m.get("emissive", [0, 0, 0])],
        })
    return result
