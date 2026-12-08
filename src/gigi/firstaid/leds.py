"""
One LED per supply bin, driven straight from the Orange Pi 5 Pro's 40-pin header.

Hiro lights a bin's LED while it points at it (Design A: "Point + Light"), and
the lit bins stay on for a little while after the conversation so the person
can still find them.

Pin choice: the eight header pins that are plain GPIO (no I2C, UART, SPI,
PWM or CAN function; per Orange Pi's wiringOP pin table for the 5 Pro). The
robot's left bins use the GPIO1 bank and the right bins the GPIO4 bank, and
pins 12 and 15 are left spare.

=======  ==========  ===========  ========  ==============  =============
Bin      Supply      Header pin   GPIO      Linux chip      Linux line
=======  ==========  ===========  ========  ==============  =============
left_1   wipes       29           GPIO1_A4  gpiochip1       4  (GPIO 36)
left_2   gauze       31           GPIO1_A6  gpiochip1       6  (GPIO 38)
left_3   bandages    22           GPIO1_B0  gpiochip1       8  (GPIO 40)
right_1  burn cream  35           GPIO4_A7  gpiochip4       7  (GPIO 135)
right_2  ice packs   37           GPIO4_A6  gpiochip4       6  (GPIO 134)
right_3  gloves      40           GPIO4_A5  gpiochip4       5  (GPIO 133)
=======  ==========  ===========  ========  ==============  =============

Rockchip numbering: GPIO<bank>_<group><n> is line group*8 + n on gpiochip<bank>
(A=0, B=1, C=2, D=3); the global number is bank*32 + that line.

Wiring per LED: header pin -> 330 ohm resistor -> LED anode (long leg);
LED cathode (short leg) -> any GND pin (6, 9, 14, 20, 25, 30, 34, 39).
The pins are 3.3 V; at 330 ohm a red LED draws about 4 mA.

A different wiring can be set without editing code in the robot-local,
gitignored ``hiroBinLeds.json``::

    {"left_1": {"chip": "gpiochip1", "line": 4, "pin": 29}, ...}

The ``swap`` command writes it for you when two bins' LEDs are wired to each
other's pins (``swap wipes bandages``); ``reset`` goes back to the table above.

Lines are requested only while an LED is lit and released when all are off,
so the daemon (bin calibration in the portal) and the first-aid activity can
both use them, one at a time. A released line keeps its last level, so every
line is driven low before it is released, and ``BinLeds`` drives them all low
once at start: an unused pin floats or is pulled up at boot, and a pull-up is
enough to make an LED glow. Without libgpiod (on a laptop) it only logs.

    python -m gigi.firstaid.leds test           # light each bin's LED in turn
    python -m gigi.firstaid.leds on gauze       # light one (Ctrl+C to stop)
    python -m gigi.firstaid.leds off            # drive all six low
    python -m gigi.firstaid.leds swap wipes bandages   # LEDs wired the other way round
    python -m gigi.firstaid.leds reset          # back to the default pins
"""

from __future__ import annotations

import json
import logging
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, Optional

from gigi.core.config import PROJECT_ROOT
from gigi.firstaid.bins import BIN_IDS, DEFAULT_SUPPLIES, find_bin

logger = logging.getLogger(__name__)

LED_CONFIG_FILE = PROJECT_ROOT / "hiroBinLeds.json"
LINGER_SECONDS = 20.0  # lit bins stay on this long after a conversation


@dataclass(frozen=True)
class LedPin:
    pin: int  # physical header pin
    gpio: str  # Rockchip name, e.g. GPIO1_A4
    chip: str  # gpiochip device name
    line: int  # line offset on that chip

    def as_dict(self) -> dict:
        return {"pin": self.pin, "gpio": self.gpio, "chip": self.chip, "line": self.line}


def rockchip_line(gpio: str) -> tuple:
    """"GPIO4_A7" -> ("gpiochip4", 7)."""
    bank, rest = gpio.upper().replace("GPIO", "").split("_")
    group = "ABCD".index(rest[0])
    return f"gpiochip{int(bank)}", group * 8 + int(rest[1:])


def _pin(pin: int, gpio: str) -> LedPin:
    chip, line = rockchip_line(gpio)
    return LedPin(pin, gpio, chip, line)


