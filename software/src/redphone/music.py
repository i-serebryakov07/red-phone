"""The waiting music. The melodies are in the public domain, and this file makes their sound."""

from functools import lru_cache

import numpy as np

from .sound import to_pcm
from .station import RATE

LEVEL = 0.35  # Peak. The music is quieter than a voice.
NAMES = {name: index for index, name in enumerate(("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"))}


def notes(text):
    """Read steps such as `E5 D#5 - A4+C5`. A hyphen makes the last note longer. A dot is a pause."""
    steps = []
    for step in text.split():
        if step == "-":
            steps[-1][1] += 1
        else:
            steps.append([[] if step == "." else [frequency(name) for name in step.split("+")], 1])
    return steps


def frequency(name):
    return 440 * 2 ** ((NAMES[name[:-1]] + 12 * int(name[-1]) - 57) / 12)


def pluck(pitch, seconds):
    """Make one note that sounds like an electric piano."""
    time = np.arange(int(RATE * seconds)) / RATE
    sound = sum(level * np.sin(2 * np.pi * pitch * n * time) * np.exp(-time * (1.6 + n))
                for n, level in ((1, 1), (2, 0.45), (3, 0.2), (4, 0.1)) if pitch * n < 3400)
    return sound * np.minimum(time / 0.006, 1) * np.minimum((seconds - time) / 0.05, 1)


def render(step_seconds, *voices):
    """Mix the voices. Each one is a text for `notes` and a level."""
    parsed = [(notes(text), level) for text, level in voices]
    total = max(sum(length for _, length in steps) for steps, _ in parsed)
    sound = np.zeros(int(RATE * (total * step_seconds + 1)))
    for steps, level in parsed:
        position = 0
        for pitches, length in steps:
            start = int(RATE * position * step_seconds)
            for pitch in pitches:
                note = level * pluck(pitch, length * step_seconds + 0.6)[:len(sound) - start]
                sound[start:start + len(note)] += note
            position += length
    end = int(RATE * total * step_seconds)
    sound[:len(sound) - end] += sound[end:]  # The last notes continue in the first ones.
    return sound[:end]


def canon():
    """Canon in D by Johann Pachelbel."""
    chords = ["D4 F#4 A4 F#4", "A4 C#5 E5 C#5", "B4 D5 F#5 D5", "F#4 A4 C#5 A4",
              "G4 B4 D5 B4", "D4 F#4 A4 F#4", "G4 B4 D5 B4", "A4 C#5 E5 C#5"]
    slow = "F#5 - - - E5 - - - D5 - - - C#5 - - - B4 - - - A4 - - - B4 - - - C#5 - - -"
    middle = "D5 - F#5 - A5 - G5 - F#5 - D5 - F#5 - E5 - D5 - B4 - D5 - A5 - G5 - B5 - A5 - G5 -"
    fast = ("F#5 D5 E5 C#6 D6 F#6 A6 A5 B5 G5 A5 F#5 D5 D6 D6 C#6 "
            "B5 A5 G5 F#5 F#5 E5 D5 C#5 D5 E5 F#5 G5 A5 G5 F#5 E5")
    return render(0.27, (" ".join(chords * 3), 0.35), (f"{slow} {middle} {fast}", 0.8))


def elise():
    """Für Elise by Ludwig van Beethoven."""
    theme = "E5 D#5 E5 D#5 E5 B4 D5 C5 A4 - . C4 E4 A4 B4 - . E4 G#4 B4 C5 - . E4 "
    end = "E5 D#5 E5 D#5 E5 B4 D5 C5 A4 - . C4 E4 A4 B4 - . E4 C5 B4 A4 - - - "
    middle = "B4 C5 D5 E5 - - G4 F5 E5 D5 - - F4 E5 D5 C5 - - E4 D5 C5 B4 - . E4 E5 . . E5 E6 . . D#5 "
    return render(0.21, (theme + end + middle + theme + end, 0.8))


@lru_cache
def loop(name) -> bytes:
    """Return the melody in the station format."""
    sound = {"canon": canon, "elise": elise}[name]()
    return to_pcm(sound * LEVEL / np.abs(sound).max())
