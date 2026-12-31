"""The Codex client against a small App Server."""

import asyncio
import json
import shutil
import tempfile

import pytest
import websockets

from redphone import codex
from redphone.calls import Bridge, LaunchError
from redphone.codex import CodexAdapter, CodexClient

MAIN, NAMER = "thread-main", "thread-namer"


def note(method, **params):
    return {"method": method, "params": params}


def started_codex():
    adapter = CodexAdapter(MAIN)
    assert adapter.on_server(note("turn/started", threadId=MAIN, turn={"id": "t1"})) == [
        {"type": "state", "state": "working"}]
    return adapter


def test_codex_question_answer_and_result():
    adapter = started_codex()
    # The terminal names the thread in a temporary thread. Its completion is not a round.
    assert adapter.on_server(note("turn/completed", threadId=NAMER, turn={"id": "n1", "status": "completed"})) == []
    item = {"type": "agentMessage", "id": "call_1", "text": "Where?\n- Locally\n- CI", "delivery": "async",
            "questions": [{"title": "Where should the tests run?", "options": ["Locally", "CI"]}]}
    assert adapter.on_server(note("item/completed", threadId=MAIN, turnId="t1", item=item)) == [{
        "type": "event", "event_id": "call_1", "kind": "question",
        "questions": [{"text": "Where should the tests run?", "options": ["Locally", "CI"]}]}]

    request, reason = adapter.answer("call_1", ["Locally"])
    assert reason is None and request["method"] == "turn/steer"
    assert request["params"]["expectedTurnId"] == "t1"
    assert request["params"]["input"][0]["text"] == "Locally"

    user = {"type": "userMessage", "content": [{"type": "text", "text": "Locally"}]}
    assert adapter.on_server(note("item/started", threadId=MAIN, turnId="t1", item=user)) == [
        {"type": "resolve", "event_id": "call_1"}]
    assert adapter.answer("call_1", ["CI"]) == (None, "stale")
    assert adapter.task("Next")[1] == "busy"

    final = {"type": "agentMessage", "id": "m2", "text": "Tests pass locally.", "questions": None}
    adapter.on_server(note("item/completed", threadId=MAIN, turnId="t1", item=final))
    assert adapter.on_server(note("turn/completed", threadId=MAIN, turn={"id": "t1", "status": "completed"})) == [
        {"type": "state", "state": "idle"},
        {"type": "event", "event_id": "t1", "kind": "result", "text": "Tests pass locally."}]

    request, reason = adapter.task("Now run the integration tests")
    assert reason is None and request["method"] == "turn/start"
    assert request["params"] == {"threadId": MAIN, "input": [
        {"type": "text", "text": "Now run the integration tests", "text_elements": []}]}


def test_codex_turn_end_withdraws_open_questions():
    adapter = started_codex()
    item = {"type": "agentMessage", "id": "call_2", "questions": [{"title": "A?"}, {"title": "B?"}]}
    adapter.on_server(note("item/completed", threadId=MAIN, turnId="t1", item=item))
    request, _ = adapter.answer("call_2", ["yes", "no"])
    assert request["params"]["input"][0]["text"] == "1. yes\n2. no"
    messages = adapter.on_server(note("turn/completed", threadId=MAIN, turn={"id": "t1", "status": "interrupted"}))
    assert messages[0] == {"type": "resolve", "event_id": "call_2"}
    assert messages[-1]["text"].startswith("The round ended with status interrupted.")


