"""The real script of the skill `call-user` against the socket of the Bridge."""

import asyncio
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

import pytest

from redphone import skill
from redphone.agent_calls import AgentCalls, project_folder
from redphone.calls import Bridge, Hello
from redphone.claude import ClaudeHooks
from redphone.server import create_app
from redphone.station import VirtualStation
from test_bridge import FakeSpeech
from test_claude import until

SCRIPT = Path(__file__).parents[1] / "skill/call-user/call.py"


class Caller:
    def __init__(self, folder):
        self.path = f"{folder}/s"
        self.bridge = Bridge()
        self.reason = ""
        self.known = {}
        calls = AgentCalls(self.bridge, lambda: self.reason, lambda: "/", lambda *key: self.known.get(key))
        self.hooks = ClaudeHooks(self.bridge, self.path, calls)

    async def start(self, *arguments):
        environment = {key: value for key, value in os.environ.items() if key != "CODEX_THREAD_ID"}
        return await asyncio.create_subprocess_exec(
            sys.executable, SCRIPT, *arguments, stdout=asyncio.subprocess.PIPE,
            env={**environment, "REDPHONE_SOCKET": self.path, "CLAUDE_CODE_SESSION_ID": "s1"})


async def result(process):
    async with asyncio.timeout(5):
        output, _ = await process.communicate()
    assert process.returncode == 0
    return json.loads(output)


def with_caller(check):
    folder = tempfile.mkdtemp(dir="/tmp")  # The path of a Unix socket must be short.

    async def main():
        caller = Caller(folder)
        server = asyncio.create_task(caller.hooks.run())
        try:
            await until(lambda: caller.hooks.server)
            await check(caller)
        finally:
            server.cancel()
            await asyncio.gather(server, return_exceptions=True)
    try:
        asyncio.run(main())
    finally:
        shutil.rmtree(folder)


def test_answer_returns_to_the_command():
    async def check(caller):
        bridge = caller.bridge
        process = await caller.start("Start it?", "--option", "Yes", "--option", "Later")
        await until(lambda: bridge.ringing)
        event = bridge.ringing
        assert event.session.agent == "claude" and event.questions[0].options == ["Yes", "Later"]
        bridge.pickup()
        assert await bridge.answer(event.id, ["Later"]) == "delivered"
        assert await result(process) == {"status": "answered", "answer": "Later"}
        await until(lambda: not bridge.sessions)
        assert bridge.line == "off_hook"

        process = await caller.start("And now?")
        await until(lambda: bridge.current())  # No ring, because the user is still on the line.
        bridge.hangup()
        assert await result(process) == {"status": "hung_up"}
    with_caller(check)


def test_missed_and_stopped_calls_end():
    async def check(caller):
        caller.bridge.ring_seconds = 0.05
        assert await result(await caller.start("Anybody?")) == {"status": "missed"}
        caller.bridge.ring_seconds = 30
        process = await caller.start("Anybody?")
        await until(lambda: caller.bridge.ringing)
        process.kill()
        await until(lambda: not caller.bridge.sessions)
        assert caller.bridge.line == "on_hook"
    with_caller(check)


def test_a_phone_that_cannot_ring_ends_the_call_at_once(tmp_path):
    async def check(caller):
        caller.reason = "The phone is off or not connected."
        assert await result(await caller.start("Hi")) == {"status": "unavailable", "reason": caller.reason}
        assert (await result(await caller.start("x" * 601)))["status"] == "invalid"
        assert not caller.bridge.sessions
        caller.path = str(tmp_path / "none")
        assert (await result(await caller.start("Hi")))["status"] == "unavailable"
    with_caller(check)


def test_call_uses_the_session_that_is_on_the_line():
    async def check(caller):
        async def send(_message):
            raise AssertionError("The answer must go to the command.")

        bridge = caller.bridge
        session = caller.known["claude", "s1"] = bridge.open_session(Hello(agent="claude", project="proj"), send)
        bridge.pickup(session.id)
        process = await caller.start("Which one?")
        await until(lambda: bridge.current())
        assert await bridge.answer(bridge.current().id, ["This one"]) == "delivered"
        assert (await result(process))["answer"] == "This one"
        assert bridge.bound is session
    with_caller(check)


def test_reasons_of_the_application():
    async def check():
        station = VirtualStation()
        hub = create_app(speech=FakeSpeech(), station=station).state.hub
        reason = hub.claude.agent_calls.unavailable
        assert "off" in reason(), "The application has no phone call yet."
        hub.call = type("Call", (), {"station": station})()
        assert "off" in reason()
        station.attach()
        assert reason() == ""
        hub.settings.do_not_disturb = True
        assert "disturb" in reason()
    asyncio.run(check())


def test_project_folder():
    assert project_folder("/w/red-phone/software/src", "/w") == "red-phone"
    assert project_folder("/other/place", "/w") == "place"


def test_skill_switch(tmp_path):
    assert not skill.is_on(tmp_path)
    skill.switch(True, tmp_path)
    skill.switch(True, tmp_path)
    assert skill.is_on(tmp_path)
    assert (tmp_path / ".claude/skills/call-user/SKILL.md").exists()
    skill.switch(False, tmp_path)
    assert not skill.is_on(tmp_path) and skill.SOURCE.exists()
    (tmp_path / ".agents/skills/call-user").mkdir()
    with pytest.raises(skill.SkillError):
        skill.switch(True, tmp_path)
    assert not (tmp_path / ".claude/skills/call-user").exists()
