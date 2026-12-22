# /// script
# requires-python = ">=3.10"
# dependencies = ["numba", "numpy", "pillow"]
# ///
"""Generate assets/crystal.avif: a looping vortex of sharp crystal blades.

The plane makes one full turn per loop while a twist winds it into a spiral.
Triangle waves fold it along that spiral into pointed, hard-edged blades, and a
streaked light field is sampled through them, once per color channel for
chromatic aberration.

Requires ffmpeg with libsvtav1.
Usage: uv run scripts/crystal.py              writes assets/crystal.avif
       uv run scripts/crystal.py INDEX OUT    writes one still frame
"""
import subprocess
import sys
from pathlib import Path

import numpy as np
from numba import njit, prange
from PIL import Image, ImageFilter

W, H = 1760, 640  # twice the displayed size, for high-density screens
SUPERSAMPLE = 2
FRAMES, FPS = 360, 20
CRF = 48
ZOOM = 3.1
SEED = 3

TWIST, TWIST_PULSE, TWIST_RADIUS = 6.5, 0.5, 1.7
SHATTER, BLADES = 0.25, 0.8
# Screen-space folds: angle, frequency, amplitude, sway
SHARDS = np.array([[0.5, 0.55, 0.34, 0.05], [2.0, 0.8, 0.26, 0.06],
                   [1.2, 1.5, 0.13, 0.05], [2.7, 3.1, 0.06, 0.05]])

FREQ = np.array([0.45, 0.6, 0.85, 1.2, 1.7, 3.4, 8.5])
AMP = np.array([0.62, 0.5, 0.38, 0.26, 0.17, 0.085, 0.045])
SWAY = np.array([0.07, 0.08, 0.08, 0.09, 0.09, 0.11, 0.14])
FOLDS = len(FREQ)
FREQ = FREQ * np.random.default_rng(7).uniform(0.85, 1.15, 3 * FOLDS)[2 * FOLDS:]
rng = np.random.default_rng(SEED)
FOLD_ANGLE = rng.uniform(0, np.pi, FOLDS)
PUSH_ANGLE = FOLD_ANGLE + rng.uniform(0.7, 2.2, FOLDS)
PHASE = rng.uniform(0, 1, FOLDS)
SWAY_PHASE = rng.uniform(0, 6.28, FOLDS)

# Light level -> RGB: black, deep blue, violet, magenta, pink, white
LEVELS = np.array([0, 0.24, 0.48, 0.74, 0.97, 1.15])
RAMP = np.array([[0, 3, 60, 215, 255, 255], [0, 0, 4, 14, 150, 255], [3, 60, 225, 250, 255, 255]], float)
RIM = np.array([180.0, 80.0, 240.0])
SHIFT = np.array([-0.007, 0.0, 0.007])


@njit(fastmath=True, inline="always")
def triangle(x):
    return 2 * abs(2 * (x - np.floor(x + 0.5))) - 1


@njit(fastmath=True)
def light(x, y, a, shards, folds):
    for k in range(shards.shape[0]):
        c, s, freq, amp, phase = shards[k]
        w = triangle((x * c + y * s) * freq + phase) * amp
        x, y = x - w * s, y + w * c
    r, turn = np.sqrt(x * x + y * y), np.arctan2(y, x) / (2 * np.pi)
    swirl = turn + TWIST * np.exp(-r / TWIST_RADIUS) / (2 * np.pi)
    r *= 1 + BLADES * (0.30 * triangle(5 * swirl) + 0.13 * triangle(13 * swirl + 0.3))
    angle = a + (TWIST + TWIST_PULSE * np.sin(a)) * np.exp(-r / TWIST_RADIUS) + 2 * np.pi * turn
    angle += BLADES * (0.30 * triangle(r * 0.9) + 0.10 * triangle(r * 2.6 + 0.2))
    x, y = r * np.cos(angle), r * np.sin(angle)
    for k in range(folds.shape[0]):
        c, s, pc, ps, freq, amp, phase = folds[k]
        w = triangle((x * c + y * s) * freq + phase) * amp
        x, y = x + w * pc, y + w * ps
    big = np.sin(x * 3.3 + 1.1 * np.sin(y * 1.1 + a) + 0.6)
    fine = np.sin(x * 15 + 3 * np.sin(y * 1.3)) * 0.5 + np.sin(x * 37 + y * 2) * 0.3
    level = 0.40 + 0.46 * big + 0.30 * fine * (0.3 + 0.7 * min(max(big + 0.3, 0.0), 1.0))
    gate = 0.5 + 0.5 * np.sin(y * 1.9 + x * 0.6 - a + 1)
    return min(max(level, 0.0), 1.2) * (0.30 + 0.85 * gate**1.3)


