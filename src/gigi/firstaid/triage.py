"""
Understands a spoken injury description for Hiro, the first-aid Gigi.

``triage(text)`` turns a speech-to-text transcript such as "I sliced my finger
on the box cutter and it's bleeding" into:

- the injury type: cut, scrape, burn or bump
- the body part, if one was mentioned
- modifiers: bleeding, helping someone else, hot glue
- red flags that mean Hiro must tell the person to get help now
- supplies asked for by name ("where are the gloves?")

``Triage.supplies()`` and ``Triage.steps()`` then give the supply names to
point at, in order, and the short spoken care steps.

Matching is rule based and works offline. Transcripts are noisy, so the
patterns cover common verb forms and makerspace tools, and a short negation
window ("it's not bleeding") stops a negated word from counting. When nothing
matches, the dialogue can ask a language model for a label and run the reply
back through ``parse_injury_label``.

The care steps follow standard advice for minor injuries. Anything with a red
flag gets "get help now" advice instead of a do-it-yourself routine.
"""

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

INJURY_TYPES = ("cut", "scrape", "burn", "bump")
# Not spoken by people as a category, but recognized from "nose" + bleeding.
NOSEBLEED = "nosebleed"

# --- Pattern tables -------------------------------------------------------
# Each entry is (regex, weight). Regexes are matched against normalized text
# (lowercase, punctuation removed) with word boundaries added around them.

_INJURY_PATTERNS: Dict[str, Sequence[Tuple[str, int]]] = {
    "cut": (
        (r"cut(?:s|ting)?", 2),
        (r"paper cut", 2),
        (r"slic(?:e|ed|es|ing)", 2),
        (r"nick(?:ed)?", 2),
        (r"gash(?:ed)?", 2),
        (r"lacerat(?:ion|ed)", 2),
        (r"punctur(?:e|ed)", 2),
        (r"stabbed", 2),
        (r"box cutter", 1),
        (r"x ?acto|exacto", 1),
        (r"razor", 1),
        (r"knife", 1),
        (r"blade", 1),
        (r"(?:table|band|jig|hand|circular|miter|scroll) ?saw", 1),
        (r"scissors", 1),
    ),
    "scrape": (
        (r"scrap(?:e|ed|es|ing)", 2),
        (r"scratch(?:ed|es)?", 2),
        (r"graz(?:e|ed)", 2),
        (r"abrasion", 2),
        (r"skinned", 2),
        (r"(?:rug|friction|carpet) burn", 3),
        (r"road rash", 2),
        (r"sander|sanding|belt sander", 1),
    ),
    "burn": (
        # "rug burn" and "friction burn" are scrapes.
        (r"(?<!rug )(?<!friction )(?<!carpet )burn(?:s|ed|t|ing)?", 2),
        (r"scald(?:s|ed|ing)?", 2),
        (r"hot glue", 2),
        (r"glue gun", 2),
        (r"solder(?:ing)?(?: iron)?", 2),
        (r"(?:hot|clothes) iron", 2),
        (r"blister(?:s|ed)?", 1),
        (r"sing(?:e|ed)", 2),
        (r"steam", 1),
        (r"hot", 1),
        (r"laser", 1),
    ),
    "bump": (
        (r"bump(?:ed|s)?", 2),
        (r"bruis(?:e|ed|es)", 2),
        (r"hit", 2),
        (r"smash(?:ed)?", 2),
        (r"smack(?:ed)?", 2),
        (r"bang(?:ed)?", 2),
        (r"pinch(?:ed)?", 2),
        (r"crush(?:ed)?", 2),
        (r"jam(?:med)?", 2),
        (r"stub(?:bed)?", 2),
        (r"knock(?:ed)?", 2),
        (r"sprain(?:ed)?", 2),
        (r"twist(?:ed)?", 2),
        (r"swollen|swell(?:ing|ed)?", 1),
        (r"hammer(?:ed)?", 1),
        (r"fell|fall", 1),
        (r"dropped", 1),
        (r"caught", 1),
        (r"vise|vice|clamp|clamped|drill press", 1),
    ),
}

