"""Make synthetic speech faster: shorten the pauses, then change the tempo without a change of the pitch."""

from time import perf_counter

import numpy as np

STEP_SECONDS = 0.01
QUIET = 0.01  # RMS of a pause. Speech from the models has an RMS of 0.05 or more.
KEEP_SECONDS = 0.16  # The longest pause that stays
EDGE_SECONDS = 0.03  # Keep the soft start and end of a word.
LETTERS = 13  # Letters in one second of speech, without the long pauses
FASTEST_LETTERS = 18  # A complete reading is not shorter than this.
END_SECONDS = 1.2  # After a complete reading, a pause of this length is the end.


class Pauses:
    """Shorten the pauses in a stream. Remove the pause at the start and at the end."""

    def __init__(self, rate):
        self.step = round(rate * STEP_SECONDS)
        self.keep, self.edge = round(KEEP_SECONDS / STEP_SECONDS), round(EDGE_SECONDS / STEP_SECONDS)
        self.waiting = np.zeros(0, np.float32)
        self.pause = []  # Quiet steps after the last speech
        self.started = False
        self.breaks = 0  # Pauses that speech followed

    def add(self, samples):
        self.waiting = np.concatenate([self.waiting, samples])
        count = len(self.waiting) // self.step
        steps = self.waiting[:count * self.step].reshape(count, self.step)
        self.waiting = self.waiting[count * self.step:]
        output = []
        for step in steps:
            if np.sqrt(np.mean(step ** 2)) < QUIET:
                self.pause.append(step)
                continue
            if not self.started:
                output += self.pause[-self.edge:]
            elif len(self.pause) > self.keep:
                self.breaks += 1
                half = self.keep // 2
                output += [*self.pause[:half], *self.pause[-half:]]
            else:
                output += self.pause
            self.started, self.pause = True, []
            output.append(step)
        return np.concatenate(output) if output else np.zeros(0, np.float32)

    def finish(self):
        """Return the soft end of the last word."""
        if not self.started:
            return np.zeros(0, np.float32)
        return np.concatenate([*self.pause[:self.edge], np.zeros(0, np.float32)])


class Tempo:
    """Change the tempo of a stream with WSOLA: overlap parts that fit together."""

    def __init__(self, rate, speed):
        self.half = round(rate * 0.015)  # Half of a window of 30 ms
        self.search = round(rate * 0.008)
        self.window = np.hanning(2 * self.half + 1)[:-1].astype(np.float32)
        self.speed = speed
        self.waiting = np.zeros(self.search, np.float32)
        self.offset = -self.search  # The input position of the first waiting sample
        self.position = 0.0
        self.tail = np.zeros(self.half, np.float32)  # The second half of the last window
        self.natural = None  # The input that follows the last window
        self.received = self.made = 0

    def add(self, samples):
        self.received += len(samples)
        self.waiting = np.concatenate([self.waiting, samples])
        output = []
        while True:
            start = round(self.position) - self.offset
            # The next window and its natural continuation must be there.
            if start + self.search + 3 * self.half > len(self.waiting):
                break
            if self.natural is not None:
                area = self.waiting[start - self.search:start + self.search + self.half]
                match = np.correlate(area, self.natural, "valid")
                energy = np.convolve(area ** 2, np.ones(self.half, np.float32), "valid")
                start += int(np.argmax(match / np.sqrt(energy + 1e-6))) - self.search
            part = self.waiting[start:start + 2 * self.half] * self.window
            if self.natural is None:
                part[:self.half] = self.waiting[start:start + self.half]  # No fade at the start
            output.append(self.tail + part[:self.half])
            self.tail = part[self.half:]
            self.natural = self.waiting[start + self.half:start + 2 * self.half]
            self.position += self.half * self.speed
            drop = round(self.position) - self.search - self.offset
            if drop > 0:
                self.waiting, self.offset = self.waiting[drop:], self.offset + drop
        self.made += sum(map(len, output))
        return np.concatenate(output) if output else np.zeros(0, np.float32)

    def finish(self):
        rest = round(self.received / self.speed) - self.made
        return self.add(np.zeros(4 * self.half + 2 * self.search + round(self.half * self.speed) * 2,
                                 np.float32))[:max(rest, 0)]


class Pace:
    """Both steps for one phrase."""

    def __init__(self, rate, speed):
        self.pauses = Pauses(rate)
        self.tempo = Tempo(rate, speed) if speed != 1 else None

    def add(self, samples):
        samples = self.pauses.add(samples)
        return self.tempo.add(samples) if self.tempo else samples

    def finish(self):
        samples = self.pauses.finish()
        return np.concatenate([self.tempo.add(samples), self.tempo.finish()]) if self.tempo else samples


def paced(blocks, rate, text, speed, ahead=float("inf")):
    """Yield faster speech without gaps in a word.

    The model is slower than fast speech. The first `ahead` seconds of the player have other sound. After them, a
    block leaves only if the model stays ahead until the end, or if a pause of the voice follows it.
    """
    pace = Pace(rate, speed)
    start = perf_counter()
    sound_end = start + ahead  # The player is silent after this time.
    made = held_seconds = 0.0
    held = []
    expected = len(text) / LETTERS / speed

    def release():
        nonlocal sound_end, held_seconds
        block = np.concatenate(held)
        sound_end = max(sound_end, perf_counter()) + held_seconds
        held.clear()
        held_seconds = 0.0
        return block

    try:
        for samples in blocks:
            breaks = pace.pauses.breaks
            samples = pace.add(samples)
            if pace.pauses.breaks > breaks and held:
                yield release()  # The next words can come later.
            if len(samples):
                held.append(samples)
                made += len(samples) / rate
                held_seconds += len(samples) / rate
                now = perf_counter()
                left = max(expected - made, 0)  # Seconds of sound that the model still makes
                margin = len(samples) / rate  # The last block must be there before its time.
                if left * (now - start) / made <= max(sound_end - now, 0) + held_seconds + max(left - margin, 0):
                    yield release()
            quiet = len(pace.pauses.pause) * STEP_SECONDS
            if quiet >= END_SECONDS and made * speed >= len(text) / FASTEST_LETTERS:
                break  # The model sometimes continues after the text.
        held.append(pace.finish())
        held_seconds += len(held[-1]) / rate
        yield release()
    finally:
        blocks.close()
