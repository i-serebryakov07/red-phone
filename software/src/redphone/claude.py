"""Claude Code sessions. The plugin in `software/claude-plugin` sends their hooks to a Unix socket."""

import asyncio
from contextlib import suppress
from itertools import count
import json
import os
from pathlib import Path
import re
import socket
from time import monotonic

from .calls import Bridge, EventIn, Hello, LaunchError, Session

DEFAULT_SOCKET = Path.home() / "Library/Application Support/RedPhone/claude.sock"
MAX_HOOK_BYTES = 16 * 1024 * 1024  # A Write call contains the complete file.
CHECK_SECONDS = 5
LISTEN_SECONDS = 3  # The hook that waits for a task starts a moment after the round ends.
START_SECONDS = 60
KEEP_STOPPED_SECONDS = 24 * 3600
LONG = 24000
# The CLI has no list of models. These names select the latest model of each family.
MODELS = [{"id": name.lower(), "name": name, "efforts": ["low", "medium", "high", "xhigh", "max"]}
          for name in ("Fable", "Opus", "Sonnet", "Haiku")]


def approval(tool, tool_input):
    """Describe one Claude tool call."""
    def text(key):
        return str(tool_input.get(key) or "")

    names = {"Write": "Write a file", "Edit": "Change a file", "NotebookEdit": "Change a notebook",
             "Read": "Read a file"}
    title, subject, detail, reason, decidable = f"Use the tool {tool}"[:200], "", "", "", True
    if tool == "Bash":
        title, subject, reason = "Run a command", text("command"), text("description")
    elif tool in names:
        title, subject = names[tool], text("file_path") or text("notebook_path")
        if tool == "Edit":
            detail = "\n".join([*(f"-{line}" for line in text("old_string").splitlines()),
                                *(f"+{line}" for line in text("new_string").splitlines())])
        else:
            detail = text("content") or text("new_source")
    elif tool == "WebFetch":
        title, subject = "Open a web page", text("url")
    elif tool == "WebSearch":
        title, subject = "Search the web", text("query")
    elif tool == "ExitPlanMode":
        title, detail, decidable = "Approve the plan", text("plan"), False
    else:
        # The phone reads the subject, so the arguments must be there.
        subject = json.dumps(tool_input, ensure_ascii=False, indent=2)
    # Never ask for a decision on text that is not complete.
    decidable = decidable and max(len(subject), len(detail)) <= LONG
    return {"title": title, "subject": subject[:LONG], "detail": detail[:LONG], "reason": reason[:4000],
            "decidable": decidable}


