"""The HTTP routes of the web application."""

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from time import time
from typing import Callable, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError, field_validator

from . import debug, music, phrases, skill
from .access import CODE_SECONDS, COOKIE, Access, device_name
from .calls import Bridge, CallConflict, LaunchError, Session
from .claude import MODELS as CLAUDE_MODELS, ClaudeHooks
from .codex import CodexClient
from .demo import DemoAgent, Theater
from .operator import Operator
from .sound import to_wav, tone
from .speech import MAX_AUDIO_BYTES, MODELS, SpeechWorker
from .station import RATE, VirtualStation
from .store import Choice, OperatorChoice, Project, Settings, Store
from .terminals import Terminals, project_folders, project_path

YEAR = 365 * 24 * 3600


@dataclass
class Hub:
    """The parts of the running application."""

    bridge: Bridge
    store: Store
    speech: SpeechWorker
    access: Access
    terminals: Terminals
    claude: ClaudeHooks
    codex: CodexClient
    demo: DemoAgent
    operator: Operator
    settings: Settings
    theater: Theater
    call: object | None = None  # A PhoneCall, if the station is on
    sockets: dict[int, set] = field(default_factory=dict)  # Open WebSockets of each paired device
    background: Callable = asyncio.create_task  # Runs a coroutine that a browser must not stop
    debug_folder: Path | None = None  # Set in the debug mode
    summaries: dict[str, str] = field(default_factory=dict)  # Project ID -> "loading" or an error

    @property
    def station(self):
        return self.call and self.call.station

    def snapshot(self):
        status = self.station and self.station.status
        return {
            **self.bridge.snapshot(),
            "do_not_disturb": self.settings.do_not_disturb,
            "station": {"enabled": self.station is not None, "connected": status is not None,
                        "handset_up": bool(status and status.handset_up),
                        "virtual": isinstance(self.station, VirtualStation),
                        "mac_audio": self.call is not None and self.call.mac is not None},
            "terminals": self.terminals.public(),
            "debug": self.debug_folder is not None,
            "story": self.theater.public(),
        }

    async def start_agent(self, agent, project, task, model="", effort="") -> Session:
        """Start an agent that works without a terminal."""
        folder = await asyncio.to_thread(project_path, self.settings.projects_dir, project)
        session = await (self.claude if agent == "claude" else self.codex).start(folder, task, model, effort)
        self.store.task(session, task, "delivered")
        return session

    def open_terminal(self, session_id):
        """Open a session in a browser terminal. Use the current one if it runs."""
        session = self.bridge.sessions.get(session_id)
        if session is None:
            raise CallConflict("This session is closed.")
        if not self.terminals.running(session.terminal):
            command = self.claude.open_command(session) or self.codex.open_command(session)
            if command is None:
                raise CallConflict("This session is open in its own terminal on the Mac.")
            arguments, folder = command
            session.terminal = self.terminals.start(session.agent, session.project, folder, arguments, True).id
            self.bridge.publish()
        return self.terminals.items[session.terminal]

    def apply(self, settings: Settings):
        self.settings = settings
        self.bridge.ring_seconds = settings.ring_seconds
        self.bridge.set_do_not_disturb(settings.do_not_disturb)

    def change(self, **changes) -> Settings:
        """Check, store and apply new settings."""
        try:
            new = Settings.model_validate({**self.settings.model_dump(), **changes})
        except ValidationError as exc:
            raise HTTPException(422, exc.errors()[0]["msg"].removeprefix("Value error, ")) from exc
        self.store.save_settings(new)
        debug.log("software", "settings", changes=changes)
        self.apply(new)
        self.speech.settings_changed()
        self.bridge.publish()
        return new

    def change_project(self, project_id, **changes) -> Project:
        if not any(project.id == project_id for project in self.settings.projects):
            raise HTTPException(404, "This project does not exist.")
        projects = [{**project.model_dump(), **(changes if project.id == project_id else {})}
                    for project in self.settings.projects]
        return next(project for project in self.change(projects=projects).projects if project.id == project_id)

    async def summarize(self, project: Project):
        """Let the operator model describe the project."""
        if self.summaries.get(project.id) == "loading":
            return
        self.summaries[project.id] = "loading"
        try:
            folder = await asyncio.to_thread(project_path, self.settings.projects_dir, project.folder)
            summary = await self.operator.summarize(project, folder)
            current = next((item for item in self.settings.projects if item.id == project.id), None)
            if current and current.summary == project.summary:  # The user did not write a text in the meantime.
                self.change_project(project.id, summary=summary)
        except LaunchError as exc:
            self.summaries[project.id] = str(exc)
        except Exception as exc:
            self.summaries[project.id] = f"The summary failed: {type(exc).__name__}."
        else:
            del self.summaries[project.id]


