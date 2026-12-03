"""Bake a looping summer sky and the v34 chalk-hill illustration into one texture."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
from PIL import Image


WIDTH, HEIGHT = 2048, 1024


def smooth(value):
    value = np.clip(value, 0.0, 1.0)
    return value * value * (3.0 - 2.0 * value)


def noise(x, y, table):
    """Interpolate periodic lattice noise with a fixed seed."""
    i, j = np.floor(x).astype(int), np.floor(y).astype(int)
    tx, ty = smooth(x - i), smooth(y - j)
    size = table.shape[0]
    def row(jj):
        return (1 - tx) * table[jj % size, i % size] + tx * table[jj % size, (i + 1) % size]
    return (1 - ty) * row(j) + ty * row(j + 1)


def bake(relief, target):
    # Pixel centres on a lat-long sphere. Project high, drifting cloud layers onto
    # a plane before sampling noise so their apparent size recedes at the horizon.
    longitude = ((np.arange(WIDTH) + .5) / WIDTH * 2 - 1) * np.pi
    latitude = (.5 - (np.arange(HEIGHT)[:, None] + .5) / HEIGHT) * np.pi
    up = np.sin(latitude)
    x = np.cos(longitude) * np.cos(latitude)
    y = np.sin(longitude) * np.cos(latitude)
    zenith = smooth(np.power(np.maximum(up, 0), .54))
    horizon_rgb = np.array([188., 206., 213.])
    zenith_rgb = np.array([83., 148., 199.])
    color = np.broadcast_to(horizon_rgb + (zenith_rgb - horizon_rgb) * zenith[..., None],
                            (HEIGHT, WIDTH, 3)).copy()
    depth = np.maximum(.11, up + .08)
    px, py = 2.2 * x / depth, 3.8 * y / depth
    table = np.random.default_rng(34915).random((256, 256))
    density = np.zeros_like(px)
    for octave, weight in enumerate((.52, .26, .13, .06, .03)):
        f = 2.01 ** octave
        density += weight * noise(px * f + 37 * octave, py * f + 19 * octave, table)
    cloud = smooth((density - .49) / .205) * smooth((up - .018) / .13)
    cloud_rgb = np.array([222., 227., 228.]) + 17 * smooth((density - .57) / .18)[..., None]
    color += (cloud_rgb - color) * (.79 * cloud)[..., None]
    # Same elevation window as v34's sky shader. The PNG has its top row at
    # the top of the hill silhouette (Three.js flipped the texture on upload).
    relief = Image.open(relief).convert("RGBA")
    slope = np.tan(latitude[:, 0])
    v = 1 - (slope + .033) / .279
    rows = (v >= 0) & (v <= 1)
    hill = np.array(relief.resize((WIDTH, relief.height), Image.Resampling.BICUBIC))
    layer = hill[np.rint(v[rows] * (relief.height - 1)).astype(int)].astype(float)
    alpha = layer[:, :, 3:4] * (.89 / 255)
    color[rows] += (layer[:, :, :3] - color[rows]) * alpha
    target.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.uint8(np.clip(np.rint(color), 0, 255))).save(target)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("relief", type=Path, help="src/assets/chalk-hills.png from v34")
    parser.add_argument("target", type=Path, help="output PNG to import as CitySkyDay")
    args = parser.parse_args()
    bake(args.relief, args.target)