# Tie-break order when two injury types score the same.
_PRIORITY = ("burn", "cut", "scrape", "bump")

_BLEEDING = (r"bleed(?:s|ing)?", r"bled", r"blood(?:y)?")

# Red flags: (name, regex). Any non-negated match means "get help now".
_RED_FLAGS: Sequence[Tuple[str, str]] = (
    ("heavy_bleeding", r"(?:a lot of|lots of|so much|tons of|too much) blood"),
    ("heavy_bleeding", r"(?:won'?t|will not|doesn'?t|does not|can'?t|cannot) stop bleeding"),
    ("heavy_bleeding", r"(?:bleeding|blood) (?:a lot|everywhere|heavily|badly|really bad)"),
    ("heavy_bleeding", r"spurting|gushing|pouring"),
    ("heavy_bleeding", r"(?:really |very )?deep (?:cut|gash|wound)|really deep|very deep"),
    ("heavy_bleeding", r"(?:cut|chopped|sliced) (?:it |the tip )?off|amputat\w*"),
    ("broken_bone", r"(?:see|seeing|can see) (?:the )?bone|bone (?:is )?(?:sticking|showing)"),
    ("broken_bone", r"broken (?:bone|finger|thumb|toe|arm|wrist|ankle|leg|hand|foot)|(?:it'?s|is|think it'?s) broken|fractur\w*|bent (?:wrong|weird|backwards)|crooked"),
    ("broken_bone", r"can'?t move (?:it|my)"),
    ("eye", r"eyes?|eyeball"),
    ("head", r"dizzy|pass(?:ed)? out|faint(?:ed|ing)?|unconscious|black(?:ed)? out|confused|throw(?:ing)? up|threw up|vomit\w*|concussion"),
    ("breathing", r"can'?t breathe|cannot breathe|(?:trouble|hard) (?:breathing|to breathe)|chest pain"),
    ("chemical", r"chemical\w*|acid|bleach|lye|solvent"),
    ("electrical", r"electric(?:al|ity)?|electrocut\w*|shocked|got shocked|live wire"),
    ("large_burn", r"(?:bigger|larger) than (?:my|your|a|the) (?:palm|hand)|whole (?:hand|arm|leg)|charred|leathery"),
    ("allergy", r"allerg\w*|throat (?:is )?(?:closing|swelling)|hives"),
    ("numb", r"numb|can'?t feel"),
)

# What to say for each red flag, in the order red flags are listed above.
RED_FLAG_ADVICE: Dict[str, str] = {
    "breathing": "Call 9 1 1 now.",
    "head": "Sit down and stay still until help comes.",
    "heavy_bleeding": "Press gauze firmly on the wound and keep pressing. Don't lift it to check.",
    "eye": "Don't rub your eye. Rinse it gently with clean water.",
    "chemical": "Rinse the area with lots of cool running water for at least fifteen minutes.",
    "electrical": "Make sure the power is off before anyone touches the person.",
    "large_burn": "Cool it under running water. Don't put cream on a large burn.",
    "broken_bone": "Keep it still. Don't try to straighten it.",
    "allergy": "If you have an epinephrine pen, use it now.",
    "numb": "Keep it still and get it checked.",
}

_HELPING_OTHER = (
    r"(?:my |a )?(?:friend|buddy|classmate|coworker|partner|kid|child|son|daughter)",
    r"someone|somebody|this (?:guy|girl|person)|he|she|they|his|her|their",
)

_HOT_GLUE = (r"hot glue", r"glue gun", r"glue")

