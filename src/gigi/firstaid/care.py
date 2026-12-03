"""
Hiro's care mode plumbing: settings, the care log, supply stock, and the line
protocol between the daemon and the running first-aid activity.

Files (robot-local, gitignored; they never leave the robot except through the
portal, and they hold no audio, names or faces):

- ``hiroSettings.json``: behaviour settings the portal can change.
- ``data/hiro_care_log.jsonl``: one JSON record per interaction (what injury,
  which supplies, how each step went, pain score, satisfaction, timing).

Protocol (the activity is a subprocess of the daemon):

- Activity -> daemon: stdout lines ``@@HIRO {"kind": ..., ...}``. The daemon
  forwards each as ``{"status": "hiro_event", ...}`` to the portal.
- Daemon -> activity: JSON lines on the activity's stdin, such as
  ``{"type": "say", "text": ...}`` (staff speaks through Hiro),
  ``{"type": "heard", "text": ...}`` (typed input, as if spoken),
  ``{"type": "cancel"}``, ``{"type": "pause"}``, ``{"type": "resume"}`` and
  ``{"type": "settings", "settings": {...}}``.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from gigi.core.config import DATA_DIR, PROJECT_ROOT

SETTINGS_FILE = PROJECT_ROOT / "hiroSettings.json"
CARE_LOG_FILE = DATA_DIR / "hiro_care_log.jsonl"
EVENT_PREFIX = "@@HIRO "

# The activity that runs when nothing else is ("home mode"), and the
# activities that read commands from their stdin.
FIRST_AID_SCRIPT = "hiro_first_aid.py"
CONTROLLABLE_SCRIPTS = (FIRST_AID_SCRIPT,)

SUPPLIES = ("wipes", "gauze", "bandages", "burn cream", "ice packs", "gloves")

DEFAULT_SETTINGS: Dict[str, Any] = {
    # "first_aid": boot into Hiro First Aid; "alive": the original idle mode.
    "home_mode": "first_aid",
    # Ask "Have you done that?" after each care step.
    "confirm_steps": True,
    # Longest quiet wait after "not yet" for an untimed step, in minutes.
    "wait_minutes": 3,
    # "baymax": slow, soft, even voice with pauses; "classic": the old voice.
    "voice": "baymax",
    # Spoken introduction when care mode starts.
    "intro": True,
    # Ask the on-robot language model to label injuries the rules missed.
    "use_llm": True,
    # Show what Hiro says as subtitles on its screen.
    "subtitles": True,
    # Supply stock: {"wipes": {"count": 20, "since": <unix time>}}. The count
    # is what was put in the bin at "since"; uses after it are subtracted.
    "stock": {},
    "low_stock_at": 3,
}

_BOOL_KEYS = ("confirm_steps", "intro", "use_llm", "subtitles")


# --- Settings -------------------------------------------------------------

def load_settings(path: Optional[Path] = None) -> Dict[str, Any]:
    """Returns the settings, with defaults for anything missing or invalid."""
    path = Path(path) if path is not None else SETTINGS_FILE
    settings = json.loads(json.dumps(DEFAULT_SETTINGS))
    try:
        with open(path, "r", encoding="utf-8") as f:
            stored = json.load(f)
    except (OSError, ValueError):
        return settings
    if isinstance(stored, dict):
        try:
            settings.update(sanitize_settings(stored, settings))
        except ValueError:
            pass
    return settings


def sanitize_settings(update: Dict[str, Any], current: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Validates a (partial) settings update. Unknown keys are dropped.

    Raises ValueError for a value of the wrong kind.
    """
    current = current or DEFAULT_SETTINGS
    clean: Dict[str, Any] = {}
    for key, value in update.items():
        if key not in DEFAULT_SETTINGS:
            continue
        if key in _BOOL_KEYS:
            if not isinstance(value, bool):
                raise ValueError(f"{key} must be true or false.")
            clean[key] = value
        elif key == "home_mode":
            if value not in ("first_aid", "alive"):
                raise ValueError("home_mode must be 'first_aid' or 'alive'.")
            clean[key] = value
        elif key == "voice":
            if value not in ("baymax", "classic"):
                raise ValueError("voice must be 'baymax' or 'classic'.")
            clean[key] = value
        elif key in ("wait_minutes", "low_stock_at"):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{key} must be a number.")
            clean[key] = max(0, min(30 if key == "wait_minutes" else 100, int(value)))
        elif key == "stock":
            if not isinstance(value, dict):
                raise ValueError("stock must be an object.")
            stock = dict(current.get("stock", {}))
            for supply, entry in value.items():
                if supply not in SUPPLIES or not isinstance(entry, dict):
                    continue
                count = entry.get("count")
                if isinstance(count, bool) or not isinstance(count, (int, float)) or count < 0:
                    raise ValueError(f"Stock count for {supply} must be a positive number.")
                since = entry.get("since", time.time())
                if isinstance(since, bool) or not isinstance(since, (int, float)):
                    since = time.time()
                stock[supply] = {"count": int(count), "since": float(since)}
            clean[key] = stock
    return clean


