"""The fixed phrases and their prepared sound."""

import asyncio

import numpy as np

from redphone import phrases
from redphone.calls import Approval, Bridge, EventIn, Hello, Question, spoken_text
from redphone.claude import approval as claude_approval
from redphone.phrases import Fixed
from redphone.speech import SpeechWorker
from redphone.store import Project, Settings


class Voice:
    """A model that records the texts. Its first try for a phrase is too long."""

    def __init__(self):
        self.texts = []

    def stream(self, text, model, voice, *_):
        self.texts.append(text)
        seconds = 60 if self.texts.count(text) == 1 else 1
        yield 1000, np.ones(1000 * seconds, np.float32) / 2, {"model": model}


def with_worker(folder, check, **settings):
    current = Settings(projects=[Project(agent="codex", name="Site", folder="web")], **settings)

    async def main():
        voice = Voice()
        worker = SpeechWorker(voice, lambda: current, folder)
        try:
            async with asyncio.timeout(5):
                await check(worker, voice, current)
        finally:
            worker.close()

    asyncio.run(main())


async def idle():
    pass


async def prepare_all(worker):
    task = asyncio.create_task(worker.prepare(idle))
    while worker.prepared.missing():
        await asyncio.sleep(0.005)
    task.cancel()


def test_prepared_phrases_need_no_model(tmp_path):
    async def check(worker, voice, settings):
        await prepare_all(worker)
        texts = phrases.all_texts(settings)
        assert set(voice.texts) == set(texts) and "Site." in texts and "Семь." in texts
        assert len(worker.prepared.clip(Fixed("Семь.")).samples) == 1000, "A long result gets another try."
        voice.texts.clear()

        parts = [phrases.fixed("Number", "ru"), *phrases.digits("12", "ru"), phrases.fixed("is not in use.", "ru")]
        phrase = worker.speak(parts)
        assert phrase.blocks, "The sound starts before the event loop runs."
        await phrase.finished()
        assert phrase.complete and len(phrase.blocks) == 4 and not voice.texts

        mixed = worker.speak([phrases.name("Codex"), "Готово.", "Ещё текст.", phrases.fixed("Press 0 to deny.", "ru")])
        assert len(mixed.blocks) == 1
        await mixed.finished()
        assert voice.texts == ["Готово. Ещё текст."] and len(mixed.blocks) == 3

    with_worker(tmp_path / "voice", check)


def test_a_missing_phrase_and_a_new_voice_use_the_model(tmp_path):
    async def check(worker, voice, settings):
        await prepare_all(worker)
        settings.voice = "Serena"
        voice.texts.clear()
        await worker.speak(phrases.fixed("Say the task.", "ru")).finished()
        assert voice.texts == ["Говорите задачу."]
        settings.voice = "Ryan"
        assert not worker.prepared.missing(), "The files of the first voice stay."
        settings.phone_language = "en"
        missing = worker.prepared.missing()
        assert "Say the task." in missing and "Site." not in missing

    with_worker(tmp_path / "voice", check)


def test_without_a_folder_all_texts_use_the_model():
    async def check(worker, voice, settings):
        await worker.speak(phrases.fixed("Say the task.", "en")).finished()
        assert voice.texts == ["Say the task."] and worker.prepared.missing() == []

    with_worker(None, check)


def event(**content):
    async def make():
        bridge = Bridge()
        session = bridge.open_session(Hello(agent="codex", project="web"), None)
        second = bridge.open_session(Hello(agent="codex", project="web"), None)
        return [bridge.add_event(item, EventIn(event_id="e", **content)) for item in (session, second)]
    return asyncio.run(make())


def test_spoken_parts():
    first, second = event(kind="approval", approval=Approval(title="Run a command", subject="npm  test", detail="x"))
    parts = spoken_text(first, "ru", "Site")
    assert parts == ["Codex.", "Site.", "просит разрешение.", "Выполнить команду.", "npm test", "Подробности на экране."]
    assert [isinstance(part, Fixed) for part in parts] == [True, True, True, True, False, True]
    assert spoken_text(second, "en")[:3] == ["Codex.", "web.", "Two."]
    long, _ = event(kind="question", questions=[Question(text="x" * 700)])
    assert spoken_text(long, "en")[-1] == "Please read the question on screen."
    empty, _ = event(kind="result", text="")
    assert spoken_text(empty, "ru")[-1] == "Работа закончена."


def test_all_titles_and_errors_have_a_translation():
    for tool in ("Bash", "Edit", "Write", "Read", "NotebookEdit", "WebFetch", "WebSearch", "ExitPlanMode"):
        assert f"{claude_approval(tool, {})['title']}." in phrases.RUSSIAN
    from redphone.voice import FAILED

    assert set(FAILED.values()) <= set(phrases.RUSSIAN)
    assert phrases.fixed("Another text", "ru") == "Another text"
