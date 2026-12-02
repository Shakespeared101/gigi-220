"""
Supply bins and pointing poses for Hiro, the first-aid Gigi.

Hiro sits between six open supply bins, three on each side. Each bin is pointed
at by the arm on its own side: the robot's LEFT arm points at the left bins and
its RIGHT arm at the right bins. The torso does not turn. The neck can turn so
Hiro also looks at the bin.

Poses are stored in normalized joint units [-0.95, 0.95], the same units the
gestures in gesture_definitions.py use. Movement maps them onto the robot's own
motor calibration (motorData_calibrated.json: min/center/max per joint), so the
existing per-robot calibration stays the single source of truth for limb
orientation and travel limits. The bin poses only add "where the bins are".

"Left" and "right" are from the ROBOT's point of view: the robot's left bins
are on your right when you face Hiro.

Bin poses depend on where the bins physically sit around each robot, so like
motor calibration they live in a robot-local, git-ignored file
(hiroBinPoses.json at the project root).
"""

import json
import logging
import os
import tempfile
import time
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, Optional

from gigi.core.config import PROJECT_ROOT

logger = logging.getLogger(__name__)

BIN_POSES_FILE = PROJECT_ROOT / "hiroBinPoses.json"

# Position 1 is the bin closest to the front edge of the base.
BIN_IDS = ("left_1", "left_2", "left_3", "right_1", "right_2", "right_3")

# Supply layout from the Hiro design (Design A, Fig. 1).
DEFAULT_SUPPLIES: Dict[str, str] = {
    "left_1": "wipes",
    "left_2": "gauze",
    "left_3": "bandages",
    "right_1": "burn cream",
    "right_2": "ice packs",
    "right_3": "gloves",
}

# Joints a bin pose may set, per side. Torso is deliberately excluded.
POSE_JOINTS: Dict[str, tuple] = {
    "left": ("left_shoulder", "left_elbow", "neck"),
    "right": ("right_shoulder", "right_elbow", "neck"),
}

# Arm joints of the non-pointing side, sent home while the other arm points.
_OTHER_ARM: Dict[str, tuple] = {
    "left": ("right_shoulder", "right_elbow"),
    "right": ("left_shoulder", "left_elbow"),
}

POSE_LIMIT = 0.95  # Movement.get_angle clamps normalized values to this too.


def bin_side(bin_id: str) -> str:
    """Returns 'left' or 'right' for a bin id such as 'left_2'."""
    if bin_id not in BIN_IDS:
        raise ValueError(f"Unknown bin '{bin_id}'. Expected one of: {', '.join(BIN_IDS)}")
    return bin_id.split("_", 1)[0]


def default_bin_poses() -> Dict[str, Any]:
    """Uncalibrated defaults: every bin pose is the neutral home pose."""
    bins = {}
    for bin_id in BIN_IDS:
        side, position = bin_id.split("_", 1)
        bins[bin_id] = {
            "side": side,
            "position": int(position),
            "supply": DEFAULT_SUPPLIES[bin_id],
            "calibrated": False,
            "pose": {joint: 0.0 for joint in POSE_JOINTS[side]},
        }
    return {"version": 1, "bins": bins}


def sanitize_pose(bin_id: str, pose: Any) -> Dict[str, float]:
    """
    Keeps only the joints a bin on this side may use, as floats clamped to
    [-POSE_LIMIT, POSE_LIMIT]. Raises ValueError on a malformed pose.
    """
    side = bin_side(bin_id)
    if not isinstance(pose, dict):
        raise ValueError("Pose must be an object mapping joint names to values.")

    clean: Dict[str, float] = {}
    for joint in POSE_JOINTS[side]:
        if joint not in pose:
            continue
        value = pose[joint]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"Joint '{joint}' must be a number, got {value!r}.")
        value = float(value)
        if value != value:  # NaN
            raise ValueError(f"Joint '{joint}' must be a finite number.")
        clean[joint] = round(max(-POSE_LIMIT, min(POSE_LIMIT, value)), 3)
    return clean


