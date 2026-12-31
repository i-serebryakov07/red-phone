"""Make the temporary dialogue with local Qwen3-TTS and find the time of each word.

Run it with the speech environment: ../.venv/bin/python voice.py [line ...]
This writes to build/film/voice-local. The film uses the recordings in build/film/voice.
After you replace a WAV file, run: ../.venv/bin/python voice.py --align
"""

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).parent
os.environ.setdefault("HF_HOME", str(ROOT.parent / ".redphone-models"))

import numpy as np
import soundfile as sf

from redphone.models import QwenTTS, WhisperSTT
from redphone.speech import model_path

OUT = ROOT / "build" / "film" / "voice-local"
FINAL = OUT.with_name("voice")  # The ElevenLabs recordings
TAKES = 3


class LargeQwen(QwenTTS):
    repo = "mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-6bit"


LINES = {  # voice, text
    "caller": ("Ryan", "Hey Claude, build me a landing page for Red Phone."),
    "question": ("Serena", "Which theme would you prefer? Press one for light, two for dark."),
    "ready": ("Serena", "Your website is ready."),
}


def trim(audio, rate):
    level = np.abs(audio) > 0.012
    first, last = np.argmax(level), len(level) - np.argmax(level[::-1])
    return audio[max(0, first - int(0.03 * rate)):last + int(0.12 * rate)]


def words(file):
    from mlx_whisper import transcribe

    samples, rate = sf.read(file, always_2d=True)
    samples = samples.mean(axis=1)
    # Whisper reads 16 kHz.
    at = np.arange(0, len(samples) / rate, 1 / 16000)
    audio = np.interp(at, np.arange(len(samples)) / rate, samples).astype(np.float32)
    result = transcribe(audio, path_or_hf_repo=str(model_path(WhisperSTT)), language="en", word_timestamps=True,
                        initial_prompt="Claude, Red Phone.")
    return [dict(word=w["word"].strip(), start=round(float(w["start"]), 3), end=round(float(w["end"]), 3))
            for part in result["segments"] for w in part["words"]]


def make(names):
    tts = LargeQwen()
    tts.load(model_path(LargeQwen))
    for name in names:
        voice, text = LINES[name]
        for take in range(TAKES):
            audio = trim(np.concatenate(list(tts.stream(text, voice))), tts.rate)
            sf.write(OUT / f"{name}-{take}.wav", audio, tts.rate)
    tts.unload()


def heard(file):
    return " ".join(w["word"] for w in words(file))


def plain(text):
    text = text.lower().replace("1", "one").replace("2", "two")
    return "".join(c for c in text if c.isalpha())


def select(names):
    """Keep the calmest take that Whisper hears correctly."""
    for name in names:
        takes = sorted(OUT.glob(f"{name}-*.wav"), key=lambda f: -sf.info(f).duration)
        for file in takes:
            print(name, file.name, f"{sf.info(file).duration:.2f} s", heard(file), flush=True)
        good = [f for f in takes if plain(heard(f)) == plain(LINES[name][1])]
        if not good:
            raise SystemExit(f"No clear take of {name}.")
        (OUT / f"{name}.wav").write_bytes(good[0].read_bytes())


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    if "--align" not in sys.argv:
        chosen = sys.argv[1:] or list(LINES)
        make(chosen)
        select(chosen)
    for folder in (OUT, FINAL):
        if not all((folder / f"{name}.wav").exists() for name in LINES):
            continue
        timing = {name: dict(duration=sf.info(folder / f"{name}.wav").duration, words=words(folder / f"{name}.wav"))
                  for name in LINES}
        (folder / "words.json").write_text(json.dumps(timing, indent=1))
        for name, item in timing.items():
            print(folder.name, name, round(item["duration"], 2), [(w["word"], w["start"]) for w in item["words"]])
