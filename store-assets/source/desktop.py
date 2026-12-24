"""Draw the desktop background (misty hills at first light):  python desktop.py out.jpg [width height]"""
import sys
import numpy as np
from PIL import Image, ImageFilter

out, w, h = sys.argv[1], *(int(n) for n in (sys.argv[2:4] or (2400, 1500)))
rng = np.random.default_rng(7)
rgb = lambda c: np.array([int(c[i:i + 2], 16) for i in (1, 3, 5)], float)
mix = lambda a, b, t: a + (b - a) * t[..., None]
y, x = np.mgrid[0:h, 0:w]
v, u = y / h, x / w

stops = [(0, "#a9c8dc"), (.35, "#c9dde8"), (.55, "#e6ecea"), (.66, "#f5e6d2"), (1, "#f5e6d2")]
img = np.stack([np.interp(v, [s for s, _ in stops], [rgb(c)[i] for _, c in stops]) for i in range(3)], -1)
glow = np.exp(-(((u - .3) / .34) ** 2 + ((v - .66) / .17) ** 2))
img = mix(img, rgb("#fff3dc"), glow * .75)

def ridge(base, height, seed, detail):
    r, t, line = np.random.default_rng(seed), np.linspace(0, 1, w), np.zeros(w)
    for octave in range(1, detail):
        line += np.sin(t * 2 * np.pi * (.55 * 1.9 ** octave) + r.uniform(0, 6.3)) / 1.95 ** octave
    return base - height * line

layers = [(.660, .030, 3, 6, "#b3c6cb", "#dfe3dd"), (.705, .042, 11, 6, "#93b0b1", "#cfd9d3"), (.765, .046, 5, 5, "#6f9690", "#b4c9bf"),
          (.840, .050, 23, 5, "#4d7a6c", "#8fb09f"), (.930, .040, 31, 4, "#2f5b4d", "#4f7f69")]
for base, height, seed, detail, top, low in layers:
    line = ridge(base, height, seed, detail)[None, :]
    depth = np.clip((v - line) / .11, 0, 1)
    edge = np.clip((v - line) * h / 1.6 + .5, 0, 1)
    sun = np.exp(-((u - .3) / .4) ** 2) * (1 - depth) * .22
    img = mix(img, mix(mix(np.broadcast_to(rgb(top), img.shape), rgb(low), depth ** .8), rgb("#ffe9c4"), sun), edge)

img += rng.normal(0, 1.1, (h, w, 1))            # a little grain, so the sky does not band
Image.fromarray(np.clip(img, 0, 255).astype("uint8")).filter(ImageFilter.GaussianBlur(.5)).save(out, quality=88)