_BODY_PARTS: Sequence[Tuple[str, str]] = (
    ("fingertip", r"finger ?tips?"),
    ("finger", r"fingers?|pinky|pinkie"),
    ("thumb", r"thumbs?"),
    ("knuckle", r"knuckles?"),
    ("palm", r"palms?"),
    ("hand", r"hands?"),
    ("wrist", r"wrists?"),
    ("forearm", r"forearms?"),
    ("elbow", r"elbows?"),
    ("arm", r"arms?"),
    ("shoulder", r"shoulders?"),
    ("knee", r"knees?"),
    ("shin", r"shins?"),
    ("ankle", r"ankles?"),
    ("foot", r"foot|feet"),
    ("toe", r"toes?"),
    ("leg", r"legs?"),
    ("forehead", r"forehead"),
    ("head", r"head"),
    ("face", r"face|cheek|chin|jaw"),
    ("lip", r"lips?"),
    ("nose", r"nose"),
    ("ear", r"ears?"),
    ("eye", r"eyes?"),
    ("neck", r"neck"),
    ("chest", r"chest"),
    ("stomach", r"stomach|belly"),
)

# Supply names as they appear on the bins (gigi.firstaid.bins.DEFAULT_SUPPLIES),
# with the words people use for them.
SUPPLY_PATTERNS: Dict[str, Sequence[str]] = {
    "burn cream": (r"burn (?:cream|gel|ointment)", r"aloe(?: vera)?", r"ointment", r"cream"),
    "ice packs": (r"ice ?packs?", r"cold ?packs?", r"ice"),
    "bandages": (r"bandages?", r"band ?aids?", r"plasters?"),
    "gauze": (r"gauze(?: pads?)?", r"pads?"),
    "wipes": (r"(?:antiseptic |alcohol |cleaning )?wipes?", r"antiseptic", r"alcohol pads?"),
    "gloves": (r"gloves?",),
}

_WAKE = (
    r"hiro|hero|heroes|hyro|hiroh|hi ro|hey ro|hairo|heero",
    r"help|first aid|first-aid",
    r"i'?m hurt|i am hurt|got hurt|hurt (?:my|myself)|injur(?:ed|y)",
    r"ouch|ow+",
)

_FIRST_PERSON = r"my|myself|i(?:'?ve)? (?:just |accidentally )?(?:got|get|have|did)|me"
_SUPPLY_QUESTION = r"where(?:'?s| is| are)?|need|get|grab|give me|looking for|show me|find|want"

_NEGATORS = {
    "not", "no", "never", "without", "isnt", "isn't", "wasnt", "wasn't",
    "dont", "don't", "didnt", "didn't", "doesnt", "doesn't", "aren't",
    "arent", "nothing",
}

_YES = r"yes|yeah|yep|yup|sure|please|ok(?:ay)?|i do|another|more|something else|one more"
_NO = r"no|nope|nah|i'?m (?:good|fine|ok(?:ay)?)|that'?s (?:all|it)|thanks|thank you|nothing|done|all good"
_REPEAT = r"repeat|again|say (?:that|it) again|what was|one more time|didn'?t (?:hear|catch)"


# --- Guides ---------------------------------------------------------------

@dataclass(frozen=True)
class CareGuide:
    injury: str
    spoken: str  # "a cut", used in "Okay, a cut on your finger."
    supplies: Tuple[str, ...]
    steps: Tuple[str, ...]


GUIDES: Dict[str, CareGuide] = {
    "cut": CareGuide(
        injury="cut",
        spoken="a cut",
        supplies=("wipes", "bandages"),
        steps=(
            "Rinse the cut under clean running water.",
            "Gently clean around it with a wipe.",
            "Pat it dry, then cover it with a bandage.",
        ),
    ),
    "scrape": CareGuide(
        injury="scrape",
        spoken="a scrape",
        supplies=("wipes", "bandages"),
        steps=(
            "Rinse the scrape with clean water to wash out any dirt.",
            "Gently clean around it with a wipe.",
            "Cover it with a bandage to keep it clean.",
        ),
    ),
    "burn": CareGuide(
        injury="burn",
        spoken="a burn",
        supplies=("burn cream",),
        steps=(
            "Hold the burn under cool running water for ten to twenty minutes. Don't use ice.",
            "Take off any rings or anything tight near the burn.",
            "Once it's cooled, spread a thin layer of burn cream on it.",
            "Don't pop any blisters. If the burn is bigger than your palm, get help.",
        ),
    ),
    NOSEBLEED: CareGuide(
        injury=NOSEBLEED,
        spoken="a nosebleed",
        supplies=("gauze",),
        steps=(
            "Sit down and lean forward, not back.",
            "Pinch the soft part of your nose and hold it for ten minutes. Breathe through your mouth.",
            "Use gauze to catch the blood.",
            "If it's still bleeding after twenty minutes, or it started after a hit to the head, get help.",
        ),
    ),
    "bump": CareGuide(
        injury="bump",
        spoken="a bump",
        supplies=("ice packs",),
        steps=(
            "If it's an instant ice pack, squeeze it to start it. Wrap it in a paper towel.",
            "Hold it on the sore spot for fifteen to twenty minutes.",
            "Rest it, and raise it up if you can.",
            "If it looks bent, you can't move it, or the pain gets worse, get help.",
        ),
    ),
}

