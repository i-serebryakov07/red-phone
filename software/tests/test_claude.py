"""The real plugin script against the hook socket of the Bridge."""

import asyncio
from contextlib import suppress
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

from redphone import claude
from redphone.calls import Bridge
from redphone.claude import ClaudeHooks, approval

HOOK = Path(__file__).parents[1] / "claude-plugin/hook.py"


class Hooks:
    """Starts hooks as Claude Code does."""

    def __init__(self, folder):
        self.path = f"{folder}/s"
        self.bridge = Bridge()
        self.claude = ClaudeHooks(self.bridge, self.path)
        self.running = []

    async def start(self, event, *arguments, session="s1", environment=(), **fields):
        process = await asyncio.create_subprocess_exec(
            sys.executable, HOOK, *arguments, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            env={"REDPHONE_SOCKET": self.path, "CLAUDE_CODE_ENTRYPOINT": "cli", "CLAUDE_PID": str(os.getpid()),
                 **dict(environment)})
        self.running.append(process)
        process.stdin.write(json.dumps({"hook_event_name": event, "session_id": session, "cwd": "/w/proj",
                                        **fields}).encode())
        process.stdin.close()
        return process

    async def call(self, event, *arguments, **fields):
        return await output(await self.start(event, *arguments, **fields))

    @property
    def session(self):
        [session] = self.bridge.sessions.values()
        return session

    async def event(self):
        await until(lambda: self.bridge.events)
        [event] = self.bridge.events.values()
        return event


async def output(process):
    async with asyncio.timeout(5):
        text = await process.stdout.read()
        error = await process.stderr.read()
        return await process.wait(), json.loads(text or b"{}"), error.decode()


async def until(condition):
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.01)


def with_hooks(check):
    folder = tempfile.mkdtemp(dir="/tmp")  # The path of a Unix socket must be short.

    async def main():
        hooks = Hooks(folder)
        server = asyncio.create_task(hooks.claude.run())
        try:
            await until(lambda: hooks.claude.server)
            await check(hooks)
        finally:
            for process in hooks.running:
                with suppress(ProcessLookupError):
                    process.kill()
            server.cancel()
            await asyncio.gather(server, return_exceptions=True)
    try:
        asyncio.run(main())
    finally:
        shutil.rmtree(folder)


def test_plugin_covers_the_events():
    hooks = json.loads((HOOK.parent / "hooks/hooks.json").read_text())["hooks"]
    assert set(hooks) == {"SessionStart", "SessionEnd", "UserPromptSubmit", "Stop", "Interrupt",
                          "PreToolUse", "PermissionRequest", "PostToolUse", "PostToolUseFailure"}
    assert hooks["PreToolUse"][0]["matcher"] == "AskUserQuestion"
    for event in ("SessionStart", "Stop"):
        assert [bool(hook.get("asyncRewake")) for hook in hooks[event][0]["hooks"]] == [False, True]


def test_result_and_next_task():
    async def check(hooks):
        await hooks.call("SessionStart", source="startup")
        assert (hooks.session.label, hooks.session.state, hooks.session.rings) == ("Claude · proj", "idle", False)
        waiter = await hooks.start("SessionStart", "wait", source="startup")
        await until(lambda: hooks.claude.sessions["s1"].waiter)
        await hooks.call("UserPromptSubmit", prompt="Hi")
        assert hooks.session.state == "working"
        hooks.bridge.set_rings(hooks.session, True)
        await hooks.call("Stop", last_assistant_message="Done.")
        assert hooks.bridge.line == "ringing"
        assert (await hooks.call("Stop", "wait"))[0] == 0, "One hook that waits is sufficient."
        hooks.bridge.pickup()
        assert hooks.bridge.current().text == "Done."
        assert await hooks.bridge.task(hooks.session.id, "Run the tests") == "delivered"
        code, _, error = await output(waiter)
        assert code == 2 and error.endswith("\n\nRun the tests")
        await hooks.call("SessionEnd", reason="other")
        assert not hooks.bridge.sessions
    with_hooks(check)


def test_task_without_a_waiting_hook_is_not_sent(monkeypatch):
    monkeypatch.setattr(claude, "LISTEN_SECONDS", 0.05)

    async def check(hooks):
        await hooks.call("SessionStart", source="startup")
        hooks.bridge.pickup(hooks.session.id)
        assert await hooks.bridge.task(hooks.session.id, "Next") == "offline"
        waiter = await hooks.start("Stop", "wait")
        await until(lambda: hooks.claude.sessions["s1"].waiter)
        waiter.kill()
        await until(lambda: not hooks.claude.sessions["s1"].waiter)
        assert await hooks.bridge.task(hooks.session.id, "Next") == "offline"
    with_hooks(check)


