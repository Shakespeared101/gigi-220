"""
Hiro first-aid features built on top of the Gigi platform.

- bins: the six supply bins (3 per side), their per-robot pointing poses,
  and helpers that point Hiro's same-side arm at a bin.
"""

from gigi.firstaid.bins import (
    BIN_IDS,
    BIN_POSES_FILE,
    default_bin_poses,
    load_bin_poses,
    save_bin_pose,
    sanitize_pose,
    find_bin,
    pointing_targets,
    point_at_bin,
)

__all__ = [
    "BIN_IDS",
    "BIN_POSES_FILE",
    "default_bin_poses",
    "load_bin_poses",
    "save_bin_pose",
    "sanitize_pose",
    "find_bin",
    "pointing_targets",
    "point_at_bin",
]