def test_codex_approval_is_answered_on_the_original_request():
    adapter = started_codex()
    command = {"threadId": MAIN, "turnId": "t1", "itemId": "i1", "kind": "command", "command": "npm test", "cwd": "/p"}
    ask = {"id": 0, "method": "item/commandExecution/requestApproval", "params": command}
    [event] = adapter.on_server(ask)
    assert event["approval"]["subject"] == "npm test" and event["approval"]["decidable"]
    assert adapter.decide(event["event_id"], True) == ({"id": 0, "result": {"decision": "accept"}}, None)
    assert adapter.decide(event["event_id"], True) == (None, "stale")

    [event] = adapter.on_server({**ask, "id": 7})
    resolved = note("serverRequest/resolved", threadId=MAIN, requestId=7)
    assert adapter.on_server(resolved) == [{"type": "resolve", "event_id": event["event_id"]}]
    assert adapter.decide(event["event_id"], True) == (None, "stale")

    # Requests that other clients handle are not calls.
    assert adapter.on_server({"id": 5, "method": "item/tool/call", "params": command}) == []

    # Lasting or unknown grants stay in the terminal.
    for method, extra in ((ask["method"], {"networkApprovalContext": {"host": "x"}}),
                          (ask["method"], {"kind": "writeStdin"}),
                          ("item/fileChange/requestApproval", {}),
                          ("item/permissions/requestApproval", {"permissions": {}}),
                          ("mcpServer/elicitation/request", {"message": "Sign in"})):
        [event] = adapter.on_server({"id": 8, "method": method, "params": {**command, **extra}})
        assert not event["approval"]["decidable"]

    change = {"type": "fileChange", "id": "i1", "changes": [{"path": "a.py", "kind": {"type": "add"}, "diff": "+x"}]}
    adapter.on_server(note("item/started", threadId=MAIN, turnId="t1", item=change))
    [event] = adapter.on_server({"id": 9, "method": "item/fileChange/requestApproval", "params": command})
    assert event["approval"]["subject"] == "a.py" and event["approval"]["decidable"]
    assert adapter.decide(event["event_id"], False)[0]["result"] == {"decision": "decline"}


class Server:
    """Holds threads as the App Server does. It records the requests."""

    def __init__(self):
        self.threads = {}
        self.requests = []
        self.socket = None
        self.tools = {}

    def add(self, thread_id, **fields):
        self.threads[thread_id] = {"id": thread_id, "cwd": "/w/proj", "ephemeral": False, "source": "cli",
                                   "parentThreadId": None, "status": {"type": "idle"}, **fields}

    async def note(self, method, **params):
        await self.socket.send(json.dumps(note(method, **params)))

    async def handle(self, socket):
        self.socket = socket
        async for raw in socket:
            message = json.loads(raw)
            if "id" not in message or "method" not in message:
                self.requests.append(("reply", message))
                continue
            method, params = message["method"], message["params"]
            self.requests.append((method, params))
            result = {}
            if method == "thread/loaded/list":
                result = {"data": list(self.threads)}
            elif method in ("thread/read", "thread/resume"):
                result = {"thread": self.threads[params["threadId"]]}
            elif method == "thread/start":
                self.add("new", cwd=params["cwd"])
                result = {"thread": self.threads["new"]}
            elif method == "config/read":
                result = {"config": {"mcp_servers": {"files": {"command": "x"}}}}
            elif method == "mcpServerStatus/list":
                result = {"data": [{"name": "files", "tools": self.tools}]}
            await socket.send(json.dumps({"id": message["id"], "result": result}))

    def sent(self, method):
        return [params for name, params in self.requests if name == method]


async def until(condition):
    async with asyncio.timeout(3):
        while not condition():
            await asyncio.sleep(0.005)


def with_server(check, monkeypatch):
    monkeypatch.setattr(codex, "POLL_SECONDS", 0.01)
    folder = tempfile.mkdtemp(dir="/tmp")

    async def main():
        server, bridge = Server(), Bridge()
        client = CodexClient(bridge, f"{folder}/s")
        async with websockets.unix_serve(server.handle, f"{folder}/s"):
            task = asyncio.create_task(client.run())
            try:
                await until(client.connected.is_set)
                await check(server, bridge, client)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
    try:
        asyncio.run(main())
    finally:
        shutil.rmtree(folder)


