"""The fixed texts of the phone, and their prepared sound.

The code uses the English text. `fixed` returns it in the language of the phone. A `Fixed` text has a sound file
for each model and voice, so it starts at once. Other text needs the TTS model at that moment.
"""

from collections import namedtuple
import hashlib
import io
import json
from pathlib import Path
import wave

RUSSIAN = {
    # Operator and dialing
    "Operator. What can I do for you?": "Оператор. Слушаю вас.",
    "Not sent. What should I do?": "Не отправлено. Что сделать?",
    "Number": "Номер",
    "is not in use.": "не обслуживается.",
    "Press 1 for the last session. Press 2 for a new one.": "Один — последняя сессия. Два — новая.",
    "Say the task.": "Говорите задачу.",
    # Events
    "asks for permission.": "просит разрешение.",
    "Press 9 to allow. Press 0 to deny.": "Девять — разрешить. Ноль — запретить.",
    "Press 0 to deny.": "Ноль — запретить.",
    "Please decide on screen.": "Решите на экране.",
    "The details are on screen.": "Подробности на экране.",
    "Please read the question on screen.": "Прочитайте вопрос на экране.",
    "The full result is on screen.": "Полный результат на экране.",
    "The round is complete.": "Работа закончена.",
    # Titles of the actions
    "Run a command.": "Выполнить команду.",
    "Change a file.": "Изменить файл.",
    "Change files.": "Изменить файлы.",
    "Write a file.": "Записать файл.",
    "Read a file.": "Прочитать файл.",
    "Change a notebook.": "Изменить блокнот.",
    "Open a web page.": "Открыть страницу в интернете.",
    "Search the web.": "Искать в интернете.",
    "Approve the plan.": "Одобрить план.",
    "Connect to the network.": "Подключиться к сети.",
    "Get more permissions.": "Получить больше прав.",
    "Answer in the terminal.": "Ответить в терминале.",
    # Errors
    "The session does not listen to the phone. Continue at the computer.":
        "Сессия не слушает телефон. Продолжите за компьютером.",
    "The agent is still working.": "Агент ещё работает.",
    "This question is no longer open.": "Этот вопрос уже закрыт.",
    "This request is no longer pending.": "Этот запрос уже закрыт.",
    "This request is not on the line.": "Этого запроса нет на линии.",
    "This session is not on the line.": "Этой сессии нет на линии.",
    "The delivery status is unknown. Check the terminal.": "Неизвестно, дошло ли сообщение. Проверьте терминал.",
    "The operator does not answer.": "Оператор не отвечает.",
    "The operator gave an answer that the phone cannot use.": "Оператор ответил непонятно.",
    "Claude did not start in time.": "Claude не запустился вовремя.",
    "Claude did not answer.": "Claude не ответил.",
    "Claude does not trust this folder yet. Run claude there one time on the Mac.":
        "Claude ещё не доверяет этой папке. Запустите его там один раз на компьютере.",
    "Claude works, but it does not report to the phone. Install the RedPhone plugin.":
        "Claude работает, но не связан с телефоном. Установите плагин.",
    "Codex did not answer.": "Codex не ответил.",
    "Codex did not confirm the start. Look at the screen before you try again.":
        "Codex не подтвердил запуск. Посмотрите на экран.",
    "The Codex App Server did not start.": "Сервер Codex не запустился.",
    "This is a sound test. One, two, three.": "Это проверка звука. Раз, два, три.",
}
DIGITS = {
    "en": ("Zero.", "One.", "Two.", "Three.", "Four.", "Five.", "Six.", "Seven.", "Eight.", "Nine."),
    "ru": ("Ноль.", "Один.", "Два.", "Три.", "Четыре.", "Пять.", "Шесть.", "Семь.", "Восемь.", "Девять."),
}
AGENTS = {"claude": "Claude", "codex": "Codex", "demo": "Demo"}


class Fixed(str):
    """A text with a prepared sound."""


def fixed(text, language):
    """Return a known text in the language of the phone. Return another text without a change."""
    if text not in RUSSIAN:
        return text
    return Fixed(RUSSIAN[text] if language == "ru" else text)


def digits(number, language):
    return [Fixed(DIGITS[language][int(digit)]) for digit in str(number)]


def name(text):
    """Return the name of an agent or a project."""
    return Fixed(f"{text}.")


def all_texts(settings):
    """Return each text that the phone needs with these settings. The most frequent ones come first."""
    language = settings.phone_language
    return list(dict.fromkeys([
        *(name(agent) for agent in ("Claude", "Codex")), *(name(project.name) for project in settings.projects),
        *(fixed(text, language) for text in RUSSIAN), *DIGITS[language]]))


Clip = namedtuple("Clip", "rate samples")


class Prepared:
    """The sound files for one model, its options, and one voice."""

    def __init__(self, folder: Path | None, settings):
        self.folder = folder  # Without a folder, there are no files.
        self.settings = settings  # Returns the current settings
        self.memory = {}
        self.lines = set()  # Other texts with a prepared sound, for a demonstration
        self.failed = set()

    def path(self, text):
        from .models import TTS

        settings = self.settings()
        options = json.dumps(getattr(TTS[settings.tts], "options", {}), sort_keys=True)
        key = hashlib.sha256("\n".join((settings.tts, options, settings.voice, str(settings.speech_speed), text)).encode()).hexdigest()[:24]
        return self.folder / f"{key}.wav"

    def clip(self, text) -> Clip | None:
        import numpy as np

        if self.folder is None or not (isinstance(text, Fixed) or text in self.lines):
            return None
        path = self.path(text)
        if path not in self.memory:
            try:
                with wave.open(str(path)) as source:
                    samples = np.frombuffer(source.readframes(source.getnframes()), "<i2").astype(np.float32) / 32768
                    self.memory[path] = Clip(source.getframerate(), samples)
            except (OSError, EOFError, wave.Error):
                return None
        return self.memory[path]

    def save(self, text, rate, samples):
        from .speech import Phrase

        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.path(text)
        temporary = path.with_suffix(".part")
        temporary.write_bytes(Phrase.of(trim(samples, rate), rate).wav())
        temporary.replace(path)  # A stop of the Bridge leaves no half file.
        self.memory.pop(path, None)

    def remove(self, text):
        self.memory.pop(self.path(text), None)
        self.path(text).unlink(missing_ok=True)
        self.failed.discard(self.path(text))

    def missing(self):
        if self.folder is None:
            return []
        return [text for text in all_texts(self.settings())
                if self.path(text) not in self.failed and not self.path(text).exists()]


def trim(samples, rate):
    """Remove the silence at both ends."""
    import numpy as np

    loud = np.flatnonzero(np.abs(samples) > 0.02 * max(np.abs(samples).max(initial=0), 0.01))
    if not len(loud):
        return samples
    margin = rate * 40 // 1000
    return samples[max(loud[0] - margin, 0):loud[-1] + 2 * margin]


def longest(text):
    """Return the longest time in seconds that a correct reading takes. A TTS model sometimes adds sounds."""
    return 0.8 + len(text) / 9