DEFAULT_LED_PINS: Dict[str, LedPin] = {
    "left_1": _pin(29, "GPIO1_A4"),  # wipes
    "left_2": _pin(31, "GPIO1_A6"),  # gauze
    "left_3": _pin(22, "GPIO1_B0"),  # bandages
    "right_1": _pin(35, "GPIO4_A7"),  # burn cream
    "right_2": _pin(37, "GPIO4_A6"),  # ice packs
    "right_3": _pin(40, "GPIO4_A5"),  # gloves
}
SPARE_PINS = (_pin(12, "GPIO1_A7"), _pin(15, "GPIO1_B6"))


def load_led_pins(path: Optional[Path] = None) -> Dict[str, LedPin]:
    """The bin -> LED pin map, with any overrides from hiroBinLeds.json."""
    path = Path(path) if path is not None else LED_CONFIG_FILE
    pins = dict(DEFAULT_LED_PINS)
    try:
        with open(path, "r", encoding="utf-8") as f:
            stored = json.load(f)
    except (OSError, ValueError):
        return pins
    if not isinstance(stored, dict):
        return pins
    for bin_id, entry in stored.items():
        if bin_id not in BIN_IDS or not isinstance(entry, dict):
            continue
        try:
            chip = str(entry["chip"])
            line = int(entry["line"])
            if not chip.startswith("gpiochip") or not 0 <= line < 32:
                raise ValueError(f"bad chip/line {chip}/{line}")
            pins[bin_id] = LedPin(int(entry.get("pin", 0)), str(entry.get("gpio", "")), chip, line)
        except (KeyError, TypeError, ValueError) as e:
            logger.warning(f"Ignoring LED override for {bin_id}: {e}")
    return pins


def _resolve_bin(name: str) -> str:
    bin_id = name if name in BIN_IDS else find_bin(name)
    if bin_id is None:
        raise ValueError(f"Unknown bin or supply '{name}'. Use one of: {', '.join(BIN_IDS)}, or a supply name.")
    return bin_id


def save_led_pins(pins: Dict[str, LedPin], path: Optional[Path] = None) -> None:
    """Stores the bins whose pin differs from the default; no differences removes the file."""
    from gigi.firstaid.care import _write_atomic  # keeps files owned by the checkout's user

    path = Path(path) if path is not None else LED_CONFIG_FILE
    overrides = {b: pins[b].as_dict() for b in BIN_IDS if pins[b] != DEFAULT_LED_PINS[b]}
    if not overrides:
        path.unlink(missing_ok=True)
        return
    _write_atomic(path, json.dumps(overrides, indent=2))


def swap_bins(a: str, b: str, path: Optional[Path] = None) -> Dict[str, LedPin]:
    """Swaps two bins' LED pins (by bin id or supply name), saves and returns the map."""
    a_id, b_id = _resolve_bin(a), _resolve_bin(b)
    if a_id == b_id:
        raise ValueError("Pick two different bins.")
    pins = load_led_pins(path)
    pins[a_id], pins[b_id] = pins[b_id], pins[a_id]
    save_led_pins(pins, path)
    return pins


def reset_led_pins(path: Optional[Path] = None) -> Dict[str, LedPin]:
    """Back to DEFAULT_LED_PINS."""
    save_led_pins(dict(DEFAULT_LED_PINS), path)
    return dict(DEFAULT_LED_PINS)


def led_table(pins: Optional[Dict[str, LedPin]] = None) -> Dict[str, dict]:
    """For the portal: bin -> {pin, gpio, chip, line, supply}."""
    pins = pins or load_led_pins()
    return {b: {**pins[b].as_dict(), "supply": DEFAULT_SUPPLIES[b]} for b in BIN_IDS}