@njit(parallel=True, fastmath=True)
def shade(a, w, h, ss, shards, folds):
    """Average ss*ss samples per pixel, shading each sample with its own rim light."""
    out = np.zeros((h, w, 3), np.float32)
    step = ZOOM / (h * ss)
    probe = ZOOM / 640  # rim width is fixed in the image, whatever the resolution
    for j in prange(h):
        for i in range(w):
            for sub in range(ss * ss):
                x = (i * ss + sub % ss + 0.5 - w * ss / 2) * step
                y = (j * ss + sub // ss + 0.5 - h * ss / 2) * step
                mid = light(x, y, a, shards, folds)
                dx = light(x + probe, y, a, shards, folds) - mid
                dy = light(x, y + probe, a, shards, folds) - mid
                rim = min(np.sqrt(dx * dx + dy * dy) * 2.2, 1.0)
                for ch in range(3):
                    level = mid if ch == 1 else light(x + SHIFT[ch], y, a, shards, folds)
                    dark = 1 - 0.6 * rim * (level < 0.42)
                    out[j, i, ch] += np.interp(level, LEVELS, RAMP[ch]) * dark + rim * mid * RIM[ch]
    return out / (ss * ss)


def frame(index):
    a = 2 * np.pi * index / FRAMES
    shards = np.column_stack([np.cos(SHARDS[:, 0]), np.sin(SHARDS[:, 0]), SHARDS[:, 1],
                              SHARDS[:, 2] * SHATTER, SHARDS[:, 3] * np.sin(a + SHARDS[:, 0] * 5)])
    folds = np.column_stack([np.cos(FOLD_ANGLE), np.sin(FOLD_ANGLE), np.cos(PUSH_ANGLE), np.sin(PUSH_ANGLE),
                             FREQ, AMP, PHASE + SWAY * np.sin(a + SWAY_PHASE)])
    rgb = shade(a, W, H, SUPERSAMPLE, shards, folds)
    image = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8))
    glow = np.asarray(image.filter(ImageFilter.GaussianBlur(W / 176)), np.float32)
    return Image.fromarray(np.clip(rgb + glow * 0.16, 0, 255).astype(np.uint8))


def encode(out):
    command = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
               "-vf", "scale=out_color_matrix=bt709:out_range=pc", "-pix_fmt", "yuv420p10le",
               "-color_range", "pc", "-colorspace", "bt709", "-color_primaries", "bt709",
               "-color_trc", "iec61966-2-1", "-c:v", "libsvtav1", "-preset", "4", "-crf", str(CRF),
               "-loop", "0", str(out)]
    with subprocess.Popen(command, stdin=subprocess.PIPE) as ffmpeg:
        for index in range(FRAMES):
            ffmpeg.stdin.write(frame(index).tobytes())
        ffmpeg.stdin.close()
    if ffmpeg.returncode:
        sys.exit("ffmpeg failed")
    print(f"{out.name}: {out.stat().st_size / 1e6:.1f} MB, {FRAMES} frames")


if __name__ == "__main__":
    if len(sys.argv) == 3:
        frame(int(sys.argv[1])).save(sys.argv[2])
    else:
        encode(Path(__file__).resolve().parent.parent / "assets" / "crystal.avif")
