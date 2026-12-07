"""Run Hiro, the first-aid robot (Hiro's care mode; the robot boots into it).

Hiro waits in standby, listening in short windows. When someone says its name,
asks for help, or describes an injury ("Hiro, I cut my finger"), it:

1. asks what happened if it doesn't know yet ("Is it a cut, a burn, or a bump?"),
2. tells the person to get help now if it hears a red flag (heavy bleeding,
   eye injury, fainting, chemical or electrical burns...),
3. points at each supply bin in the order the supplies are used, lighting
   its LED,
4. asks for a pain rating, then gives the care steps one at a time, asking
   after each one whether it was done before going on; while a step is read,
   the LEDs of the bins it talks about light up ("clean it with a wipe"),
5. asks if they are satisfied with their care, and can repeat the steps.

Asking for a supply by name ("Hiro, where are the gloves?") skips the dialogue
and just points: the fast path for experienced makerspace users.

The conversation itself lives in ``gigi.firstaid.dialogue`` and the injury
understanding in ``gigi.firstaid.triage``; this file connects them to the
robot's microphone, voice, face and arms, and to the portal:

- every step of the conversation is reported to the portal's Care view
  (``gigi.firstaid.care.emit_event``) and each finished interaction is added
  to the robot's care log,
- staff can make Hiro say something, type what the person said, cancel an
  interaction, or change settings from the portal (``care.Inbox``).

The camera stays off: face tracking turns the torso, and the bin poses are
calibrated with the torso facing forward.

Run from the portal (Care tab, or Activities: hiro_first_aid) or on the robot with::

    python -m gigi.activities.first_aid.hiro_first_aid
"""

import argparse
import queue
import signal
import threading
import time
from types import FrameType

from gigi.core import config

# Set before importing the robot class, which reads these flags at import time.
config.HAS_VISION = False

from gigi.core.robot import GigiRobot as Character  # noqa: E402
from gigi.firstaid import bins as firstaid_bins  # noqa: E402
from gigi.firstaid import care  # noqa: E402
from gigi.firstaid.dialogue import FirstAidDialogue, InteractionCancelled  # noqa: E402
from gigi.firstaid.leds import BinLeds  # noqa: E402
from gigi.firstaid.triage import LLM_SYSTEM_PROMPT  # noqa: E402
from gigi.hardware.calibration import is_motor_calibrated  # noqa: E402

INTRO = (
    f"Hello. I am {config.ROBOT_FULL_NAME}, your personal first aid companion. "
    f"If you get hurt, just say: {config.ROBOT_NAME}, help."
)
CANCELLED = "Okay. I will be right here if you need me."
POINT_DURATION = 1.0  # seconds to move the arm to a bin
POINT_HOLD = 1.5  # seconds to keep pointing after speaking, so people can look


