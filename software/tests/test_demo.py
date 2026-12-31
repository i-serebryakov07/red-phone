"""The stories of the debug mode."""

import asyncio

import pytest

from redphone import demo
from redphone.calls import Bridge
from redphone.demo import STORIES, Theater, lines


class Speech:
    def __init__(self):
        self.lines = []

    async def prepare_lines(self, texts):
        self.lines = texts


def play(check, monkeypatch, name, language="en", video=False):
    """Run a story without delays."""
    async def work(self, seconds=0):
        await asyncio.sleep(0)
    monkeypatch.setattr(demo.Scene, "work", work)

    async def main():
        bridge = Bridge()
        theater = Theater(bridge, Speech())
        theater.start(name, language, video)
        async with asyncio.timeout(3):
            await check(bridge, theater)
            await theater.task
        assert theater.state is None and not bridge.sessions, "The agents leave after the hangup."

    asyncio.run(main())


async def event(bridge, kind):
    """Wait for the next event on the line."""
    while not (current := bridge.current()) or current.kind != kind:
        await bridge.changed.wait()
    return current


async def pickup(bridge):
    while bridge.line != "ringing":
        await bridge.changed.wait()
    bridge.pickup()


@pytest.mark.parametrize("target, allow, expected", [
    ("Staging", True, "on staging"), ("Production", True, "in production"), ("Staging", False, "did not deploy"),
])
def test_release(monkeypatch, target, allow, expected):
    async def check(bridge, theater):
        await pickup(bridge)
        await bridge.answer((await event(bridge, "question")).id, [target])
        approval = await event(bridge, "approval")
        assert approval.approval.subject == f"deploy {target.lower()}"
        await bridge.decide(approval.id, allow)
        assert expected in (await event(bridge, "result")).text
        assert theater.state["step"] == 3
        await bridge.task(bridge.bound.id, "Check the logs")
        assert "Check the logs" in (await event(bridge, "result")).text
        bridge.hangup()

    play(check, monkeypatch, "release")


@pytest.mark.parametrize("answer, allow, expected", [
    ("Roll back", True, "complete"), ("Roll back", False, "did not change"), ("Find the cause", None, "cause"),
])
def test_second_call_at_night(monkeypatch, answer, allow, expected):
    async def check(bridge, theater):
        await pickup(bridge)
        while not bridge.snapshot()["others_waiting"]:
            await bridge.changed.wait()
        await bridge.answer((await event(bridge, "question")).id, [answer])
        if allow is not None:
            await bridge.decide((await event(bridge, "approval")).id, allow)
        assert expected in (await event(bridge, "result")).text
        bridge.skip()
        assert bridge.current().session.project == "catalog"
        bridge.hangup()

    play(check, monkeypatch, "night")


def test_video_mode_ignores_the_answers(monkeypatch):
    async def check(bridge, theater):
        await pickup(bridge)
        assert theater.speech.lines == await lines("release", "ru")
        said = []
        await bridge.answer((await event(bridge, "question")).id, ["Прод"])
        approval = await event(bridge, "approval")
        said.append(approval.approval.subject)
        await bridge.decide(approval.id, False)
        said.append((await event(bridge, "result")).text)
        await bridge.task(bridge.bound.id, "Другая задача")
        said.append((await event(bridge, "result")).text)
        assert all(text in theater.speech.lines for text in said), "All speech is prepared."
        bridge.hangup()

    play(check, monkeypatch, "release", "ru", video=True)


def test_stop_removes_the_agents(monkeypatch):
    async def main():
        bridge = Bridge()
        theater = Theater(bridge, Speech())
        theater.start("night", "ru", False)
        await asyncio.sleep(0.01)
        assert bridge.sessions
        theater.stop()
        await asyncio.sleep(0.01)
        assert not bridge.sessions and theater.state is None

    asyncio.run(main())


def test_each_story_has_both_languages():
    for story in STORIES.values():
        assert len(story["steps"]["en"]) == len(story["steps"]["ru"])
    for name in STORIES:
        english, russian = (asyncio.run(lines(name, language)) for language in ("en", "ru"))
        assert len(english) == len(russian) > 2
