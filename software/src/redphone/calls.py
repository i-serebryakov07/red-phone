"""Bridge state: agent sessions, their events, and the phone line."""

import asyncio
from dataclasses import dataclass, field
from itertools import count
import re
from time import monotonic
from typing import Awaitable, Callable, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, model_validator

from . import debug, phrases

RING_SECONDS = 30
ACK_SECONDS = 20  # A stopped Claude session needs some seconds to start again.
MAX_SPOKEN = 600
MAX_SPOKEN_ACTION = 200

Agent = Literal["codex", "claude", "demo"]
SessionState = Literal["starting", "working", "idle"]


class Question(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    header: str = Field(default="", max_length=200)
    options: list[str] = Field(default_factory=list, max_length=8)


class Approval(BaseModel):
    """One action that needs permission."""

    title: str = Field(min_length=1, max_length=200)
    subject: str = Field(default="", max_length=24000)  # The command, the path, or the address
    detail: str = Field(default="", max_length=24000)
    reason: str = Field(default="", max_length=4000)
    # False if yes or no is not a complete answer. The user then decides in the terminal.
    decidable: bool = True


class EventIn(BaseModel):
    """An event as an adapter reports it."""

    event_id: str = Field(min_length=1, max_length=200)
    kind: Literal["question", "approval", "result"]
    approval: Approval | None = None
    questions: list[Question] = Field(default_factory=list, max_length=8)
    text: str = Field(default="", max_length=24000)

    @model_validator(mode="after")
    def check_content(self):
        if self.kind == "question" and not self.questions:
            raise ValueError("A question event needs at least one question.")
        if self.kind != "question" and self.questions:
            raise ValueError("Only a question event has questions.")
        if (self.kind == "approval") != (self.approval is not None):
            raise ValueError("An approval event needs the action.")
        return self


class Hello(BaseModel):
    agent: Agent
    project: str = Field(max_length=250)
    terminal: str = Field(default="", max_length=64)  # Set if the browser started the agent


class CallConflict(Exception):
    """The action does not match the current line or event state."""


class InvalidAnswer(Exception):
    pass


class LaunchError(Exception):
    """An agent or a terminal did not start."""


# Sends one message to the adapter and returns its acknowledgement.
Sender = Callable[[dict], Awaitable[dict]]


@dataclass
class Session:
    id: str
    agent: str
    project: str
    label: str
    send: Sender
    terminal: str = ""
    state: str = "starting"
    key: str = ""  # The ID in the CLI. The log keeps the ring choice for it.
    rings: bool = True
    can_open: bool = False  # A browser terminal can open this session.
    active: float = field(default_factory=monotonic)  # The time of the last change

    def public(self):
        return {"id": self.id, "agent": self.agent, "project": self.project,
                "label": self.label, "terminal": self.terminal, "state": self.state,
                "rings": self.rings, "can_open": self.can_open}


@dataclass
class Event:
    id: str
    session: Session
    source_id: str
    kind: str
    questions: list[Question]
    text: str
    created: int
    approval: Approval | None = None
    rang: bool = False
    presented: bool = False
    missed: bool = False
    send: Sender | None = None  # Set if this event has its own way back to the agent
    speech: object | None = None  # A Phrase. It starts with the ring or on the line.
    speech_state: str = "idle"
    speech_error: str | None = None
    speech_metrics: dict = field(default_factory=dict)

    @property
    def priority(self):
        return (1 if self.kind == "result" else 0, self.created)

    def content(self):
        if self.kind == "question":
            return {"questions": [question.model_dump() for question in self.questions]}
        return self.approval.model_dump() if self.kind == "approval" else {"text": self.text}

    @property
    def preview(self):
        text = {"question": lambda: self.questions[0].text, "result": lambda: self.text,
                "approval": lambda: f"{self.approval.title}: {self.approval.subject}"}[self.kind]()
        return " ".join(text.split())[:160]

    def public(self):
        return {
            "id": self.id, "session_id": self.session.id, "label": self.session.label,
            "kind": self.kind, "text": self.text, "missed": self.missed,
            "questions": [question.model_dump() for question in self.questions],
            "approval": None if self.approval is None else self.approval.model_dump(),
            "speech_state": self.speech_state, "speech_error": self.speech_error,
            "speech_metrics": self.speech_metrics,
        }


def reads_complete_action(event: Event):
    """Return True if the phone reads the complete action. Key 9 needs this."""
    return event.approval.decidable and len(event.approval.subject) <= MAX_SPOKEN_ACTION


MARKDOWN = [
    (re.compile(r"```.*?(```|$)", re.DOTALL), " "),
    (re.compile(r"!?\[([^\]]*)\]\([^)]*\)"), r"\1"),  # A link
    (re.compile(r"https?://\S+"), ""),
    (re.compile(r"^\s*(#+|>|[-*+]|\|?[-:| ]+\|?$)\s*", re.MULTILINE), ""),
    (re.compile(r"\*\*|__|`"), ""),
    (re.compile(r"\s*\|\s*"), ", "),
]


def plain(text: str):
    """Remove the marks that a voice cannot read."""
    for pattern, replacement in MARKDOWN:
        text = pattern.sub(replacement, text)
    return " ".join(text.split())


def spoken_text(event: Event, language="en", project=None) -> list[str]:
    """Return the parts of the message. The phone has a prepared sound for the fixed ones."""
    def fixed(text):
        return phrases.fixed(text, language)

    number = event.session.label.partition("#")[2]  # It separates two sessions in one project.
    parts = [phrases.name(phrases.AGENTS[event.session.agent]), f"{event.session.project}." if project is None
             else phrases.name(project), *phrases.digits(number, language)]
    if event.kind == "result":
        text = plain(event.text)
        if not text:
            return [*parts, fixed("The round is complete.")]
        if len(text) <= MAX_SPOKEN // 2:
            return [*parts, text]
        return [*parts, text[:MAX_SPOKEN // 2].rsplit(" ", 1)[0] + "…", fixed("The full result is on screen.")]
    if event.kind == "approval":
        action = event.approval
        parts += [fixed("asks for permission."), fixed(f"{action.title}.")]
        if not reads_complete_action(event):
            return [*parts, fixed("Please decide on screen.")]
        subject = " ".join(action.subject.split())
        return [*parts, *([subject] if subject else []), *([fixed("The details are on screen.")] if action.detail else [])]
    questions = []
    for question in event.questions:
        options = " ".join(f"{index}. {option}." for index, option in enumerate(question.options, 1))
        questions.append(f"{question.text} {options}".strip())
    text = " ".join(questions)
    # Never cut an option or a question in speech. Keep long content on screen.
    return [*parts, fixed("Please read the question on screen.") if len(text) > MAX_SPOKEN else text]


class Log:
    """Receives each change of an event. The store keeps them. This class ignores them.

    The outcomes are `answered`, `allowed`, `denied`, `heard`, `replaced`, `terminal`, and `closed`.
    """

    def opened(self, event: Event):
        pass

    def missed(self, event: Event):
        pass

    def closed(self, event: Event, outcome: str, reply=None):
        pass

    def delivered(self, event: Event, status: str):
        pass

    def task(self, session: Session, text: str, status: str):
        pass

    def ring_choice(self, key: str) -> bool | None:
        """Return the choice of the user, or None."""

    def save_ring_choice(self, key: str, rings: bool):
        pass


class Bridge:
    def __init__(self, ring_seconds=RING_SECONDS, ack_seconds=ACK_SECONDS, log: Log | None = None):
        self.log = log or Log()
        self.do_not_disturb = False
        self.ring_seconds = ring_seconds
        self.ack_seconds = ack_seconds
        self.sessions: dict[str, Session] = {}
        self.events: dict[str, Event] = {}
        self.line = "on_hook"  # on_hook, ringing, off_hook
        self.bound: Session | None = None
        self.dialing = False  # The user starts an agent. A new event must not take the line.
        self.external = False  # Another application uses the phone. Agent calls wait.
        self.ringing: Event | None = None
        self.ring_started = 0.0
        self.ring_timer: asyncio.TimerHandle | None = None
        self.last: dict | None = None
        self.changed = asyncio.Event()
        self.order = count()
        # Called with an event that became current on an off-hook line.
        self.on_present: Callable[[Event], None] = lambda event: None
        self.on_ring: Callable[[Event], None] = lambda event: None

    # State broadcasting

    def publish(self):
        current = self.current()
        if current is not None and self.line == "off_hook" and not current.presented:
            current.presented = True
            self.on_present(current)
        previous, self.changed = self.changed, asyncio.Event()
        previous.set()

    def snapshot(self):
        current = self.current()
        waiting = [event for event in self.pending() if event is not current]
        calls = self.calls()
        return {
            "line": self.line,
            "external": self.external,
            "session": None if self.bound is None else self.bound.public(),
            "ringing": None if self.ringing is None else {
                "event_id": self.ringing.id, "label": self.ringing.session.label,
                "session_id": self.ringing.session.id, "kind": self.ringing.kind,
                "remaining_seconds": max(0, self.ring_started + self.ring_seconds - monotonic()),
            },
            "current": None if current is None or self.line != "off_hook" else current.public(),
            "queue": [{"id": event.id, "label": event.session.label, "kind": event.kind,
                       "session_id": event.session.id, "preview": event.preview,
                       "missed": event.missed, "rings": event.session.rings} for event in waiting],
            "others_waiting": sum(
                1 for event in calls if event is not current and event.session is not self.bound
            ),
            "sessions": [session.public() for session in self.sessions.values()],
            "last": self.last,
        }

    # Queries

    def pending(self, session: Session | None = None):
        events = [event for event in self.events.values()
                  if session is None or event.session is session]
        return sorted(events, key=lambda event: event.priority)

    def calls(self):
        """The events of the sessions that ring."""
        return [event for event in self.pending() if event.session.rings]

    def current(self):
        if self.bound is None:
            return None
        events = self.pending(self.bound)
        return events[0] if events else None

    def event(self, event_id: str) -> Event:
        event = self.events.get(event_id)
        if event is None:
            raise CallConflict("This request is no longer pending.")
        return event

    # Adapter side

    def open_session(self, hello: Hello, send: Sender, key="", rings=True):
        choice = self.log.ring_choice(key) if key else None
        same = [s for s in self.sessions.values() if (s.agent, s.project) == (hello.agent, hello.project)]
        name = {"codex": "Codex", "claude": "Claude", "demo": "Demo"}[hello.agent]
        base = f"{name} · {hello.project}"
        used = {s.label for s in same}
        label = next(text for n in count(1) if (text := base if n == 1 else f"{base} #{n}") not in used)
        session = Session(str(uuid4()), hello.agent, hello.project, label, send, hello.terminal,
                          key=key, rings=rings if choice is None else choice)
        self.sessions[session.id] = session
        debug.log("software", "session opened", session=label, agent=hello.agent)
        self.publish()
        return session

    def close_session(self, session: Session):
        self.sessions.pop(session.id, None)
        debug.log("software", "session closed", session=session.label)
        for event in self.pending(session):
            self.drop(event, "closed")
        if self.bound is session:
            self.bound = None
        self.ring_next()
        self.publish()

    def set_rings(self, session: Session, rings: bool):
        session.rings = rings
        if session.key:
            self.log.save_ring_choice(session.key, rings)
        if not rings and self.ringing is not None and self.ringing.session is session:
            self.stop_ring()
            self.ring_next()
        self.publish()

    def set_state(self, session: Session, state: SessionState):
        if state != session.state:
            debug.log("software", "session state", session=session.label, state=state)
        session.state, session.active = state, monotonic()
        self.publish()

    def latest(self, agent: str, project: str) -> Session | None:
        """Return the session with the last activity."""
        found = [s for s in self.sessions.values() if (s.agent, s.project) == (agent, project)]
        return max(found, key=lambda session: session.active, default=None)

    def add_event(self, session: Session, payload: EventIn, send: Sender | None = None):
        if any(e.session is session and e.source_id == payload.event_id for e in self.events.values()):
            return
        if payload.kind == "result":
            # A newer result replaces an older one from the same session.
            for old in self.pending(session):
                if old.kind == "result":
                    self.drop(old, "heard" if old.presented else "replaced")
        event = Event(str(uuid4()), session, payload.event_id, payload.kind,
                      payload.questions, payload.text, next(self.order), payload.approval, send=send)
        self.events[event.id] = event
        self.log.opened(event)
        debug.log("software", "event", session=session.label, kind=event.kind, id=event.id, content=event.content())
        if not session.rings and self.bound is not session:
            self.stay_silent(event)
        elif self.line == "on_hook":
            self.ring(event)
        elif self.line == "off_hook" and self.bound is None and not self.dialing:
            self.bound = session
        self.publish()
        return event

    def resolve(self, session: Session, source_id: str):
        for event in self.pending(session):
            if event.source_id == source_id:
                heard = event.kind == "result" and event.presented
                self.drop(event, "heard" if heard else "terminal")
                self.ring_next()
        self.publish()

    def drop(self, event: Event, outcome: str, reply=None):
        self.events.pop(event.id, None)
        debug.log("software", "event closed", session=event.session.label, kind=event.kind, id=event.id, outcome=outcome)
        if event.speech is not None:
            event.speech.cancel()  # The model is then free for the next message.
        self.log.closed(event, outcome, reply)
        if self.ringing is event:
            self.stop_ring()

    # Ringing

    def ring(self, event: Event):
        self.stop_ring()
        if self.do_not_disturb:
            self.miss(event.session)
            return
        if self.external:
            if event.kind == "question":  # The terminal must not wait until the end of the other call.
                self.notify_missed(event)
            return
        event.rang = True
        self.ringing = event
        self.line = "ringing"
        self.ring_started = monotonic()
        debug.log("software", "ring", session=event.session.label, kind=event.kind)
        self.on_ring(event)
        self.ring_timer = asyncio.get_running_loop().call_later(self.ring_seconds, self.ring_timeout, event)

    def stop_ring(self):
        if self.ring_timer is not None:
            self.ring_timer.cancel()
        self.ring_timer = None
        self.ringing = None
        if self.line == "ringing":
            self.line = "on_hook"

    def ring_timeout(self, event: Event):
        if self.ringing is not event:
            return
        self.stop_ring()
        self.miss(event.session)
        self.publish()

    def miss(self, session: Session):
        for event in self.pending(session):
            self.mark_missed(event)

    def mark_missed(self, event: Event):
        event.rang = True
        if not event.missed:
            event.missed = True
            debug.log("software", "missed", session=event.session.label, kind=event.kind)
            self.log.missed(event)
        if event.kind != "result":
            self.notify_missed(event)

    def stay_silent(self, event: Event):
        """The event only appears on the screen. Claude shows a question in its terminal at once."""
        event.rang = True
        if event.kind == "question":
            self.notify_missed(event)

    def set_do_not_disturb(self, on: bool):
        self.do_not_disturb = on
        if on and self.ringing is not None:
            self.ring_timeout(self.ringing)

    def ring_next(self):
        if self.line != "on_hook" or self.external:
            return
        fresh = [event for event in self.calls() if not event.rang and not event.presented]
        for event in sorted(fresh, key=lambda event: event.created):
            if self.line == "on_hook" and not event.rang:
                self.ring(event)

    def notify_missed(self, event: Event):
        async def send():
            try:
                await (event.send or event.session.send)({"type": "missed", "event_id": event.source_id})
            except Exception:
                pass
        asyncio.get_running_loop().create_task(send())

    # Phone side

    def pickup(self, session_id: str | None = None):
        """Pick up the handset. With a session, call it. This also works during another call."""
        if self.external:
            raise CallConflict("Another application uses the phone.")
        if session_id is not None:
            session = self.sessions.get(session_id)
            if session is None:
                raise CallConflict("This session is closed.")
            self.stop_ring()
            self.line = "off_hook"
            self.bound = session
            debug.log("software", "pickup", session=session.label)
            self.publish()
            return
        if self.line == "off_hook":
            raise CallConflict("The handset is already off the hook.")
        event = self.ringing
        self.stop_ring()
        self.line = "off_hook"
        debug.log("software", "pickup")
        if event is None:
            event = next(iter(self.calls()), None)
        self.bound = None if event is None else event.session
        self.publish()

    def hangup(self):
        if self.line != "off_hook":
            raise CallConflict("The handset is not off the hook.")
        self.bound = None
        self.line = "on_hook"
        debug.log("software", "hangup")
        for event in self.pending():
            if event.presented and event.kind == "result":
                self.drop(event, "heard")
            elif event.presented:
                self.mark_missed(event)
        self.ring_next()
        self.publish()

    def skip(self):
        """Move the handset to the next session with a pending event. Without one, leave the session."""
        if self.line != "off_hook":
            raise CallConflict("Pick up the handset first.")
        current = self.current()
        if current is not None and current.kind == "result":
            self.drop(current, "heard")
        # A skipped call does not come again during this pickup.
        others = [event for event in self.calls() if event.session is not self.bound and not event.presented]
        self.bound = others[0].session if others else None
        self.publish()

    def set_external(self, on: bool, handset_up=False):
        """Give the phone to another application, or take it back. The waiting calls ring after that."""
        if on == self.external:
            return
        if on:
            ringing = self.ringing
            self.external = True
            self.stop_ring()
            if ringing is not None:
                ringing.rang = False  # It rings again later.
            if self.line == "off_hook":
                self.hangup()
        else:
            self.external = False
            if handset_up:
                self.line = "off_hook"  # The dial tone starts.
            self.ring_next()
        self.publish()

    def stop_dialing(self, session: Session | None = None):
        """Give the line to the new session, or to an event that came in the meantime."""
        self.dialing = False
        if self.line == "off_hook" and self.bound is None:
            event = next((event for event in self.calls() if not event.presented), None)
            self.bound = session or (event and event.session)
        self.publish()

    def on_line(self, event_id: str, kind: str) -> Event:
        if self.line != "off_hook":
            raise CallConflict("Pick up the handset first.")
        event = self.event(event_id)
        if event.kind != kind or event.session is not self.bound:
            raise CallConflict("This request is not on the line.")
        return event

    async def answer(self, event_id: str, answers: list[str]):
        event = self.on_line(event_id, "question")
        if len(answers) != len(event.questions) or any(not a.strip() for a in answers):
            raise InvalidAnswer("Answer every question.")
        answers = [a.strip() for a in answers]
        return await self.reply(event, "answered", answers, {"type": "answer", "answers": answers})

    async def decide(self, event_id: str, allow: bool):
        event = self.on_line(event_id, "approval")
        if not event.approval.decidable:
            raise CallConflict("Decide this request in the terminal.")
        return await self.reply(event, "allowed" if allow else "denied", None, {"type": "decision", "allow": allow})

    async def reply(self, event: Event, outcome: str, content, message: dict):
        self.drop(event, outcome, content)
        self.publish()
        status = await self.deliver(event.session, {**message, "event_id": event.source_id}, event.send)
        self.log.delivered(event, status)
        self.report(outcome, event.session, status)
        return status

    def report(self, action: str, session: Session, status: str):
        self.last = {"id": next(self.order), "action": action, "label": session.label, "status": status}
        self.publish()

    async def task(self, session_id: str, text: str):
        session = self.sessions.get(session_id)
        if self.line != "off_hook" or session is None or session is not self.bound:
            raise CallConflict("This session is not on the line.")
        if session.state != "idle":
            raise CallConflict("The agent is still working.")
        if not text.strip():
            raise InvalidAnswer("Enter a task.")
        status = await self.deliver(session, {"type": "task", "text": text.strip()})
        if status == "delivered":
            for event in self.pending(session):
                if event.kind == "result":
                    self.drop(event, "heard")
            session.state = "working"
        self.log.task(session, text.strip(), status)
        self.report("task", session, status)
        return status

    async def deliver(self, session: Session, message: dict, send: Sender | None = None):
        """Send once. Never repeat a message with an unknown outcome."""
        start = monotonic()
        try:
            ack = await asyncio.wait_for((send or session.send)(message), self.ack_seconds)
        except (TimeoutError, ConnectionError):
            status = "unknown"
        else:
            status = "delivered" if ack.get("ok") else ack.get("reason") or "rejected"
        debug.log("software", "delivery", session=session.label, status=status,
                  ms=round((monotonic() - start) * 1000), message=message)
        return status
