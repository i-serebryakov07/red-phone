"""Codex sessions. The Bridge is a second client of the shared App Server.

The App Server sends the events and the approval requests of a thread to each subscribed client.
The first answer to a request applies.
"""

import asyncio
from contextlib import suppress
from itertools import count
import json
import logging
import os
from pathlib import Path
from time import monotonic

from pydantic import ValidationError
import websockets

from .calls import Bridge, EventIn, Hello, LaunchError, Session

FEATURES = {"features.default_mode_request_user_input": True}
CHAT_CONFIG = {"web_search": "live", "project_doc_max_bytes": 0, "features.apps": False, "features.plugins": False,
               "features.hooks": False, "features.multi_agent": False, "features.goals": False,
               "features.image_generation": False, "features.browser_use": False, "features.computer_use": False}
SILENT = ["item/agentMessage/delta", "item/plan/delta", "item/commandExecution/outputDelta",
          "item/fileChange/outputDelta", "item/reasoning/textDelta", "item/reasoning/summaryTextDelta"]
SOURCE = "redphone"  # It marks the threads that the phone started.
RPC_SECONDS = 8
RETRY_SECONDS = 5
POLL_SECONDS = 3
# The Bridge keeps a thread loaded, so the App Server does not report a closed terminal.
# The Bridge thus leaves an idle thread at times. The App Server unloads it after 60 s without a client.
LEAVE_SECONDS = 600
RETURN_SECONDS = 90


def question_text(question):
    options = []
    for option in question.get("options") or []:
        label = option.get("label") if isinstance(option, dict) else option
        if isinstance(label, str) and label.strip():
            options.append(label.strip())
    return {"text": str(question.get("title") or question.get("question") or "Question"),
            "options": options[:8]}


APPROVALS = ("item/commandExecution/requestApproval", "item/fileChange/requestApproval",
             "item/permissions/requestApproval")
REQUESTS = (*APPROVALS, "item/tool/requestUserInput", "mcpServer/elicitation/request")


