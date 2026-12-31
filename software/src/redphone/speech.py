"""Local speech inference. The application runs the models on one worker thread."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import io
import os
from pathlib import Path
import shutil
import subprocess
from time import perf_counter
import wave

from . import debug
from .models import STT, TTS
from .pace import paced
from .phrases import Prepared, longest

# huggingface_hub reads HF_HOME at import, so set it before the lazy imports below.
os.environ.setdefault("HF_HOME", str(Path(__file__).resolve().parents[2] / ".redphone-models"))

MAX_RECORD_SECONDS = 30
MAX_AUDIO_BYTES = 4 * 1024 * 1024
PART_GAP_SECONDS = 0.12  # Between a prepared sound and the next part
ATTEMPTS = 4  # To prepare one phrase
MODELS = {"tts": TTS, "stt": STT}


class SpeechError(Exception):
    pass


def elapsed(start):
    return round((perf_counter() - start) * 1000)


def model_path(model):
    """Return the folder of a downloaded model, or None."""
    from huggingface_hub import snapshot_download

    try:
        path = Path(snapshot_download(model.repo, allow_patterns=model.files, local_files_only=True))
    except OSError:
        return None
    return path if all((path / name).exists() for name in model.needs) else None


def download_model(model):
    from huggingface_hub import snapshot_download

    snapshot_download(model.repo, allow_patterns=model.files)


def read_wav(data):
    """Return the samples of a 16 kHz mono WAV file, or None for another format. The station sends this format."""
    import numpy as np

    try:
        with wave.open(io.BytesIO(data)) as source:
            if (source.getframerate(), source.getnchannels(), source.getsampwidth()) != (16000, 1, 2):
                return None
            return np.frombuffer(source.readframes(16000 * MAX_RECORD_SECONDS), "<i2")
    except (wave.Error, EOFError):
        return None


def convert(data):
    """Convert a recording of the browser to 16 kHz mono samples."""
    import numpy as np

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        from imageio_ffmpeg import get_ffmpeg_exe

        ffmpeg = get_ffmpeg_exe()
    try:
        completed = subprocess.run(
            [ffmpeg, "-nostdin", "-v", "error", "-protocol_whitelist", "pipe",
             "-i", "pipe:0", "-vn", "-t", str(MAX_RECORD_SECONDS), "-ac", "1",
             "-ar", "16000", "-f", "s16le", "pipe:1"],
            input=data, capture_output=True, check=True, timeout=15,
        )
    except FileNotFoundError as exc:
        raise SpeechError("Install FFmpeg and add it to PATH.") from exc
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise SpeechError("Could not read the recording.") from exc
    return np.frombuffer(completed.stdout, dtype="<i2")


class Speech:
    """The interface between the application and the models in models.py. Use it from one thread."""

    def __init__(self):
        self.active = {}  # Type -> (key, loaded model)

    def model(self, kind, key):
        """Load the model on first use. Return it and the load time in milliseconds."""
        if kind in self.active and self.active[kind][0] == key:
            return self.active[kind][1], 0
        start = perf_counter()
        model = MODELS[kind][key]()
        path = model_path(model)
        if path is None:
            raise SpeechError(f"{model.name} is not on this Mac. Download it in the settings.")
        if kind in self.active:  # Two models of one type use too much memory.
            _, old = self.active.pop(kind)
            if hasattr(old, "unload"):
                old.unload()
        model.load(path)
        self.active[kind] = key, model
        return model, elapsed(start)

    def stream(self, text, key, voice, speed=1.0, ahead=float("inf")):
        """Yield the sample rate, a block of samples, and the metrics. For `ahead`, see `paced`."""
        model, load_ms = self.model("tts", key)
        start = perf_counter()
        first_ms = None
        blocks = model.stream(text, voice if voice in model.voices else model.voices[0])
        for samples in paced(blocks, model.rate, text, speed, ahead):
            if first_ms is None:
                first_ms = elapsed(start)
            yield model.rate, samples, {"model": key, "model_load_ms": load_ms, "first_sound_ms": first_ms,
                                        "inference_ms": elapsed(start)}

    def transcribe(self, data, key, language="ru", detect=True, words=""):
        """Return the text and the metrics. With `detect`, the speech can be in the other language."""
        import numpy as np

        start = perf_counter()
        samples = read_wav(data)
        if samples is None:
            samples = convert(data)
        audio = samples.astype(np.float32) / 32768.0
        if not audio.size or not np.any(audio):
            raise SpeechError("The recording is empty.")
        decode_ms = elapsed(start)

        model, load_ms = self.model("stt", key)
        start = perf_counter()
        text, detected = model.transcribe(audio, language, detect, words)
        return text, {"model": key, "language": detected, "decode_ms": decode_ms, "model_load_ms": load_ms,
                      "inference_ms": elapsed(start)}


class Phrase:
    """Speech that a model makes in the background. A player can start with the first block."""

    def __init__(self):
        self.rate = 0
        self.blocks = []
        self.done = False
        self.error: SpeechError | None = None
        self.cancelled = False
        self.metrics = {}
        self.number = 0  # The recordings of the debug mode have it.
        self.folder = None
        self.changed = asyncio.Event()

    @classmethod
    def of(cls, samples, rate):
        """Return a complete phrase."""
        phrase = cls()
        phrase.add(rate, samples, {})
        phrase.finish()
        return phrase

    @property
    def complete(self):
        return self.done and self.error is None and not self.cancelled

    def notify(self):
        previous, self.changed = self.changed, asyncio.Event()
        previous.set()

    def add(self, rate, samples, metrics):
        self.rate = rate
        self.blocks.append(samples)
        self.metrics = metrics
        self.notify()

    def finish(self, error=None):
        self.done, self.error = True, error
        self.notify()

    def cancel(self):
        """Stop the model after the current block."""
        self.cancelled = True

    @property
    def seconds(self):
        return sum(map(len, self.blocks)) / self.rate if self.rate else 0

    async def started(self):
        """Wait for the first block."""
        async for _ in self.stream():
            return

    async def finished(self):
        async for _ in self.stream():
            pass

    async def stream(self):
        """Yield all blocks from the start. Raise SpeechError if the model failed."""
        index = 0
        while True:
            changed = self.changed
            while index < len(self.blocks):
                yield self.blocks[index]
                index += 1
            if self.done:
                if self.error is not None:
                    raise self.error
                return
            if changed is self.changed:
                await changed.wait()

    def pcm(self):
        import numpy as np

        samples = np.concatenate(self.blocks) if self.blocks else np.zeros(0)
        return (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()

    def wav(self):
        stream = io.BytesIO()
        with wave.open(stream, "wb") as target:
            target.setnchannels(1)
            target.setsampwidth(2)
            target.setframerate(self.rate or 16000)
            target.writeframes(self.pcm())
        return stream.getvalue()


class SpeechWorker:
    """Runs one inference at a time outside the event loop."""

    def __init__(self, speech, settings, folder=None):
        """`folder` gets the prepared phrases."""
        self.speech = speech
        self.prepared = Prepared(folder, settings)
        self.wake = asyncio.Event()  # The settings changed.
        self.settings = settings  # Returns the current settings
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="redphone-speech")
        self.downloads: dict[tuple, str] = {}  # (type, key) -> "loading" or an error

    def close(self):
        self.worker.shutdown(wait=False, cancel_futures=True)

    async def run(self, function, *args):
        try:
            return await asyncio.get_running_loop().run_in_executor(self.worker, function, *args)
        except SpeechError:
            raise
        except ImportError as exc:
            raise SpeechError("Install the speech dependencies with uv sync --extra speech.") from exc
        except Exception as exc:
            raise SpeechError(f"Speech model error: {type(exc).__name__}.") from exc

    def speak(self, parts, voice=None) -> Phrase:
        """Start to make speech from a text or a list of parts. A prepared part needs no model."""
        import numpy as np

        parts = [parts] if isinstance(parts, str) else list(parts)
        text = " ".join(parts)
        steps = []  # Clips and texts. Texts next to each other go to the model together.
        for part in parts:
            clip = None if voice else self.prepared.clip(part)
            if clip is None and steps and isinstance(steps[-1], str):
                steps[-1] += f" {part}"
            else:
                steps.append(str(part) if clip is None else clip)

        def add_clip(clip):
            gap = np.zeros(int(clip.rate * PART_GAP_SECONDS), np.float32)
            return clip.rate, np.concatenate([clip.samples, gap]), {"prepared": True}

        phrase = Phrase()
        phrase.number, phrase.folder = debug.number("said"), debug.place()
        start = perf_counter()
        settings = self.settings()
        loop = asyncio.get_running_loop()

        def work():
            if phrase.cancelled:
                return
            for step in steps:
                if not isinstance(step, str):
                    loop.call_soon_threadsafe(phrase.add, *add_clip(step))
                    continue
                ahead = max(phrase.seconds - (perf_counter() - start), 0)
                blocks = self.speech.stream(step, settings.tts, voice or settings.voice, settings.speech_speed, ahead)
                try:
                    for block in blocks:
                        loop.call_soon_threadsafe(phrase.add, *block)
                        if phrase.cancelled:
                            return
                finally:
                    blocks.close()

        while steps and not isinstance(steps[0], str):
            phrase.add(*add_clip(steps.pop(0)))  # The sound starts before the model works.

        async def follow():
            try:
                if steps:
                    await self.run(work)
            except SpeechError as exc:
                phrase.finish(exc)
            except asyncio.CancelledError:
                phrase.finish(SpeechError("The Bridge stopped."))
                raise
            else:
                phrase.finish()
            finally:
                if debug.run is not None:
                    debug.log("speech", "said", text=text, voice=voice or settings.voice, cancelled=phrase.cancelled,
                              error=phrase.error and str(phrase.error), total_ms=elapsed(start), **phrase.metrics,
                              sound=debug.save(phrase.folder, f"said-{phrase.number:02}-model", phrase.pcm(),
                                               phrase.rate or 16000) if phrase.blocks else "")

        phrase.task = asyncio.create_task(follow())
        return phrase

    async def transcribe(self, data):
        settings = self.settings()
        sound = ""
        if debug.run is not None:
            sound = await asyncio.to_thread(self.save_heard, data)
        start = perf_counter()
        try:
            text, metrics = await self.run(self.speech.transcribe, data, settings.stt, settings.language,
                                           settings.detect_language, self.words(settings))
        except SpeechError as exc:
            debug.log("speech", "not heard", error=str(exc), sound=sound)
            raise
        debug.log("speech", "heard", text=text.strip(), total_ms=elapsed(start), sound=sound, **metrics)
        return text.strip(), metrics

    @staticmethod
    def words(settings):
        """Return the names and terms that the user can say."""
        return ", ".join(filter(None, [settings.vocabulary.strip(), *(project.name for project in settings.projects)]))

    @staticmethod
    def save_heard(data):
        """Keep the samples that the model gets."""
        folder, name = debug.place(), f"heard-{debug.number('heard'):02}"
        try:
            samples = read_wav(data)
            return debug.save(folder, name, (convert(data) if samples is None else samples).tobytes())
        except SpeechError:
            return ""  # The recognition reports it.

    # Prepared phrases

    async def prepare(self, idle):
        """Make the missing phrases, one at a time. `idle` waits until nobody uses the phone."""
        while True:
            self.wake.clear()
            missing = self.prepared.missing()
            if not missing:
                await self.wake.wait()
                continue
            await idle()
            path = self.prepared.path(missing[0])
            try:
                await self.make(missing[0])
            except SpeechError as exc:
                self.prepared.failed.add(path)
                debug.log("speech", "not prepared", text=missing[0], error=str(exc))

    async def make(self, text):
        """Prepare one phrase. Try again if the model adds sounds."""
        import numpy as np

        settings, start = self.settings(), perf_counter()

        def work():
            best = None
            for attempt in range(ATTEMPTS):
                rate, blocks = 0, []
                try:
                    for rate, samples, _ in self.speech.stream(text, settings.tts, settings.voice,
                                                               settings.speech_speed):
                        blocks.append(samples)
                except RuntimeError:  # The model did not finish.
                    if best is None and attempt == ATTEMPTS - 1:
                        raise
                    continue
                samples = np.concatenate(blocks)
                if best is None or len(samples) < len(best[1]):
                    best = rate, samples
                if len(best[1]) <= longest(text) / settings.speech_speed * rate:
                    break
            return best

        rate, samples = await self.run(work)
        now = self.settings()
        if (now.tts, now.voice, now.speech_speed) == (settings.tts, settings.voice, settings.speech_speed):
            self.prepared.save(text, rate, samples)
        debug.log("speech", "prepared", text=text, total_ms=elapsed(start), audio_ms=round(1000 * len(samples) / rate))

    async def prepare_lines(self, texts):
        """Prepare the texts of a demonstration now."""
        if self.prepared.folder is None:
            return
        for text in texts:
            if not self.prepared.path(text).exists():
                await self.make(text)
            self.prepared.lines.add(text)

    def settings_changed(self):
        self.prepared.failed.clear()
        self.wake.set()

    async def warm(self):
        """Load the selected models before the first call."""
        settings = self.settings()
        for kind, key in (("stt", settings.stt), ("tts", settings.tts)):
            try:
                await self.run(self.speech.model, kind, key)
            except SpeechError:
                pass  # The first use reports it.

    # Downloads

    def models(self):
        """Describe all models. This reads the disk."""
        def state(kind, key, model):
            if (kind, key) in self.downloads:
                return self.downloads[kind, key]
            try:
                return "ready" if model_path(model) else "missing"
            except ImportError:
                return "Install the speech dependencies with uv sync --extra speech."

        return {kind: [{"id": key, "name": model.name, "megabytes": model.megabytes,
                        "voices": getattr(model, "voices", []), "state": state(kind, key, model)}
                       for key, model in models.items()] for kind, models in MODELS.items()}

    async def download(self, kind, key):
        if self.downloads.get((kind, key)) == "loading":
            return
        self.downloads[kind, key] = "loading"
        try:
            await asyncio.to_thread(download_model, MODELS[kind][key])
        except Exception as exc:
            self.downloads[kind, key] = f"The download failed: {type(exc).__name__}."
        else:
            del self.downloads[kind, key]


def benchmark(tts_output: Path, stt_input: Path, text: str, language, tts: str, stt: str):
    import numpy as np
    import soundfile as sf

    speech = Speech()
    measurements = []
    for run in ("cold", "warm"):
        blocks = []
        for rate, samples, metrics in speech.stream(text, tts, None):
            blocks.append(samples)
        samples = np.concatenate(blocks)
        sf.write(tts_output, samples, rate, format="WAV")
        measurements.append({"run": run, "stage": "tts", **metrics, "audio_ms": round(len(samples) / rate * 1000)})
    data = stt_input.read_bytes()
    if len(data) > MAX_AUDIO_BYTES:
        raise SpeechError("The recording exceeds 4 MB.")
    for run in ("cold", "warm"):
        transcript, metrics = speech.transcribe(data, stt, language or "ru", language is None)
        measurements.append({"run": run, "stage": "stt", **metrics, "text": transcript})
    return measurements
