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


class FakeGpio:
    available = True

    def __init__(self, busy=False):
        self.busy = busy
        self.values = {}
        self.held = False

    def acquire(self, by_chip):
        if self.busy:
            raise OSError("Device or resource busy")
        self.held = True

    def set(self, chip, line, on):
        self.values[(chip, line)] = on

    def release(self):
        self.held = False
        self.values = {k: False for k in self.values}
        self.releases = getattr(self, "releases", 0) + 1


class FakeLineRequest:
    def __init__(self, lines, log):
        self.values = {line: 0 for line in lines}
        self.log = log

    def set_value(self, line, value):
        self.values[line] = value

    def release(self):
        self.log.append(dict(self.values))


class GpiodV2Tests(unittest.TestCase):
    """_Gpio with a stand-in for the libgpiod 2 Python module."""

    def test_release_drives_lines_low_first(self):
        # The kernel keeps a released line at its last level: a lit LED that
        # was released without going low first stayed on.
        import types
        from unittest import mock

        released = []
        line_mod = types.SimpleNamespace(
            Direction=types.SimpleNamespace(OUTPUT="out"),
            Value=types.SimpleNamespace(ACTIVE=1, INACTIVE=0),
        )
        fake = types.SimpleNamespace(
            line=line_mod,
            LineSettings=lambda **kw: kw,
            request_lines=lambda path, consumer, config: FakeLineRequest(next(iter(config)), released),
        )
        with mock.patch.dict(sys.modules, {"gpiod": fake, "gpiod.line": line_mod}):
            from gigi.firstaid import leds

            gpio = leds._Gpio()
            gpio.acquire({"gpiochip4": [5, 6, 7]})
            gpio.set("gpiochip4", 5, True)
            gpio.release()
        self.assertEqual(released, [{5: 0, 6: 0, 7: 0}])
        self.assertEqual(gpio.requests, {})


class BinLedTests(unittest.TestCase):
    def setUp(self):
        from gigi.firstaid import leds
        self.leds_module = leds
        self.gpio = FakeGpio()
        self.leds = leds.BinLeds(pins=dict(leds.DEFAULT_LED_PINS), gpio=self.gpio)

    def test_pin_map(self):
        m = self.leds_module
        self.assertEqual(m.rockchip_line("GPIO4_A7"), ("gpiochip4", 7))
        self.assertEqual(m.rockchip_line("GPIO1_B0"), ("gpiochip1", 8))
        self.assertEqual(m.rockchip_line("GPIO4_B2"), ("gpiochip4", 10))  # same rule as verify_dc_motor.py
        pins = {b: p.pin for b, p in m.DEFAULT_LED_PINS.items()}
        self.assertEqual(pins, {"left_1": 29, "left_2": 31, "left_3": 22, "right_1": 35, "right_2": 37, "right_3": 40})
        # Plain GPIO only: never the I2C (3, 5, 27, 28), UART, SPI, PWM or CAN pins.
        used = set(pins.values()) | {p.pin for p in m.SPARE_PINS}
        self.assertEqual(used, {12, 15, 22, 29, 31, 35, 37, 40})
        self.assertEqual(len({(p.chip, p.line) for p in m.DEFAULT_LED_PINS.values()}), 6)

    def test_light_by_supply_and_off(self):
        self.assertIsNone(self.leds.light("gauze"))
        self.assertIsNone(self.leds.light("gloves"))
        self.assertTrue(self.gpio.values[("gpiochip1", 6)])
        self.assertTrue(self.gpio.values[("gpiochip4", 5)])
        self.assertFalse(self.gpio.values[("gpiochip1", 4)])
        self.leds.off()
        self.assertFalse(self.gpio.held)
        self.assertIn("Unknown", self.leds.light("lasers"))

    def test_exclusive_and_linger(self):
        self.leds.light("wipes")
        self.leds.light("ice packs", exclusive=True)
        self.assertEqual(self.leds.lit, {"right_2"})
        self.leds.off_after(0.05)
        time.sleep(0.2)
        self.assertEqual(self.leds.lit, set())
        self.assertFalse(self.gpio.held)

    def test_parks_all_lines_low_at_start(self):
        # An unused pin may be pulled up at boot, enough to make its LED glow.
        gpio = FakeGpio()
        self.leds_module.BinLeds(gpio=gpio)
        self.assertEqual(len(gpio.values), 6)
        self.assertFalse(any(gpio.values.values()))
        self.assertFalse(gpio.held)
        self.leds_module.BinLeds(gpio=FakeGpio(busy=True))  # another process has them: no error

    def test_show_lights_exactly_those(self):
        self.leds.light("gauze")
        self.leds.show(["wipes", "bandages"])
        self.assertEqual(self.leds.lit, {"left_1", "left_3"})
        self.assertTrue(self.gpio.values[("gpiochip1", 4)])
        self.assertFalse(self.gpio.values[("gpiochip1", 6)])
        releases = self.gpio.releases
        self.leds.show([])
        self.assertEqual(self.leds.lit, set())
        self.assertFalse(self.gpio.held)
        self.leds.show([])  # nothing to do: lines are not touched again
        self.assertEqual(self.gpio.releases, releases + 1)
        self.leds.show(["lasers"])
        self.assertEqual(self.leds.lit, set())

    def test_swap_and_reset(self):
        m = self.leds_module
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "hiroBinLeds.json"
            pins = m.swap_bins("wipes", "bandages", path)
            self.assertEqual(pins["left_1"].pin, 22)
            self.assertEqual(pins["left_3"].pin, 29)
            reloaded = m.load_led_pins(path)
            self.assertEqual(reloaded, pins)
            self.assertEqual(set(json.loads(path.read_text())), {"left_1", "left_3"})
            # Swapping back needs no file at all.
            m.swap_bins("left_1", "left_3", path)
            self.assertFalse(path.exists())
            m.swap_bins("burn-cream", "ice-packs", path)
            self.assertEqual(m.load_led_pins(path)["right_1"].pin, 37)
            m.reset_led_pins(path)
            self.assertEqual(m.load_led_pins(path), m.DEFAULT_LED_PINS)
            with self.assertRaises(ValueError):
                m.swap_bins("wipes", "lasers", path)
            with self.assertRaises(ValueError):
                m.swap_bins("wipes", "left_1", path)

    def test_busy_lines_report_an_error(self):
        leds = self.leds_module.BinLeds(gpio=FakeGpio(busy=True))
        self.assertIn("busy", leds.light("gauze"))

    def test_overrides_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "hiroBinLeds.json"
            path.write_text(json.dumps({
                "left_2": {"chip": "gpiochip1", "line": 7, "pin": 12, "gpio": "GPIO1_A7"},
                "right_1": {"chip": "/dev/evil", "line": 1},
                "nope": {"chip": "gpiochip1", "line": 1},
            }))
            pins = self.leds_module.load_led_pins(path)
        self.assertEqual(pins["left_2"].pin, 12)
        self.assertEqual(pins["right_1"].pin, 35)  # bad override ignored
        table = self.leds_module.led_table(pins)
        self.assertEqual(table["left_2"]["supply"], "gauze")
