"""
Hiro's Baymax-style voice: a calm male Piper voice, slowed down and evened out.

Baymax talks slowly and evenly, with soft emphasis and a clear pause between
sentences. Piper (https://github.com/OHF-Voice/piper1-gpl) is a small offline
neural TTS that runs well on the Orange Pi's CPU, and its synthesis settings
give that cadence directly:

- ``length_scale`` > 1 slows the speech down,
- a low ``noise_scale`` flattens the intonation (less "acting"),
- a low ``noise_w_scale`` keeps the rhythm even,
- ``sentence_silence`` adds a pause after each sentence.

A light low-pass filter then softens the "s" sounds, like a voice coming from
inside a soft robot.

The voice model lives in ``Resources/piper/<voice>.onnx`` (plus ``.onnx.json``)
and is installed with ``python tools/install_hiro_voice.py``. Without Piper or
the model, ``load_voice`` returns None and Hiro keeps the original voice.

Measured on the candidates (median pitch / pitch spread), en_US-norman is the
closest match: mid pitch (about 110 Hz) and very even. en_US-john and
en_GB-alan are good alternatives; set ``GIGI_HIRO_VOICE`` to try them.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

import numpy as np

from gigi.core.config import HIRO_VOICE, HIRO_VOICE_DIR

VOICE_DIR = HIRO_VOICE_DIR
DEFAULT_VOICE = HIRO_VOICE
CANDIDATE_VOICES = ("en_US-norman-medium", "en_US-john-medium", "en_GB-alan-medium")


@dataclass(frozen=True)
class Cadence:
    length_scale: float = 1.22
    noise_scale: float = 0.35
    noise_w_scale: float = 0.4
    sentence_silence: float = 0.45
    softening_hz: float = 5500.0  # low-pass cutoff; 0 turns it off


BAYMAX = Cadence()


class HiroVoice:
    """Synthesizes speech with a Piper voice and Baymax's cadence."""

    def __init__(self, piper_voice, name: str, cadence: Cadence = BAYMAX) -> None:
        self._voice = piper_voice
        self.name = name
        self.cadence = cadence
        self.sample_rate = int(piper_voice.config.sample_rate)

    @property
    def tag(self) -> str:
        """Identifies this voice and cadence in the speech cache."""
        c = self.cadence
        return f"piper:{self.name}:{c.length_scale}:{c.noise_scale}:{c.noise_w_scale}:{c.sentence_silence}:{c.softening_hz}"

    def synthesize(self, text: str) -> Tuple[np.ndarray, int]:
        """Returns (mono float32 samples in -1..1, sample rate)."""
        try:  # optional dependency, imported only when speaking
            from piper_tts import SynthesisConfig
        except ImportError:
            from piper import SynthesisConfig  # piper-tts 1.3 named its package "piper"

        c = self.cadence
        config = SynthesisConfig(
            length_scale=c.length_scale,
            noise_scale=c.noise_scale,
            noise_w_scale=c.noise_w_scale,
            sentence_silence=c.sentence_silence,
        )
        chunks = [chunk.audio_float_array for chunk in self._voice.synthesize(text, syn_config=config)]
        if not chunks:
            return np.zeros(int(0.1 * self.sample_rate), dtype=np.float32), self.sample_rate
        audio = np.concatenate(chunks).astype(np.float32)
        audio = soften(audio, self.sample_rate, c.softening_hz)
        return audio, self.sample_rate


def soften(audio: np.ndarray, sample_rate: int, cutoff_hz: float) -> np.ndarray:
    """Gentle one-pole low-pass (applied forwards and backwards, so no delay)."""
    if cutoff_hz <= 0 or cutoff_hz >= sample_rate / 2 or audio.size == 0:
        return audio
    alpha = float(np.exp(-2.0 * np.pi * cutoff_hz / sample_rate))
    try:
        from scipy.signal import filtfilt

        out = filtfilt([1.0 - alpha], [1.0, -alpha], audio).astype(np.float32)
    except Exception:
        out = audio.copy()
        for _ in range(2):  # forwards, then backwards
            prev = 0.0
            for i in range(out.size):
                prev = (1.0 - alpha) * out[i] + alpha * prev
                out[i] = prev
            out = out[::-1]
    peak = float(np.max(np.abs(out))) or 1.0
    return out * min(1.0, 0.95 / peak) if peak > 0.95 else out


def model_path(name: str = DEFAULT_VOICE) -> Path:
    return VOICE_DIR / f"{name}.onnx"


def load_voice(name: Optional[str] = None, cadence: Cadence = BAYMAX) -> Optional[HiroVoice]:
    """Loads the Baymax-style voice, or returns None (with a log line) if unavailable."""
    name = name or DEFAULT_VOICE
    path = model_path(name)
    if not path.exists() or not Path(str(path) + ".json").exists():
        print(f"[HiroVoice] Voice model {path} not installed; using the classic voice. "
              "Install it with: python tools/install_hiro_voice.py")
        return None
    try:
        from piper_tts import PiperVoice
    except ImportError:
        try:
            from piper import PiperVoice  # piper-tts before 1.4
        except ImportError:
            print("[HiroVoice] piper-tts is not installed; using the classic voice. "
                  "Install it with: python tools/install_hiro_voice.py")
            return None
    try:
        return HiroVoice(PiperVoice.load(str(path)), name, cadence)
    except Exception as e:
        print(f"[HiroVoice] Could not load {path}: {e}; using the classic voice.")
        return None