_BLEEDING_STEP = "Press a gauze pad firmly on it until the bleeding stops. That can take a few minutes."
_BLEEDING_COVER_STEP = "Once the bleeding stops, cover it with a bandage."
_BLEEDING_LIMIT_STEP = "If it's still bleeding after ten minutes of pressure, get help."
_GLOVES_STEP = "Put on gloves before you touch the wound."
_GLUE_STEP = "If glue is stuck to the skin, leave it on. Peeling it off can tear the skin."

ESCALATION_MESSAGE = (
    "This sounds serious. Please call 9 1 1, or have someone get a staff member right now."
)


# --- Matching helpers -----------------------------------------------------

def normalize(text: Optional[str]) -> str:
    """Lowercases a transcript and strips punctuation except apostrophes."""
    if not isinstance(text, str):
        return ""
    text = text.lower().replace("’", "'").replace("-", " ")
    text = re.sub(r"[^a-z0-9' ]+", " ", text)
    return " ".join(text.split())


def _compile(pattern: str) -> "re.Pattern[str]":
    return re.compile(r"(?<![a-z0-9'])(?:" + pattern + r")(?![a-z0-9'])")


_CACHE: Dict[str, "re.Pattern[str]"] = {}


def _rx(pattern: str) -> "re.Pattern[str]":
    rx = _CACHE.get(pattern)
    if rx is None:
        rx = _CACHE[pattern] = _compile(pattern)
    return rx


def _negated(text: str, start: int) -> bool:
    """True if one of the two words before ``start`` negates the match."""
    before = text[:start].split()[-2:]
    return any(w in _NEGATORS or w.endswith("n't") for w in before)


def _matches(text: str, pattern: str, allow_negated: bool = False) -> List["re.Match[str]"]:
    found = []
    for m in _rx(pattern).finditer(text):
        if allow_negated or not _negated(text, m.start()):
            found.append(m)
    return found


def _any(text: str, patterns: Sequence[str], allow_negated: bool = False) -> bool:
    return any(_matches(text, p, allow_negated) for p in patterns)


def _strip(text: str, patterns: Sequence[str]) -> str:
    for p in patterns:
        text = _rx(p).sub(" ", text)
    return " ".join(text.split())


# --- Result ---------------------------------------------------------------

