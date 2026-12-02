"""Tests for Hiro's injury understanding (gigi.firstaid.triage) and dialogue (gigi.firstaid.dialogue)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from gigi.firstaid import triage as t  # noqa: E402
from gigi.firstaid.dialogue import (  # noqa: E402
    ASK_PROMPTS, FOLLOW_UP, GOODBYE, HIGH_PAIN_REPLY, HIGH_PAIN_STEP, NOT_SATISFIED,
    NOT_UNDERSTOOD, OW_PROMPT, PAIN_QUESTION, FirstAidDialogue,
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

    def dialogue(self, llm=None):
        return FirstAidDialogue(
            say=self.say, listen=self.listen, point=self.point, rest=self.rest,
            find_bin=BINS.get, llm=llm, log=lambda m: None, sleep=lambda s: None,
        )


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


if __name__ == "__main__":
    unittest.main()