def test_question_goes_to_the_phone_only_if_the_session_rings():
    tool_input = {"questions": [{"question": "Where?", "header": "Tests",
                                 "options": [{"label": "Locally"}, {"label": "CI"}]}]}

    async def check(hooks):
        await hooks.call("UserPromptSubmit", prompt="Hi")
        ask = {"tool_name": "AskUserQuestion", "tool_input": tool_input}
        assert (await hooks.call("PreToolUse", **ask))[1] == {}
        assert hooks.bridge.line == "on_hook" and not hooks.bridge.events

        hooks.bridge.set_rings(hooks.session, True)
        process = await hooks.start("PreToolUse", **ask)
        event = await hooks.event()
        hooks.bridge.pickup()
        assert await hooks.bridge.answer(event.id, ["CI"]) == "delivered"
        answer = (await output(process))[1]["hookSpecificOutput"]
        assert answer["permissionDecision"] == "allow"
        assert answer["updatedInput"] == {**tool_input, "answers": {"Where?": "CI"}}

        process = await hooks.start("PreToolUse", **ask)
        await hooks.event()
        hooks.bridge.hangup()
        assert (await output(process))[1] == {}, "A missed question returns to the terminal form."
        await until(lambda: not hooks.bridge.events)
    with_hooks(check)


def test_permission_decision_and_terminal_answer():
    async def check(hooks):
        await hooks.call("UserPromptSubmit", prompt="Hi")
        ask = {"tool_name": "Bash", "tool_input": {"command": "npm test"}}
        hooks.bridge.pickup(hooks.session.id)
        for allow, behavior in ((True, "allow"), (False, "deny")):
            process = await hooks.start("PermissionRequest", **ask)
            event = await hooks.event()
            assert event.approval.subject == "npm test"
            assert await hooks.bridge.decide(event.id, allow) == "delivered"
            assert (await output(process))[1]["hookSpecificOutput"]["decision"]["behavior"] == behavior

        process = await hooks.start("PermissionRequest", **ask)
        await hooks.event()
        await hooks.call("PostToolUse", tool_name="Bash", tool_input={"command": "ls"}, tool_response="x")
        assert hooks.bridge.events, "Another command does not answer this request."
        await hooks.call("PostToolUse", **ask)
        assert (await output(process))[1] == {} and not hooks.bridge.events

        process = await hooks.start("PermissionRequest", **ask)
        await hooks.event()
        process.terminate()  # Claude Code does this after a denial in the terminal.
        await until(lambda: not hooks.bridge.events)
        await hooks.call("Interrupt", source="user")
        assert hooks.session.state == "idle"
    with_hooks(check)


def test_background_session_starts_and_continues(monkeypatch):
    commands = []

    async def check(hooks):
        environment = {"CLAUDE_JOB_DIR": "/jobs/abc"}

        async def run_claude(folder, *arguments):
            commands.append((folder, *arguments))
            await hooks.call("SessionStart", source="startup", cwd=folder, environment=environment)
            return "abc"

        monkeypatch.setattr(claude, "run_claude", run_claude)
        folder = os.path.realpath("/tmp")
        session = await hooks.claude.start(folder, "-v fix it")
        assert commands == [(folder, "--bg", " -v fix it")]
        assert session.rings and session.state == "working"
        assert hooks.claude.open_command(session) == (["claude", "attach", "abc"], folder)
        await hooks.call("UserPromptSubmit", prompt="fix it", environment=environment)
        await hooks.call("Stop", environment=environment)
        await hooks.call("SessionEnd", reason="other")
        assert hooks.session is session and session.state == "idle"
        hooks.bridge.pickup(session.id)
        assert await hooks.bridge.task(session.id, "Continue") == "delivered"
        assert commands[-1] == (folder, "--resume", "s1", "--bg", "Continue")
    with_hooks(check)


def test_other_hosts_and_a_missing_bridge_see_no_effect(tmp_path):
    async def check(hooks):
        result = await hooks.call("SessionStart", source="startup", environment={"CLAUDE_CODE_ENTRYPOINT": "sdk-ts"})
        assert result == (0, {}, "") and not hooks.bridge.sessions
        nowhere = {"REDPHONE_SOCKET": str(tmp_path / "none")}
        assert await hooks.call("Stop", environment=nowhere) == (0, {}, "")
        ended = {**nowhere, "CLAUDE_PID": "999999"}
        assert await hooks.call("Stop", "wait", environment=ended) == (0, {}, "")
    with_hooks(check)


def test_claude_approval_needs_complete_text():
    assert approval("Bash", {"command": "ls"})["decidable"]
    assert not approval("Bash", {"command": "x" * 24001})["decidable"]
    assert not approval("ExitPlanMode", {"plan": "Do it"})["decidable"]
    assert approval("Edit", {"file_path": "a", "old_string": "x", "new_string": "y"})["detail"] == "-x\n+y"
    assert "prod" in approval("mcp__db__drop", {"name": "prod"})["subject"], "The phone must read the arguments."
