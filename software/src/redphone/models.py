"""The speech models. All model-specific code is in this file.

Each model class has `name`, `repo`, `files` (download patterns), `needs` (files that a complete download has),
`megabytes`, `package` (for version reports), and `load(path)`. Speech calls `load` one time before the first use.
The class can have `unload()`.

- A TTS model has `voices` and `stream(text, voice)`. The first voice is the default. `stream` yields blocks of
  float32 samples as soon as they exist. `rate` is the sample rate after `load`.
- An STT model has `transcribe(audio, language, detect, words)`. The audio is 16 kHz mono float32.
  The language is "ru" or "en". With `detect`, the model selects the other one if it is sure.
  `words` has names and terms that help the model. It returns the text and the language.

Import model libraries inside the methods. The Bridge must start without them.
"""

from contextlib import redirect_stdout
from pathlib import Path
import re
import sys
import tempfile

CYRILLIC = re.compile("[а-яё]", re.IGNORECASE)
SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")
NO_SPEECH = 0.6  # Whisper finds no speech above this probability.
SURE = 0.8  # The share of the other language that changes the default
MIN_SENTENCE = 25  # A shorter sentence goes together with the next one.


def select_language(probabilities, default):
    """Return the default language. Return the other one only with a clear result."""
    other = "en" if default == "ru" else "ru"
    here, there = probabilities.get(default, 0), probabilities.get(other, 0)
    return other if there > SURE * (here + there) else default


def sentences(text):
    """Split a text, so the first part is ready early."""
    parts = []
    for part in SENTENCE_END.split(text.strip()):
        if parts and len(parts[-1]) < MIN_SENTENCE:
            parts[-1] += " " + part
        else:
            parts.append(part)
    return parts


class QwenTTS:
    name = "Qwen3-TTS 0.6B"
    repo = "mlx-community/Qwen3-TTS-12Hz-0.6B-CustomVoice-6bit"
    files = ["*.json", "*.safetensors", "*.txt"]
    needs = ["model.safetensors", "speech_tokenizer/model.safetensors"]
    megabytes = 1700
    package = "mlx-audio"
    voices = ["Ryan", "Aiden", "Eric", "Dylan", "Uncle_Fu", "Serena", "Vivian", "Ono_Anna", "Sohee"]
    # A shorter block starts earlier, but each block costs extra work.
    BLOCK_SECONDS = 0.32
    # A low temperature gives calm speech. The model setting of 0.9 sounded drunk and added sounds.
    options = {"temperature": 0.3}
    TOKENS = 12.5  # In one second of sound

    def load(self, path):
        from mlx_audio.tts.utils import load_model

        # mlx-audio prints load messages. Keep stdout clean for the benchmark JSON.
        with redirect_stdout(sys.stderr):
            self.model = load_model(path)
        self.rate = self.model.sample_rate

    def stream(self, text, voice):
        import mlx.core as mx
        import numpy as np

        language = "Russian" if CYRILLIC.search(text) else "English"
        try:
            made, limit = 0, 4 + len(text) / 5  # The model sometimes does not find the end.
            for result in self.model.generate(text, voice=voice, lang_code=language, stream=True,
                                              streaming_interval=self.BLOCK_SECONDS,
                                              max_tokens=round(limit * self.TOKENS), **self.options):
                yield np.asarray(result.audio, dtype=np.float32)
                made += np.size(result.audio) / self.rate
            if made >= limit - 0.2:
                raise RuntimeError("The model did not finish the text.")
        finally:
            mx.clear_cache()

    def unload(self):
        import mlx.core as mx

        del self.model
        mx.clear_cache()