class PickupIn(BaseModel):
    session_id: str | None = None


class AnswerIn(BaseModel):
    answers: list[str] = Field(min_length=1, max_length=8)


class DecisionIn(BaseModel):
    allow: bool


class TaskIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class SpeakIn(BaseModel):
    text: str = Field(min_length=1, max_length=600)
    voice: str | None = Field(default=None, max_length=50)


class SettingsIn(BaseModel):
    """The fields to change."""

    voice: str | None = Field(default=None, max_length=50)
    tts: Literal[tuple(MODELS["tts"])] | None = None
    stt: Literal[tuple(MODELS["stt"])] | None = None
    language: Literal["ru", "en"] | None = None
    detect_language: bool | None = None
    phone_language: Literal["ru", "en"] | None = None
    speech_speed: float | None = Field(default=None, ge=1, le=1.6)
    end_seconds: float | None = Field(default=None, ge=0.6, le=3)
    speech_threshold: int | None = Field(default=None, ge=100, le=3000)
    vocabulary: str | None = Field(default=None, max_length=600)
    ring_seconds: int | None = Field(default=None, ge=10, le=110)
    do_not_disturb: bool | None = None
    projects_dir: str | None = Field(default=None, min_length=1, max_length=1000)
    operator: OperatorChoice | None = None
    hold_sound: Literal["canon", "elise", "tone"] | None = None


class SkillIn(BaseModel):
    on: bool


class SessionIn(BaseModel):
    rings: bool


class ProjectIn(Choice):
    """A new project, or the changed fields of a project."""

    name: str = Field(min_length=1, max_length=60)
    folder: str = Field(min_length=1, max_length=250)
    number: str = Field(default="", pattern=r"^[0-9]{0,8}$")
    summary: str = Field(default="", max_length=4000)


class TerminalIn(BaseModel):
    agent: Literal["claude", "codex"]
    project: str = Field(min_length=1, max_length=250)


class AgentIn(Choice):
    project: str = Field(min_length=1, max_length=250)
    task: str = Field(min_length=1, max_length=4000)

    @field_validator("task", mode="before")
    @classmethod
    def strip(cls, value):
        return value.strip() if isinstance(value, str) else value


class PairIn(BaseModel):
    code: str = Field(pattern=r"^\d{6}$")


