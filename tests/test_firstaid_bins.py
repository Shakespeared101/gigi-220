"""
Tests for Hiro's supply-bin pointing poses (gigi.firstaid.bins) and the
daemon's bin_* commands. No hardware needed: Movement is faked.
"""

import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = str(PROJECT_ROOT / "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from gigi.firstaid import bins  # noqa: E402
import gigi.hardware.calibration  # noqa: E402,F401  (patched below)


class FakeMovement:
    def __init__(self, calibrated=True):
        self.is_calibrated = calibrated
        self.allow_uncalibrated = False
        self.moves = []
        self.homed = 0
        self.released = 0

    def smooth_sequence(self, motors_, duration=2.0, number_steps=60):
        return [{"time": duration, "motors": dict(motors_)}]

    def move_sequence(self, seq, stop_event=None):
        self.moves.append(seq[-1]["motors"])

    def home_position(self, duration=1.5):
        self.homed += 1

    def release(self):
        self.released += 1


class TestBinPoses(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "hiroBinPoses.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_defaults_cover_six_bins_three_per_side(self):
        data = bins.load_bin_poses(self.path)
        self.assertEqual(set(data["bins"]), set(bins.BIN_IDS))
        sides = [b["side"] for b in data["bins"].values()]
        self.assertEqual(sides.count("left"), 3)
        self.assertEqual(sides.count("right"), 3)
        for entry in data["bins"].values():
            self.assertFalse(entry["calibrated"])
            self.assertTrue(all(v == 0.0 for v in entry["pose"].values()))

    def test_left_bins_use_left_arm_and_never_torso(self):
        data = bins.load_bin_poses(self.path)
        for bin_id, entry in data["bins"].items():
            joints = set(entry["pose"])
            self.assertNotIn("torso", joints)
            side = bin_id.split("_")[0]
            other = "right" if side == "left" else "left"
            self.assertIn(f"{side}_shoulder", joints)
            self.assertIn(f"{side}_elbow", joints)
            self.assertNotIn(f"{other}_shoulder", joints)

    def test_sanitize_drops_foreign_joints_and_clamps(self):
        pose = bins.sanitize_pose("left_1", {
            "left_shoulder": 2.0, "left_elbow": -0.42, "torso": 0.5, "right_shoulder": 0.3,
        })
        self.assertEqual(pose, {"left_shoulder": 0.95, "left_elbow": -0.42})

    def test_sanitize_rejects_bad_values(self):
        with self.assertRaises(ValueError):
            bins.sanitize_pose("left_1", {"left_shoulder": "up"})
        with self.assertRaises(ValueError):
            bins.sanitize_pose("left_1", {"left_shoulder": float("nan")})
        with self.assertRaises(ValueError):
            bins.sanitize_pose("left_1", ["not", "a", "dict"])
        with self.assertRaises(ValueError):
            bins.sanitize_pose("middle_1", {})

    def test_save_round_trip_marks_calibrated(self):
        bins.save_bin_pose("right_2", {"right_shoulder": 0.5, "right_elbow": 0.1, "neck": -0.3}, path=self.path)
        data = bins.load_bin_poses(self.path)
        entry = data["bins"]["right_2"]
        self.assertTrue(entry["calibrated"])
        self.assertEqual(entry["pose"], {"right_shoulder": 0.5, "right_elbow": 0.1, "neck": -0.3})
        self.assertIn("calibrated_at", entry)
        self.assertFalse(data["bins"]["right_1"]["calibrated"])

    @unittest.skipIf(sys.platform == "win32", "POSIX permissions only")
    def test_saved_file_is_world_readable(self):
        bins.save_bin_pose("left_1", {"left_shoulder": 0.2}, path=self.path)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o644)

    def test_corrupt_file_falls_back_to_defaults(self):
        self.path.write_text("{not json")
        data = bins.load_bin_poses(self.path)
        self.assertEqual(set(data["bins"]), set(bins.BIN_IDS))

    def test_find_bin_by_id_or_supply(self):
        data = bins.load_bin_poses(self.path)
        self.assertEqual(bins.find_bin("left_2", data), "left_2")
        self.assertEqual(bins.find_bin("Gauze", data), "left_2")
        self.assertEqual(bins.find_bin("ice pack", data), "right_2")
        self.assertEqual(bins.find_bin("burn-cream", data), "right_1")
        self.assertIsNone(bins.find_bin("scalpel", data))
        self.assertIsNone(bins.find_bin("", data))

    def test_pointing_targets_send_other_arm_home(self):
        bins.save_bin_pose("left_3", {"left_shoulder": 0.6, "left_elbow": 0.2, "neck": 0.4}, path=self.path)
        targets = bins.pointing_targets("left_3", bins.load_bin_poses(self.path))
        self.assertEqual(targets["left_shoulder"], 0.6)
        self.assertEqual(targets["right_shoulder"], 0.0)
        self.assertEqual(targets["right_elbow"], 0.0)
        self.assertNotIn("torso", targets)

    def test_point_at_bin_moves_and_returns_home(self):
        poses = bins.load_bin_poses(self.path)
        m = FakeMovement()
        self.assertTrue(bins.point_at_bin(m, "right_3", hold=0, return_home=True, poses=poses))
        self.assertEqual(len(m.moves), 1)
        self.assertEqual(m.homed, 1)

    def test_point_at_bin_respects_lockout(self):
        m = FakeMovement(calibrated=False)
        self.assertFalse(bins.point_at_bin(m, "right_3", poses=bins.load_bin_poses(self.path)))
        self.assertEqual(m.moves, [])


class TestDaemonBinCommands(unittest.TestCase):
    def setUp(self):
        from gigi.core import daemon
        self.daemon = daemon
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "hiroBinPoses.json"
        self.sent = []
        self.done = threading.Event()
        self.fake = FakeMovement()

        def capture(msg):
            self.sent.append(msg)
            self.done.set()

        self.patches = [
            mock.patch.object(daemon, "send_to_active_client", side_effect=capture),
            mock.patch.object(bins, "BIN_POSES_FILE", self.path),
            mock.patch("gigi.hardware.calibration.is_motor_calibrated", return_value=True),
            mock.patch.object(daemon.execution_manager, "get_status",
                              return_value={"running": False, "ambient": False, "name": None}),
        ]
        for p in self.patches:
            p.start()
        daemon.bin_session.movement = self.fake
        daemon.bin_session.paused_ambient = False
        daemon.bin_session.was_paused = False
        self.saved_paused = daemon.execution_manager.paused
        daemon.execution_manager.paused = False

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.daemon.bin_session.movement = None
        self.daemon.bin_session.paused_ambient = False
        self.daemon.execution_manager.paused = self.saved_paused
        self.tmp.cleanup()

    def send(self, payload):
        self.done.clear()
        self.daemon.process_command_line(json.dumps(payload) if isinstance(payload, dict) else payload)
        self.assertTrue(self.done.wait(3), f"No reply to {payload}")
        return self.sent[-1]

    def test_bin_get_returns_all_bins(self):
        reply = self.send({"command": "bin_get"})
        self.assertEqual(reply["status"], "bin_poses")
        self.assertEqual(set(reply["bins"]), set(bins.BIN_IDS))

    def test_bin_move_previews_pose_without_saving(self):
        reply = self.send({"command": "bin_move", "bin": "left_1", "pose": {"left_shoulder": 0.3, "torso": 0.9}})
        self.assertEqual(reply["status"], "bin_moved")
        self.assertEqual(reply["pose"], {"left_shoulder": 0.3})
        self.assertEqual(self.fake.moves[-1]["left_shoulder"], 0.3)
        self.assertNotIn("torso", self.fake.moves[-1])
        self.assertFalse(self.path.exists())

    def test_bin_save_then_point_by_supply_name(self):
        reply = self.send({"command": "bin_save", "bin": "left_2", "pose": {"left_shoulder": 0.55, "left_elbow": -0.2}})
        self.assertEqual(reply["status"], "bin_saved")
        self.assertTrue(reply["bins"]["left_2"]["calibrated"])

        reply = self.send({"command": "bin_point", "supply": "gauze", "hold": 0})
        self.assertEqual(reply["status"], "bin_pointed")
        self.assertEqual(reply["bin"], "left_2")
        self.assertEqual(self.fake.moves[-1]["left_shoulder"], 0.55)
        self.assertEqual(self.fake.homed, 1)

    def test_plain_text_bin_point(self):
        bins.save_bin_pose("right_3", {"right_shoulder": 0.4}, path=self.path)
        reply = self.send("bin_point gloves")
        self.assertEqual(reply["status"], "bin_pointed")
        self.assertEqual(reply["bin"], "right_3")

    def test_unknown_bin_is_an_error(self):
        reply = self.send({"command": "bin_point", "bin": "middle_9"})
        self.assertEqual(reply["status"], "error")

    def test_refuses_while_activity_runs(self):
        with mock.patch.object(self.daemon.execution_manager, "get_status",
                               return_value={"running": True, "ambient": False, "name": "story_game.py"}):
            reply = self.send({"command": "bin_move", "bin": "left_1", "pose": {"left_shoulder": 0.3}})
        self.assertEqual(reply["status"], "error")
        self.assertEqual(reply["error"], "busy")
        self.assertEqual(self.fake.moves, [])

    def test_refuses_when_uncalibrated(self):
        with mock.patch("gigi.hardware.calibration.is_motor_calibrated", return_value=False):
            reply = self.send({"command": "bin_home"})
        self.assertEqual(reply["error"], "uncalibrated")

    def test_rapid_moves_run_in_order(self):
        values = [round(0.05 * i, 2) for i in range(1, 13)]
        for v in values:
            self.daemon.process_command_line(json.dumps(
                {"command": "bin_move", "bin": "right_1", "pose": {"right_shoulder": v}}))
        deadline = threading.Event()
        for _ in range(60):
            if len(self.fake.moves) >= len(values):
                break
            deadline.wait(0.05)
        self.assertEqual([m["right_shoulder"] for m in self.fake.moves], values)

    def test_face_stays_on_while_pointing(self):
        # Alive mode draws Hiro's face, so bin pointing must not stop it.
        em = self.daemon.execution_manager
        with mock.patch.object(em, "get_status",
                               return_value={"running": False, "ambient": True, "name": "alive_mode.py"}), \
             mock.patch.object(em, "stop_current") as stop_current, \
             mock.patch.object(em, "start_ambient", return_value=(False, "already active")) as start_ambient:
            reply = self.send({"command": "bin_move", "bin": "left_1", "pose": {"left_shoulder": 0.3}})
            self.assertEqual(reply["status"], "bin_moved")
            stop_current.assert_not_called()
            self.assertTrue(em.paused)  # no ambient restart can home the arms mid-session

            reply = self.send({"command": "bin_release"})
            self.assertEqual(reply["status"], "bin_released")
            self.assertFalse(em.paused)
            start_ambient.assert_called_once_with(greeting=False)

    def test_release_keeps_ambient_paused_if_it_was_before(self):
        em = self.daemon.execution_manager
        em.paused = True
        with mock.patch.object(em, "start_ambient") as start_ambient:
            self.send({"command": "bin_home"})
            self.send({"command": "bin_release"})
        self.assertTrue(em.paused)
        start_ambient.assert_not_called()

    def test_release_frees_motors(self):
        reply = self.send({"command": "bin_release"})
        self.assertEqual(reply["status"], "bin_released")
        self.assertEqual(self.fake.released, 1)
        self.assertIsNone(self.daemon.bin_session.movement)


if __name__ == "__main__":
    unittest.main()
