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

_spec = importlib.util.spec_from_file_location(
    "hiro_face_under_test", PROJECT_ROOT / "src/gigi/expression/hiro_face.py"
)
hiro_face = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = hiro_face  # dataclasses need the module registered
_spec.loader.exec_module(hiro_face)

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


class HiroDrawnFaceTests(unittest.TestCase):
    SIZES = [(1280, 720), (1920, 480), (800, 480), (1024, 600), (480, 800)]

    def test_definition_uses_drawn_face(self):
        self.assertEqual(HIRO.get("procedural"), "hiro")
        self.assertEqual(HIRO["part_slices"], hiro_face.PART_SLICES)

    @staticmethod
    def _ink_box(img):
        return img.convert("L").point(lambda v: 255 if v < 128 else 0).getbbox()

    def test_every_frame_fits_its_region_at_any_size(self):
        eyes_bottom = HIRO["part_slices"]["Eyes"][1]
        for size in self.SIZES:
            for i in range(1, hiro_face.FRAME_COUNT + 1):
                img = hiro_face.draw_frame(i, size)
                self.assertEqual(img.size, size)
                left, top, right, bottom = self._ink_box(img)
                self.assertGreater(left, 0, f"{size} frame {i}")
                self.assertLess(right, size[0], f"{size} frame {i}")
                self.assertGreater(top, 0, f"{size} frame {i}")
                self.assertLessEqual(bottom, math.floor(size[1] * eyes_bottom), f"{size} frame {i}")

    def test_eyes_are_round_and_face_is_big(self):
        for size in self.SIZES:
            img = hiro_face.draw_frame(1, size).convert("L")
            lay = hiro_face.layout(size)
            # Crop at the left eye's right edge so the line isn't measured.
            eye_right = int(size[0] / 2 - lay.spacing / 2 + lay.eye_diameter / 2) + 1
            eye = img.crop((0, 0, eye_right, size[1]))
            left, top, right, bottom = self._ink_box(eye)
            self.assertAlmostEqual(right - left, bottom - top, delta=3, msg=str(size))
            face_left, _, face_right, _ = self._ink_box(img)
            if size[0] >= size[1]:
                self.assertGreaterEqual((face_right - face_left) / size[0], 0.5, str(size))

    def test_frames_are_cached_per_size(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"HIRO_FACE_CACHE": tmp}):
            first = hiro_face.load_frames((320, 180))
            self.assertEqual(sorted(first), list(range(1, hiro_face.FRAME_COUNT + 1)))
            self.assertTrue((Path(tmp) / "320x180" / f"v{hiro_face.VERSION}" / "frame_001.png").is_file())
            with mock.patch.object(hiro_face, "draw_frame", side_effect=AssertionError("redrawn")):
                again = hiro_face.load_frames((320, 180))
            self.assertEqual(list(again[4].getdata()), list(first[4].getdata()))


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