class CodexAdapter:
    """Maps App Server traffic of one thread to Bridge messages. Holds no I/O."""

    def __init__(self, thread_id):
        self.main = thread_id
        self.turn: str | None = None
        self.last_text = ""
        self.questions: dict[str, dict] = {}  # item id -> {"turn": id, "count": n}
        self.approvals: dict[str, object] = {}  # event id -> JSON-RPC id of the request
        self.changes: dict[str, list] = {}  # item id -> file changes
        self.ids = count(1)

    def on_server(self, message):
        """Return the Bridge messages for one App Server message."""
        method = message.get("method")
        params = message.get("params") or {}
        if params.get("threadId") != self.main:
            return []
        if self.turn is None and str(method).startswith("item/"):
            self.turn = params.get("turnId")  # The Bridge connected during this round.
        if "id" in message and method in REQUESTS:
            event_id = f"approval-{next(self.ids)}"
            self.approvals[event_id] = message.get("id")
            return [{"type": "event", "event_id": event_id, "kind": "approval",
                     "approval": self.approval(method, params)}]
        if method == "serverRequest/resolved":
            return self.withdraw(lambda request: request == params.get("requestId"))
        if method == "turn/started":
            self.turn = (params.get("turn") or {}).get("id")
            self.last_text = ""
            return [{"type": "state", "state": "working"}]
        if method == "item/started":
            item = params.get("item") or {}
            if item.get("type") == "fileChange":
                self.changes[item.get("id")] = item.get("changes") or []
            if item.get("type") == "userMessage":
                # The user answered in the terminal or on the phone.
                return self.resolve(lambda q: q["turn"] == params.get("turnId"))
            return []
        if method == "item/completed":
            item = params.get("item") or {}
            if item.get("type") != "agentMessage":
                return []
            if item.get("questions"):
                questions = [question_text(q) for q in item["questions"] if isinstance(q, dict)]
                if not questions:
                    return []
                self.questions[item["id"]] = {"turn": params.get("turnId"), "count": len(questions)}
                return [{"type": "event", "event_id": item["id"], "kind": "question", "questions": questions}]
            if item.get("text"):
                self.last_text = item["text"]
            return []
        if method == "turn/completed":
            turn = params.get("turn") or {}
            messages = self.resolve(lambda q: True) + self.withdraw(lambda request: True)
            self.changes.clear()
            self.turn = None
            status = turn.get("status")
            text = self.last_text
            if status != "completed":
                text = f"The round ended with status {status}. {text}".strip()
            messages += [
                {"type": "state", "state": "idle"},
                {"type": "event", "event_id": turn.get("id") or f"turn-{next(self.ids)}",
                 "kind": "result", "text": text[:24000]},
            ]
            return messages
        return []

    def resolve(self, match):
        done = [item for item, question in self.questions.items() if match(question)]
        for item in done:
            del self.questions[item]
        return [{"type": "resolve", "event_id": item} for item in done]

    def withdraw(self, match):
        done = [event_id for event_id, request in self.approvals.items() if match(request)]
        for event_id in done:
            del self.approvals[event_id]
        return [{"type": "resolve", "event_id": event_id} for event_id in done]

    def approval(self, method, params):
        reason = str(params.get("reason") or "")[:4000]
        if method == APPROVALS[0]:
            command = str(params.get("command") or "")
            network = params.get("networkApprovalContext")
            plain = params.get("kind", "command") == "command" and not network and bool(command)
            return {"title": "Connect to the network" if network else "Run a command",
                    "subject": command[:24000], "detail": str(params.get("cwd") or ""), "reason": reason,
                    "decidable": plain and len(command) <= 24000}
        if method == APPROVALS[1]:
            changes = self.changes.get(params.get("itemId")) or []
            diff = "\n".join(f"{change.get('path')}\n{change.get('diff') or ''}" for change in changes)
            return {"title": "Change files" if len(changes) > 1 else "Change a file",
                    "subject": "\n".join(str(change.get("path")) for change in changes)[:24000],
                    "detail": diff[:24000], "reason": reason,
                    # A grant for a folder lasts longer than one action.
                    "decidable": bool(changes) and not params.get("grantRoot") and len(diff) <= 24000}
        if method != APPROVALS[2]:
            return {"title": "Answer in the terminal", "reason": reason or str(params.get("message") or "")[:4000],
                    "decidable": False}
        return {"title": "Get more permissions", "detail": json.dumps(params.get("permissions"), indent=2)[:24000],
                "reason": reason, "decidable": False}

    def decide(self, event_id, allow):
        """Return the response to the approval request, or a reason to reject the decision."""
        if event_id not in self.approvals:
            return None, "stale"
        return {"id": self.approvals.pop(event_id),
                "result": {"decision": "accept" if allow else "decline"}}, None

    def request(self, method, params):
        return {"id": f"redphone-{next(self.ids)}", "method": method, "params": params}

    def answer(self, event_id, answers):
        """Return a `turn/steer` request, or a reason to reject the answer."""
        question = self.questions.get(event_id)
        if question is None or question["turn"] != self.turn or self.turn is None:
            return None, "stale"
        if len(answers) == 1:
            text = answers[0]
        else:
            text = "\n".join(f"{index}. {answer}" for index, answer in enumerate(answers, 1))
        return self.request("turn/steer", {
            "threadId": self.main, "expectedTurnId": self.turn,
            "input": [{"type": "text", "text": text, "text_elements": []}],
        }), None

    def task(self, text):
        """Return a `turn/start` request, or a reason to reject the task."""
        if self.turn is not None:
            return None, "busy"
        return self.request("turn/start", {
            "threadId": self.main, "input": [{"type": "text", "text": text, "text_elements": []}],
        }), None


