import asyncio
import threading

import numpy as np
import pytest

from redphone.calls import plain
from redphone.models import select_language, sentences
from redphone.sound import RATE, PhoneFilter, to_wav
from redphone.speech import SpeechError, SpeechWorker, read_wav
from redphone.store import Project, Settings


class SlowSpeech:
    """Makes one block each time the test allows it."""

    def __init__(self):
        self.allowed = threading.Semaphore(0)
        self.made = 0
        self.closed = threading.Event()

    def stream(self, text, model, voice, *_):
        try:
            for _ in range(5):
                assert self.allowed.acquire(timeout=3)
                self.made += 1
                yield 24000, np.ones(240, np.float32), {}
                if text == "fail":
                    raise ValueError
        finally:
            self.closed.set()


def with_worker(check):
    async def main():
        speech = SlowSpeech()
        worker = SpeechWorker(speech, Settings)
        try:
            async with asyncio.timeout(5):
                await check(worker, speech)
        finally:
            speech.allowed.release(20)
            worker.close()

    asyncio.run(main())


def test_first_block_does_not_wait_for_the_phrase():
    async def check(worker, speech):
        phrase = worker.speak("text")
        speech.allowed.release()
        await phrase.started()
        assert speech.made == 1 and not phrase.done
        speech.allowed.release(4)
        await phrase.finished()
        assert phrase.complete and len(phrase.wav()) == 44 + 5 * 480
        assert len([block async for block in phrase.stream()]) == 5, "A second reader gets all blocks."

    with_worker(check)


def test_cancel_frees_the_model():
    async def check(worker, speech):
        phrase = worker.speak("text")
        speech.allowed.release()
        await phrase.started()
        phrase.cancel()
        speech.allowed.release()
        await phrase.finished()
        assert speech.closed.is_set() and speech.made <= 2 and not phrase.complete

    with_worker(check)


def test_failure_in_the_middle():
    async def check(worker, speech):
        phrase = worker.speak("fail")
        speech.allowed.release()
        with pytest.raises(SpeechError):
            await phrase.finished()
        assert not phrase.complete

    with_worker(check)


@pytest.mark.parametrize("rate", [24000, 44100])
def test_filter_does_not_depend_on_the_blocks(rate):
    samples = np.random.default_rng(1).normal(0, 0.1, rate).astype(np.float32)

    def convert(size):
        phone = PhoneFilter(rate)
        return b"".join([*(phone.add(samples[i:i + size]) for i in range(0, len(samples), size)), phone.finish()])

    assert len(convert(rate)) == 2 * RATE
    assert convert(rate) == convert(333)


def test_station_recordings_need_no_conversion():
    assert list(read_wav(to_wav(np.arange(4, dtype="<i2").tobytes()))) == [0, 1, 2, 3]
    assert read_wav(b"webm") is None


def test_text_for_the_voice():
    text = "## Done\n\n- **Fixed** `test_a`, see [the log](http://x.test/1)\n\n```py\nx = 1\n```\n| a | b |\n|---|---|\n2 * 3"
    assert plain(text) == "Done Fixed test_a, see the log, a, b, 2 * 3"
    assert sentences("Готово. Тесты прошли, но сборка упала. Что делать?") == [
        "Готово. Тесты прошли, но сборка упала.", "Что делать?"]


@pytest.mark.parametrize("probabilities, default, expected", [
    ({"ru": 0.5, "en": 0.4}, "ru", "ru"),
    ({"ru": 0.3, "en": 0.6}, "ru", "ru"),  # Not clear
    ({"ru": 0.05, "en": 0.6}, "ru", "en"),
    ({"ru": 0.7, "en": 0.1}, "en", "ru"),
    ({"uk": 0.9, "ru": 0.06, "en": 0.01}, "ru", "ru"),  # Other languages do not count.
    ({}, "en", "en"),
])
def test_default_language_wins_without_a_clear_result(probabilities, default, expected):
    assert select_language(probabilities, default) == expected


def test_old_settings_and_the_words_for_the_model():
    old = Settings.model_validate_json('{"language": "", "stt": "tinyasr"}')
    assert (old.language, old.detect_language, old.phone_language, old.stt) == ("ru", True, "ru", "tinyasr")
    settings = Settings(vocabulary=" Tailscale ", projects=[Project(agent="codex", name="Site", folder="web")])
    assert SpeechWorker.words(settings) == "Tailscale, Site"
    assert SpeechWorker.words(Settings()) == ""


def test_recorder_uses_the_settings():
    from redphone.sound import Recorder

    frame = (np.random.default_rng(1).normal(0, 1000, 320)).astype("<i2").tobytes()
    assert Recorder(3000).add(frame) is None
    short, loud = Recorder(300, 0.6), Recorder(3000)
    for sound in [frame] * 20 + [bytes(640)] * 29:
        assert short.add(sound) is None and loud.add(sound) is None
    assert short.add(bytes(640)) and loud.frames is None
