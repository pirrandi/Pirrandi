"""Generate assets/crystal.webp: a looping vortex of refracted crystal facets.

The plane makes one full turn per loop while a twist winds it into a spiral.
Triangle waves fold it along that spiral into pointed, hard-edged blades, and a
streaked light field is sampled through them, once per color channel for
chromatic aberration.

Requires numpy and pillow. Usage: python scripts/crystal.py
"""
from multiprocessing import Pool
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

W, H = 880, 320
SUPERSAMPLE = 2
FRAMES, FRAME_MS = 200, 90
ZOOM = 3.1
TWIST, TWIST_PULSE, TWIST_RADIUS = 6.5, 0.5, 1.7
SHATTER = 0.25
BLADES = 0.8
# Screen-space folds: angle, frequency, amplitude, sway
SHARDS = ((0.5, 0.55, 0.34, 0.05), (2.0, 0.8, 0.26, 0.06), (1.2, 1.5, 0.13, 0.05), (2.7, 3.1, 0.06, 0.05))
RIM = 1.0
SEED = 3

FREQ = np.array([0.45, 0.6, 0.85, 1.2, 1.7, 3.4, 8.5])
AMP = np.array([0.62, 0.5, 0.38, 0.26, 0.17, 0.085, 0.045])
SWAY = np.array([0.07, 0.08, 0.08, 0.09, 0.09, 0.11, 0.14])
FOLDS = len(FREQ)

# Light level -> RGB: black, deep blue, violet, magenta, pink, white
LEVELS = [0, 0.24, 0.48, 0.74, 0.97, 1.15]
RAMP = ([0, 3, 60, 215, 255, 255], [0, 0, 4, 14, 150, 255], [3, 60, 225, 250, 255, 255])
EDGE = (90, 40, 120)

FREQ = FREQ * np.random.default_rng(7).uniform(0.85, 1.15, 3 * FOLDS)[2 * FOLDS:]
rng = np.random.default_rng(SEED)
FOLD_ANGLE = rng.uniform(0, np.pi, FOLDS)
PUSH_ANGLE = FOLD_ANGLE + rng.uniform(0.7, 2.2, FOLDS)
PHASE = rng.uniform(0, 1, FOLDS)
SWAY_PHASE = rng.uniform(0, 6.28, FOLDS)


def triangle(x):
    return 2 * np.abs(2 * (x - np.floor(x + 0.5))) - 1


def vortex(x, y, a):
    # A few straight folds keep the spiral from looking mechanical
    for angle, freq, amp, sway in SHARDS:
        c, s = np.cos(angle), np.sin(angle)
        w = triangle((x * c + y * s) * freq + sway * np.sin(a + angle * 5)) * amp * SHATTER
        x, y = x - w * s, y + w * c
    # Fold radius and angle with triangle waves: blades with pointed tips
    r, turn = np.hypot(x, y), np.arctan2(y, x) / (2 * np.pi)
    swirl = TWIST * np.exp(-r / TWIST_RADIUS) / (2 * np.pi)
    r = r * (1 + BLADES * (0.30 * triangle(5 * (turn + swirl)) + 0.13 * triangle(13 * (turn + swirl) + 0.3)))
    angle = a + (TWIST + TWIST_PULSE * np.sin(a)) * np.exp(-r / TWIST_RADIUS)
    angle = angle + 2 * np.pi * turn + BLADES * (0.30 * triangle(r * 0.9) + 0.10 * triangle(r * 2.6 + 0.2))
    return r * np.cos(angle), r * np.sin(angle)


def light(x, y, a):
    x, y = vortex(x, y, a)
    for k in range(FOLDS):
        s = x * np.cos(FOLD_ANGLE[k]) + y * np.sin(FOLD_ANGLE[k])
        phase = PHASE[k] + SWAY[k] * np.sin(a + SWAY_PHASE[k])
        w = triangle(s * FREQ[k] + phase) * AMP[k]
        x, y = x + w * np.cos(PUSH_ANGLE[k]), y + w * np.sin(PUSH_ANGLE[k])
    big = np.sin(x * 3.3 + 1.1 * np.sin(y * 1.1 + a) + 0.6)
    fine = np.sin(x * 15 + 3 * np.sin(y * 1.3)) * 0.5 + np.sin(x * 37 + y * 2) * 0.3
    level = 0.40 + 0.46 * big + 0.30 * fine * (0.3 + 0.7 * np.clip(big + 0.3, 0, 1))
    gate = 0.5 + 0.5 * np.sin(y * 1.9 + x * 0.6 - a + 1)
    return np.clip(level, 0, 1.2) * (0.30 + 0.85 * gate**1.3)


def frame(index):
    a = 2 * np.pi * index / FRAMES
    w, h = W * SUPERSAMPLE, H * SUPERSAMPLE
    x, y = np.meshgrid((np.arange(w) - w / 2) / h * ZOOM, (np.arange(h) - h / 2) / h * ZOOM)
    x, y = x.astype(np.float32), y.astype(np.float32)
    center = light(x, y, a)
    gy, gx = np.gradient(center)
    edge = np.clip(np.hypot(gx, gy) * 2 * SUPERSAMPLE, 0, 1) * center
    crease = np.clip(np.abs(np.gradient(gx, axis=1) + np.gradient(gy, axis=0)) * 9 * SUPERSAMPLE, 0, 1)
    crease = 1 - 0.75 * RIM * crease * (center < 0.55)
    channels = []
    for shift, ramp, tint in zip((-0.007, 0, 0.007), RAMP, EDGE):
        level = light(x + shift, y, a) if shift else center
        channels.append(np.interp(level, LEVELS, ramp) * crease + edge * tint * (1 + RIM))
    rgb = np.clip(np.stack(channels, -1), 0, 255).astype(np.uint8)
    image = Image.fromarray(rgb).resize((W, H), Image.LANCZOS)
    glow = np.asarray(image.filter(ImageFilter.GaussianBlur(5)), np.float32)
    return np.clip(np.asarray(image, np.float32) + glow * 0.16, 0, 255).astype(np.uint8)


if __name__ == "__main__":
    with Pool() as pool:
        frames = [Image.fromarray(f) for f in pool.map(frame, range(FRAMES))]
    out = Path(__file__).resolve().parent.parent / "assets" / "crystal.webp"
    frames[0].save(out, save_all=True, append_images=frames[1:], duration=FRAME_MS,
                   loop=0, quality=35, method=2)
    print(f"{out.name}: {out.stat().st_size / 1e6:.1f} MB, {FRAMES} frames")
