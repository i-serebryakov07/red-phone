"""The operator: a fast agent that answers short questions or sends work to the agent of a project."""

import asyncio
import json
from pathlib import Path
from time import monotonic
from typing import Literal

from pydantic import BaseModel, ValidationError

from . import debug
from .calls import Bridge, LaunchError
from .claude import ClaudeChat
from .codex import CodexClient
from .models import CYRILLIC
from .store import DEFAULT_PATH, OperatorChoice, Project

FOLDER = DEFAULT_PATH.parent / "operator"  # An empty folder
ANSWER_SECONDS = 30  # A web search takes about 8 s.
SUMMARY_SECONDS = 180

INSTRUCTIONS = """You are the operator of a telephone. A developer calls you to talk with coding agents.
A voice reads your text aloud, and the text of the caller comes from speech recognition. It can contain errors, \
for example in the names of projects.

Return one of these actions:
- answer: Answer a general question, or a question about the projects and the agents below. Put the answer in "say".
- route: Send work to the agent of a project. Put the name of the project in "project". Put the complete request in \
"task", in the language of the caller. Do not add requirements that the caller did not state.
- ask: Ask one short question in "say" if the project or the request is not clear. Never guess a project.

Rules:
- You cannot read files or change anything. Send each question about the code of a project to its agent.
- Set "agent" only if the caller names an agent. Otherwise leave it empty.
- Set "session" to "new" or "current" only if the caller asks for a new session or for the current one. \
Otherwise use "unknown".
- Use the language of the caller in "say". Use one to three short sentences. Do not use Markdown, links or sources.

Projects:
"""

SUMMARY = """Describe the software project in the current folder for a telephone operator. The operator uses your text \
to select the correct project for a request and to answer general questions about it.
Read the README and the main files first. Read only files in this folder. Never repeat passwords, keys or personal data.
Write at most 120 words in English, as plain text without Markdown: what the project does, its main parts, \
its technology, and other names that a person can use for it."""

SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["action", "say", "project", "agent", "task", "session"],
    "properties": {
        "action": {"type": "string", "enum": ["answer", "ask", "route"]},
        "say": {"type": "string"},
        "project": {"type": "string"},
        "agent": {"type": "string", "enum": ["", "claude", "codex"]},
        "task": {"type": "string"},
        "session": {"type": "string", "enum": ["new", "current", "unknown"]},
    },
}


class Reply(BaseModel):
    action: Literal["answer", "ask", "route"]
    say: str = ""
    project: str = ""
    agent: Literal["", "claude", "codex"] = ""
    task: str = ""
    session: Literal["new", "current", "unknown"] = "unknown"


class OperatorCall:
    """One conversation. It ends when the user hangs up."""

    def __init__(self, operator):
        self.operator = operator
        self.chat = asyncio.create_task(operator.open(INSTRUCTIONS + operator.projects(), FOLDER))

    async def ask(self, text) -> Reply:
        """Return a reply that the phone can use."""
        debug.log("software", "operator request", text=text)
        start = monotonic()
        try:
            async with asyncio.timeout(ANSWER_SECONDS):
                chat = await asyncio.shield(self.chat)
                answer = await chat.ask(f"{self.operator.agents()}\n\nThe caller says: {text}", SCHEMA)
            debug.log("software", "operator reply", ms=round((monotonic() - start) * 1000), reply=answer)
            reply = Reply.model_validate_json(answer)
        except TimeoutError as exc:
            raise LaunchError("The operator does not answer.") from exc
        except ValidationError as exc:
            raise LaunchError("The operator gave an answer that the phone cannot use.") from exc
        russian = bool(CYRILLIC.search(text))
        if reply.action == "route" and self.operator.settings().project(reply.project) is None:
            return Reply(action="ask", say="Для какого проекта?" if russian else "For which project?")
        if reply.action == "route" and not reply.task.strip():
            return Reply(action="ask", say="Что нужно сделать?" if russian else "What is the task?")
        if reply.action != "route" and not reply.say.strip():
            reply.say = "Повторите, пожалуйста." if russian else "Please say that again."
        return reply

    def close(self):
        async def close():
            self.chat.cancel()
            (chat,) = await asyncio.gather(self.chat, return_exceptions=True)
            if not isinstance(chat, BaseException):
                await chat.close()

        self.operator.background(close())


class Operator:
    def __init__(self, bridge: Bridge, codex: CodexClient, settings, background=asyncio.create_task):
        self.bridge = bridge
        self.codex = codex
        self.settings = settings  # Returns the current settings
        self.background = background

    def call(self) -> OperatorCall:
        return OperatorCall(self)

    async def open(self, instructions, folder, read_files=False):
        choice: OperatorChoice = self.settings().operator
        if folder == FOLDER:
            FOLDER.mkdir(parents=True, exist_ok=True)
        arguments = (instructions, folder, choice.model, choice.effort, read_files)
        return ClaudeChat(*arguments) if choice.agent == "claude" else await self.codex.chat(*arguments)

    def projects(self):
        return "\n".join(json.dumps({"name": project.name, "default agent": project.agent, "summary": project.summary},
                                    ensure_ascii=False) for project in self.settings().projects) or "None."

    def agents(self):
        """Describe the open sessions of the known projects."""
        names = {project.folder: project.name for project in self.settings().projects}
        lines = [f"- {session.agent} in {names[session.project]}: {session.state}"
                 for session in self.bridge.sessions.values() if session.project in names]
        return "Open sessions now:\n" + ("\n".join(lines) or "None.")

    async def summarize(self, project: Project, folder: Path) -> str:
        """Read the project and describe it. This is the only task of the operator that reads files."""
        try:
            async with asyncio.timeout(SUMMARY_SECONDS):
                chat = await self.open("You describe software projects. You only read files.", folder, True)
                try:
                    return (await chat.ask(f"The name of the project is {project.name}.\n{SUMMARY}")).strip()[:4000]
                finally:
                    await chat.close()
        except TimeoutError as exc:
            raise LaunchError("The summary took too long.") from exc
