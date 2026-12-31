"""Faster speech without gaps."""

import numpy as np

from redphone import pace
from redphone.pace import Pace, paced

RATE = 16000


def voice(seconds):
    return (0.3 * np.sin(2 * np.pi * 200 * np.arange(round(RATE * seconds)) / RATE)).astype(np.float32)


def silence(seconds):
    return np.zeros(round(RATE * seconds), np.float32)


def test_pauses_and_tempo():
    sound = np.concatenate([silence(0.5), voice(1), silence(2), voice(1), silence(1)])
    for speed in (1, 1.25, 1.5):
        item = Pace(RATE, speed)
        result = np.concatenate([*(item.add(part) for part in np.array_split(sound, 37)), item.finish()])
        assert abs(len(result) / RATE - 2.2 / speed) < 0.06
        first = result[RATE // 10:RATE // 2]
        spectrum = np.abs(np.fft.rfft(first))
        assert abs(spectrum.argmax() * RATE / len(first) - 200) < 5, "The pitch stays."
        assert np.sqrt((first ** 2).mean()) > 0.19, "The parts fit together."


def test_silence_only():
    assert not len(np.concatenate(list(paced(iter_blocks([silence(1)]), RATE, "a", 1.25))))


def iter_blocks(blocks):
    yield from blocks


def play(monkeypatch, blocks, text, ahead, cost):
    """Run `paced` with a model that needs `cost` seconds for a block. Return the time and length of each release."""
    clock = [0.0]
    monkeypatch.setattr(pace, "perf_counter", lambda: clock[0])

    def model():
        for block in blocks:
            clock[0] += cost
            yield block

    return [(clock[0], len(block) / RATE) for block in paced(model(), RATE, text, 1.0, ahead)]


def test_a_slow_model_leaves_no_gap_in_a_sentence(monkeypatch):
    text = "x" * 130  # 10 seconds of speech
    sentence = [voice(1)] * 5
    blocks = [*sentence, silence(0.5), *sentence]
    released = play(monkeypatch, blocks, text, 0, 1.3)
    assert released[0][0] < 10, "The first sentence does not wait for the end."
    end = 0
    gaps = 0
    for time, seconds in released:
        gaps += time > end + 0.01 and end > 0
        end = max(end, time) + seconds
    assert gaps <= 1, "A gap is possible only at the pause."
    assert play(monkeypatch, blocks, text, 6, 1.3)[0][0] < 2, "Other sound gives the model time."
    assert play(monkeypatch, blocks, text, 0, 0.5)[0][0] == 0.5, "A fast model starts at once."


def test_the_end_after_a_complete_reading():
    made = []

    def model(first):
        for block in (voice(first), silence(1.3), voice(1), voice(1)):
            made.append(block)
            yield block

    paced_seconds = [sum(map(len, paced(model(seconds), RATE, "x" * 18, 1.0))) / RATE for seconds in (1.5, 0.5)]
    assert paced_seconds[0] < 1.6, "The sound after the text goes away."
    assert paced_seconds[1] > 2.5, "An incomplete reading continues after the pause."
