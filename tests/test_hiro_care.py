"""Tests for Hiro's care mode plumbing (gigi.firstaid.care), the Baymax voice
filter and the face holder's resting face. None of them need robot hardware."""

import importlib.util
import io
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = str(PROJECT_ROOT / "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from gigi.firstaid import care  # noqa: E402


def load_by_path(name, relative):
    """Loads a module without importing gigi.expression (which pulls in speech)."""
    spec = importlib.util.spec_from_file_location(name, PROJECT_ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "hiroSettings.json"

    def tearDown(self):
        self.dir.cleanup()

    def test_defaults_boot_into_first_aid(self):
        settings = care.load_settings(self.path)
        self.assertEqual(settings["home_mode"], "first_aid")
        self.assertTrue(settings["confirm_steps"])
        self.assertEqual(settings["voice"], "baymax")

    def test_save_and_reload(self):
        care.save_settings({"confirm_steps": False, "voice": "classic", "wait_minutes": 5}, self.path)
        settings = care.load_settings(self.path)
        self.assertFalse(settings["confirm_steps"])
        self.assertEqual(settings["voice"], "classic")
        self.assertEqual(settings["wait_minutes"], 5)
        self.assertEqual(settings["home_mode"], "first_aid")  # untouched

    def test_rejects_bad_values_and_drops_unknown_keys(self):
        with self.assertRaises(ValueError):
            care.sanitize_settings({"confirm_steps": "yes"})
        with self.assertRaises(ValueError):
            care.sanitize_settings({"home_mode": "party"})
        self.assertEqual(care.sanitize_settings({"rm -rf": 1}), {})
        self.assertEqual(care.sanitize_settings({"wait_minutes": 999})["wait_minutes"], 30)

    def test_corrupt_file_gives_defaults(self):
        self.path.write_text("{not json")
        self.assertEqual(care.load_settings(self.path)["home_mode"], "first_aid")

    def test_stock_merges_per_supply(self):
        care.save_settings({"stock": {"gauze": {"count": 10, "since": 100.0}}}, self.path)
        care.save_settings({"stock": {"wipes": {"count": 4, "since": 200.0}, "lasers": {"count": 1}}}, self.path)
        stock = care.load_settings(self.path)["stock"]
        self.assertEqual(set(stock), {"gauze", "wipes"})


class CareLogTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "data" / "log.jsonl"

    def tearDown(self):
        self.dir.cleanup()

    def record(self, started, supplies):
        return {"started": started, "injuries": [{"injury": "cut", "supplies": supplies}], "steps": []}

    def test_append_read_clear(self):
        care.append_record(self.record(1.0, ["wipes"]), self.path)
        care.append_record(self.record(2.0, ["gauze"]), self.path)
        with open(self.path, "a") as f:
            f.write("garbage\n")
        records = care.read_records(path=self.path)
        self.assertEqual([r["started"] for r in records], [1.0, 2.0])
        self.assertEqual(len(care.read_records(limit=1, path=self.path)), 0)  # newest line is garbage
        care.clear_records(self.path)
        self.assertEqual(care.read_records(path=self.path), [])
        care.clear_records(self.path)  # clearing twice is fine

    def test_stock_report(self):
        records = [
            self.record(50.0, ["wipes", "bandages"]),
            self.record(150.0, ["wipes", "bandages"]),
            self.record(160.0, ["wipes"]),
        ]
        settings = dict(care.DEFAULT_SETTINGS, stock={"wipes": {"count": 4, "since": 100.0}}, low_stock_at=2)
        report = care.stock_report(settings, records)
        self.assertEqual(report["wipes"], {"count": 4, "used": 2, "left": 2, "low": True})
        self.assertIsNone(report["bandages"]["left"])
        self.assertEqual(report["bandages"]["used"], 2)


class ProtocolTests(unittest.TestCase):
    def test_event_round_trip(self):
        out = io.StringIO()
        care.emit_event("step", stream=out, number=1, total=3, text="Rinse it.")
        line = out.getvalue().rstrip("\n")
        event = care.parse_event_line(line)
        self.assertEqual(event["kind"], "step")
        self.assertEqual(event["number"], 1)

    def test_ordinary_lines_are_not_events(self):
        for line in ("[Hiro] Says: hello", "@@HIRO not json", '@@HIRO {"no": "kind"}', ""):
            self.assertIsNone(care.parse_event_line(line))

    def test_inbox_dispatch(self):
        got = []
        inbox = care.Inbox({"say": got.append})
        inbox.dispatch('{"type": "say", "text": "Help is coming."}\n')
        inbox.dispatch('{"type": "unknown"}\n')
        inbox.dispatch("not json\n")
        self.assertEqual(got, [{"type": "say", "text": "Help is coming."}])

    def test_inbox_reads_a_stream(self):
        got = []
        inbox = care.Inbox({"heard": got.append}, stream=io.StringIO('{"type": "heard", "text": "I cut my finger"}\n'))
        self.assertTrue(inbox.start())
        inbox.thread.join(timeout=2)
        self.assertEqual(got[0]["text"], "I cut my finger")


class VoiceFilterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import numpy  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("numpy unavailable")
        cls.voice = load_by_path("hiro_voice_under_test", "src/gigi/expression/hiro_voice.py")

    def test_soften_cuts_highs_keeps_lows(self):
        import numpy as np

        sr = 22050
        t = np.arange(sr) / sr
        low = np.sin(2 * np.pi * 200 * t).astype(np.float32) * 0.5
        high = np.sin(2 * np.pi * 9000 * t).astype(np.float32) * 0.5
        out_low = self.voice.soften(low, sr, 5500)
        out_high = self.voice.soften(high, sr, 5500)
        self.assertEqual(out_low.shape, low.shape)
        self.assertGreater(np.abs(out_low).max(), 0.45)
        self.assertLess(np.abs(out_high).max(), 0.35)

    def test_missing_model_falls_back(self):
        self.assertIsNone(self.voice.load_voice("en_US-nobody-medium"))


class FaceHolderTests(unittest.TestCase):
    def test_resting_face_matches_screen(self):
        try:
            import numpy  # noqa: F401
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("numpy/Pillow unavailable")
        holder = load_by_path("face_holder_under_test", "src/gigi/expression/face_holder.py")
        with tempfile.TemporaryDirectory() as cache:
            import os
            os.environ["HIRO_FACE_CACHE"] = cache
            try:
                image = holder.resting_face((320, 120))
            finally:
                del os.environ["HIRO_FACE_CACHE"]
        self.assertEqual(image.shape, (120, 320, 3))
        self.assertEqual(int(image[0, 0, 0]), 255)  # white background
        self.assertLess(int(image[60, 160 - 60, 0]), 60)  # the line between the eyes


if __name__ == "__main__":
    unittest.main()