def main() -> None:
    parser = argparse.ArgumentParser(description="Hiro first aid")
    parser.add_argument("--no-intro", action="store_true", help="Skip the spoken introduction")
    parser.add_argument("--no-greeting", action="store_true", help="Same as --no-intro (used by the daemon)")
    parser.add_argument("--no-llm", action="store_true", help="Use only the offline rules to understand injuries")
    parser.add_argument("--listen-window", type=float, default=10.0, help="Seconds per standby listening window")
    args, _ = parser.parse_known_args()

    print("====================================================")
    print("              HIRO: First Aid Assistant              ")
    print("====================================================")

    settings = care.load_settings()
    care.emit_event("state", state="starting")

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

    # One LED per bin (gigi.firstaid.leds): lit while Hiro points at it, then
    # while Hiro reads each care step that uses it ("clean it with a wipe"),
    # and for a little while after the conversation.
    leds = BinLeds()

    can_point = bool(gigi.movement) and calibrated
    if not can_point:
        print("[Hiro] Motors are uncalibrated or disabled: Hiro will say where bins are instead of pointing.")

    # --- Portal commands (staff) ---------------------------------------

    staff_lines: "queue.Queue[str]" = queue.Queue()  # for Hiro to say
    typed: "queue.Queue[str]" = queue.Queue()  # typed in place of speech
    cancel = threading.Event()
    paused = threading.Event()
    dialogue: FirstAidDialogue | None = None

    def apply_settings(new: dict) -> None:
        settings.update(new)
        if dialogue is not None:
            dialogue.confirm_steps = bool(settings["confirm_steps"])
            dialogue.wait_minutes = float(settings["wait_minutes"])
            dialogue.llm = llm if settings["use_llm"] else None
        if gigi.speech is not None and hasattr(gigi.speech, "set_voice"):
            gigi.speech.set_voice(settings["voice"])
        if not settings["subtitles"]:
            subtitle(None)

    def on_pause(command: dict) -> None:
        paused.set()
        care.emit_event("state", state="paused", reason=command.get("reason"))

    def on_resume(command: dict) -> None:
        paused.clear()
        care.emit_event("state", state="standby")

    inbox = care.Inbox({
        "say": lambda c: staff_lines.put(str(c.get("text", ""))),
        "heard": lambda c: typed.put(str(c.get("text", ""))),
        "cancel": lambda c: cancel.set(),
        "pause": on_pause,
        "resume": on_resume,
        "settings": lambda c: apply_settings(care.sanitize_settings(c.get("settings") or {}, settings)),
    })
    inbox.start()

    # --- Robot callables for the dialogue -------------------------------

    def subtitle(text: str | None) -> None:
        """Shows what Hiro says on screen (spelled "Hiro"; the voice says "Hero")."""
        if gigi.face:
            gigi.face.overlay_text = text if settings.get("subtitles", True) else None
            gigi.face.refresh()

    def in_interaction() -> bool:
        return dialogue is not None and dialogue.record is not None

    def check_cancel() -> None:
        if cancel.is_set():
            cancel.clear()
            if in_interaction():
                speak(CANCELLED)
                raise InteractionCancelled()

    def speak(text: str, movement: dict | None = None) -> None:
        print(f"[Hiro] Says: {text}")
        care.emit_event("said", text=text)
        subtitle(text)
        gigi.run_character(viseme_data={"text": text, "file": None}, movement_data=movement)
        subtitle(None)

    def say_staff_lines() -> None:
        while not staff_lines.empty():
            line = staff_lines.get()
            if line:
                care.emit_event("said", text=line, staff=True)
                print(f"[Hiro] Staff says: {line}")
                subtitle(line)
                gigi.run_character(viseme_data={"text": line, "file": None})
                subtitle(None)

    def say(text: str) -> None:
        check_cancel()
        say_staff_lines()
        speak(text)

    def listen(timeout: float) -> str:
        check_cancel()
        say_staff_lines()
        if paused.is_set():
            time.sleep(min(timeout, 1.0))
            return ""
        try:
            heard = typed.get_nowait()
            care.emit_event("heard", text=heard, typed=True)
            print(f"[Hiro] Typed: {heard}")
            return heard
        except queue.Empty:
            pass
        care.emit_event("listening", seconds=timeout)
        if not gigi.hearing:
            # No microphone: wait for typed input instead.
            try:
                heard = typed.get(timeout=timeout)
                care.emit_event("heard", text=heard, typed=True)
                return heard
            except queue.Empty:
                return ""
        gigi.hearing.texts = []
        gigi.listen_backchannel(timeout=timeout, show_camera_feed=False)
        heard = " ".join(t for t in gigi.hearing.texts if t).strip()
        if heard:
            print(f"[Hiro] Heard: {heard}")
            care.emit_event("heard", text=heard)
        elif not typed.empty():
            heard = typed.get_nowait()
            care.emit_event("heard", text=heard, typed=True)
        check_cancel()
        return heard

    def point(bin_id: str, text: str) -> bool:
        error = leds.light(bin_id)
        if error:
            print(f"[Hiro] {error}")
        if not can_point:
            return False
        check_cancel()
        targets = firstaid_bins.pointing_targets(bin_id)
        targets["duration"] = POINT_DURATION
        care.emit_event("pointing", bin=bin_id)
        speak(text, movement=targets)
        time.sleep(POINT_HOLD)
        return True

    def highlight(supplies: list) -> None:
        """Lights the bins a care step talks about (none: all off)."""
        error = leds.show(supplies)
        if error:
            print(f"[Hiro] {error}")

    def rest() -> None:
        if can_point:
            gigi.movement.home_position(duration=1.0)
            gigi.movement.release()  # don't hold the servos while waiting

    llm = None
    if gigi.conversation and not args.no_llm:
        def llm(text: str):
            return gigi.conversation.get_response(system_prompt=LLM_SYSTEM_PROMPT, user_prompt=text)

    def on_event(kind: str, data: dict) -> None:
        if kind == "state" and data.get("state") == "talking":
            leds.off()  # a new person: clear the last conversation's bins
        if kind == "interaction":
            leds.off_after()
            try:
                care.append_record(data["record"])
            except OSError as e:
                print(f"[Hiro] Could not write the care log: {e}")
        care.emit_event(kind, **data)

    dialogue = FirstAidDialogue(
        say=say, listen=listen, point=point, rest=rest, llm=llm, on_event=on_event,
        highlight=highlight,
    )
    apply_settings({})

    try:
        if can_point:
            gigi.movement.home_position()
            gigi.movement.release()
        if settings["intro"] and not (args.no_intro or args.no_greeting):
            speak(INTRO)
        care.emit_event("ready", can_point=can_point, has_hearing=bool(gigi.hearing), settings=settings)
        care.emit_event("state", state="standby")
        print("[Hiro] Standing by. Say 'Hiro, help' or describe an injury.")
        while running:
            try:
                dialogue.standby(timeout=args.listen_window)
            except InteractionCancelled:
                pass  # cancelled while in standby: nothing to stop
    except Exception as e:
        print(f"[Hiro] Error in main loop: {e}")
    finally:
        print("[Hiro] Cleaning up...")
        care.emit_event("state", state="stopped")
        leds.close()
        if gigi.movement:
            if can_point:
                gigi.movement.home_position()
            gigi.movement.release()
        gigi.stop_character()
        print("[Hiro] Finished.")


if __name__ == "__main__":
    main()