@dataclass
class Triage:
    text: str = ""
    injury: Optional[str] = None
    body_part: Optional[str] = None
    bleeding: bool = False
    helping_other: bool = False
    hot_glue: bool = False
    red_flags: List[str] = field(default_factory=list)
    requested_supplies: List[str] = field(default_factory=list)
    scores: Dict[str, int] = field(default_factory=dict)

    @property
    def escalate(self) -> bool:
        return bool(self.red_flags)

    @property
    def understood(self) -> bool:
        """True if there is something Hiro can act on."""
        return bool(self.injury or self.escalate or self.requested_supplies or self.bleeding)

    @property
    def supply_only(self) -> bool:
        """A request for supplies by name with no injury described (the fast path)."""
        return bool(self.requested_supplies) and not (self.injury or self.escalate or self.bleeding)

    def summary(self) -> str:
        """For example "a cut on your finger", or "" when the injury is unknown."""
        if not self.injury:
            return ""
        text = GUIDES[self.injury].spoken
        if self.body_part and self.injury != NOSEBLEED:
            owner = "their" if self.helping_other else "your"
            text += f" on {owner} {self.body_part}"
        return text

    def supplies(self) -> List[str]:
        """Supply names to point at, in the order they are used."""
        out: List[str] = []

        def add(name: str) -> None:
            if name not in out:
                out.append(name)

        if self.helping_other and (self.bleeding or self.injury in ("cut", "scrape")):
            add("gloves")
        if self.bleeding or "heavy_bleeding" in self.red_flags:
            add("gauze")
        if self.escalate:
            # Serious injuries get only what is needed right now, not a routine.
            for name in self.requested_supplies:
                add(name)
            return out
        if self.injury:
            for name in GUIDES[self.injury].supplies:
                add(name)
        if self.bleeding and self.injury not in ("cut", "scrape", NOSEBLEED):
            add("bandages")
        for name in self.requested_supplies:
            add(name)
        return out

    def advice(self) -> List[str]:
        """What to do right now for each red flag, most urgent first."""
        return [RED_FLAG_ADVICE[f] for f in RED_FLAG_ADVICE if f in self.red_flags]

    def steps(self) -> List[str]:
        """Numbered care steps for a minor injury (empty when escalating)."""
        if self.escalate:
            return []
        steps: List[str] = []
        if "gloves" in self.supplies():
            steps.append(_GLOVES_STEP)
        own_bleeding_steps = self.injury == NOSEBLEED
        if self.bleeding and not own_bleeding_steps:
            steps.append(_BLEEDING_STEP)
        if self.injury:
            guide = list(GUIDES[self.injury].steps)
            if self.injury == "burn" and self.hot_glue:
                guide.insert(1, _GLUE_STEP)
            steps.extend(guide)
        if self.bleeding and not own_bleeding_steps:
            if self.injury not in ("cut", "scrape"):
                steps.append(_BLEEDING_COVER_STEP)
            steps.append(_BLEEDING_LIMIT_STEP)
        return steps


# --- Public API -----------------------------------------------------------

def find_requested_supplies(text: str) -> List[str]:
    """Supply names mentioned in ``text``, in the order of SUPPLY_PATTERNS."""
    norm = normalize(text)
    found = []
    for supply, patterns in SUPPLY_PATTERNS.items():
        if _any(norm, patterns):
            found.append(supply)
            # "burn cream" also contains "cream"; avoid matching it twice.
            norm = _strip(norm, patterns)
    return found


def step_supplies(step: str) -> List[str]:
    """Supplies a care step talks about, so their bins can be lit while it is read.

    "Gently clean around it with a wipe." -> ["wipes"]; "Don't use ice." -> [].
    """
    return find_requested_supplies(step)


def triage(text: Optional[str]) -> Triage:
    """Extracts injury type, body part, modifiers and red flags from a transcript."""
    norm = normalize(text)
    result = Triage(text=norm)
    if not norm:
        return result

    result.requested_supplies = find_requested_supplies(norm)
    # Supply names must not count as injuries: "burn cream" is not a burn.
    injury_text = norm
    for supply in result.requested_supplies:
        injury_text = _strip(injury_text, SUPPLY_PATTERNS[supply])

    scores = {}
    for injury, patterns in _INJURY_PATTERNS.items():
        score = sum(w * len(_matches(injury_text, p)) for p, w in patterns)
        if score:
            scores[injury] = score
    result.scores = scores
    if scores:
        best = max(scores.values())
        result.injury = next(i for i in _PRIORITY if scores.get(i) == best)

    result.bleeding = _any(injury_text, _BLEEDING)
    result.helping_other = _any(injury_text, _HELPING_OTHER)
    result.hot_glue = _any(injury_text, _HOT_GLUE)

    for name, pattern in _RED_FLAGS:
        if name not in result.red_flags and _matches(injury_text, pattern):
            result.red_flags.append(name)
    if "heavy_bleeding" in result.red_flags:
        result.bleeding = True

    first = None
    for part, pattern in _BODY_PARTS:
        for m in _matches(injury_text, pattern, allow_negated=True):
            if first is None or m.start() < first[0]:
                first = (m.start(), part)
    if first:
        result.body_part = first[1]

    if result.bleeding and result.body_part == "nose" and result.injury in (None, "bump"):
        result.injury = NOSEBLEED

    return result


