"""
Draws Hiro's face (two black eyes joined by a line) at any screen size.

Sprite characters are normally PNG frames stretched to fill the screen, which
squashes round eyes into ovals on screens that are not 16:9. Hiro's face is
simple enough to draw instead, so ``Face`` asks this module for frames at the
exact screen resolution: the eyes stay round and the face fills the screen.

The frames follow fuzzy's numbering (see ``face_definitions``):

* 1–7: blink (1 open, 4 closed, 7 open again)
* 8, 9: smile (mouth only, so the eyes are simply open)
* 10, 11: look_right (the robot's right, which is the viewer's left)
* 12, 13: look_left (the robot's left, which is the viewer's right)
* 14: look_up
* 15: look_down

Frames are cached as PNGs under ``~/.cache/hiro-face/<w>x<h>/v<version>`` so
each screen size is drawn once. Only Pillow is needed.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Tuple

from PIL import Image, ImageDraw

# Bump when the drawing changes so cached frames are redrawn.
VERSION = 2

FRAME_COUNT = 15
BACKGROUND = 255
INK = 17

# Vertical part boundaries for the "hiro" character. The eyes sit mid-screen,
# so the Eyes region covers almost everything; Nose and Mouth stay blank.
PART_SLICES = {"Eyes": [0, 0.9], "Nose": [0.9, 0.95], "Mouth": [0.95, 1]}

# Proportions of the face.
FACE_WIDTH = 0.80  # widest the face may be, as a fraction of the screen width
EYE_HEIGHT = 0.40  # largest eye diameter, as a fraction of the screen height
MIN_SPACING = 3.0  # eye centres at least 3 eye diameters apart
MAX_SPACING = 4.5  # on wide screens the eyes may spread a little further
LINE_RATIO = 1 / 12  # line thickness relative to the eye diameter
EDGE_MARGIN = 0.02  # keep this much of the screen clear when looking around

BLINK_OPENNESS = {1: 1.0, 2: 0.65, 3: 0.25, 4: 0.0, 5: 0.25, 6: 0.65, 7: 1.0}
# Gaze as (x, y) fractions of the full shift. Positive x moves right on screen.
GAZE = {10: (-0.5, 0), 11: (-1, 0), 12: (0.5, 0), 13: (1, 0), 14: (0, -1), 15: (0, 1)}

SUPERSAMPLE = 3


@dataclass(frozen=True)
class Layout:
    width: int
    height: int
    eye_diameter: float
    spacing: float  # distance between the eye centres
    line: float
    center_y: float
    max_dx: float
    max_dy: float


def layout(size: Tuple[int, int]) -> Layout:
    """Places the face as large as fits, centred, for a ``(width, height)`` screen."""
    w, h = size
    d = min(FACE_WIDTH * w / (MIN_SPACING + 1), EYE_HEIGHT * h)
    spacing = max(MIN_SPACING * d, min(MAX_SPACING * d, FACE_WIDTH * w - d))
    center_y = h / 2
    eyes_bottom = PART_SLICES["Eyes"][1] * h

    half_face = (spacing + d) / 2
    max_dx = max(0.0, min(0.10 * w, w / 2 - half_face - EDGE_MARGIN * w))
    room_up = center_y - d / 2 - EDGE_MARGIN * h
    room_down = eyes_bottom - EDGE_MARGIN * h - (center_y + d / 2)
    max_dy = max(0.0, min(0.08 * h, room_up, room_down))
    return Layout(w, h, d, spacing, max(3.0, d * LINE_RATIO), center_y, max_dx, max_dy)


def draw_frame(index: int, size: Tuple[int, int]) -> Image.Image:
    """Draws frame ``index`` (1–15) as an RGB image of ``size``."""
    lay = layout(size)
    s = SUPERSAMPLE
    img = Image.new("L", (lay.width * s, lay.height * s), BACKGROUND)
    draw = ImageDraw.Draw(img)

    openness = BLINK_OPENNESS.get(index, 1.0)
    gx, gy = GAZE.get(index, (0, 0))
    cx = lay.width / 2 + gx * lay.max_dx
    cy = lay.center_y + gy * lay.max_dy

    left_x = (cx - lay.spacing / 2) * s
    right_x = (cx + lay.spacing / 2) * s
    y = cy * s
    half_line = lay.line / 2 * s
    draw.rectangle((left_x, y - half_line, right_x, y + half_line), fill=INK)

    rx = lay.eye_diameter / 2 * s
    # A closed eye flattens into a short bar slightly thicker than the line.
    ry = max(lay.eye_diameter / 2 * openness, lay.line * 0.9) * s
    for ex in (left_x, right_x):
        draw.ellipse((ex - rx, y - ry, ex + rx, y + ry), fill=INK)

    return img.resize((lay.width, lay.height), Image.LANCZOS).convert("RGB")


def cache_dir(size: Tuple[int, int]) -> Path:
    base = Path(os.environ.get("HIRO_FACE_CACHE", Path.home() / ".cache" / "hiro-face"))
    return base / f"{size[0]}x{size[1]}" / f"v{VERSION}"


def load_frames(size: Tuple[int, int]) -> Dict[int, Image.Image]:
    """Returns frames 1–15 at ``size``, drawing and caching any that are missing."""
    size = (int(size[0]), int(size[1]))
    folder = cache_dir(size)
    frames: Dict[int, Image.Image] = {}
    for i in range(1, FRAME_COUNT + 1):
        path = folder / f"frame_{i:03}.png"
        try:
            with Image.open(path) as cached:
                if cached.size == size:
                    frames[i] = cached.convert("RGB")
                    continue
        except OSError:
            pass
        frames[i] = draw_frame(i, size)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            frames[i].save(path)
        except OSError:
            pass  # A read-only home only costs a redraw next time.
    return frames
