"""Pack the original illustrations, signage, and generated v34 textures into mip-safe pages."""
import math

import numpy as np
from PIL import Image


PAGE = 2048
PAD = 5
PIXEL_BUDGET = 8_000_000


def srgb(values):
    a = np.clip(np.asarray(values), 0.0, 1.0)
    return np.rint(255 * np.where(a <= .0031308, 12.92 * a, 1.055 * a ** (1 / 2.4) - .055)).astype("u1")


def prepare_rectangles(source, textures):
    sources = []
    for texture in textures:
        path = source / texture["file"]
        with Image.open(path) as image:
            w, h = image.size
        # A long street sign needs horizontal resolution much more than a patch of asphalt.
        cap = 960 if max(w, h) >= 1.9 * min(w, h) else 512
        scale = min(1.0, cap / max(w, h))
        sources.append((path, max(1, round(w * scale)), max(1, round(h * scale))))
    shrink = min(1.0, math.sqrt(PIXEL_BUDGET / max(1, sum(w * h for _, w, h in sources))))
    return [(None, 8, 8)] + [(p, max(1, round(w * shrink)), max(1, round(h * shrink))) for p, w, h in sources]


def layout(rectangles):
    """Best-fit decreasing shelves keep atlas generation deterministic and dependency-free."""
    pages = []
    placements = [None] * len(rectangles)
    order = sorted(range(len(rectangles)), key=lambda i: (-rectangles[i][2], -rectangles[i][1], i))
    for i in order:
        _, width, height = rectangles[i]
        w, h = width + PAD * 2, height + PAD * 2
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
        placements[i] = (page_no, shelf[1] + PAD, shelf[0] + PAD, width, height)
        shelf[1] += w
    return placements, len(pages)


def build_atlases(source, output, textures):
    rectangles = prepare_rectangles(source, textures)
    placements, count = layout(rectangles)
    pages = []
    for page_no in range(count):
        used = [(i, s) for i, s in enumerate(placements) if s[0] == page_no]
        edge = max(max(s[1] + s[3] + PAD, s[2] + s[4] + PAD) for _, s in used)
        size = min(PAGE, 2 ** math.ceil(math.log2(max(16, edge))))
        canvas = Image.new("RGBA", (size, size))
        for i, (_, x, y, w, h) in used:
            file = rectangles[i][0]
            if file is None:
                tile = Image.new("RGBA", (w, h), "white")
            else:
                with Image.open(file) as original:
                    tile = original.convert("RGBA").resize((w, h), Image.Resampling.LANCZOS)
            # Periodically extended gutters protect bilinear/trilinear taps from adjacent tiles.
            padded = np.pad(np.asarray(tile), ((PAD, PAD), (PAD, PAD), (0, 0)), mode="wrap")
            canvas.paste(Image.fromarray(padded), (x - PAD, y - PAD))
            placements[i] = (page_no, [x / size, y / size, w / size, h / size])
        name = f"atlas{page_no}.png"
        canvas.save(output / name, compress_level=6)
        pages.append(name)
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