class _Gpio:
    """Holds requested output lines through libgpiod (v2 API, with a v1 fallback)."""

    def __init__(self) -> None:
        try:
            import gpiod  # noqa: F401

            self.gpiod = gpiod
        except ImportError:
            self.gpiod = None
        self.requests: Dict[str, object] = {}  # chip -> request (v2) or list of lines (v1)
        self.lines: Dict[str, list] = {}  # chip -> requested line offsets

    @property
    def available(self) -> bool:
        return self.gpiod is not None and sys.platform.startswith("linux")

    def acquire(self, by_chip: Dict[str, Iterable[int]]) -> None:
        gpiod = self.gpiod
        for chip, lines in by_chip.items():
            if chip in self.requests:
                continue
            lines = sorted(set(lines))
            if hasattr(gpiod, "request_lines"):  # libgpiod 2.x
                from gpiod.line import Direction, Value

                self.requests[chip] = gpiod.request_lines(
                    f"/dev/{chip}",
                    consumer="hiro-bin-leds",
                    config={tuple(lines): gpiod.LineSettings(direction=Direction.OUTPUT, output_value=Value.INACTIVE)},
                )
            else:  # libgpiod 1.x
                c = gpiod.Chip(chip)
                bulk = [c.get_line(n) for n in lines]
                for line in bulk:
                    line.request(consumer="hiro-bin-leds", type=gpiod.LINE_REQ_DIR_OUT, default_val=0)
                self.requests[chip] = bulk
            self.lines[chip] = lines

    def set(self, chip: str, line: int, on: bool) -> None:
        req = self.requests[chip]
        if isinstance(req, list):
            next(x for x in req if x.offset() == line).set_value(1 if on else 0)
        else:
            from gpiod.line import Value

            req.set_value(line, Value.ACTIVE if on else Value.INACTIVE)

    def release(self) -> None:
        """Drives every held line low, then releases it.

        The kernel leaves a released line at its last level, so releasing a lit
        line would leave its LED on.
        """
        for chip, req in self.requests.items():
            try:
                if isinstance(req, list):
                    for line in req:
                        line.set_value(0)
                        line.release()
                else:
                    from gpiod.line import Value

                    for line in self.lines.get(chip, ()):
                        req.set_value(line, Value.INACTIVE)
                    req.release()
            except Exception as e:
                logger.warning(f"Releasing LED lines failed: {e}")
        self.requests = {}
        self.lines = {}


