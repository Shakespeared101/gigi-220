"""
Tests for Hiro's face sprites (the "hiro" character) and the default
character switch. No display needed: only the definitions and PNGs are checked.
"""

import importlib.util
import math
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = str(PROJECT_ROOT / "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from PIL import Image  # noqa: E402

# Load by path so the tests don't need OpenCV/pygame from gigi.expression.
_spec = importlib.util.spec_from_file_location(
    "face_definitions_under_test",
    PROJECT_ROOT / "src/gigi/expression/face_definitions.py",
)
face_definitions = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(face_definitions)

CHARACTERS = face_definitions.CHARACTERS
FACE_IMAGE_DIR = face_definitions.FACE_IMAGE_DIR
HIRO = CHARACTERS["hiro"]


class HiroDefinitionTests(unittest.TestCase):
    def test_matches_fuzzy_sequences(self):
        # BASIC_SEQUENCES is built from fuzzy and used for every character,
        # so hiro must offer the same animation names and frame numbers.
        self.assertEqual(HIRO["part_sequence"], CHARACTERS["fuzzy"]["part_sequence"])

    def test_part_slices_cover_screen_without_gaps(self):
        edges = [HIRO["part_slices"][p] for p in face_definitions.GLOBAL_PARTS]
        self.assertEqual(edges[0][0], 0)
        self.assertEqual(edges[-1][1], 1)
        for (_, bottom), (top, _) in zip(edges, edges[1:]):
            self.assertEqual(bottom, top)


class HiroAssetTests(unittest.TestCase):
    def test_every_referenced_slice_exists(self):
        for part, sequences in HIRO["part_sequence"].items():
            for name, frames in sequences:
                for i in frames:
                    path = FACE_IMAGE_DIR / "hiro" / part / f"{name}_slice_{i}.png"
                    self.assertTrue(path.is_file(), path)

    def test_slices_stack_to_full_frame(self):
        full = Image.open(FACE_IMAGE_DIR / f"{HIRO['base_image_name']}001.png")
        width, height = full.size
        stacked = 0
        for part in face_definitions.GLOBAL_PARTS:
            crop = Image.open(FACE_IMAGE_DIR / "hiro" / part / "idle_slice_1.png")
            self.assertEqual(crop.width, width)
            top, bottom = HIRO["part_slices"][part]
            self.assertEqual(
                crop.height, math.floor(height * bottom) - math.floor(height * top)
            )
            stacked += crop.height
        self.assertEqual(stacked, height)

    def test_eyes_stay_inside_eye_region(self):
        # Gaze and blink must never draw into the Nose/Mouth slices, or the
        # eyes would be cut off when parts from different frames are combined.
        for i in range(1, 16):
            img = Image.open(FACE_IMAGE_DIR / f"{HIRO['base_image_name']}{i:03}.png")
            gray = img.convert("L")
            eye_bottom = math.floor(img.height * HIRO["part_slices"]["Eyes"][1])
            lower = gray.crop((0, eye_bottom, img.width, img.height))
            self.assertGreater(lower.getextrema()[0], 240, f"frame {i}")

    def test_blink_closes_on_frame_four(self):
        def ink_rows(i):
            g = Image.open(FACE_IMAGE_DIR / "hiro" / "Eyes" / f"blink_slice_{i}.png").convert("L")
            return sum(1 for y in range(g.height) if min(g.crop((0, y, g.width, y + 1)).getdata()) < 128)

        self.assertLess(ink_rows(4), ink_rows(1) / 3)
        self.assertEqual(ink_rows(1), ink_rows(7))


class DefaultCharacterTests(unittest.TestCase):
    def _load_config(self):
        spec = importlib.util.spec_from_file_location(
            "config_under_test", PROJECT_ROOT / "src/gigi/core/config.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_default_is_hiro(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GIGI_CHARACTER", None)
            self.assertEqual(self._load_config().DEFAULT_CHARACTER, "hiro")

    def test_env_override(self):
        with mock.patch.dict(os.environ, {"GIGI_CHARACTER": "fuzzy"}):
            self.assertEqual(self._load_config().DEFAULT_CHARACTER, "fuzzy")


if __name__ == "__main__":
    unittest.main()