class CodexThread:
    def __init__(self, client, thread_id, folder):
        self.client = client
        self.adapter = CodexAdapter(thread_id)
        self.folder = folder
        self.session: Session | None = None
        self.backlog = []  # Messages from before the session opens
        self.started_here = False  # No terminal keeps this thread loaded.
        self.idle_since = monotonic()
        self.left = 0.0  # The time when the Bridge left the thread

    def receive(self, message):
        if self.session is None:
            self.backlog.append(message)
            return
        bridge = self.client.bridge
        for output in self.adapter.on_server(message):
            if output["type"] == "state":
                self.idle_since = monotonic()
                bridge.set_state(self.session, output["state"])
            elif output["type"] == "resolve":
                bridge.resolve(self.session, output["event_id"])
            else:
                with suppress(ValidationError):
                    bridge.add_event(self.session, EventIn.model_validate(output))

    async def on_bridge(self, message):
        kind = message["type"]
        if kind == "decision":
            response, reason = self.adapter.decide(message["event_id"], message["allow"] is True)
            if response is None:
                return {"ok": False, "reason": reason}
            # The App Server confirms with serverRequest/resolved. The terminal then closes its form.
            await self.client.send(response)
            return {"ok": True}
        if kind == "answer":
            request, reason = self.adapter.answer(message["event_id"], message["answers"])
        elif kind == "task":
            if self.left:
                await self.client.subscribe(self)
            request, reason = self.adapter.task(message["text"])
        else:
            return {"ok": True}
        if request is None:
            return {"ok": False, "reason": reason}
        try:
            await self.client.call(request["method"], request["params"])
        except CodexError as exc:
            return {"ok": False, "reason": str(exc)}
        return {"ok": True}


class CodexChat:
    """A temporary thread that only the Bridge uses. It is not a session of the phone."""

    def __init__(self, client, thread_id, effort):
        self.client = client
        self.id = thread_id
        self.effort = effort
        self.text = ""
        self.answer: asyncio.Future | None = None

    def receive(self, message):
        params = message.get("params") or {}
        if message["method"] == "item/completed":
            item = params.get("item") or {}
            if item.get("type") == "agentMessage" and item.get("text"):
                self.text = item["text"]
        elif message["method"] == "turn/completed" and self.answer and not self.answer.done():
            status = (params.get("turn") or {}).get("status")
            if status == "completed" and self.text:
                self.answer.set_result(self.text)
            else:
                self.fail(f"Codex ended with status {status}.")

    def fail(self, reason):
        if self.answer and not self.answer.done():
            self.answer.set_exception(LaunchError(reason))

    async def ask(self, text, schema=None):
        """Return the last message of the round. With a schema, this is JSON."""
        self.text, self.answer = "", asyncio.get_running_loop().create_future()
        params = {"threadId": self.id, "input": [{"type": "text", "text": text, "text_elements": []}]}
        if self.effort:
            params["effort"] = self.effort
        if schema:
            params["outputSchema"] = schema
        try:
            await self.client.call("turn/start", params)
        except (CodexError, ConnectionError) as exc:
            raise LaunchError(f"Codex did not answer. {exc}") from exc
        return await self.answer

    async def close(self):
        self.client.chats.pop(self.id, None)
        with suppress(CodexError, ConnectionError):
            await self.client.call("thread/unsubscribe", {"threadId": self.id})


class CodexError(Exception):
    """The App Server rejected a request."""


def default_socket():
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    return home / "app-server-control/app-server-control.sock"