async def run_claude(folder, *arguments):
    """Run a short Claude command. Return the ID of its background session."""
    try:
        process = await asyncio.create_subprocess_exec(
            "claude", *arguments, cwd=folder, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    except OSError as exc:
        raise LaunchError(f"Could not start Claude: {exc.strerror}.") from exc
    try:
        output, _ = await asyncio.wait_for(process.communicate(), START_SECONDS)
    except TimeoutError:
        process.kill()
        raise LaunchError("Claude did not start in time.")
    text = output.decode(errors="replace")
    if match := re.search(r"backgrounded · (\w+)", text):
        return match[1]
    if "not trusted" in text.lower():
        raise LaunchError("Claude does not trust this folder yet. Run claude there one time on the Mac.")
    lines = text.strip().splitlines()
    raise LaunchError(f"Claude did not start. {lines[-1] if lines else ''}".strip()[:300])


class ClaudeChat:
    """Short questions to `claude -p`. It keeps the conversation, because each question is a new process."""

    def __init__(self, instructions, folder, model="", effort="", read_files=False):
        self.folder = folder
        self.options = ["--safe-mode", "--strict-mcp-config", "--no-session-persistence", "--output-format", "json",
                        "--system-prompt", instructions]
        tools = "Read,Glob,Grep" if read_files else "WebSearch"
        self.options += ["--tools", tools, "--allowedTools", tools]
        for name, value in (("--model", model), ("--effort", effort)):
            if value:
                self.options += [name, value]
        self.lines = []

    async def ask(self, text, schema=None):
        """Return the answer. With a schema, this is JSON."""
        self.lines.append(f"Caller: {text}")
        options = self.options + (["--json-schema", json.dumps(schema)] if schema else [])
        try:
            process = await asyncio.create_subprocess_exec(
                "claude", "-p", *options, cwd=self.folder, stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        except OSError as exc:
            raise LaunchError(f"Could not start Claude: {exc.strerror}.") from exc
        try:
            output, _ = await process.communicate("\n\n".join(self.lines).encode())
        finally:
            if process.returncode is None:  # The user hung up.
                process.kill()
        try:
            result = json.loads(output)
            if result["is_error"]:
                raise LaunchError(f"Claude did not answer. {result.get('result', '')}"[:300].strip())
            answer = json.dumps(result["structured_output"], ensure_ascii=False) if schema else result["result"]
        except (ValueError, KeyError, TypeError) as exc:
            raise LaunchError("Claude did not answer.") from exc
        self.lines.append(f"You: {answer}")
        return answer

    async def close(self):
        pass


def prompt_argument(text):
    """The CLI reads a leading hyphen as an option."""
    return f" {text}" if text.startswith("-") else text


class ClaudeSession:
    """One Claude Code session. Its hooks come through `ClaudeHooks`."""

    def __init__(self, bridge: Bridge, session_id, folder):
        self.bridge = bridge
        self.id = session_id
        self.folder = folder
        self.session: Session | None = None
        self.pid = 0
        self.job = ""  # The short ID of a background session
        self.stopped = 0.0  # Claude Code stops an idle background session after some time.
        self.has_task = False  # The process starts with a task, so it is not idle.
        self.ids = count(1)
        self.result_id: str | None = None
        self.asks: dict[str, asyncio.Future] = {}
        self.approvals: dict[str, tuple] = {}  # event ID -> (decision, tool, input)
        self.waiter: asyncio.Future | None = None
        self.listening = asyncio.Event()

    def add_event(self, **event):
        self.bridge.add_event(self.session, EventIn(**event))

    def withdraw_approvals(self, tool=None, tool_input=None):
        for decision, asked_tool, asked_input in self.approvals.values():
            if not decision.done() and (tool is None or (tool, tool_input) == (asked_tool, asked_input)):
                decision.set_result(None)

    async def hook(self, payload, reply: asyncio.Future):
        """Return the output of the hook. `reply` ends if Claude Code stops the hook."""
        event = payload.get("hook_event_name")
        if event == "PermissionRequest":
            return await self.permission(payload, reply)
        if event == "PreToolUse" and payload.get("tool_name") == "AskUserQuestion":
            return await self.ask(payload.get("tool_input") or {}, reply)
        if event in ("PostToolUse", "PostToolUseFailure"):
            # The user allowed the action in the terminal. Claude Code does not stop the hook then.
            self.withdraw_approvals(payload.get("tool_name"), payload.get("tool_input") or {})
        elif event == "SessionStart" and payload.get("source") != "compact" and not self.has_task:
            self.bridge.set_state(self.session, "idle")
        elif event == "UserPromptSubmit":
            self.has_task = False
            self.withdraw_approvals()
            if self.result_id:
                self.bridge.resolve(self.session, self.result_id)
                self.result_id = None
            self.bridge.set_state(self.session, "working")
        elif event == "Interrupt":
            self.withdraw_approvals()
            self.bridge.set_state(self.session, "idle")
        elif event == "Stop":
            self.withdraw_approvals()
            self.bridge.set_state(self.session, "idle")
            self.result_id = f"stop-{next(self.ids)}"
            self.add_event(event_id=self.result_id, kind="result",
                           text=str(payload.get("last_assistant_message") or "")[:LONG])
        return {}

    async def permission(self, payload, reply):
        tool, tool_input = str(payload.get("tool_name") or ""), payload.get("tool_input") or {}
        if tool == "AskUserQuestion":  # A question has its own hook.
            return {}
        event_id = f"approval-{next(self.ids)}"
        decision = asyncio.get_running_loop().create_future()
        self.approvals[event_id] = (decision, tool, tool_input)
        try:
            self.add_event(event_id=event_id, kind="approval", approval=approval(tool, tool_input))
            await asyncio.wait((decision, reply), return_when=asyncio.FIRST_COMPLETED)
        finally:
            self.approvals.pop(event_id, None)
        if not decision.done() or decision.result() is None:
            self.bridge.resolve(self.session, event_id)
            return {}
        answer = {"behavior": "allow"} if decision.result() else {
            "behavior": "deny", "message": "The user denied this action on the phone."}
        return {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": answer}}

    async def ask(self, tool_input, reply):
        questions = [q for q in tool_input.get("questions") or [] if isinstance(q, dict) and q.get("question")]
        if not questions:
            return {}
        event_id = f"ask-{next(self.ids)}"
        answer = asyncio.get_running_loop().create_future()
        self.asks[event_id] = answer
        try:
            self.add_event(event_id=event_id, kind="question", questions=[{
                "text": q["question"], "header": str(q.get("header") or "")[:200],
                "options": [str(o.get("label")) for o in q.get("options") or [] if isinstance(o, dict)][:8],
            } for q in questions])
            await asyncio.wait((answer, reply), return_when=asyncio.FIRST_COMPLETED)
        finally:
            self.asks.pop(event_id, None)
        if not answer.done() or answer.result() is None:
            # Silent, missed, hung up, or cancelled in the terminal: the form appears in the terminal.
            self.bridge.resolve(self.session, event_id)
            return {}
        answers = {q["question"]: text for q, text in zip(questions, answer.result())}
        return {"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "allow",
            "updatedInput": {**tool_input, "answers": answers},
        }}

    async def wait(self, reply, write):
        """Hold the background hook until a task comes. One hook for each session is sufficient."""
        if self.waiter is not None:
            return {}
        self.waiter = waiter = asyncio.get_running_loop().create_future()
        self.listening.set()
        try:
            await asyncio.wait((waiter, reply), return_when=asyncio.FIRST_COMPLETED)
            if waiter.done() and waiter.result() is not None:
                text, taken = waiter.result()
                try:
                    await write({"task": text})
                    confirmed = await reply == b"ok\n"
                except OSError:
                    confirmed = False
                if not taken.done():
                    taken.set_result(confirmed)
                return None
            return {}
        finally:
            self.waiter = None
            self.listening.clear()

    async def on_bridge(self, message):
        kind = message.get("type")
        if kind == "task":
            return await self.task(message["text"])
        if kind == "decision":
            decision, *_ = self.approvals.get(message["event_id"], (None,))
            value = message["allow"] is True
        else:
            decision = self.asks.get(message.get("event_id"))
            value = message["answers"] if kind == "answer" else None
        if decision is None or decision.done():
            return {"ok": False, "reason": "stale"}
        decision.set_result(value)
        return {"ok": True}

    async def task(self, text):
        if self.stopped:
            # Other options here would start a copy with a new ID.
            self.has_task = True
            try:
                await run_claude(self.folder, "--resume", self.id, "--bg", prompt_argument(text))
            except LaunchError as exc:
                self.has_task = False
                return {"ok": False, "reason": str(exc)}
            return {"ok": True}
        try:
            await asyncio.wait_for(self.listening.wait(), LISTEN_SECONDS)
        except TimeoutError:
            return {"ok": False, "reason": "offline"}
        if self.waiter is None or self.waiter.done():
            return {"ok": False, "reason": "busy"}
        taken = asyncio.get_running_loop().create_future()
        self.waiter.set_result((text, taken))
        if not await taken:
            raise ConnectionError("The hook ended before it confirmed the task.")
        return {"ok": True}

    def end(self):
        """The process ended. Stop all hooks that wait."""
        self.withdraw_approvals()
        for future in (*self.asks.values(), self.waiter):
            if future is not None and not future.done():
                future.set_result(None)


def is_alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


class ClaudeHooks:
    """Receives the hooks and keeps one `ClaudeSession` for each session."""

    def __init__(self, bridge: Bridge, path=None, agent_calls=None):
        self.bridge = bridge
        self.agent_calls = agent_calls  # An AgentCalls. It uses the same socket.
        self.path = str(path or os.environ.get("REDPHONE_SOCKET") or DEFAULT_SOCKET)
        self.sessions: dict[str, ClaudeSession] = {}
        self.launching: list[str] = []  # Folders where the phone starts an agent now
        self.server = None

    async def run(self):
        with socket.socket(socket.AF_UNIX) as probe:
            with suppress(OSError):
                probe.connect(self.path)
                print("Another Bridge receives the Claude sessions.", flush=True)
                return
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        Path(self.path).unlink(missing_ok=True)
        self.server = await asyncio.start_unix_server(self.handle, self.path, limit=MAX_HOOK_BYTES)
        os.chmod(self.path, 0o600)
        try:
            while True:
                await asyncio.sleep(CHECK_SECONDS)
                self.check()
        finally:
            self.server.close()
            Path(self.path).unlink(missing_ok=True)

    def check(self):
        """Close the sessions that ended without a hook."""
        for item in list(self.sessions.values()):
            if item.stopped:
                removed = not (Path.home() / ".claude/jobs" / item.job).exists()
                if removed or monotonic() - item.stopped > KEEP_STOPPED_SECONDS:
                    self.close(item)
            elif not is_alive(item.pid):
                self.ended(item)

    def close(self, item):
        item.end()
        self.sessions.pop(item.id, None)
        self.bridge.close_session(item.session)

    def ended(self, item):
        if not item.job:
            self.close(item)
            return
        # The conversation stays. A new task continues it.
        item.end()
        item.stopped = monotonic()
        self.bridge.set_state(item.session, "idle")

    async def handle(self, reader, writer):
        async def write(output):
            writer.write(json.dumps(output).encode() + b"\n")
            await writer.drain()

        reply = None
        try:
            message = json.loads(await reader.readline())
            reply = asyncio.ensure_future(reader.readline())  # It ends if the hook ends.
            if "call" in message:
                output = await self.agent_calls.call(message["call"], reply, write)
            else:
                output = await self.dispatch(message, reply, write)
            if output is not None:
                await write(output)
        except (ValueError, KeyError, TypeError, OSError):
            pass
        finally:
            if reply is not None:
                reply.cancel()
            writer.close()

    async def dispatch(self, message, reply, write):
        payload = message["hook"]
        event, session_id = payload["hook_event_name"], payload["session_id"]
        item = self.sessions.get(session_id)
        if event == "SessionEnd":
            if item is not None:
                self.close(item) if payload.get("reason") in ("clear", "resume") else self.ended(item)
            return {}
        if item is None:
            if message.get("again") and any(other.pid == message["pid"] and not other.stopped
                                            for other in self.sessions.values()):
                return {}  # The process has a newer session, for example after /clear.
            state = await self.state(session_id) if message.get("again") else (
                "idle" if event in ("SessionStart", "Stop") else "working")
            item = self.sessions.get(session_id) or self.open(session_id, payload, message, state)
        item.pid, item.job, item.stopped = message["pid"], message.get("job") or "", 0.0
        item.session.can_open = bool(item.job)
        return await (item.wait(reply, write) if message.get("wait") else item.hook(payload, reply))

    def open(self, session_id, payload, message, state):
        folder = payload["cwd"]
        item = ClaudeSession(self.bridge, session_id, folder)
        terminal = message.get("terminal") or ""
        started = bool(message.get("job")) and os.path.realpath(folder) in self.launching
        for other in list(self.sessions.values()):
            if other.pid == message["pid"] and not other.stopped:
                self.close(other)  # One process has one session.
        item.session = self.bridge.open_session(
            Hello(agent="claude", project=Path(folder).name, terminal=terminal),
            item.on_bridge, key=f"claude:{session_id}", rings=started or bool(terminal))
        item.has_task = started
        self.bridge.set_state(item.session, "working" if started else state)
        self.sessions[session_id] = item
        return item

    async def state(self, session_id):
        """Ask Claude Code for the state after a restart of the Bridge."""
        with suppress(OSError, ValueError, TimeoutError):
            process = await asyncio.create_subprocess_exec(
                "claude", "agents", "--json", stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            output, _ = await asyncio.wait_for(process.communicate(), 10)
            for entry in json.loads(output):
                if entry.get("sessionId") == session_id:
                    return "idle" if entry.get("status") == "idle" else "working"
        return "working"

    def open_command(self, session: Session):
        for item in self.sessions.values():
            if item.session is session and item.job:
                return ["claude", "attach", item.job], item.folder

    async def start(self, folder, task, model="", effort="") -> Session:
        """Start a background session and wait for its first hook."""
        folder = os.path.realpath(folder)
        self.launching.append(folder)
        try:
            # A later --resume cannot have these options. It would start a copy.
            options = [*(["--model", model] if model else []), *(["--effort", effort] if effort else [])]
            job = await run_claude(folder, *options, "--bg", prompt_argument(task))
            for _ in range(75):
                for item in self.sessions.values():
                    if item.job == job:
                        self.bridge.set_rings(item.session, True)
                        return item.session
                await asyncio.sleep(0.2)
        finally:
            self.launching.remove(folder)
        raise LaunchError("Claude works, but it does not report to the phone. Install the RedPhone plugin.")