def create_router(hub: Hub):
    router = APIRouter()
    bridge = hub.bridge

    def local_only(request: Request):
        if not hub.access.is_local(request):
            raise HTTPException(403, "Do this on the Mac.")

    # Line

    @router.post("/line/pickup", status_code=204)
    async def pickup(payload: PickupIn):
        bridge.pickup(payload.session_id)

    @router.post("/line/hangup", status_code=204)
    async def hangup():
        bridge.hangup()

    @router.post("/line/skip", status_code=204)
    async def skip():
        bridge.skip()

    @router.post("/line/transcribe")
    async def transcribe(request: Request):
        if bridge.line != "off_hook":
            raise CallConflict("Pick up the handset first.")
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > MAX_AUDIO_BYTES:
                raise HTTPException(413, "The recording exceeds 4 MB.")
            data.extend(chunk)
        if not data:
            raise HTTPException(422, "The recording is empty.")
        text, metrics = await hub.speech.transcribe(bytes(data))
        if not text:
            raise HTTPException(422, "Speech was not recognized. Record again or type the text.")
        return {"text": text, "metrics": metrics}

    # Events and sessions

    @router.post("/events/{event_id}/answer")
    async def answer(event_id: str, payload: AnswerIn):
        return {"status": await bridge.answer(event_id, payload.answers)}

    @router.post("/events/{event_id}/decision")
    async def decide(event_id: str, payload: DecisionIn):
        return {"status": await bridge.decide(event_id, payload.allow)}

    @router.get("/events/{event_id}/audio")
    async def audio(event_id: str):
        event = bridge.event(event_id)
        if event.speech_state != "ready":
            raise HTTPException(404, "Speech is not ready yet.")
        return Response(event.speech.wav(), media_type="audio/wav")

    @router.post("/sessions/{session_id}/task")
    async def task(session_id: str, payload: TaskIn):
        return {"status": await bridge.task(session_id, payload.text)}

    @router.patch("/sessions/{session_id}", status_code=204)
    async def change_session(session_id: str, payload: SessionIn):
        session = bridge.sessions.get(session_id)
        if session is None:
            raise CallConflict("This session is closed.")
        bridge.set_rings(session, payload.rings)

    @router.post("/sessions/{session_id}/terminal")
    async def open_terminal(session_id: str):
        return hub.open_terminal(session_id).public()

    # Agents

    @router.post("/agents")
    async def start_agent(payload: AgentIn):
        # A browser that goes away must not stop the start.
        return (await asyncio.shield(hub.start_agent(
            payload.agent, payload.project, payload.task, payload.model, payload.effort))).public()

    @router.get("/projects")
    async def projects():
        return {"folder": hub.settings.projects_dir,
                "folders": await asyncio.to_thread(project_folders, hub.settings.projects_dir),
                "projects": [{**project.model_dump(), "summary_state": hub.summaries.get(project.id, "")}
                             for project in hub.settings.projects]}

    @router.post("/projects")
    async def add_project(payload: ProjectIn):
        await asyncio.to_thread(project_path, hub.settings.projects_dir, payload.folder)
        project = Project(**payload.model_dump())
        hub.change(projects=[*hub.settings.model_dump()["projects"], project.model_dump()])
        if not project.summary:
            hub.background(hub.summarize(project))
        return project

    @router.put("/projects/{project_id}")
    async def change_project(project_id: str, payload: ProjectIn):
        await asyncio.to_thread(project_path, hub.settings.projects_dir, payload.folder)
        return hub.change_project(project_id, **payload.model_dump())

    @router.post("/projects/{project_id}/summary", status_code=202)
    async def summarize(project_id: str):
        hub.background(hub.summarize(hub.change_project(project_id)))

    @router.delete("/projects/{project_id}", status_code=204)
    async def remove_project(project_id: str):
        hub.change_project(project_id)  # Check that it exists.
        hub.change(projects=[project.model_dump() for project in hub.settings.projects if project.id != project_id])

    @router.get("/agents/models")
    async def agent_models():
        return {"claude": CLAUDE_MODELS, "codex": await hub.codex.models()}

    @router.post("/terminals")
    async def launch(payload: TerminalIn):
        folder = await asyncio.to_thread(project_path, hub.settings.projects_dir, payload.project)
        return hub.terminals.start(payload.agent, payload.project, folder, [payload.agent]).public()

    @router.delete("/terminals/{terminal_id}", status_code=204)
    async def stop(terminal_id: str):
        await hub.terminals.remove(terminal_id)

    @router.get("/skill")
    async def skill_state():
        return {"on": skill.is_on()}

    @router.put("/skill")
    async def switch_skill(payload: SkillIn):
        skill.switch(payload.on)
        return {"on": skill.is_on()}

    # History

    @router.get("/history")
    async def history(search: str = "", before: int | None = None, missed: bool = False):
        return hub.store.history(search[:200], before, missed)

    @router.delete("/history", status_code=204)
    async def clear_history():
        hub.store.delete_history()

    @router.delete("/history/{entry_id}", status_code=204)
    async def delete_entry(entry_id: int):
        hub.store.delete_history(entry_id)

    # Settings and speech

    @router.get("/settings")
    async def settings():
        return hub.settings.model_dump()

    @router.patch("/settings")
    async def change_settings(payload: SettingsIn, request: Request):
        changes = payload.model_dump(exclude_none=True)
        if "projects_dir" in changes:
            local_only(request)  # This folder limits what a paired device can start.
            if not await asyncio.to_thread(project_folders, changes["projects_dir"]):
                raise HTTPException(422, "This folder does not exist or has no project folders.")
        voices = MODELS["tts"][changes.get("tts", hub.settings.tts)].voices
        if "voice" in changes and changes["voice"] not in voices:
            raise HTTPException(422, "This model does not have this voice.")
        if changes.get("voice", hub.settings.voice) not in voices:
            changes["voice"] = voices[0]
        new = hub.change(**changes)
        if hub.call and {"tts", "stt"} & changes.keys():
            hub.background(hub.speech.warm())
        return new.model_dump()

    @router.get("/speech/models")
    async def speech_models():
        return await asyncio.to_thread(hub.speech.models)

    @router.post("/speech/models/{kind}/{key}", status_code=202)
    async def download_model(kind: Literal["tts", "stt"], key: str):
        if key not in MODELS[kind]:
            raise HTTPException(404, "This model does not exist.")
        hub.background(hub.speech.download(kind, key))

    @router.get("/speech/phrases")
    async def list_phrases():
        """List the fixed phrases. The phone prepares them if the station is on."""
        prepared = hub.speech.prepared
        texts = phrases.all_texts(hub.settings) if hub.call and prepared.folder else []
        return [{"id": prepared.path(text).stem, "text": text, "ready": prepared.path(text).exists(),
                 "failed": prepared.path(text) in prepared.failed} for text in texts]

    def phrase_text(phrase_id):
        prepared = hub.speech.prepared
        found = [text for text in phrases.all_texts(hub.settings)
                 if prepared.folder and prepared.path(text).stem == phrase_id]
        if not found:
            raise HTTPException(404, "This phrase does not exist.")
        return found[0]

    @router.post("/speech/phrases/{phrase_id}", status_code=204)
    async def make_phrase(phrase_id: str):
        await hub.speech.make(phrase_text(phrase_id))

    @router.get("/speech/phrases/{phrase_id}")
    async def phrase_sound(phrase_id: str):
        path = hub.speech.prepared.path(phrase_text(phrase_id))
        if not path.exists():
            raise HTTPException(404, "This phrase is not ready yet.")
        return FileResponse(path, media_type="audio/wav")

    @router.post("/speech")
    async def speak(payload: SpeakIn):
        phrase = hub.speech.speak(payload.text, payload.voice)
        await phrase.finished()
        return Response(phrase.wav(), media_type="audio/wav")

    @router.get("/hold")
    async def hold_sound(name: Literal["canon", "elise", "tone"] | None = None):
        """Return the waiting sound for a browser. It is a loop."""
        name = name or hub.settings.hold_sound
        if name == "tone":
            sound = tone(330, 0.3, 0.06) + bytes(3 * 2 * RATE)
        else:
            sound = await asyncio.to_thread(music.loop, name)
        return Response(to_wav(sound), media_type="audio/wav", headers={"Cache-Control": "no-store"})

    # Station

    @router.get("/station")
    async def station():
        status = hub.station and hub.station.status
        if not status:
            return {"status": None}
        fields = status._asdict()
        fields["key"] = status.key.decode("ascii", "replace").strip("\0")
        return {"status": fields}

    @router.post("/station/{test}", status_code=204)
    async def test_station(test: Literal["ring", "sound"]):
        if hub.call is None:
            raise CallConflict("The station is off.")
        hub.call.test_ring() if test == "ring" else hub.call.test_sound()

    # Devices

    @router.get("/me")
    async def me(request: Request):
        return {"local": hub.access.is_local(request), "allowed": hub.access.allowed(request)}

    @router.post("/pair", status_code=204)
    async def pair(payload: PairIn, request: Request, response: Response):
        token = hub.access.pair(payload.code, device_name(request.headers.get("user-agent", "")))
        if token is None:
            raise HTTPException(403, "The code is wrong or expired. Get a new code on the Mac.")
        # The Tailscale address has no HTTPS, so the cookie cannot be Secure. WireGuard encrypts the traffic.
        response.set_cookie(COOKIE, token, max_age=YEAR, httponly=True, samesite="strict", path="/")

    @router.post("/pairing-code")
    async def pairing_code(request: Request):
        local_only(request)
        return {"code": hub.access.new_code(), "expires": time() + CODE_SECONDS}

    @router.get("/devices")
    async def devices():
        ip = hub.access.remote_ip
        return {"url": ip and f"http://{ip}:{hub.access.port}", "devices": hub.store.devices()}

    @router.delete("/devices/{device_id}", status_code=204)
    async def remove_device(device_id: int, request: Request):
        local_only(request)
        hub.store.remove_device(device_id)
        for socket in list(hub.sockets.get(device_id, ())):
            await socket.close(code=1008)

    return router