def test_client_finds_terminal_threads_and_sends_a_task(monkeypatch):
    async def check(server, bridge, client):
        server.add("temp", ephemeral=True)
        server.add("sub", parentThreadId="t")
        server.add("t")
        await until(lambda: bridge.sessions)
        [session] = bridge.sessions.values()
        assert (session.label, session.state, session.rings) == ("Codex · proj", "idle", False)
        assert client.open_command(session) == (["codex", "resume", "t"], "/w/proj")
        bridge.pickup(session.id)
        assert await bridge.task(session.id, "Run the tests") == "delivered"
        assert server.sent("turn/start")[0]["input"][0]["text"] == "Run the tests"
        await server.note("turn/completed", threadId="t", turn={"id": "1", "status": "completed"})
        await until(bridge.current)
        await server.note("thread/closed", threadId="t")
        del server.threads["t"]
        await until(lambda: not bridge.sessions)
    with_server(check, monkeypatch)


def test_client_starts_a_thread_that_rings(monkeypatch):
    async def check(server, bridge, client):
        session = await client.start("/w/other", "Fix it")
        assert session.rings and session.state == "working" and len(bridge.sessions) == 1
        assert server.sent("thread/start")[0] == {"cwd": "/w/other", "config": codex.FEATURES, "threadSource": "redphone"}
        assert server.sent("turn/start")[0]["threadId"] == "new"
        await asyncio.sleep(0.05)
        assert len(bridge.sessions) == 1, "The poll must not open the thread again."
        await server.note("turn/completed", threadId="new", turn={"id": "1", "status": "completed"})
        await until(lambda: bridge.line == "ringing")
    with_server(check, monkeypatch)


def test_client_starts_a_thread_with_a_model(monkeypatch):
    async def check(server, bridge, client):
        await client.start("/w/other", "Fix it", "gpt-6-luna", "low")
        assert server.sent("thread/start")[0]["model"] == "gpt-6-luna"
        assert server.sent("turn/start")[0]["effort"] == "low"
    with_server(check, monkeypatch)


def test_chat_has_no_files_and_no_tools_of_the_user(monkeypatch):
    async def check(server, bridge, client):
        chat = await client.chat("Be short.", "/w/empty", "gpt-6-luna", "low")
        params = server.sent("thread/start")[0]
        assert params["ephemeral"] and params["environments"] == [] and params["sandbox"] == "read-only"
        assert params["config"]["mcp_servers.files.enabled"] is False
        assert params["config"]["features.shell_tool"] is False
        answer = asyncio.create_task(chat.ask("Hello", {"type": "object"}))
        await until(lambda: server.sent("turn/start"))
        await server.note("item/completed", threadId="new", turnId="1", item={"type": "agentMessage", "text": "{}"})
        await server.note("turn/completed", threadId="new", turn={"id": "1", "status": "completed"})
        assert await answer == "{}"
        await asyncio.sleep(0.05)
        assert not bridge.sessions, "A chat is not a session of the phone."
        await chat.close()

        server.tools = {"read": {}}
        with pytest.raises(LaunchError):
            await client.chat("Be short.", "/w/empty")
        assert not client.chats
    with_server(check, monkeypatch)


def test_client_leaves_an_idle_thread_to_find_a_closed_terminal(monkeypatch):
    monkeypatch.setattr(codex, "LEAVE_SECONDS", 0.05)

    async def check(server, bridge, client):
        server.add("open")
        server.add("closed")
        await until(lambda: len(server.sent("thread/unsubscribe")) == 2)
        server.threads["open"]["status"] = {"type": "active"}  # Its terminal started a round.
        del server.threads["closed"]
        await until(lambda: len(bridge.sessions) == 1)
        await until(lambda: len(server.sent("thread/resume")) >= 3)
        assert server.sent("thread/resume")[-1]["threadId"] == "open"
    with_server(check, monkeypatch)
