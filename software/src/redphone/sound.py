"""Sound processing for the phone line."""

from collections import deque
import io
import wave

import numpy as np

from .speech import MAX_RECORD_SECONDS
from .station import RATE

SPEECH_PEAK = 0.95  # Part of the station limit of 0.9 V
SPEECH_LEVEL = 0.5  # RMS before the limiter
FIRST_PEAK = 0.3  # The expected peak of a voice, until a block is louder

# RMS at 300-3400 Hz. On the VEF, noise gave 40-230 and speech gave 800-14000.
# Handling of the handset is loud below 300 Hz.
# The user can change the limit in the settings.
SPEECH_RMS = 300
FRAME_SECONDS = 0.02
START_FRAMES = 5  # Loud frames in the last START_WINDOW frames
START_WINDOW = 8
END_SECONDS = 1.2
PRE_ROLL_FRAMES = 20


def to_pcm(samples):
    return (samples * 32767).astype("<i2").tobytes()


def tone(frequency, seconds, level=0.15):
    time = np.arange(int(RATE * seconds)) / RATE
    samples = level * np.sin(2 * np.pi * frequency * time)
    fade = min(len(samples) // 2, RATE // 200)
    samples[:fade] *= np.linspace(0, 1, fade)
    samples[-fade:] *= np.linspace(1, 0, fade)
    return to_pcm(samples)


def compress(samples):
    """Make quiet parts of the speech louder. The input peak is 1."""
    window = np.hanning(RATE * 80 // 1000 + 1)
    level = np.sqrt(np.convolve(samples ** 2, window / window.sum(), "same")[:len(samples)])
    gain = np.minimum(SPEECH_LEVEL / np.maximum(level, 1e-4), 4)
    gain *= np.minimum(level / 0.02, 1)  # Keep the pauses quiet.
    return np.tanh(samples * gain / 0.9)


class PhoneFilter:
    """Convert speech with a rate of 16 kHz or more to the station format, block by block.

    Each step uses the sound before and after the block, so the blocks fit together.
    """

    BLOCK = 0.2  # Seconds
    MARGIN = 0.1

    def __init__(self, rate):
        self.rate = rate
        self.block, self.margin = round(rate * self.BLOCK), round(rate * self.MARGIN)
        self.waiting = np.zeros(self.margin, np.float32)  # It starts with the margin of the next block.
        self.received = self.made = 0  # Samples at the rate of the input
        self.peak = FIRST_PEAK
        size = self.block + 2 * self.margin
        self.size = round(size * RATE / rate)
        # The phone line carries 300-3400 Hz. Other frequencies only use the range of the DAC.
        # The ear is more sensitive at 1-3 kHz. The slope makes the voice louder at the same peak.
        frequencies = np.arange(self.size // 2 + 1) * RATE / self.size
        self.response = np.clip(frequencies / 800, 0.5, 2) * ((frequencies >= 300) & (frequencies <= 3800))
        fade = np.sin(np.linspace(0, np.pi / 2, self.margin // 2)) ** 2
        self.window = np.ones(size)
        self.window[:len(fade)], self.window[-len(fade):] = fade, fade[::-1]

    def add(self, samples):
        """Return the sound that is ready."""
        self.received += len(samples)
        self.waiting = np.concatenate([self.waiting, samples])
        output = []
        while len(self.waiting) >= self.block + 2 * self.margin:
            output.append(self.convert(self.waiting[:self.block + 2 * self.margin]))
            self.waiting = self.waiting[self.block:]
            self.made += self.block
        return b"".join(output)

    def finish(self):
        """Return the rest of the sound."""
        rest = round((self.received - self.made) * RATE / self.rate)
        self.waiting = np.concatenate([self.waiting, np.zeros(self.block + 2 * self.margin, np.float32)])
        return self.add(np.zeros(0, np.float32))[:2 * rest]

    def convert(self, samples):
        spectrum = np.fft.rfft(samples * self.window)[:len(self.response)]
        shaped = np.fft.irfft(spectrum * self.response, self.size) * self.size / len(samples)
        previous, self.peak = self.peak, max(self.peak, np.abs(shaped).max())
        margin = round(self.margin * RATE / self.rate)
        level = np.interp(np.arange(self.size), [0, margin], [previous, self.peak])  # No step in the volume
        return to_pcm(compress(shaped / level)[margin:-margin] * SPEECH_PEAK)


def to_wav(samples):
    stream = io.BytesIO()
    with wave.open(stream, "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(RATE)
        target.writeframes(samples)
    return stream.getvalue()


def speech_level(frame):
    """Return the RMS value of the speech band."""
    samples = np.frombuffer(frame, "<i2").astype(np.float32)
    window = np.hanning(len(samples))
    power = np.abs(np.fft.rfft(samples * window)) ** 2
    frequencies = np.fft.rfftfreq(len(samples), 1 / RATE)
    band = power[(frequencies >= 300) & (frequencies <= 3400)].sum()
    return np.sqrt(2 * band / len(samples) / (window ** 2).sum())


class Recorder:
    """Find one utterance in the frames from the phone."""

    def __init__(self, threshold=SPEECH_RMS, end_seconds=END_SECONDS):
        self.threshold = threshold
        self.end_seconds = end_seconds
        self.recent = deque(maxlen=PRE_ROLL_FRAMES)
        self.loud = deque(maxlen=START_WINDOW)
        self.frames = None  # A list after the speech starts
        self.quiet = 0

    def add(self, frame):
        """Return the recording after the speech ends."""
        loud = speech_level(frame) >= self.threshold
        if self.frames is None:
            self.recent.append(frame)
            self.loud.append(loud)
            if sum(self.loud) >= START_FRAMES:
                self.frames = list(self.recent)
            return None
        self.frames.append(frame)
        self.quiet = 0 if loud else self.quiet + 1
        if (self.quiet * FRAME_SECONDS >= self.end_seconds or
                len(self.frames) * FRAME_SECONDS >= MAX_RECORD_SECONDS):
            return b"".join(self.frames)
        return None
