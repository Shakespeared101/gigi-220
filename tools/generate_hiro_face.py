#!/usr/bin/env python3
"""Generate the sprite frames for Hiro's minimal face.

Hiro's face is a plain white screen with two solid black eyes joined by a thin
horizontal line (inspired by the gentle healthcare-robot look). There is no
nose or mouth, so the Nose and Mouth regions are blank in every frame.

The frames reuse fuzzy's numbering so the shared ``BASIC_SEQUENCES`` lookup
and the viseme player work unchanged:

* 1–7: blink (1 open, 4 closed, 7 open again)
* 8, 9: smile (mouth only; blank for Hiro)
* 10, 11: look_right (the robot's right, which is the viewer's left)
* 12, 13: look_left (the robot's left, which is the viewer's right)
* 14: look_up
* 15: look_down

The script writes the full frames as ``Assets/face/hiro face.NNN.png``, plus
the per-part slices the renderer loads from ``Assets/face/hiro/<Part>/``. It
crops the slices exactly as ``Face.initialize_character(save=True)`` does,
using ``part_slices`` from ``face_definitions``.

Usage::

    python tools/generate_hiro_face.py
"""

from __future__ import annotations

import importlib.util
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

# Load face_definitions by path: importing the gigi.expression package would
# pull in OpenCV and pygame, which this script does not need.
_spec = importlib.util.spec_from_file_location(
    "face_definitions", REPO_ROOT / "src/gigi/expression/face_definitions.py"
)
_face_definitions = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_face_definitions)
CHARACTERS = _face_definitions.CHARACTERS
FACE_IMAGE_DIR = _face_definitions.FACE_IMAGE_DIR

WIDTH, HEIGHT = 1280, 720
SUPERSAMPLE = 4  # Draw large, then downsample for smooth anti-aliased edges.

BACKGROUND = (255, 255, 255)
INK = (17, 17, 17)

EYE_CENTER_Y = 340
EYE_SPACING = 430  # Distance between the two eye centres.
EYE_RADIUS = 72
LINE_THICKNESS = 12

# Eye openness for blink frames 1–7 (1.0 = fully open).
BLINK_OPENNESS = {1: 1.0, 2: 0.65, 3: 0.25, 4: 0.0, 5: 0.25, 6: 0.65, 7: 1.0}

# Whole-face gaze offsets (dx, dy) in pixels. Positive dx moves right on screen.
GAZE_OFFSETS = {
    10: (-55, 0),
    11: (-110, 0),
    12: (55, 0),
    13: (110, 0),
    14: (0, -60),
    15: (0, 60),
}

FRAME_COUNT = 15


def draw_frame(openness: float = 1.0, dx: int = 0, dy: int = 0) -> Image.Image:
    """Draw one full frame of the face and return it at screen resolution."""
    s = SUPERSAMPLE
    img = Image.new("RGB", (WIDTH * s, HEIGHT * s), BACKGROUND)
    draw = ImageDraw.Draw(img)

    cy = (EYE_CENTER_Y + dy) * s
    left_x = (WIDTH / 2 - EYE_SPACING / 2 + dx) * s
    right_x = (WIDTH / 2 + EYE_SPACING / 2 + dx) * s
    half_line = LINE_THICKNESS / 2 * s

    draw.rectangle((left_x, cy - half_line, right_x, cy + half_line), fill=INK)

    rx = EYE_RADIUS * s
    # A closed eye flattens into a short bar slightly thicker than the line.
    ry = max(EYE_RADIUS * openness, LINE_THICKNESS * 0.9) * s
    for cx in (left_x, right_x):
        draw.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=INK)

    return img.resize((WIDTH, HEIGHT), Image.LANCZOS)


def frame_params(index: int) -> tuple[float, int, int]:
    """Return (openness, dx, dy) for a one-based frame index."""
    openness = BLINK_OPENNESS.get(index, 1.0)
    dx, dy = GAZE_OFFSETS.get(index, (0, 0))
    return openness, dx, dy


def main() -> None:
    character = CHARACTERS["hiro"]
    base = FACE_IMAGE_DIR / character["base_image_name"]
    out_dir = FACE_IMAGE_DIR / character["name"]

    frames: dict[int, Image.Image] = {}
    for i in range(1, FRAME_COUNT + 1):
        frames[i] = draw_frame(*frame_params(i))
        frames[i].save(f"{base}{i:03}.png")

    # Same cropping rule as Face.initialize_character(save=True).
    for part, sequences in character["part_sequence"].items():
        top, bottom = character["part_slices"][part]
        part_dir = out_dir / part
        part_dir.mkdir(parents=True, exist_ok=True)
        for name, indices in sequences:
            for i in indices:
                crop = frames[i].crop(
                    (0, math.floor(HEIGHT * top), WIDTH, math.floor(HEIGHT * bottom))
                )
                crop.save(part_dir / f"{name}_slice_{i}.png")

    print(f"Wrote {FRAME_COUNT} frames to {FACE_IMAGE_DIR} and slices to {out_dir}")


if __name__ == "__main__":
    main()
