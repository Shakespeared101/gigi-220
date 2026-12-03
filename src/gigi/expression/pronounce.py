"""
Rewrites text the way Hiro's voice should say it.

Some words are spelled one way but should be spoken another ("Hiro" is said
"Hero"). The mapping lives in ``gigi.core.config.PRONUNCIATIONS``. Only the
audio changes: subtitles and logs keep the written spelling.
"""

import re

from gigi.core.config import PRONUNCIATIONS


def spoken_form(text: str | None) -> str | None:
    """Rewrite ``text`` the way the voice should say it (see PRONUNCIATIONS).

    Matches whole words, ignoring case, and keeps a leading capital, so
    "Hiro, help" becomes "Hero, help". Recordings are cached by this rewritten
    text, so changing a pronunciation never reuses old audio.
    """
    if not text:
        return text
    for written, said in PRONUNCIATIONS.items():
        def _replace(m: "re.Match[str]", said: str = said) -> str:
            word = m.group(0)
            return said.upper() if word.isupper() and len(word) > 1 else (
                said[0].upper() + said[1:] if word[0].isupper() else said.lower())
        text = re.sub(rf"\b{re.escape(written)}\b", _replace, text, flags=re.IGNORECASE)
    return text
