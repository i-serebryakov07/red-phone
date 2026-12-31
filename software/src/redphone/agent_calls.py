"""Calls that an agent starts itself with the skill `call-user`."""

import asyncio
from pathlib import Path
from typing import Callable, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, ValidationError, model_validator

from .calls import MAX_SPOKEN, Bridge, EventIn, Hello, Question, Session

LIMIT_SECONDS = 560  # Claude Code stops a command after 10 minutes.


class CallIn(BaseModel):
    text: str = Field(min_length=1)
    options: list[str] = Field(default_factory=list, max_length=8)
    agent: Literal["claude", "codex"]
    folder: str = Field(min_length=1, max_length=1000)
    session: str = Field(default="", max_length=200)  # The ID in the CLI

    @model_validator(mode="after")
    def check_length(self):
        # The phone must read the complete question. Each option gets a number.
        if len(self.text) + sum(len(option) + 6 for option in self.options) > MAX_SPOKEN:
            raise ValueError(f"The text and the options are longer than {MAX_SPOKEN} characters.")
        return self


def project_folder(folder, projects_dir):
    """Return the name of the project folder. The agent can be in a folder below it."""
    path, root = Path(folder), Path(projects_dir).expanduser()
    if path != root and path.is_relative_to(root):
        return path.relative_to(root).parts[0]
    return path.name or "/"


class AgentCalls:
    """Each call is one question. The agent waits for its answer."""

    def __init__(self, bridge: Bridge, unavailable: Callable[[], str], projects_dir: Callable[[], str],
                 find: Callable[[str, str], Session | None]):
        self.bridge = bridge
        self.unavailable = unavailable  # Returns the reason, or an empty text
        self.projects_dir = projects_dir
        self.find = find  # agent, ID in the CLI -> the session that the phone has already

    async def call(self, request, reply: asyncio.Future, write):
        """Return the result. `reply` ends if the agent stops the command."""
        try:
            request = CallIn.model_validate(request)
        except ValidationError as exc:
            return {"status": "invalid", "reason": exc.errors()[0]["msg"].removeprefix("Value error, ")}
        if reason := self.unavailable():
            return {"status": "unavailable", "reason": reason}
        await write({"status": "waiting"})

        result = asyncio.get_running_loop().create_future()
        event_id = f"call-{uuid4()}"
        event = None

        async def send(message):
            if result.done() or reply.done():
                return {"ok": False, "reason": "stale"}
            if message["type"] == "answer":
                result.set_result({"status": "answered", "answer": message["answers"][0]})
            else:
                result.set_result({"status": "hung_up" if event and event.presented else "missed"})
            return {"ok": True}

        # The user can be on the line with this agent. The question must come to the same line.
        known = self.find(request.agent, request.session)
        session = known if known and known.rings else self.bridge.open_session(
            Hello(agent=request.agent, project=project_folder(request.folder, self.projects_dir())), send)
        try:
            if session is not known:
                self.bridge.set_state(session, "working")
            event = self.bridge.add_event(session, EventIn(event_id=event_id, kind="question", questions=[
                Question(text=request.text, options=request.options)]), send)
            await asyncio.wait((result, reply), timeout=LIMIT_SECONDS, return_when=asyncio.FIRST_COMPLETED)
            return result.result() if result.done() else {"status": "missed"}
        finally:
            if session is known:
                self.bridge.resolve(session, event_id)
            else:
                self.bridge.close_session(session)