class CodexClient:
    def __init__(self, bridge: Bridge, path=None, claim_terminal=lambda folder: ""):
        self.bridge = bridge
        self.path = path or default_socket()
        self.claim_terminal = claim_terminal  # Folder -> ID of a browser terminal without a session
        self.socket = None
        self.connected = asyncio.Event()
        self.retry = asyncio.Event()
        self.changed = asyncio.Event()
        self.lock = asyncio.Lock()  # Two tasks must not open the same thread.
        self.ids = count(1)
        self.calls: dict[int, asyncio.Future] = {}
        self.threads: dict[str, CodexThread] = {}
        self.ignored: set[str] = set()
        self.chats: dict[str, CodexChat] = {}

    # Connection

    async def run(self):
        while True:
            try:
                await self.connect()
            except (OSError, websockets.WebSocketException, CodexError):
                pass  # The App Server does not run, or it stopped.
            except Exception:
                logging.getLogger(__name__).exception("The Codex connection failed")
            self.retry.clear()
            with suppress(TimeoutError):
                await asyncio.wait_for(self.retry.wait(), RETRY_SECONDS)

    async def connect(self):
        async with websockets.unix_connect(
            os.path.realpath(self.path), uri="ws://localhost/", max_size=None, open_timeout=RPC_SECONDS,
        ) as self.socket:
            reader = asyncio.create_task(self.read())
            try:
                await self.call("initialize", {
                    "clientInfo": {"name": "redphone", "title": "RedPhone", "version": "0.1.0"},
                    "capabilities": {"experimentalApi": True, "optOutNotificationMethods": SILENT}})
                await self.send({"method": "initialized"})
                self.connected.set()
                await self.follow(reader)
            finally:
                reader.cancel()
                await asyncio.gather(reader, return_exceptions=True)
                self.disconnected()

    def disconnected(self):
        self.socket = None
        self.connected.clear()
        for future in self.calls.values():
            if not future.done():
                future.set_exception(ConnectionError("The Codex App Server closed the connection."))
        self.calls.clear()
        self.ignored.clear()
        for chat in self.chats.values():
            chat.fail("The Codex App Server closed the connection.")
        self.chats.clear()
        for thread in list(self.threads.values()):
            self.close(thread)

    async def read(self):
        async for raw in self.socket:
            message = json.loads(raw)
            if "method" not in message:
                future = self.calls.pop(message.get("id"), None)
                if future is not None and not future.done():
                    future.set_result(message)
                continue
            params = message.get("params") or {}
            if message["method"] == "thread/started":
                self.changed.set()
            if chat := self.chats.get(params.get("threadId")):
                chat.receive(message)
                continue
            thread = self.threads.get(params.get("threadId"))
            if thread is None:
                continue
            if message["method"] in ("thread/closed", "thread/archived", "thread/deleted"):
                self.close(thread)
            else:
                thread.receive(message)

    async def send(self, message):
        if self.socket is None:
            raise ConnectionError("Codex is not connected.")
        try:
            await self.socket.send(json.dumps(message))
        except websockets.WebSocketException as exc:
            raise ConnectionError from exc

    async def call(self, method, params):
        request = next(self.ids)
        self.calls[request] = future = asyncio.get_running_loop().create_future()
        try:
            await self.send({"id": request, "method": method, "params": params})
            response = await asyncio.wait_for(future, RPC_SECONDS)
        except TimeoutError as exc:
            raise ConnectionError("No response from Codex.") from exc
        finally:
            self.calls.pop(request, None)
        if "error" in response:
            raise CodexError(str(response["error"].get("message", "rejected"))[:200])
        return response["result"]

    # Threads

    async def follow(self, reader):
        while not reader.done():
            self.changed.clear()
            async with self.lock:
                await self.poll()
            changed = asyncio.create_task(self.changed.wait())
            await asyncio.wait((reader, changed), timeout=POLL_SECONDS, return_when=asyncio.FIRST_COMPLETED)
            changed.cancel()

    async def poll(self):
        loaded = set((await self.call("thread/loaded/list", {}))["data"])
        self.ignored &= loaded
        for thread_id in loaded - self.threads.keys() - self.ignored - self.chats.keys():
            with suppress(CodexError):  # A new thread has no data before its first round. Try again later.
                await self.adopt(thread_id)
        for thread_id, thread in list(self.threads.items()):
            if thread_id not in loaded:
                self.close(thread)
                continue
            with suppress(CodexError):
                await self.check(thread)

    async def check(self, thread):
        """Find out if a terminal still uses this thread."""
        now = monotonic()
        if thread.left:
            status = (await self.call("thread/read", {"threadId": thread.adapter.main}))["thread"]["status"]["type"]
            if status == "active" or now - thread.left > RETURN_SECONDS:
                await self.subscribe(thread)
        elif (not thread.started_here and thread.session.state == "idle"
              and now - thread.idle_since > LEAVE_SECONDS
              and self.bridge.bound is not thread.session and not self.bridge.pending(thread.session)):
            await self.call("thread/unsubscribe", {"threadId": thread.adapter.main})
            thread.left = now

    async def subscribe(self, thread):
        result = await self.call("thread/resume", {"threadId": thread.adapter.main, "excludeTurns": True})
        thread.left, thread.idle_since = 0.0, monotonic()
        return result["thread"]

    async def adopt(self, thread_id):
        info = (await self.call("thread/read", {"threadId": thread_id}))["thread"]
        if info.get("ephemeral") or info.get("parentThreadId") or isinstance(info.get("source"), dict):
            self.ignored.add(thread_id)  # A temporary thread or a subagent
            return
        thread = self.threads[thread_id] = CodexThread(self, thread_id, info["cwd"])
        thread.started_here = info.get("threadSource") == SOURCE
        try:
            info = await self.subscribe(thread)
        except BaseException:
            self.threads.pop(thread_id, None)
            raise
        self.open(thread, "working" if info["status"]["type"] == "active" else "idle")

    def open(self, thread, state, rings=False):
        terminal = "" if thread.started_here else self.claim_terminal(thread.folder)
        thread.session = self.bridge.open_session(
            Hello(agent="codex", project=Path(thread.folder).name, terminal=terminal),
            thread.on_bridge, key=f"codex:{thread.adapter.main}", rings=rings or bool(terminal))
        thread.session.can_open = True
        self.bridge.set_state(thread.session, state)
        backlog, thread.backlog = thread.backlog, []
        for message in backlog:
            thread.receive(message)

    def close(self, thread):
        self.threads.pop(thread.adapter.main, None)
        if thread.session is not None:
            self.bridge.close_session(thread.session)

    def open_command(self, session: Session):
        for thread in self.threads.values():
            if thread.session is session:
                return ["codex", "resume", thread.adapter.main], thread.folder

    async def models(self):
        """Return the models of this account."""
        if self.socket is None:
            return []
        try:
            data = (await self.call("model/list", {}))["data"]
        except (CodexError, ConnectionError):
            return []
        return [{"id": model["model"], "name": model["displayName"],
                 "efforts": [effort["reasoningEffort"] for effort in model["supportedReasoningEfforts"]]}
                for model in data if not model.get("hidden")]

    async def chat(self, instructions, folder, model="", effort="", read_files=False) -> CodexChat:
        """Open a temporary thread. It has the web search. With `read_files`, it can also read files."""
        if self.socket is None:
            await self.start_server()
        try:
            async with self.lock:
                config = (await self.call("config/read", {"cwd": str(folder)}))["config"]
                servers = config.get("mcp_servers") or {}
                params = {
                    "cwd": str(folder), "ephemeral": True, "approvalPolicy": "never", "sandbox": "read-only",
                    "developerInstructions": instructions, "threadSource": SOURCE,
                    # The servers of the user can change things and read files.
                    "config": {**CHAT_CONFIG, **{f"mcp_servers.{name}.enabled": False for name in servers}}}
                if model:
                    params["model"] = model
                if not read_files:
                    params["environments"] = []  # No shell and no files. The sandbox alone permits all reads.
                    params["config"]["features.shell_tool"] = False
                chat = CodexChat(self, (await self.call("thread/start", params))["thread"]["id"], effort)
                self.chats[chat.id] = chat
            tools = (await self.call("mcpServerStatus/list", {"threadId": chat.id}))["data"]
        except CodexError as exc:
            raise LaunchError(f"Codex did not start. {exc}") from exc
        except ConnectionError as exc:
            raise LaunchError("Codex did not answer.") from exc
        if any(server.get("tools") for server in tools):
            await chat.close()
            raise LaunchError("Codex did not turn off its MCP servers.")
        return chat

    async def start(self, folder, task, model="", effort="") -> Session:
        """Start a thread with its first task."""
        if self.socket is None:
            await self.start_server()
        try:
            async with self.lock:
                info = (await self.call("thread/start", {
                    "cwd": str(folder), "config": FEATURES, "threadSource": SOURCE,
                    **({"model": model} if model else {})}))["thread"]
                thread = self.threads[info["id"]] = CodexThread(self, info["id"], str(folder))
                thread.started_here = True
                self.open(thread, "working", rings=True)
            self.bridge.set_rings(thread.session, True)
            request, _ = thread.adapter.task(task)
            # The effort of the first round also applies to the next rounds.
            await self.call(request["method"], {**request["params"], **({"effort": effort} if effort else {})})
        except CodexError as exc:
            raise LaunchError(f"Codex did not start. {exc}") from exc
        except ConnectionError as exc:
            raise LaunchError("Codex did not confirm the start. Look at the screen before you try again.") from exc
        return thread.session

    async def start_server(self):
        try:
            process = await asyncio.create_subprocess_exec(
                "codex", "app-server", "daemon", "start", stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            async with asyncio.timeout(20):
                await process.wait()
                self.retry.set()
                await self.connected.wait()
        except (OSError, TimeoutError) as exc:
            raise LaunchError("The Codex App Server did not start.") from exc