class SupertonicTTS:
    name = "Supertonic 3"
    repo = "Supertone/supertonic-3"
    files = ["config.json", "onnx/*", "voice_styles/*"]
    needs = ["onnx/vector_estimator.onnx", "onnx/text_encoder.onnx", "onnx/duration_predictor.onnx",
             "onnx/vocoder.onnx", "voice_styles/M1.json"]
    megabytes = 385
    package = "supertonic"
    voices = ["M1", "M2", "M3", "M4", "M5", "F1", "F2", "F3", "F4", "F5"]
    PAUSE_SECONDS = 0.25

    def load(self, path):
        from supertonic import TTS

        self.model = TTS(model_dir=path, auto_download=False)
        self.rate = self.model.sample_rate

    def stream(self, text, voice):
        import numpy as np

        style = self.model.get_voice_style(voice_name=voice)
        language = "ru" if CYRILLIC.search(text) else "en"
        for index, sentence in enumerate(sentences(text)):
            if index:
                yield np.zeros(int(self.rate * self.PAUSE_SECONDS), dtype=np.float32)
            samples, _ = self.model.synthesize(sentence, voice_style=style, lang=language)
            yield np.asarray(samples, dtype=np.float32).reshape(-1)


class WhisperSTT:
    name = "Whisper large v3 turbo"
    repo = "mlx-community/whisper-large-v3-turbo"
    files = ["config.json", "weights.safetensors"]
    needs = files
    megabytes = 1600
    package = "mlx-whisper"

    def load(self, path):
        import mlx.core as mx
        from mlx_whisper.transcribe import ModelHolder

        # Warm the same cache that transcribe() uses, so load time is separate.
        ModelHolder.get_model(path, mx.float16)
        self.path = path

    def transcribe(self, audio, language, detect, words):
        from mlx_whisper.transcribe import transcribe

        if detect:
            language = select_language(self.probabilities(audio), language)
        result = transcribe(
            audio, path_or_hf_repo=self.path, task="transcribe", language=language, verbose=None,
            condition_on_previous_text=False, initial_prompt=words or None,
        )
        # The model invents a text such as "Thank you." for a noise.
        speech = any(part["no_speech_prob"] < NO_SPEECH for part in result["segments"])
        return result["text"].strip() if speech else "", result["language"]

    def probabilities(self, audio):
        """Return the probability of each language."""
        import mlx.core as mx
        from mlx_whisper.audio import N_FRAMES, N_SAMPLES, log_mel_spectrogram, pad_or_trim
        from mlx_whisper.transcribe import ModelHolder

        model = ModelHolder.get_model(self.path, mx.float16)
        mel = log_mel_spectrogram(audio, n_mels=model.dims.n_mels, padding=N_SAMPLES)
        return model.detect_language(pad_or_trim(mel, N_FRAMES, axis=-2).astype(mx.float16))[1]

    def unload(self):
        import mlx.core as mx
        from mlx_whisper.transcribe import ModelHolder

        ModelHolder.model = ModelHolder.model_path = None
        mx.clear_cache()


class TinySTT:
    name = "TinyASR"
    repo = "TelegramMessenger/TinyASR"
    files = ["models/en-ru-uk.tzf.gz", "models/silero_vad.onnx.gz"]
    needs = files
    megabytes = 35
    package = "tinyasr"

    def load(self, path):
        from tinyasr import Model

        model, vad = (Path(path) / name for name in self.files)
        self.model = Model(model, vad=vad, offline=True, threads=4)  # The M1 has four fast cores.

    def transcribe(self, audio, language, detect, words):
        """The library cannot use `words`."""
        import soundfile as sf

        # The library reads only files. The system removes this one at once.
        with tempfile.NamedTemporaryFile(suffix=".wav") as recording:
            sf.write(recording.name, audio, 16000, subtype="PCM_16")
            result = self.model.transcribe(recording.name, language=["ru", "en"] if detect else language)
        return result.text.strip(), result.pieces[0].language if result.pieces else language


# The settings select one model of each type. The first one is the default.
TTS = {"qwen": QwenTTS, "supertonic": SupertonicTTS}
STT = {"whisper": WhisperSTT, "tinyasr": TinySTT}
