"""Run Hiro, the first-aid robot.

Hiro waits in standby, listening in short windows. When someone says its name,
asks for help, or describes an injury ("Hiro, I cut my finger"), it:

1. asks what happened if it doesn't know yet ("Is it a cut, a burn, or a bump?"),
2. tells the person to get help now if it hears a red flag (heavy bleeding,
   eye injury, fainting, chemical or electrical burns...),
3. points at each supply bin in the order the supplies are used,
4. speaks short numbered care steps,
5. asks if they need anything else, and can repeat the steps.

Asking for a supply by name ("Hiro, where are the gloves?") skips the dialogue
and just points: the fast path for experienced makerspace users.

The conversation itself lives in ``gigi.firstaid.dialogue`` and the injury
understanding in ``gigi.firstaid.triage``; this file only connects them to the
robot's microphone, voice, face and arms. Bin poses come from the robot's
``hiroBinPoses.json`` (calibrate them in the portal's Bin Pointing tab).

The camera stays off: face tracking turns the torso, and the bin poses are
calibrated with the torso facing forward.

Run from the portal (Activities: hiro_first_aid) or on the robot with::

    python -m gigi.activities.first_aid.hiro_first_aid
"""

import argparse
import signal
import time
from types import FrameType

from gigi.core import config

# Set before importing the robot class, which reads these flags at import time.
config.HAS_VISION = False

from gigi.core.robot import GigiRobot as Character  # noqa: E402
from gigi.firstaid import bins as firstaid_bins  # noqa: E402
from gigi.firstaid.dialogue import FirstAidDialogue  # noqa: E402
from gigi.firstaid.triage import LLM_SYSTEM_PROMPT  # noqa: E402
from gigi.hardware.calibration import is_motor_calibrated  # noqa: E402

INTRO = (
    f"Hello. I am {config.ROBOT_FULL_NAME}, your personal first aid companion. "
    f"If you get hurt, just say: {config.ROBOT_NAME}, help."
)
POINT_DURATION = 1.0  # seconds to move the arm to a bin
POINT_HOLD = 1.5  # seconds to keep pointing after speaking, so people can look


def main() -> None:
    parser = argparse.ArgumentParser(description="Hiro first aid")
    parser.add_argument("--no-intro", action="store_true", help="Skip the spoken introduction")
    parser.add_argument("--no-llm", action="store_true", help="Use only the offline rules to understand injuries")
    parser.add_argument("--listen-window", type=float, default=10.0, help="Seconds per standby listening window")
    args, _ = parser.parse_known_args()

    print("====================================================")
    print("              HIRO: First Aid Assistant              ")
    print("====================================================")

    calibrated = is_motor_calibrated()
    gigi = Character(wakeup=calibrated, activity="Hiro First Aid")
    gigi.disable_face_tracking = True
    if gigi.face:
        gigi.face.overlay_text = None
    time.sleep(1)

    running = True

    def handle_signal(signum: int, frame: FrameType | None) -> None:
        nonlocal running
        print(f"[Hiro] Received signal {signum}. Exiting...")
        running = False

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    can_point = bool(gigi.movement) and calibrated
    if not can_point:
        print("[Hiro] Motors are uncalibrated or disabled: Hiro will say where bins are instead of pointing.")

    def subtitle(text: str | None) -> None:
        """Shows what Hiro says on screen (spelled "Hiro"; the voice says "Hero")."""
        if gigi.face:
            gigi.face.overlay_text = text
            gigi.face.refresh()

    def say(text: str) -> None:
        print(f"[Hiro] Says: {text}")
        subtitle(text)
        gigi.run_character(viseme_data={"text": text, "file": None})
        subtitle(None)

    def listen(timeout: float) -> str:
        if not gigi.hearing:
            time.sleep(timeout)
            return ""
        gigi.hearing.texts = []
        gigi.listen_backchannel(timeout=timeout, show_camera_feed=False)
        heard = " ".join(t for t in gigi.hearing.texts if t).strip()
        if heard:
            print(f"[Hiro] Heard: {heard}")
        return heard

    def point(bin_id: str, text: str) -> bool:
        if not can_point:
            return False
        targets = firstaid_bins.pointing_targets(bin_id)
        targets["duration"] = POINT_DURATION
        subtitle(text)
        gigi.run_character(viseme_data={"text": text, "file": None}, movement_data=targets)
        time.sleep(POINT_HOLD)
        subtitle(None)
        return True

    def rest() -> None:
        if can_point:
            gigi.movement.home_position(duration=1.0)
            gigi.movement.release()  # don't hold the servos while waiting

    llm = None
    if gigi.conversation and not args.no_llm:
        def llm(text: str):
            return gigi.conversation.get_response(system_prompt=LLM_SYSTEM_PROMPT, user_prompt=text)

    dialogue = FirstAidDialogue(say=say, listen=listen, point=point, rest=rest, llm=llm)

    try:
        if can_point:
            gigi.movement.home_position()
            gigi.movement.release()
        if not args.no_intro:
            say(INTRO)
        print("[Hiro] Standing by. Say 'Hiro, help' or describe an injury.")
        while running:
            dialogue.standby(timeout=args.listen_window)
    except Exception as e:
        print(f"[Hiro] Error in main loop: {e}")
    finally:
        print("[Hiro] Cleaning up...")
        if gigi.movement:
            if can_point:
                gigi.movement.home_position()
            gigi.movement.release()
        gigi.stop_character()
        print("[Hiro] Finished.")


if __name__ == "__main__":
    main()
