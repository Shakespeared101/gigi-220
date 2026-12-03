"""
Tests for how Hiro sounds and what it shows: the "Hiro" -> "Hero"
pronunciation and subtitle line wrapping. The wrapping tests need the
display libraries (OpenCV, pygame) and are skipped where they are missing.
"""

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = str(PROJECT_ROOT / "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

import importlib.util  # noqa: E402

# Load by path: importing the gigi.expression package pulls in the whole
# speech stack, which pronounce.py itself does not need.
_spec = importlib.util.spec_from_file_location(
    "pronounce_under_test", PROJECT_ROOT / "src/gigi/expression/pronounce.py"
)
_pronounce = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_pronounce)
spoken_form = _pronounce.spoken_form

try:
    from gigi.expression.face_display import wrap_text
except Exception as e:  # pragma: no cover - depends on installed display libs
    wrap_text = None
    DISPLAY_ERROR = e


class PronunciationTests(unittest.TestCase):
    def test_hiro_is_said_hero(self):
        self.assertEqual(spoken_form("Hello. I am Hiro Hamada."), "Hello. I am Hero Hamada.")
        self.assertEqual(spoken_form("just say: hiro, help"), "just say: hero, help")
        self.assertEqual(spoken_form("Hiro's bins"), "Hero's bins")

    def test_other_words_untouched(self):
        for text in ("Hiroshima", "Shiro", "", None):
            self.assertEqual(spoken_form(text), text)


@unittest.skipIf(wrap_text is None, "face display module unavailable")
class SubtitleWrapTests(unittest.TestCase):
    @staticmethod
    def measure(line):
        return 10 * len(line)  # 10 px per character

    def test_wraps_to_width(self):
        text = "Step 2. Gently clean around it with a wipe."
        lines = wrap_text(text, self.measure, 200)
        self.assertGreater(len(lines), 1)
        self.assertTrue(all(self.measure(line) <= 200 for line in lines))
        self.assertEqual(" ".join(lines), text)

    def test_keeps_newlines_and_long_words(self):
        self.assertEqual(wrap_text("a\nb", self.measure, 200), ["a", "b"])
        self.assertEqual(wrap_text("supercalifragilistic ok", self.measure, 50), ["supercalifragilistic", "ok"])

    def test_short_text_is_one_line(self):
        self.assertEqual(wrap_text("Take the wipes from this bin.", self.measure, 1000),
                         ["Take the wipes from this bin."])


if __name__ == "__main__":
    unittest.main()
