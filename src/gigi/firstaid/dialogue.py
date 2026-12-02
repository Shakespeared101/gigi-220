"""
Hiro's first-aid conversation: Standby -> Wake -> Ask -> Point -> Instruct -> (Escalate).

The robot is reached only through the callables passed in, so the whole flow
can be tested without hardware:

- ``say(text)`` speaks and returns when done.
- ``listen(timeout)`` returns the transcript of one answer ("" for silence).
- ``point(bin_id, text)`` points at a bin while saying ``text``. It returns
  False if the arm could not move (for example, uncalibrated motors).
- ``rest()`` lowers the arms after pointing.
- ``llm(text)``, optional, returns a model reply used to label injuries the
  rules did not recognize.

Typical use from an activity::

    dialogue = FirstAidDialogue(say=..., listen=..., point=..., rest=...)
    while running:
        dialogue.standby(timeout=10)
"""

import threading
import time
from typing import Callable, List, Optional

from gigi.firstaid import bins as firstaid_bins
from gigi.firstaid.triage import (
    ESCALATION_MESSAGE,
    Triage,
    classify_reply,
    is_wake,
    parse_injury_label,
    strip_wake_words,
    triage,
)

ASK_PROMPTS = (
    "I'm Hiro. I can help. What happened? Is it a cut, a burn, or a bump?",
    "Sorry, I didn't catch that. Did you cut, burn, or bump yourself?",
)
NOT_UNDERSTOOD = (
    "I'm not sure what happened. Please find a staff member to help you. "
    "The first aid supplies are in the bins beside me."
)
NO_ANSWER = "Okay. I'll be right here if you need me."
FOLLOW_UP = "Do you need anything else? You can say repeat to hear the steps again."
GOODBYE = "Okay. Take care of yourself. I'll be right here."
STAY = "Stay calm. I'll stay right here with you."
MAX_FOLLOW_UPS = 3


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
        step_pause: float = 0.8,
        log: Optional[Callable[[str], None]] = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.say = say
        self.listen = listen
        self.point = point
        self.rest = rest or (lambda: None)
        self.find_bin = find_bin or firstaid_bins.find_bin
        self.llm = llm
        self.llm_timeout = llm_timeout
        self.listen_timeout = listen_timeout
        self.step_pause = step_pause
        self.log = log or (lambda msg: print(f"[Hiro] {msg}"))
        self.sleep = sleep
        self.last_result: Optional[Triage] = None

    # --- States -----------------------------------------------------------

    def standby(self, timeout: float = 10.0) -> bool:
        """Listens once. Returns True if what it heard started an interaction."""
        heard = self.listen(timeout)
        if not is_wake(heard):
            return False
        self.log(f"Wake: '{heard}'")
        self.respond(heard)
        return True

    def respond(self, first_text: str = "") -> Optional[Triage]:
        """Runs one interaction, starting from what woke Hiro."""
        started = time.monotonic()
        heard: List[str] = []
        text = strip_wake_words(first_text)
        if text:
            heard.append(text)
        result = triage(" ".join(heard))

        if result.supply_only:
            self.log(f"Fast path for {result.requested_supplies}")
            self._show_supplies(result.supplies(), fast=True)
            self.rest()
            self.last_result = result
            return result

        if not result.understood:
            result = self._ask(heard)
            if result is None:
                return None

        self.last_result = result
        self.log(
            f"Triage: injury={result.injury} body={result.body_part} bleeding={result.bleeding} "
            f"other={result.helping_other} red_flags={result.red_flags} supplies={result.supplies()}"
        )

        if result.escalate:
            self.say(ESCALATION_MESSAGE)
            for line in result.advice():
                self.say(line)
        elif result.summary():
            self.say(f"Okay, {result.summary()}. I'll help you take care of it.")
        else:
            self.say("Okay. Let's stop the bleeding first.")

        self._show_supplies(result.supplies())
        self.rest()
        self.log(f"Supplies shown {time.monotonic() - started:.1f}s after wake")

        if result.escalate:
            self.say(STAY)
            return result

        self._instruct(result.steps())
        self._follow_up(result)
        return result

    # --- Steps ------------------------------------------------------------

    def _ask(self, heard: List[str]) -> Optional[Triage]:
        """Asks what happened, up to twice, then tries the language model."""
        any_answer = bool(heard)
        for prompt in ASK_PROMPTS:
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

    def _instruct(self, steps: List[str]) -> None:
        for number, step in enumerate(steps, start=1):
            self.say(f"Step {number}. {step}")
            self.sleep(self.step_pause)

    def _follow_up(self, result: Triage) -> None:
        for _ in range(MAX_FOLLOW_UPS):
            self.say(FOLLOW_UP)
            answer = self.listen(8.0)
            self.log(f"Follow-up: '{answer}'")
            reply = classify_reply(answer)
            if reply == "repeat":
                self._instruct(result.steps())
                continue
            follow = triage(strip_wake_words(answer))
            if follow.understood:
                self.respond(answer)
                return
            if reply == "yes":
                self.respond("")
                return
            self.say(GOODBYE)
            return
        self.say(GOODBYE)