class BinLeds:
    """Lights supply-bin LEDs. Thread-safe; never raises into the caller."""

    def __init__(self, pins: Optional[Dict[str, LedPin]] = None, gpio: Optional[_Gpio] = None) -> None:
        self.pins = pins or load_led_pins()
        self.gpio = gpio or _Gpio()
        self.lit: set = set()
        self.lock = threading.Lock()
        self._timer: Optional[threading.Timer] = None
        if not self.gpio.available:
            logger.info("libgpiod unavailable: bin LEDs are simulated")
        else:
            self.park()

    def _by_chip(self) -> Dict[str, list]:
        by_chip: Dict[str, list] = {}
        for p in self.pins.values():
            by_chip.setdefault(p.chip, []).append(p.line)
        return by_chip

    def park(self) -> Optional[str]:
        """Drives all six lines low and releases them, so no LED glows at rest.

        Skipped while another process has them (it is lighting a bin).
        """
        if not self.gpio.available:
            return None
        with self.lock:
            if self.lit:
                return None
            try:
                self.gpio.acquire(self._by_chip())
                for p in self.pins.values():
                    self.gpio.set(p.chip, p.line, False)
                return None
            except Exception as e:
                logger.info(f"Bin LEDs not parked: {e}")
                return f"Bin LEDs unavailable: {e}"
            finally:
                self.gpio.release()

    def _apply(self) -> Optional[str]:
        """Sets every LED to match ``self.lit``. Returns an error message, if any."""
        if not self.gpio.available:
            print(f"[BinLeds] (simulated) lit: {sorted(self.lit) or 'none'}")
            return None
        try:
            if not self.lit:
                self.gpio.release()
                return None
            self.gpio.acquire(self._by_chip())
            for bin_id, p in self.pins.items():
                self.gpio.set(p.chip, p.line, bin_id in self.lit)
            return None
        except Exception as e:  # busy (another process holds them), no permission...
            self.gpio.release()
            message = f"Bin LEDs unavailable: {e}"
            logger.warning(message)
            return message

    def _cancel_timer(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def light(self, bin_or_supply: str, exclusive: bool = False) -> Optional[str]:
        """Turns on a bin's LED (by bin id or supply name). Returns an error message or None."""
        bin_id = find_bin(bin_or_supply) if bin_or_supply not in self.pins else bin_or_supply
        if bin_id is None:
            return f"Unknown bin or supply '{bin_or_supply}'"
        with self.lock:
            self._cancel_timer()
            if exclusive:
                self.lit = set()
            self.lit.add(bin_id)
            return self._apply()

    def show(self, supplies: Iterable[str]) -> Optional[str]:
        """Lights exactly these bins (by supply name or bin id); none turns all off."""
        wanted = set()
        for name in supplies:
            bin_id = name if name in self.pins else find_bin(name)
            if bin_id is not None:
                wanted.add(bin_id)
        with self.lock:
            self._cancel_timer()
            if wanted == self.lit:  # already showing these (or nothing lit and nothing held)
                return None
            self.lit = wanted
            return self._apply()

    def off(self, bin_or_supply: Optional[str] = None) -> Optional[str]:
        """Turns one LED off, or all of them."""
        with self.lock:
            self._cancel_timer()
            if bin_or_supply is None:
                self.lit = set()
            else:
                self.lit.discard(find_bin(bin_or_supply) if bin_or_supply not in self.pins else bin_or_supply)
            return self._apply()

    def off_after(self, seconds: float = LINGER_SECONDS) -> None:
        """Leaves the lit LEDs on for ``seconds``, then turns them all off."""
        with self.lock:
            self._cancel_timer()
            if not self.lit:
                return
            self._timer = threading.Timer(seconds, self.off)
            self._timer.daemon = True
            self._timer.start()

    def blink(self, bin_or_supply: str, times: int = 3, period: float = 0.5) -> Optional[str]:
        """Blinks one LED (a wiring check), then leaves it off."""
        error = None
        for _ in range(max(1, times)):
            error = self.light(bin_or_supply, exclusive=True)
            if error:
                break
            time.sleep(period / 2)
            self.off()
            time.sleep(period / 2)
        return error

    def test_all(self, seconds_each: float = 1.0) -> Optional[str]:
        """Lights each bin in order: left_1 ... right_3."""
        for bin_id in BIN_IDS:
            p = self.pins[bin_id]
            print(f"[BinLeds] {bin_id} ({DEFAULT_SUPPLIES[bin_id]}): header pin {p.pin}, {p.gpio}, {p.chip} line {p.line}")
            error = self.light(bin_id, exclusive=True)
            if error:
                return error
            time.sleep(seconds_each)
        return self.off()

    def close(self) -> None:
        self.off()


def main(argv: Optional[list] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Hiro's supply-bin LEDs")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("table", help="print the bin -> pin map")
    sub.add_parser("test", help="light each bin's LED in turn")
    on = sub.add_parser("on", help="light one bin until Ctrl+C")
    on.add_argument("bin", help="bin id (left_2) or supply (gauze)")
    sub.add_parser("off", help="turn all off")
    swap = sub.add_parser("swap", help="swap two bins' LED pins (e.g. swap wipes bandages; burn-cream, ice-packs)")
    swap.add_argument("first")
    swap.add_argument("second")
    sub.add_parser("reset", help="go back to the default pins")
    args = parser.parse_args(argv)

    def print_table() -> None:
        for bin_id, row in led_table().items():
            print(f"{bin_id:8} {row['supply']:11} pin {row['pin']:>2}  {row['gpio']:9} {row['chip']} line {row['line']}")

    if args.cmd == "table":
        print_table()
        return 0
    if args.cmd in ("swap", "reset"):
        try:
            swap_bins(args.first, args.second) if args.cmd == "swap" else reset_led_pins()
        except (ValueError, OSError) as e:
            print(e)
            return 1
        print_table()
        print("Saved. Restart Hiro to use it: sudo systemctl restart gigi-bluetooth")
        return 0
    leds = BinLeds()
    if args.cmd == "test":
        error = leds.test_all()
    elif args.cmd == "off":
        error = leds.off()  # BinLeds() already drove all six low
    else:
        error = leds.light(args.bin)
        if not error:
            print("Lit. Ctrl+C to turn off.")
            try:
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                pass
            error = leds.off()
    if error:
        print(error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
