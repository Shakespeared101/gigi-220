"""
Hiro's first-aid conversation: Standby -> Wake -> Ask -> Point -> Instruct -> (Escalate).

The robot is reached only through the callables passed in, so the whole flow
can be tested without hardware:

- ``say(text)`` speaks and returns when done.
- ``listen(timeout)`` returns the transcript of one answer ("" for silence).
- ``point(bin_id, text)`` points at a bin while saying ``text``. It returns
  False if the arm could not move (for example, uncalibrated motors).
- ``rest()`` lowers the arms after pointing.
- ``highlight(supplies)``, optional, is called as each care step is read with
  the supplies that step talks about (often none), so their bins can light up.
- ``llm(text)``, optional, returns a model reply used to label injuries the
  rules did not recognize.

Hiro talks like a gentle healthcare companion: it introduces itself when it
hears "ow", asks for a pain rating from one to ten, and closes by asking
"Are you satisfied with your care?". The safety lines (call 9 1 1, find a
staff member) are never dressed up.

Typical use from an activity::

    dialogue = FirstAidDialogue(say=..., listen=..., point=..., rest=...)
    while running:
        dialogue.standby(timeout=10)
"""

import threading
import time
from typing import Callable, List, Optional, Sequence

from gigi.core.config import ROBOT_FULL_NAME
from gigi.firstaid import bins as firstaid_bins
from gigi.firstaid.triage import (
    ESCALATION_MESSAGE,
    HIGH_PAIN,
    Triage,
    classify_satisfaction,
    classify_step_reply,
    is_advice_step,
    is_wake,
    parse_injury_label,
    parse_pain,
    said_ow,
    step_minutes,
    step_supplies,
    strip_wake_words,
    triage,
)

GREETING = f"Hello. I am {ROBOT_FULL_NAME}, your personal first aid companion."
WHAT_HAPPENED = "What happened? Is it a cut, a burn, or a bump?"
ASK_PROMPTS = (
    f"{GREETING} {WHAT_HAPPENED}",
    "Sorry, I didn't catch that. Did you cut, burn, or bump yourself?",
)
OW_PROMPT = (
    GREETING + " I was alerted to the need for medical attention when you said {word}. "
    + WHAT_HAPPENED
)
PAIN_QUESTION = "On a scale of one to ten, how would you rate your pain?"
HIGH_PAIN_REPLY = (
    "That sounds very painful. It's alright to cry. Crying is a natural response to pain."
)
HIGH_PAIN_STEP = "Because your pain is high, please have a staff member take a look at it."
PAIN_OK_REPLY = "Okay. Here is what to do."
NOT_UNDERSTOOD = (
    "I'm not sure what happened. Please find a staff member to help you. "
    "The first aid supplies are in the bins beside me."
)
NO_ANSWER = "Okay. I'll be right here if you need me."
FOLLOW_UP = (
    "Are you satisfied with your care? You can also say repeat to hear the steps again."
)
NOT_SATISFIED = "I'm sorry. What else can I help you with?"
GOODBYE = "You have been very brave. I will be right here if you need me."
STAY = "Stay calm. I'll stay right here with you."
MAX_FOLLOW_UPS = 3

# Checking each care step. Hiro, like Baymax, speaks without contractions.
STEP_CONFIRM_FIRST = (
    "Have you done that? Say done when you are ready, or say repeat to hear it again."
)
STEP_CONFIRM = "Have you done that?"
ADVICE_CONFIRM = "Do you understand?"
STEP_ACKS = ("Good.", "Well done.", "Excellent.")
STEP_TAKE_TIME = "That is okay. Take your time. Tell me when you are done."
STEP_STILL_HERE = "I am still here. Tell me when you are done."
STEP_HELP = "That is okay. Please ask a staff member to help you with this step."
STEP_SKIPPED = "Okay. We will skip that step."
STEP_NO_ANSWER = "I did not hear you. Did you follow that step? You can say done, not yet, or repeat."
STEP_NOT_UNDERSTOOD = "I am sorry, I did not understand. Did you follow that step? You can say done, not yet, or repeat."
STEP_MOVE_ON = "I will go on to the next step."
STEPS_AGAIN = "Here are the steps again."

