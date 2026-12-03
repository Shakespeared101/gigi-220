"""
Keeps Hiro's face on screen while one activity hands over to another.

Switching activities means one process closes its face window and the next
one takes several seconds (loading speech, hearing, motors) before it draws
its own, so the screen briefly shows the desktop. The daemon starts this tiny
program first: it shows Hiro's resting face in an always-on-top fullscreen
window, prints ``HOLDER_READY``, and stays until the daemon ends it, which
happens once the new activity prints ``[HIRO_FACE_READY]`` (see
``Face.__init__``). The new face window opens underneath, so the swap is
seamless.

It needs only OpenCV, NumPy and Pillow, so it starts in about half a second.
Run it by path, not with ``-m``: importing the ``gigi.expression`` package
would load the whole speech stack.

    python src/gigi/expression/face_holder.py [--max-seconds 90]
"""

from __future__ import annotations

import argparse
import importlib.util
import signal
import subprocess
import sys
import time
from pathlib import Path

WINDOW = "hiro_face_holder"
READY = "HOLDER_READY"


def _hiro_face():
    """Loads hiro_face.py by path (it only needs Pillow)."""
    path = Path(__file__).resolve().parent / "hiro_face.py"
    spec = importlib.util.spec_from_file_location("hiro_face_for_holder", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def screen_size() -> tuple[int, int]:
    try:
        from screeninfo import get_monitors

        monitor = get_monitors()[0]
        return monitor.width, monitor.height
    except Exception:
        return 800, 480


def resting_face(size: tuple[int, int]):
    """Hiro's open-eyed frame at ``size`` as a BGR array (from the face cache if drawn before)."""
    import numpy as np
    from PIL import Image

    hiro_face = _hiro_face()
    cached = hiro_face.cache_dir(size) / "frame_001.png"
    try:
        with Image.open(cached) as img:
            frame = img.convert("RGB")
    except OSError:
        frame = hiro_face.draw_frame(1, size)
    return np.ascontiguousarray(np.array(frame)[:, :, ::-1])


def main() -> int:
    parser = argparse.ArgumentParser(description="Hold Hiro's face on screen during activity switches")
    parser.add_argument("--max-seconds", type=float, default=90.0,
                        help="give up after this long, in case the next activity never draws its face")
    args = parser.parse_args()

    import cv2

    running = True

    def stop(signum, frame):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    size = screen_size()
    image = resting_face(size)
    cv2.namedWindow(WINDOW, cv2.WINDOW_NORMAL | cv2.WINDOW_GUI_NORMAL)
    cv2.imshow(WINDOW, image)
    cv2.waitKey(1)
    time.sleep(0.12)  # let X11 map the window before the window manager changes it
    for cmd in (
        ["wmctrl", "-r", WINDOW, "-b", "add,fullscreen,above"],
        ["xprop", "-name", WINDOW, "-f", "_MOTIF_WM_HINTS", "32c",
         "-set", "_MOTIF_WM_HINTS", "0x2, 0x0, 0x0, 0x0, 0x0"],
    ):
        try:
            subprocess.run(cmd, timeout=2, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass
    cv2.imshow(WINDOW, image)
    cv2.waitKey(50)
    print(READY, flush=True)

    deadline = time.monotonic() + args.max_seconds
    while running and time.monotonic() < deadline:
        cv2.imshow(WINDOW, image)
        cv2.waitKey(100)
    cv2.destroyAllWindows()
    return 0


if __name__ == "__main__":
    sys.exit(main())
