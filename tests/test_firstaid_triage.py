"""Tests for Hiro's injury understanding (gigi.firstaid.triage) and dialogue (gigi.firstaid.dialogue)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from gigi.firstaid import triage as t  # noqa: E402
from gigi.firstaid.dialogue import (  # noqa: E402
    ADVICE_CONFIRM, ASK_PROMPTS, FOLLOW_UP, GOODBYE, HIGH_PAIN_REPLY, HIGH_PAIN_STEP,
    NOT_SATISFIED, NOT_UNDERSTOOD, OW_PROMPT, PAIN_QUESTION, STEP_CONFIRM,
    STEP_CONFIRM_FIRST, STEP_HELP, STEP_MOVE_ON, STEP_NO_ANSWER, STEP_SKIPPED,
    STEP_STILL_HERE, STEP_TAKE_TIME, STEPS_AGAIN, FirstAidDialogue,
)
from gigi.firstaid.triage import ESCALATION_MESSAGE  # noqa: E402

BINS = {
    "wipes": "left_1",
    "gauze": "left_2",
    "bandages": "left_3",
    "burn cream": "right_1",
    "ice packs": "right_2",
    "gloves": "right_3",
}


class TriageInjuryTests(unittest.TestCase):
    def check(self, text, injury, body=None):
        r = t.triage(text)
        self.assertEqual(r.injury, injury, f"{text!r} -> {r.injury} (scores {r.scores})")
        if body is not None:
            self.assertEqual(r.body_part, body, text)
        return r

    def test_cuts(self):
        self.check("I cut my finger", "cut", "finger")
        self.check("I sliced my thumb on the box cutter", "cut", "thumb")
        self.check("Hiro I nicked my hand with an X-Acto knife", "cut", "hand")
        self.check("got a paper cut", "cut")

    def test_scrapes(self):
        self.check("I scraped my knee", "scrape", "knee")
        self.check("I got a rug burn on my elbow", "scrape", "elbow")
        self.check("scratched my arm on the sander", "scrape", "arm")

    def test_burns(self):
        self.check("I burned my hand on the soldering iron", "burn", "hand")
        self.check("hot glue got on my finger", "burn", "finger")
        r = self.check("I touched the glue gun and burnt my fingertip", "burn", "fingertip")
        self.assertTrue(r.hot_glue)

    def test_bumps(self):
        self.check("I hit my thumb with a hammer", "bump", "thumb")
        self.check("I pinched my finger in the vise", "bump", "finger")
        self.check("bumped my head on the shelf", "bump", "head")
        self.check("I think I sprained my ankle", "bump", "ankle")

    def test_pinch_in_machine(self):
        self.check("I caught my finger in the drill press", "bump", "finger")

    def test_nosebleed(self):
        r = self.check("my nose is bleeding", t.NOSEBLEED)
        self.assertEqual(r.summary(), "a nosebleed")
        self.assertEqual(r.supplies(), ["gauze"])
        self.assertIn("lean forward", r.steps()[0])
        self.assertFalse(any("bandage" in s for s in r.steps()))

    def test_unrelated_speech_is_not_an_injury(self):
        for text in ("", "what time is it", "can you print this file", "I saw it on the table"):
            r = t.triage(text)
            self.assertIsNone(r.injury, text)
            self.assertFalse(r.escalate, text)

    def test_negation(self):
        r = t.triage("I cut my finger but it's not bleeding")
        self.assertEqual(r.injury, "cut")
        self.assertFalse(r.bleeding)
        r = t.triage("I don't know, I cut my finger")
        self.assertEqual(r.injury, "cut")
        r = t.triage("I hit my head but I'm not dizzy")
        self.assertFalse(r.escalate)

    def test_curly_quotes_and_punctuation(self):
        r = t.triage("I’ve cut my finger!! It’s bleeding.")
        self.assertEqual(r.injury, "cut")
        self.assertTrue(r.bleeding)


class TriageSuppliesTests(unittest.TestCase):
    def test_cut_supplies_and_steps(self):
        r = t.triage("I cut my finger")
        self.assertEqual(r.supplies(), ["wipes", "bandages"])
        self.assertEqual(r.summary(), "a cut on your finger")
        self.assertIn("bandage", r.steps()[-1])

    def test_bleeding_cut_uses_gauze_first(self):
        r = t.triage("I cut my hand and it's bleeding")
        self.assertEqual(r.supplies(), ["gauze", "wipes", "bandages"])
        self.assertIn("gauze", r.steps()[0])
        self.assertIn("ten minutes", r.steps()[-1])

    def test_burn_never_suggests_ice(self):
        r = t.triage("I burned my hand")
        self.assertEqual(r.supplies(), ["burn cream"])
        self.assertIn("Don't use ice", r.steps()[0])
        self.assertNotIn("ice packs", r.supplies())

    def test_hot_glue_step(self):
        steps = t.triage("hot glue burned my finger").steps()
        self.assertTrue(any("glue is stuck" in s for s in steps))

    def test_bump_uses_ice_pack(self):
        self.assertEqual(t.triage("I smashed my finger").supplies(), ["ice packs"])

    def test_bump_that_bleeds_adds_gauze_and_bandage(self):
        r = t.triage("I hit my thumb with a hammer and it's bleeding")
        self.assertEqual(r.injury, "bump")
        self.assertEqual(r.supplies(), ["gauze", "ice packs", "bandages"])

    def test_helping_someone_else_adds_gloves(self):
        r = t.triage("my friend cut his hand")
        self.assertTrue(r.helping_other)
        self.assertEqual(r.supplies()[0], "gloves")
        self.assertEqual(r.summary(), "a cut on their hand")
        self.assertIn("gloves", r.steps()[0])

    def test_supply_names_are_not_injuries(self):
        r = t.triage("where is the burn cream")
        self.assertIsNone(r.injury)
        self.assertTrue(r.supply_only)
        self.assertEqual(r.supplies(), ["burn cream"])
        r = t.triage("I burned my hand, where's the burn cream")
        self.assertEqual(r.injury, "burn")
        self.assertFalse(r.supply_only)

    def test_supply_synonyms(self):
        self.assertEqual(t.find_requested_supplies("can I get a band-aid"), ["bandages"])
        self.assertEqual(t.find_requested_supplies("I need some ice"), ["ice packs"])
        self.assertEqual(t.find_requested_supplies("antiseptic wipes and gloves please"), ["wipes", "gloves"])


class TriageRedFlagTests(unittest.TestCase):
    def flags(self, text):
        return t.triage(text).red_flags

    def test_red_flags(self):
        self.assertIn("heavy_bleeding", self.flags("I cut my hand and it won't stop bleeding"))
        self.assertIn("heavy_bleeding", self.flags("there's so much blood"))
        self.assertIn("heavy_bleeding", self.flags("it's a really deep cut"))
        self.assertIn("eye", self.flags("something flew into my eye"))
        self.assertIn("head", self.flags("I hit my head and I feel dizzy"))
        self.assertIn("chemical", self.flags("I got acid on my hand"))
        self.assertIn("electrical", self.flags("I got shocked by the power supply"))
        self.assertIn("large_burn", self.flags("the burn is bigger than my palm"))
        self.assertIn("broken_bone", self.flags("I think it's broken"))

    def test_escalation_skips_routine_but_keeps_gauze(self):
        r = t.triage("I cut my arm and it won't stop bleeding")
        self.assertTrue(r.escalate)
        self.assertEqual(r.steps(), [])
        self.assertEqual(r.supplies(), ["gauze"])
        self.assertIn("Press gauze firmly", r.advice()[0])

    def test_head_injury_while_helping_needs_no_gloves(self):
        r = t.triage("my friend hit her head and she's dizzy")
        self.assertTrue(r.escalate)
        self.assertEqual(r.supplies(), [])
        self.assertIn("Sit down", r.advice()[0])

    def test_ordinary_words_do_not_escalate(self):
        for text in ("the blade broke and I cut my finger", "I cut my finger", "I scraped my knee"):
            self.assertFalse(t.triage(text).escalate, text)


class WakeAndReplyTests(unittest.TestCase):
    def test_wake_words(self):
        for text in ("Hiro", "hey hero", "help", "I'm hurt", "ouch", "Hiro, I cut my finger"):
            self.assertTrue(t.is_wake(text), text)

    def test_first_person_injury_wakes(self):
        self.assertTrue(t.is_wake("I burned my hand"))
        self.assertTrue(t.is_wake("where are the gloves"))

    def test_shop_talk_does_not_wake(self):
        for text in ("", "I'm going to cut this acrylic", "the laser is hot today", "pass the scissors"):
            self.assertFalse(t.is_wake(text), text)

    def test_strip_wake_words(self):
        self.assertEqual(t.strip_wake_words("Hey Hiro, I cut my finger"), "i cut my finger")

    def test_parse_injury_label(self):
        self.assertEqual(t.parse_injury_label("Burn."), "burn")
        self.assertEqual(t.parse_injury_label("The answer is: scrape"), "scrape")
        self.assertIsNone(t.parse_injury_label("unknown"))
        self.assertIsNone(t.parse_injury_label(None))

    def test_classify_reply(self):
        self.assertEqual(t.classify_reply("can you repeat that"), "repeat")
        self.assertEqual(t.classify_reply("no thanks"), "no")
        self.assertEqual(t.classify_reply("yes please, thanks"), "yes")
        self.assertEqual(t.classify_reply("I'm good"), "no")
        self.assertIsNone(t.classify_reply(""))

    def test_parse_pain(self):
        cases = {
            "seven": 7, "about a 7": 7, "7/10": 7, "ten out of ten": 10, "zero": 0,
            "to": 2, "for": 4, "um maybe a three": 3, "it's like 4 or 5": 4,
        }
        for text, expected in cases.items():
            self.assertEqual(t.parse_pain(text), expected, text)
        for text in ("", None, "it hurts", "fifty", "100"):
            self.assertIsNone(t.parse_pain(text), text)

    def test_classify_satisfaction(self):
        cases = {
            "yes": "satisfied", "I am satisfied with my care": "satisfied",
            "I'm good thanks": "satisfied", "yeah all good": "satisfied",
            "no": "not_satisfied", "I'm not satisfied": "not_satisfied",
            "not really": "not_satisfied", "it still hurts": "not_satisfied",
            "can you repeat that": "repeat", "": None, "banana": None,
        }
        for text, expected in cases.items():
            self.assertEqual(t.classify_satisfaction(text), expected, text)

    def test_said_ow(self):
        self.assertEqual(t.said_ow("ow"), "ow")
        self.assertEqual(t.said_ow("owww"), "ow")
        self.assertEqual(t.said_ow("Ouch!"), "ouch")
        self.assertIsNone(t.said_ow("how do I use the laser"))


class FakeRobot:
    """Records what Hiro says and points at; answers listen() from a script."""

    def __init__(self, answers=(), can_point=True):
        self.answers = list(answers)
        self.can_point = can_point
        self.said = []
        self.pointed = []
        self.rests = 0
        self.highlights = []  # (number of lines said so far, supplies)

    def say(self, text):
        self.said.append(text)

    def listen(self, timeout):
        return self.answers.pop(0) if self.answers else ""

    def point(self, bin_id, text):
        if not self.can_point:
            return False
        self.pointed.append(bin_id)
        self.said.append(text)
        return True

    def rest(self):
        self.rests += 1

    def dialogue(self, llm=None, confirm_steps=False):
        # The older flow tests read the steps straight through; StepCheckTests
        # cover asking after each step (the default on the robot).
        self.events = []
        return FirstAidDialogue(
            say=self.say, listen=self.listen, point=self.point, rest=self.rest,
            find_bin=BINS.get, llm=llm, log=lambda m: None, sleep=lambda s: None,
            confirm_steps=confirm_steps,
            on_event=lambda kind, data: self.events.append((kind, data)),
            highlight=lambda supplies: self.highlights.append((len(self.said), list(supplies))),
        )

    def steps_said(self):
        return [s for s in self.said if s.startswith("Step ")]


class DialogueTests(unittest.TestCase):
    def test_full_flow_from_wake_word(self):
        robot = FakeRobot(answers=["hiro help", "I cut my finger", "about a three", "yes"])
        self.assertTrue(robot.dialogue().standby())
        self.assertEqual(robot.said[0], ASK_PROMPTS[0])
        self.assertIn("Hiro Hamada", robot.said[0])
        self.assertIn("Okay, a cut on your finger.", robot.said[1])
        self.assertEqual(robot.pointed, ["left_1", "left_3"])
        self.assertIn(PAIN_QUESTION, robot.said)
        self.assertLess(robot.said.index(PAIN_QUESTION), robot.said.index(next(s for s in robot.said if s.startswith("Step 1."))))
        self.assertNotIn(HIGH_PAIN_REPLY, robot.said)
        self.assertEqual(robot.said[-2], FOLLOW_UP)
        self.assertEqual(robot.said[-1], GOODBYE)
        self.assertEqual(robot.rests, 1)

    def test_ow_gets_the_introduction(self):
        robot = FakeRobot(answers=["ow", "I burned my hand", "", "yes"])
        robot.dialogue().standby()
        self.assertEqual(robot.said[0], OW_PROMPT.format(word="ow"))

    def test_ouch_is_quoted_back(self):
        robot = FakeRobot(answers=["ouch", "I burned my hand", "", "yes"])
        robot.dialogue().standby()
        self.assertIn("when you said ouch.", robot.said[0])
        self.assertEqual(robot.pointed, ["right_1"])

    def test_high_pain_adds_staff_check(self):
        robot = FakeRobot(answers=["Hiro I smashed my finger", "nine", "yes"])
        robot.dialogue().standby()
        self.assertIn(HIGH_PAIN_REPLY, robot.said)
        steps = [s for s in robot.said if s.startswith("Step ")]
        self.assertTrue(steps[-1].endswith(HIGH_PAIN_STEP))

    def test_no_pain_answer_still_gives_steps(self):
        robot = FakeRobot(answers=["Hiro I scraped my knee", "", "yes"])
        robot.dialogue().standby()
        self.assertTrue(any(s.startswith("Step 1.") for s in robot.said))
        self.assertNotIn(HIGH_PAIN_STEP, " ".join(robot.said))

    def test_not_satisfied_asks_what_else(self):
        robot = FakeRobot(answers=["Hiro I cut my finger", "two", "no", "I also bumped my knee", "", "yes"])
        robot.dialogue().standby()
        self.assertIn(NOT_SATISFIED, robot.said)
        self.assertEqual(robot.pointed, ["left_1", "left_3", "right_2"])
        # The second injury doesn't ask for a pain rating again.
        self.assertEqual(robot.said.count(PAIN_QUESTION), 1)
        self.assertEqual(robot.said[-1], GOODBYE)

    def test_escalation_skips_pain_and_satisfaction(self):
        robot = FakeRobot(answers=["Hiro something got in my eye"])
        robot.dialogue().standby()
        self.assertNotIn(PAIN_QUESTION, robot.said)
        self.assertNotIn(FOLLOW_UP, robot.said)

    def test_injury_in_wake_sentence_skips_question(self):
        robot = FakeRobot(answers=["Hiro I burned my hand on the soldering iron", "", "yes"])
        robot.dialogue().standby()
        self.assertNotIn(ASK_PROMPTS[0], robot.said)
        self.assertEqual(robot.pointed, ["right_1"])

    def test_silence_in_standby_does_nothing(self):
        robot = FakeRobot(answers=[""])
        self.assertFalse(robot.dialogue().standby())
        self.assertEqual(robot.said, [])

    def test_fast_path_points_without_dialogue(self):
        robot = FakeRobot(answers=["Hiro where are the gloves"])
        robot.dialogue().standby()
        self.assertEqual(robot.pointed, ["right_3"])
        self.assertEqual(robot.said, ["The gloves are in this bin."])

    def test_reasks_then_understands(self):
        robot = FakeRobot(answers=["hiro", "um I don't know", "I bumped it on the table", "", "yes"])
        robot.dialogue().standby()
        self.assertEqual(robot.said[:2], [ASK_PROMPTS[0], ASK_PROMPTS[1]])
        self.assertEqual(robot.pointed, ["right_2"])

    def test_gives_up_politely(self):
        robot = FakeRobot(answers=["hiro", "blah", "something weird"])
        result = robot.dialogue().standby()
        self.assertTrue(result)
        self.assertEqual(robot.said[-1], NOT_UNDERSTOOD)
        self.assertEqual(robot.pointed, [])

    def test_language_model_fallback(self):
        robot = FakeRobot(answers=["hiro", "the thing got me", "", "yes"])
        robot.dialogue(llm=lambda text: "burn").standby()
        self.assertEqual(robot.pointed, ["right_1"])

    def test_language_model_failure_is_ignored(self):
        def broken(text):
            raise RuntimeError("server down")
        robot = FakeRobot(answers=["hiro", "the thing got me", "nope"])
        robot.dialogue(llm=broken).standby()
        self.assertEqual(robot.said[-1], NOT_UNDERSTOOD)

    def test_escalation_comes_first_and_skips_steps(self):
        robot = FakeRobot(answers=["Hiro I cut my arm and it won't stop bleeding"])
        robot.dialogue().standby()
        self.assertEqual(robot.said[0], ESCALATION_MESSAGE)
        self.assertEqual(robot.pointed, ["left_2"])
        self.assertFalse(any(s.startswith("Step") for s in robot.said))

    def test_repeat_steps(self):
        robot = FakeRobot(answers=["Hiro I scraped my knee", "three", "repeat please", "yes"])
        robot.dialogue().standby()
        step1 = [s for s in robot.said if s.startswith("Step 1.")]
        self.assertEqual(len(step1), 2)
        self.assertEqual(robot.said.count(FOLLOW_UP), 2)

    def test_second_injury_in_follow_up(self):
        robot = FakeRobot(answers=["Hiro I cut my finger", "four", "I also burned my hand", "yes"])
        robot.dialogue().standby()
        self.assertEqual(robot.pointed, ["left_1", "left_3", "right_1"])

    def test_without_arms_says_which_side(self):
        robot = FakeRobot(answers=["Hiro I smashed my finger", "", "yes"], can_point=False)
        robot.dialogue().standby()
        self.assertIn("The ice packs are in the bins on my right.", robot.said)

    def test_missing_bin(self):
        robot = FakeRobot(answers=["Hiro I cut my finger", "", "yes"])
        d = robot.dialogue()
        d.find_bin = lambda supply: None if supply == "wipes" else BINS[supply]
        d.standby()
        self.assertIn("I can't find the wipes bin. Please ask a staff member.", robot.said)
        self.assertEqual(robot.pointed, ["left_3"])


class StepReplyTests(unittest.TestCase):
    def test_classify_step_reply(self):
        cases = {
            "done": "done", "yes I did it": "done", "okay": "done", "finished": "done",
            "next": "done", "not yet": "not_yet", "not done": "not_yet", "no": "not_yet",
            "give me a minute": "not_yet", "hold on": "not_yet", "repeat that": "repeat",
            "what was the step": "repeat", "skip it": "skip", "I don't have any wipes": "help",
            "no I can't find the gauze": "help", "how do I do that": "help", "um": None, "": None,
        }
        for text, label in cases.items():
            self.assertEqual(t.classify_step_reply(text), label, text)

    def test_step_minutes(self):
        self.assertEqual(t.step_minutes(t.GUIDES["burn"].steps[0]), 20)
        self.assertEqual(t.step_minutes(t.GUIDES["nosebleed"].steps[1]), 10)
        self.assertEqual(t.step_minutes(t.GUIDES["cut"].steps[0]), 0)
        # A duration inside an "If ..." condition isn't time to wait.
        self.assertEqual(t.step_minutes(t.GUIDES["nosebleed"].steps[3]), 0)

    def test_advice_steps(self):
        self.assertTrue(t.is_advice_step(t.GUIDES["burn"].steps[3]))  # Don't pop any blisters
        self.assertTrue(t.is_advice_step(t.GUIDES["bump"].steps[3]))  # If it looks bent ... get help
        self.assertFalse(t.is_advice_step(t.GUIDES["bump"].steps[0]))  # If it's an instant ice pack, squeeze it
        self.assertFalse(t.is_advice_step(t.GUIDES["cut"].steps[0]))


class StepCheckTests(unittest.TestCase):
    """Hiro asks after each step whether it was done before going on."""

    CUT = ["Hiro I cut my finger", "two"]  # three action steps follow

    def run_flow(self, answers, **kw):
        robot = FakeRobot(answers=answers)
        d = robot.dialogue(confirm_steps=True)
        for key, value in kw.items():
            setattr(d, key, value)
        d.standby()
        return robot

    def test_waits_for_each_step(self):
        robot = self.run_flow(self.CUT + ["done", "done", "yes", "yes"])
        said = robot.said
        steps = robot.steps_said()
        self.assertEqual(len(steps), 3)
        # The first question teaches the words; later ones are short.
        self.assertEqual(said[said.index(steps[0]) + 1], STEP_CONFIRM_FIRST)
        self.assertEqual(said[said.index(steps[1]) + 1], STEP_CONFIRM)
        # No step is read before the previous one is confirmed.
        self.assertLess(said.index("Good."), said.index(steps[1]))
        self.assertEqual(said[-2:], [FOLLOW_UP, GOODBYE])
        outcomes = [e["outcome"] for kind, e in robot.events if kind == "step" and e["outcome"]]
        self.assertEqual(outcomes, ["done", "done", "done"])

    def test_not_yet_waits_then_continues(self):
        robot = self.run_flow(self.CUT + ["not yet", "", "okay done", "done", "done", "yes"])
        self.assertEqual(robot.said.count(STEP_TAKE_TIME), 1)
        self.assertEqual(len(robot.steps_said()), 3)
        self.assertNotIn(STEP_NO_ANSWER, robot.said)  # silence while waiting is fine

    def test_long_wait_checks_in_then_moves_on(self):
        # A burn's first step is twenty minutes under water: Hiro waits for it.
        answers = ["Hiro I burned my hand", "three", "not yet"] + [""] * 200
        robot = self.run_flow(answers, wait_window=20.0, check_in_every=60.0)
        self.assertGreaterEqual(robot.said.count(STEP_STILL_HERE), 15)
        self.assertIn(STEP_MOVE_ON, robot.said)

    def test_silence_reprompts_then_moves_on(self):
        robot = self.run_flow(self.CUT)  # nothing more is said
        self.assertEqual(len(robot.steps_said()), 3)
        self.assertEqual(robot.said.count(STEP_NO_ANSWER), 6)  # twice per step
        self.assertEqual(robot.said.count(STEP_MOVE_ON), 3)

    def test_repeat_rereads_the_step(self):
        robot = self.run_flow(self.CUT + ["say that again", "done", "done", "done", "yes"])
        steps = robot.steps_said()
        self.assertEqual(steps[0], steps[1])
        self.assertEqual(len(steps), 4)

    def test_help_and_skip(self):
        robot = self.run_flow(self.CUT + ["I don't have any wipes", "skip", "done", "yes"])
        self.assertIn(STEP_HELP, robot.said)
        self.assertIn(STEP_SKIPPED, robot.said)
        self.assertEqual(len(robot.steps_said()), 3)

    def test_red_flag_during_steps_escalates(self):
        robot = self.run_flow(self.CUT + ["done", "it won't stop bleeding"])
        self.assertIn(ESCALATION_MESSAGE, robot.said)
        self.assertEqual(len(robot.steps_said()), 2)
        self.assertNotIn(FOLLOW_UP, robot.said)
        records = [e["record"] for kind, e in robot.events if kind == "interaction"]
        self.assertTrue(records[0]["escalated"])
        self.assertEqual(records[0]["outcome"], "escalated")

    def test_advice_step_asks_if_understood(self):
        # Burn: 3 action steps, then "Don't pop any blisters..." advice.
        robot = self.run_flow(["Hiro I burned my hand", "two", "done", "done", "done", "", "yes"])
        self.assertIn(ADVICE_CONFIRM, robot.said)
        self.assertEqual(robot.said[-2:], [FOLLOW_UP, GOODBYE])

    def test_follow_up_repeat_reads_steps_without_asking(self):
        robot = self.run_flow(self.CUT + ["done", "done", "done", "repeat", "yes"])
        self.assertIn(STEPS_AGAIN, robot.said)
        after = robot.said[robot.said.index(STEPS_AGAIN):]
        self.assertNotIn(STEP_CONFIRM, after)
        self.assertEqual(len(robot.steps_said()), 6)

    def test_care_log_record(self):
        robot = self.run_flow(self.CUT + ["done", "skip", "done", "yes"])
        records = [e["record"] for kind, e in robot.events if kind == "interaction"]
        self.assertEqual(len(records), 1)
        r = records[0]
        self.assertEqual(r["injuries"][0]["injury"], "cut")
        self.assertEqual(r["injuries"][0]["body_part"], "finger")
        self.assertEqual(r["pain"], 2)
        self.assertEqual([s["outcome"] for s in r["steps"]], ["done", "skipped", "done"])
        self.assertTrue(r["satisfied"])
        self.assertEqual(r["outcome"], "cared")
        self.assertIsNotNone(r["seconds_to_supplies"])
        self.assertEqual(robot.events[-1], ("state", {"state": "standby"}))



class StepHighlightTests(unittest.TestCase):
    """While a step is read, the bins it talks about are lit."""

    def test_step_supplies(self):
        from gigi.firstaid.triage import step_supplies

        self.assertEqual(step_supplies("Gently clean around it with a wipe."), ["wipes"])
        self.assertEqual(step_supplies("Press a gauze pad firmly on it."), ["gauze"])
        self.assertEqual(step_supplies("Put on gloves before you touch the wound."), ["gloves"])
        self.assertEqual(step_supplies("Hold it under cool running water. Don't use ice."), [])
        self.assertEqual(step_supplies("If it's an instant ice pack, squeeze it."), ["ice packs"])

    def test_each_step_lights_its_bins_before_it_is_read(self):
        robot = FakeRobot(answers=["Hiro I cut my finger", "two", "done", "done", "done", "yes"])
        robot.dialogue(confirm_steps=True).standby()
        self.assertEqual([s for _, s in robot.highlights], [[], ["wipes"], ["bandages"]])
        steps = robot.steps_said()
        for (said_before, _), step in zip(robot.highlights, steps):
            self.assertEqual(robot.said[said_before], step)
        step_events = [e for kind, e in robot.events if kind == "step" and e["outcome"] is None]
        self.assertEqual([e["supplies"] for e in step_events], [[], ["wipes"], ["bandages"]])

    def test_repeat_lights_them_again(self):
        robot = FakeRobot(answers=["Hiro I cut my finger", "two", "repeat please", "yes"])
        robot.dialogue().standby()
        self.assertEqual([s for _, s in robot.highlights], [[], ["wipes"], ["bandages"]] * 2)

    def test_led_failure_does_not_stop_care(self):
        robot = FakeRobot(answers=["Hiro I cut my finger", "two", "yes"])
        d = robot.dialogue()

        def broken(supplies):
            raise OSError("Device or resource busy")

        d.highlight = broken
        d.standby()
        self.assertEqual(len(robot.steps_said()), 3)


if __name__ == "__main__":
    unittest.main()