def is_wake(text: Optional[str]) -> bool:
    """True if Hiro should wake: its name, a call for help, an injury or a supply."""
    norm = normalize(text)
    if not norm:
        return False
    if _any(norm, _WAKE, allow_negated=True):
        return True
    # Without a wake word, only a first-person injury or a supply question wakes
    # Hiro, so shop talk like "I'm going to cut this acrylic" does not.
    result = triage(norm)
    if result.supply_only:
        return _any(norm, (_SUPPLY_QUESTION,), allow_negated=True)
    return result.understood and _any(norm, (_FIRST_PERSON,), allow_negated=True)


def strip_wake_words(text: Optional[str]) -> str:
    """Removes "Hiro"/"hey Hiro" so "Hiro, I cut myself" triages as "I cut myself"."""
    norm = normalize(text)
    return _strip(norm, (r"(?:hey |hi |hello |okay |ok )?(?:" + _WAKE[0] + r")",))


def parse_injury_label(reply: Optional[str]) -> Optional[str]:
    """Reads an injury label out of a language-model reply."""
    norm = normalize(reply)
    for label in INJURY_TYPES:
        if _rx(label).search(norm):
            return label
    return None


def classify_reply(text: Optional[str]) -> Optional[str]:
    """Classifies a follow-up answer as "repeat", "yes" or "no" (or None)."""
    norm = normalize(text)
    if not norm:
        return None
    if _rx(_REPEAT).search(norm):
        return "repeat"
    # The earliest answer wins: "yes please, thanks" is yes, "no thanks" is no.
    hits = []
    for label, pattern in (("no", _NO), ("yes", _YES)):
        m = _rx(pattern).search(norm)
        if m:
            hits.append((m.start(), label))
    return min(hits)[1] if hits else None


_PAIN_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}
# Speech-to-text often hears a lone number as a homophone.
_PAIN_HOMOPHONES = {"to": 2, "too": 2, "for": 4, "ate": 8, "won": 1}
HIGH_PAIN = 8


def parse_pain(text: Optional[str]) -> Optional[int]:
    """Reads a 0–10 pain rating such as "seven", "a 7", or "7 out of 10"."""
    norm = normalize(text)
    if not norm:
        return None
    if norm in _PAIN_HOMOPHONES:
        return _PAIN_HOMOPHONES[norm]
    for word in norm.split():
        if word.isdigit():
            value = int(word)
            return value if value <= 10 else None
        if word in _PAIN_WORDS:
            return _PAIN_WORDS[word]
    return None


_SATISFIED = (
    r"(?:i am |i'?m |im )?satisfied|yes|yeah|yep|yup|sure|i'?m (?:good|fine|ok(?:ay)?)"
    r"|good|fine|great|better|thanks|thank you|that'?s (?:all|it)|all good|done|ok(?:ay)?"
)
_NOT_SATISFIED = (
    r"not (?:really |very |quite )?(?:satisfied|happy|good|fine|okay|ok|great|better)"
    r"|unsatisfied|dissatisfied|not really|no|nope|nah|still hurts?|it hurts|worse"
)


def classify_satisfaction(text: Optional[str]) -> Optional[str]:
    """Answer to "Are you satisfied with your care?": "repeat",
    "satisfied", "not_satisfied", or None."""
    norm = normalize(text)
    if not norm:
        return None
    if _rx(_REPEAT).search(norm):
        return "repeat"
    # The earliest answer wins: "not satisfied" starts before "satisfied".
    hits = []
    for label, pattern in (("not_satisfied", _NOT_SATISFIED), ("satisfied", _SATISFIED)):
        m = _rx(pattern).search(norm)
        if m:
            hits.append((m.start(), label))
    return min(hits)[1] if hits else None