def save_settings(update: Dict[str, Any], path: Optional[Path] = None) -> Dict[str, Any]:
    """Applies a partial update, writes the file atomically, and returns all settings."""
    path = Path(path) if path is not None else SETTINGS_FILE
    settings = load_settings(path)
    settings.update(sanitize_settings(update, settings))
    _write_atomic(path, json.dumps(settings, indent=2))
    return settings


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.stem}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            os.fchmod(f.fileno(), 0o644)
            _match_owner(f.fileno(), path.parent)
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _match_owner(fd: int, directory: Path) -> None:
    """The daemon runs as root; keep files owned by the code checkout's user."""
    if not hasattr(os, "geteuid") or os.geteuid() != 0:
        return
    try:
        st = os.stat(directory)
        os.fchown(fd, st.st_uid, st.st_gid)
    except OSError:
        pass


# --- Care log -------------------------------------------------------------

def append_record(record: Dict[str, Any], path: Optional[Path] = None) -> None:
    """Adds one interaction record to the care log."""
    path = Path(path) if path is not None else CARE_LOG_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")
        if new:
            os.fchmod(f.fileno(), 0o644)
            _match_owner(f.fileno(), path.parent)


def read_records(limit: int = 200, path: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Returns the newest ``limit`` records, oldest first. Bad lines are skipped."""
    path = Path(path) if path is not None else CARE_LOG_FILE
    try:
        with open(path, "r", encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return []
    records = []
    for line in lines[-max(1, int(limit)):]:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


def clear_records(path: Optional[Path] = None) -> None:
    path = Path(path) if path is not None else CARE_LOG_FILE
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def supply_uses(records: List[Dict[str, Any]], since: float = 0.0) -> Dict[str, int]:
    """Counts how often Hiro handed out each supply after ``since``."""
    uses = {supply: 0 for supply in SUPPLIES}
    for record in records:
        if record.get("started", 0) < since:
            continue
        for injury in record.get("injuries", []):
            for supply in injury.get("supplies", []):
                if supply in uses:
                    uses[supply] += 1
    return uses


def stock_report(settings: Dict[str, Any], records: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Estimated stock per supply: {"count", "used", "left", "low"} (count None if never set)."""
    low_at = settings.get("low_stock_at", 3)
    report = {}
    for supply in SUPPLIES:
        entry = settings.get("stock", {}).get(supply)
        if not entry:
            report[supply] = {"count": None, "used": supply_uses(records)[supply], "left": None, "low": False}
            continue
        used = supply_uses(records, since=entry.get("since", 0))[supply]
        left = max(0, entry["count"] - used)
        report[supply] = {"count": entry["count"], "used": used, "left": left, "low": left <= low_at}
    return report


# --- Activity side of the protocol ----------------------------------------

def emit_event(kind: str, stream=None, **data: Any) -> None:
    """Prints one event line for the daemon to forward to the portal."""
    stream = stream or sys.stdout
    payload = {"kind": kind, "time": time.time(), **data}
    try:
        stream.write(EVENT_PREFIX + json.dumps(payload, default=str) + "\n")
        stream.flush()
    except (OSError, ValueError, TypeError):
        pass


def parse_event_line(line: str) -> Optional[Dict[str, Any]]:
    """Daemon side: returns the event in an ``@@HIRO`` stdout line, else None."""
    if not line.startswith(EVENT_PREFIX):
        return None
    try:
        event = json.loads(line[len(EVENT_PREFIX):])
    except ValueError:
        return None
    return event if isinstance(event, dict) and isinstance(event.get("kind"), str) else None


class Inbox:
    """Reads daemon commands from stdin on a background thread.

    ``handlers`` maps a command type ("say", "heard", ...) to a callable taking
    the command dict. Unknown types and bad lines are ignored.
    """

    def __init__(self, handlers: Dict[str, Callable[[Dict[str, Any]], None]], stream=None):
        self.handlers = handlers
        self.stream = stream if stream is not None else sys.stdin
        self.thread: Optional[threading.Thread] = None

    def start(self) -> bool:
        """Starts reading unless stdin is a terminal or missing. Returns True if started."""
        try:
            if self.stream is None or self.stream.isatty():
                return False
        except (AttributeError, ValueError):
            return False
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        return True

    def _run(self) -> None:
        for line in self.stream:
            self.dispatch(line)

    def dispatch(self, line: str) -> None:
        try:
            command = json.loads(line)
        except ValueError:
            return
        if not isinstance(command, dict):
            return
        handler = self.handlers.get(command.get("type"))
        if handler is None:
            return
        try:
            handler(command)
        except Exception as e:
            print(f"[Hiro] Command {command.get('type')} failed: {e}", flush=True)