# Outcomes recorded for each step.
STEP_DONE = "done"
STEP_HEARD = "heard"  # advice that needs no action
STEP_SKIP = "skipped"
STEP_NEEDS_HELP = "needs_help"
STEP_UNCONFIRMED = "unconfirmed"
STEP_ESCALATED = "escalated"
STEP_SPOKEN = "spoken"  # confirmation turned off


class InteractionCancelled(Exception):
    """Raised by ``say``/``listen`` when staff cancel the interaction from the portal."""


def _is_are(supply: str) -> str:
    return "are" if supply.endswith("s") else "is"


class FirstAidDialogue:
    def __init__(
        self,
        say: Callable[[str], None],
        listen: Callable[[float], str],
        point: Callable[[str, str], bool],
        rest: Optional[Callable[[], None]] = None,
        find_bin: Optional[Callable[[str], Optional[str]]] = None,
        llm: Optional[Callable[[str], Optional[str]]] = None,
        llm_timeout: float = 8.0,
        listen_timeout: float = 12.0,
        pain_timeout: float = 6.0,
        step_pause: float = 0.8,
        log: Optional[Callable[[str], None]] = None,
        sleep: Callable[[float], None] = time.sleep,
        confirm_steps: bool = True,
        confirm_timeout: float = 10.0,
        wait_window: float = 20.0,
        wait_minutes: float = 3.0,
        check_in_every: float = 120.0,
        max_step_silences: int = 2,
        on_event: Optional[Callable[[str, dict], None]] = None,
        highlight: Optional[Callable[[List[str]], None]] = None,
    ) -> None:
        self.say = say
        self.listen = listen
        self.point = point
        self.rest = rest or (lambda: None)
        self.find_bin = find_bin or firstaid_bins.find_bin
        self.llm = llm
        self.llm_timeout = llm_timeout
        self.listen_timeout = listen_timeout
        self.pain_timeout = pain_timeout
        self.step_pause = step_pause
        self.log = log or (lambda msg: print(f"[Hiro] {msg}"))
        self.sleep = sleep
        self.last_result: Optional[Triage] = None
        self.last_pain: Optional[int] = None
        # Step checking: after each step Hiro asks whether it was done and
        # waits (up to the step's own duration for timed steps) before going on.
        self.confirm_steps = confirm_steps
        self.confirm_timeout = confirm_timeout
        self.wait_window = wait_window
        self.wait_minutes = wait_minutes
        self.check_in_every = check_in_every
        self.max_step_silences = max_step_silences
        self.on_event = on_event or (lambda kind, data: None)
        self.highlight = highlight or (lambda supplies: None)
        self.record: Optional[dict] = None
        self._taught_confirm = False
        self._acks = 0

    def emit(self, kind: str, **data) -> None:
        """Reports progress (for the portal's live view and care log); never raises."""
        try:
            self.on_event(kind, data)
        except Exception as e:
            self.log(f"Event handler failed: {e}")

    # --- States -----------------------------------------------------------

    def standby(self, timeout: float = 10.0) -> bool:
        """Listens once. Returns True if what it heard started an interaction."""
        heard = self.listen(timeout)
        if not is_wake(heard):
            return False
        self.log(f"Wake: '{heard}'")
        self.begin(heard)
        try:
            self.respond(heard)
        except InteractionCancelled:
            self.log("Interaction cancelled by staff")
            self._note("outcome", "cancelled")
        finally:
            self.finish()
        return True

    def begin(self, wake_text: str = "") -> None:
        """Starts the care log record for one interaction."""
        self._taught_confirm = False
        self.last_pain = None
        self.record = {
            "started": time.time(),
            "wake": wake_text,
            "injuries": [],
            "pain": None,
            "steps": [],
            "escalated": False,
            "satisfied": None,
            "outcome": None,
            "seconds_to_supplies": None,
        }
        self.emit("state", state="talking", wake=wake_text)

    def finish(self) -> Optional[dict]:
        """Closes the record, reports it, and returns Hiro to standby."""
        record, self.record = self.record, None
        if record is None:
            return None
        record["seconds"] = round(time.time() - record["started"], 1)
        if record["outcome"] is None:
            if record["escalated"]:
                record["outcome"] = "escalated"
            elif record["steps"]:
                record["outcome"] = "cared"
            elif record["injuries"]:
                record["outcome"] = "supplies_only"
            else:
                record["outcome"] = "not_understood"
        self.emit("interaction", record=record)
        self.emit("state", state="standby")
        return record

    def _note(self, key: str, value) -> None:
        if self.record is not None:
            self.record[key] = value

    def respond(
        self,
        first_text: str = "",
        nested: bool = False,
        prompts: Optional[Sequence[str]] = None,
    ) -> Optional[Triage]:
        """Runs one interaction, starting from what woke Hiro.

        ``nested`` marks a second injury raised during the follow-up, which
        skips the pain question. ``prompts`` replaces the opening questions.
        """
        started = time.monotonic()
        heard: List[str] = []
        text = strip_wake_words(first_text)
        if text:
            heard.append(text)
        result = triage(" ".join(heard))

        if result.supply_only:
            self.log(f"Fast path for {result.requested_supplies}")
            self._note_injury(result, started)
            self._show_supplies(result.supplies(), fast=True)
            self.rest()
            self.last_result = result
            return result

        if not result.understood:
            if prompts is None:
                ow = said_ow(first_text)
                first = OW_PROMPT.format(word=ow) if ow else ASK_PROMPTS[0]
                prompts = (first, ASK_PROMPTS[1])
            result = self._ask(heard, prompts)
            if result is None:
                return None

        self.last_result = result
        self.log(
            f"Triage: injury={result.injury} body={result.body_part} bleeding={result.bleeding} "
            f"other={result.helping_other} red_flags={result.red_flags} supplies={result.supplies()}"
        )

        self._note_injury(result, started)
        if result.escalate:
            self._escalate(result, stay=False)
        elif result.summary():
            self.say(f"Okay, {result.summary()}. I'll help you take care of it.")
        else:
            self.say("Okay. Let's stop the bleeding first.")

        self._show_supplies(result.supplies())
        self.rest()
        self.log(f"Supplies shown {time.monotonic() - started:.1f}s after wake")
        if self.record is not None and self.record["seconds_to_supplies"] is None:
            self.record["seconds_to_supplies"] = round(time.monotonic() - started, 1)

        if result.escalate:
            self.say(STAY)
            return result

        steps = result.steps()
        if not nested:
            pain = self._ask_pain()
            if pain is not None and pain >= HIGH_PAIN:
                steps.append(HIGH_PAIN_STEP)
        if not self._guide(steps):
            return result  # escalated part-way through the steps
        self._follow_up(steps)
        return result

    def _note_injury(self, result: Triage, started: float) -> None:
        entry = {
            "injury": result.injury,
            "body_part": result.body_part,
            "bleeding": result.bleeding,
            "helping_other": result.helping_other,
            "red_flags": list(result.red_flags),
            "supplies": result.supplies(),
        }
        if self.record is not None:
            self.record["injuries"].append(entry)
        self.emit("triage", **entry, escalate=result.escalate)

    def _escalate(self, result: Triage, stay: bool = True) -> None:
        self._note("escalated", True)
        self.emit("escalated", red_flags=list(result.red_flags), heard=result.text)
        self.say(ESCALATION_MESSAGE)
        for line in result.advice():
            self.say(line)
        if stay:
            self.say(STAY)

    # --- Steps ------------------------------------------------------------

    def _ask(self, heard: List[str], prompts: Sequence[str]) -> Optional[Triage]:
        """Asks what happened, up to twice, then tries the language model."""
        any_answer = bool(heard)
        for prompt in prompts:
            self.say(prompt)
            answer = self.listen(self.listen_timeout)
            self.log(f"Heard: '{answer}'")
            if answer:
                any_answer = True
                heard.append(strip_wake_words(answer))
            result = triage(" ".join(heard))
            if result.understood:
                return result
            if answer and self.llm:
                label = self._ask_llm(" ".join(heard))
                if label:
                    self.log(f"Language model labeled it: {label}")
                    result.injury = label
                    return result
        self.say(NOT_UNDERSTOOD if any_answer else NO_ANSWER)
        return None

    def _ask_llm(self, text: str) -> Optional[str]:
        """Labels ``text`` with the language model, giving up after llm_timeout."""
        box = {}

        def worker():
            try:
                box["reply"] = self.llm(text)
            except Exception as e:  # The model is optional; never let it end the conversation.
                self.log(f"Language model failed: {e}")

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        thread.join(self.llm_timeout)
        if thread.is_alive():
            self.log("Language model timed out")
            return None
        return parse_injury_label(box.get("reply"))

    def _show_supplies(self, supplies: List[str], fast: bool = False) -> None:
        for i, supply in enumerate(supplies):
            bin_id = self.find_bin(supply)
            if bin_id is None:
                self.say(f"I can't find the {supply} bin. Please ask a staff member.")
                continue
            if fast:
                line = f"The {supply} {_is_are(supply)} in this bin."
            elif i == 0:
                line = f"Take the {supply} from this bin."
            else:
                line = f"Next, the {supply}."
            if not self.point(bin_id, line):
                side = firstaid_bins.bin_side(bin_id)
                self.say(f"The {supply} {_is_are(supply)} in the bins on my {side}.")

    def _ask_pain(self) -> Optional[int]:
        """Asks for a 0–10 pain rating. Returns None if there was no usable answer."""
        self.emit("state", state="pain")
        self.say(PAIN_QUESTION)
        answer = self.listen(self.pain_timeout)
        pain = parse_pain(answer)
        self.log(f"Pain: '{answer}' -> {pain}")
        self.last_pain = pain
        self._note("pain", pain)
        if pain is not None:
            self.emit("pain", pain=pain)
        if pain is None:
            return None
        self.say(HIGH_PAIN_REPLY if pain >= HIGH_PAIN else PAIN_OK_REPLY)
        return pain

    def _instruct(self, steps: List[str]) -> None:
        """Reads all the steps without stopping (used for "repeat")."""
        for number, step in enumerate(steps, start=1):
            self._highlight(step)
            self.say(f"Step {number}. {step}")
            self.sleep(self.step_pause)

    def _guide(self, steps: List[str]) -> bool:
        """Walks through the steps one at a time, checking each was done.

        Returns False if a red flag came up and Hiro escalated instead.
        """
        total = len(steps)
        for number, step in enumerate(steps, start=1):
            self.emit("state", state="step")
            supplies = self._highlight(step)
            self.emit("step", number=number, total=total, text=step, outcome=None, supplies=supplies)
            self.say(f"Step {number}. {step}")
            if self.confirm_steps:
                outcome, follow = self._confirm_step(number, step)
            else:
                self.sleep(self.step_pause)
                outcome, follow = STEP_SPOKEN, None
            self.log(f"Step {number}/{total}: {outcome}")
            if self.record is not None:
                self.record["steps"].append({"number": number, "text": step, "outcome": outcome})
            self.emit("step", number=number, total=total, text=step, outcome=outcome)
            if outcome == STEP_ESCALATED:
                self._escalate(follow)
                return False
        return True

    def _highlight(self, step: str) -> List[str]:
        """Shows the supplies a step talks about (their bin LEDs); returns them."""
        supplies = step_supplies(step)
        try:
            self.highlight(supplies)
        except Exception as e:  # LEDs are a nicety; never let them end the conversation.
            self.log(f"Highlight failed: {e}")
        return supplies

    def _confirm_step(self, number: int, step: str):
        """Asks whether step ``number`` was done and waits for an answer.

        Returns ``(outcome, triage)``; the triage is set only when the answer
        raised a red flag (outcome ``escalated``).
        """
        advice = is_advice_step(step)
        if advice:
            question = ADVICE_CONFIRM
        elif not self._taught_confirm:
            question = STEP_CONFIRM_FIRST
            self._taught_confirm = True
        else:
            question = STEP_CONFIRM
        self.say(question)

        # Timed steps ("hold it under water for ten to twenty minutes") may
        # take a while: after "not yet", wait quietly for up to that long.
        wait_limit = max(self.wait_minutes, step_minutes(step) + 2) * 60
        waiting = False
        waited = 0.0
        last_check_in = 0.0
        silences = 0
        while True:
            timeout = self.wait_window if waiting else self.confirm_timeout
            answer = self.listen(timeout)
            self.log(f"Step {number} answer: '{answer}'")
            if not answer:
                if waiting:
                    waited += timeout
                    if waited >= wait_limit:
                        self.say(STEP_MOVE_ON)
                        return STEP_UNCONFIRMED, None
                    if waited - last_check_in >= self.check_in_every:
                        self.say(STEP_STILL_HERE)
                        last_check_in = waited
                    continue
                if advice:
                    return STEP_HEARD, None
                silences += 1
                if silences > self.max_step_silences:
                    self.say(STEP_MOVE_ON)
                    return STEP_UNCONFIRMED, None
                self.say(STEP_NO_ANSWER)
                continue

            follow = triage(strip_wake_words(answer))
            if follow.escalate:
                return STEP_ESCALATED, follow
            reply = classify_step_reply(answer)
            if reply == "repeat":
                self.say(f"Step {number}. {step}")
                self.say(ADVICE_CONFIRM if advice else STEP_CONFIRM)
                continue
            if reply == "done":
                if advice:
                    return STEP_HEARD, None
                self.say(STEP_ACKS[self._acks % len(STEP_ACKS)])
                self._acks += 1
                return STEP_DONE, None
            if reply == "help":
                self.say(STEP_HELP)
                return STEP_NEEDS_HELP, None
            if reply == "skip":
                self.say(STEP_SKIPPED)
                return STEP_SKIP, None
            if reply == "not_yet":
                if advice:
                    # "Do you understand?" "No." Say it once more, then go on.
                    self.say(step)
                    return STEP_HEARD, None
                if not waiting:
                    self.say(STEP_TAKE_TIME)
                waiting = True
                silences = 0
                continue
            # Something else: count it like silence so Hiro can't get stuck.
            silences += 1
            if silences > self.max_step_silences:
                self.say(STEP_MOVE_ON)
                return STEP_UNCONFIRMED, None
            self.say(STEP_NOT_UNDERSTOOD)

    def _follow_up(self, steps: List[str]) -> None:
        self.emit("state", state="follow_up")
        for _ in range(MAX_FOLLOW_UPS):
            self.say(FOLLOW_UP)
            answer = self.listen(8.0)
            self.log(f"Follow-up: '{answer}'")
            reply = classify_satisfaction(answer)
            if reply == "repeat":
                self.say(STEPS_AGAIN)
                self._instruct(steps)
                continue
            follow = triage(strip_wake_words(answer))
            if follow.understood:
                self.respond(answer, nested=True)
                return
            if reply == "not_satisfied":
                self._note("satisfied", False)
                self.respond("", nested=True, prompts=(NOT_SATISFIED, ASK_PROMPTS[1]))
                return
            if reply == "satisfied":
                self._note("satisfied", True)
            self.say(GOODBYE)
            return
        self.say(GOODBYE)
