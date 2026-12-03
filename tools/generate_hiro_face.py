#!/usr/bin/env python3
"""Write Hiro's face frames as PNGs (previews and the renderer's fallback).

On the robot, ``Face`` draws Hiro's face at the screen's exact size with
``gigi.expression.hiro_face``, so these files are only used if that fails.
They are also an easy way to preview a design change.

The script writes the full frames as ``Assets/face/hiro face.NNN.png``, plus
the per-part slices in ``Assets/face/hiro/<Part>/``, cropped exactly as
``Face.initialize_character`` does.

Usage::

    python tools/generate_hiro_face.py              # 1280x720
    python tools/generate_hiro_face.py 1920x480     # preview another screen
                                                    # (writes to scratch dir)
"""

from __future__ import annotations

import importlib.util
import math
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, relative: str):
    # Load by path: importing the gigi.expression package would pull in
    # OpenCV and pygame, which this script does not need.
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses look their module up here
    sys.path.insert(0, str(REPO_ROOT / "src"))
    spec.loader.exec_module(module)
    return module


hiro_face = _load("hiro_face", "src/gigi/expression/hiro_face.py")
face_definitions = _load("face_definitions", "src/gigi/expression/face_definitions.py")


def main() -> None:
    size = (1280, 720)
    preview_only = len(sys.argv) > 1
    if preview_only:
        w, h = sys.argv[1].lower().split("x")
        size = (int(w), int(h))

    character = face_definitions.CHARACTERS["hiro"]
    if preview_only:
        out = Path(tempfile.mkdtemp(prefix=f"hiro-face-{size[0]}x{size[1]}-"))
        for i in range(1, hiro_face.FRAME_COUNT + 1):
            hiro_face.draw_frame(i, size).save(out / f"hiro face.{i:03}.png")
        print(f"Wrote preview frames to {out}")
        return

    face_dir = face_definitions.FACE_IMAGE_DIR
    base = face_dir / character["base_image_name"]
    frames = {i: hiro_face.draw_frame(i, size) for i in range(1, hiro_face.FRAME_COUNT + 1)}
    for i, frame in frames.items():
        frame.save(f"{base}{i:03}.png")

    width, height = size
    for part, sequences in character["part_sequence"].items():
        top, bottom = character["part_slices"][part]
        part_dir = face_dir / character["name"] / part
        part_dir.mkdir(parents=True, exist_ok=True)
        for name, indices in sequences:
            for i in indices:
                crop = frames[i].crop(
                    (0, math.floor(height * top), width, math.floor(height * bottom))
                )
                crop.save(part_dir / f"{name}_slice_{i}.png")

    print(f"Wrote {len(frames)} frames to {face_dir} and slices to {face_dir / character['name']}")


if __name__ == "__main__":
    main()