# Answers to "Have you done that?" after a care step. Order matters only for
# ties; the earliest match in the sentence wins.
_STEP_NOT_YET = (
    r"not yet|not done|not finished|no|nope|nah|wait|hold on|hang on|one (?:sec|second|minute|moment)"
    r"|give me (?:a|one) (?:sec|second|minute|moment)|just a (?:sec|second|minute|moment)"
    r"|still (?:doing|working|going)|working on it|in a (?:sec|second|minute)|almost|nearly"
)
_STEP_HELP = (
    r"can'?t|cannot|couldn'?t|don'?t have|do not have|there (?:is|are) no|there'?s no"
    r"|don'?t know how|how do i|help me|i need help|unable|confused|don'?t understand|out of"
)
_STEP_SKIP = r"skip(?: it| that| this)?|move on|go on|next one"
_STEP_DONE = (
    r"done|did it|i did|i have|finished|all done|complete(?:d)?|yes|yeah|yep|yup|sure|ok(?:ay)?"
    r"|got it|ready|all set|next|followed|alright|good|understood|i understand|makes sense"
)


def classify_step_reply(text: Optional[str]) -> Optional[str]:
    """Answer to "Have you done that?" after a care step: "repeat", "done",
    "not_yet", "help", "skip", or None if it isn't one of those."""
    norm = normalize(text)
    if not norm:
        return None
    if _rx(_REPEAT).search(norm):
        return "repeat"
    # Being stuck ("no, I can't find the gauze") matters more than the "no".
    if _rx(_STEP_HELP).search(norm):
        return "help"
    hits = []
    # "not done" starts before "done", so the earliest phrase decides. Ties
    # go to the first label listed.
    for label, pattern in (
        ("not_yet", _STEP_NOT_YET), ("skip", _STEP_SKIP), ("done", _STEP_DONE),
    ):
        m = _rx(pattern).search(norm)
        if m:
            hits.append((m.start(), label))
    if not hits:
        return None
    first = min(start for start, _ in hits)
    for label in ("not_yet", "skip", "done"):
        if (first, label) in hits:
            return label
    return None


_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30,
}


def step_minutes(step: str) -> int:
    """The longest duration a step asks for, in minutes ("hold it for ten to
    twenty minutes" -> 20), or 0 when the step names none. Durations inside an
    "If ..." condition ("if it's still bleeding after ten minutes") don't count."""
    longest = 0
    for sentence in re.split(r"[.!?]+", step):
        norm = normalize(sentence)
        if norm.startswith("if "):
            continue
        for m in re.finditer(r"((?:\w+ )?(?:to |or )?\w+) minutes?", norm):
            for word in m.group(1).split():
                value = int(word) if word.isdigit() else _NUMBER_WORDS.get(word, 0)
                longest = max(longest, value)
    return longest


def is_advice_step(step: str) -> bool:
    """True for a step that is advice to remember ("If it's still bleeding...,
    get help", "Don't pop any blisters") rather than something to do now.
    "If it's an instant ice pack, squeeze it" is still something to do."""
    norm = normalize(step)
    if norm.startswith(("don't ", "dont ", "do not ", "never ")):
        return True
    return norm.startswith("if ") and "get help" in norm


def said_ow(text: Optional[str]) -> Optional[str]:
    """Returns "ow" or "ouch" if the person said it (Hiro's cue to introduce itself)."""
    m = _rx(r"ow+|ouch").search(normalize(text))
    if not m:
        return None
    return "ouch" if m.group(0) == "ouch" else "ow"


LLM_SYSTEM_PROMPT = (
    "You sort injury descriptions for a first-aid robot. "
    "Reply with exactly one word: cut, scrape, burn, bump, or unknown."
)
