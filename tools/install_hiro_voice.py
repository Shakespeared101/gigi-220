#!/usr/bin/env python3
"""
Installs Hiro's Baymax-style voice on the robot: the piper-tts package and a
Piper voice model in Resources/piper/.

    python tools/install_hiro_voice.py                 # en_US-norman-medium (default)
    python tools/install_hiro_voice.py en_US-john-medium en_GB-alan-medium
    python tools/install_hiro_voice.py --sample        # also writes sample WAVs

Needs internet (about 60 MB per voice). Restart the daemon afterwards:
    sudo systemctl restart gigi-bluetooth
"""

import argparse
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VOICE_DIR = ROOT / "Resources" / "piper"
BASE_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0"


def voice_url(name: str) -> str:
    # en_US-norman-medium -> en/en_US/norman/medium/en_US-norman-medium.onnx
    locale, speaker, quality = name.split("-")
    return f"{BASE_URL}/{locale.split('_')[0]}/{locale}/{speaker}/{quality}/{name}.onnx"


def download(url: str, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size > 0:
        print(f"  already have {dest.name}")
        return
    print(f"  downloading {url}")
    tmp = dest.with_suffix(dest.suffix + ".part")
    urllib.request.urlretrieve(url, tmp)
    tmp.replace(dest)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("voices", nargs="*", default=["en_US-norman-medium"])
    parser.add_argument("--sample", action="store_true", help="write a sample WAV per voice to /tmp")
    parser.add_argument("--skip-pip", action="store_true")
    args = parser.parse_args()

    if not args.skip_pip:
        print("Installing piper-tts ...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "piper-tts>=1.3"])

    VOICE_DIR.mkdir(parents=True, exist_ok=True)
    for name in args.voices:
        print(f"Voice {name}:")
        url = voice_url(name)
        download(url, VOICE_DIR / f"{name}.onnx")
        download(url + ".json", VOICE_DIR / f"{name}.onnx.json")

    if args.sample:
        sys.path.insert(0, str(ROOT / "src"))
        import importlib.util
        import soundfile as sf

        spec = importlib.util.spec_from_file_location("hiro_voice", ROOT / "src/gigi/expression/hiro_voice.py")
        hiro_voice = importlib.util.module_from_spec(spec)
        sys.modules["hiro_voice"] = hiro_voice
        spec.loader.exec_module(hiro_voice)
        text = ("Hello. I am Hero Hamada, your personal first aid companion. "
                "On a scale of one to ten, how would you rate your pain?")
        for name in args.voices:
            voice = hiro_voice.load_voice(name)
            if voice:
                audio, sr = voice.synthesize(text)
                out = Path("/tmp") / f"hiro-{name}.wav"
                sf.write(out, audio, sr)
                print(f"Sample: {out}  (play with: aplay {out})")

    print("Done. Restart Hiro: sudo systemctl restart gigi-bluetooth")
    return 0


if __name__ == "__main__":
    sys.exit(main())