def load_bin_poses(path: Optional[Path] = None) -> Dict[str, Any]:
    """
    Loads bin poses, filling anything missing or invalid from the defaults so
    callers always get all six bins.
    """
    path = Path(path) if path is not None else BIN_POSES_FILE
    data = default_bin_poses()
    if not path.exists():
        return data

    try:
        with open(path, "r", encoding="utf-8") as f:
            stored = json.load(f)
    except Exception as e:
        logger.warning(f"Could not read bin poses from {path}: {e}. Using defaults.")
        return data

    stored_bins = stored.get("bins", {}) if isinstance(stored, dict) else {}
    for bin_id, entry in data["bins"].items():
        saved = stored_bins.get(bin_id)
        if not isinstance(saved, dict):
            continue
        if isinstance(saved.get("supply"), str) and saved["supply"].strip():
            entry["supply"] = saved["supply"].strip()
        try:
            entry["pose"].update(sanitize_pose(bin_id, saved.get("pose", {})))
            entry["calibrated"] = bool(saved.get("calibrated", False))
        except ValueError as e:
            logger.warning(f"Ignoring invalid saved pose for {bin_id}: {e}")
        if saved.get("calibrated_at"):
            entry["calibrated_at"] = saved["calibrated_at"]
    return data


def save_bin_pose(
    bin_id: str,
    pose: Dict[str, Any],
    supply: Optional[str] = None,
    path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Saves one bin's pose (marking it calibrated) and returns all bin poses."""
    path = Path(path) if path is not None else BIN_POSES_FILE
    clean = sanitize_pose(bin_id, pose)
    data = load_bin_poses(path)
    entry = data["bins"][bin_id]
    entry["pose"].update(clean)
    entry["calibrated"] = True
    entry["calibrated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    if isinstance(supply, str) and supply.strip():
        entry["supply"] = supply.strip()

    # Write atomically so a power cut mid-save cannot corrupt the file.
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".hiroBinPoses.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4)
            # mkstemp creates the file 0600, and the daemon runs as root, so
            # without this the poses are unreadable by the orangepi user.
            os.fchmod(f.fileno(), 0o644)
            _match_owner(f.fileno(), path.parent)
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    logger.info(f"Saved pointing pose for {bin_id} to {path}")
    return data


def _match_owner(fd: int, directory: Path) -> None:
    """Gives the file the owner of its directory (only possible when running as root)."""
    if not hasattr(os, "geteuid") or os.geteuid() != 0:
        return
    try:
        st = os.stat(directory)
        os.fchown(fd, st.st_uid, st.st_gid)
    except OSError as e:
        logger.warning(f"Could not set owner of bin poses file: {e}")


def _normalize_name(text: str) -> str:
    text = text.strip().lower().replace("-", " ").replace("_", " ")
    return " ".join(text.split())


def find_bin(query: str, poses: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """
    Resolves a bin id ('left_2') or supply name ('gauze', 'Ice pack',
    'burn-cream') to a bin id, or None if nothing matches.
    """
    if not isinstance(query, str) or not query.strip():
        return None
    q = query.strip().lower()
    if q in BIN_IDS:
        return q

    poses = poses or load_bin_poses()
    wanted = _normalize_name(q)
    for bin_id, entry in poses["bins"].items():
        supply = _normalize_name(entry.get("supply", ""))
        if wanted == supply or wanted.rstrip("s") == supply.rstrip("s"):
            return bin_id
    return None


def pointing_targets(bin_id: str, poses: Optional[Dict[str, Any]] = None) -> Dict[str, float]:
    """
    Motor targets for pointing at a bin: the saved pose for the same-side arm
    (and neck), with the other arm sent to its neutral position.
    """
    side = bin_side(bin_id)
    poses = poses or load_bin_poses()
    targets = {joint: 0.0 for joint in _OTHER_ARM[side]}
    targets.update(deepcopy(poses["bins"][bin_id]["pose"]))
    return targets


def point_at_bin(
    movement: Any,
    bin_id: str,
    duration: float = 1.0,
    hold: float = 0.0,
    return_home: bool = False,
    poses: Optional[Dict[str, Any]] = None,
) -> bool:
    """
    Smoothly points the same-side arm at a bin using a gigi Movement instance.
    Optionally holds the pose, then returns home. Returns False if Movement
    refused to move (for example because the robot is uncalibrated).
    """
    if not getattr(movement, "is_calibrated", False) and not getattr(movement, "allow_uncalibrated", False):
        logger.warning(f"[Movement Lockout] Not pointing at {bin_id}: robot is uncalibrated.")
        return False

    targets = pointing_targets(bin_id, poses)
    movement.move_sequence(movement.smooth_sequence(motors_=targets, duration=duration))
    if hold > 0:
        time.sleep(hold)
    if return_home:
        movement.home_position(duration=duration)
    return True
