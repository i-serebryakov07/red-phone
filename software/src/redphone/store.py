"""The SQLite file with the settings, the paired devices, and the call history."""

import json
import os
from pathlib import Path
import sqlite3
from time import time
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field, model_validator

from .calls import Event, Log, Session

DEFAULT_PATH = Path.home() / "Library/Application Support/RedPhone/redphone.db"
PAGE = 40
KEEP_RING_CHOICES = 90 * 24 * 3600

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY CHECK (id = 1), data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS devices (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS rings (key TEXT PRIMARY KEY, rings INTEGER NOT NULL, changed REAL NOT NULL);
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT UNIQUE,
    created REAL NOT NULL,
    closed REAL,
    agent TEXT NOT NULL,
    project TEXT NOT NULL,
    label TEXT NOT NULL,
    kind TEXT NOT NULL,
    content TEXT NOT NULL,
    reply TEXT,
    missed INTEGER NOT NULL DEFAULT 0,
    outcome TEXT,
    status TEXT,
    search TEXT NOT NULL);
"""


class Choice(BaseModel):
    """An agent and its model. An empty value means the default of the CLI."""

    agent: Literal["claude", "codex"]
    model: str = Field(default="", pattern=r"^[\w.\[\]:-]{0,100}$")
    effort: str = Field(default="", pattern=r"^[a-z]{0,20}$")


class Project(Choice):
    """A project that the phone knows."""

    id: str = Field(default_factory=lambda: uuid4().hex)
    name: str = Field(min_length=1, max_length=60)  # The user says this name.
    folder: str = Field(min_length=1, max_length=250)
    number: str = Field(default="", pattern=r"^[0-9]{0,8}$")
    summary: str = Field(default="", max_length=4000)  # The operator reads it.


class OperatorChoice(Choice):
    """The agent that answers a call without a project."""

    agent: Literal["claude", "codex"] = "codex"
    model: str = Field(default="gpt-6-luna", pattern=r"^[\w.\[\]:-]{0,100}$")
    effort: str = Field(default="low", pattern=r"^[a-z]{0,20}$")
    number: str = Field(default="0", pattern=r"^[0-9]{0,8}$")  # Without a number, nobody can call it.


class Settings(BaseModel):
    tts: str = "qwen"
    stt: str = "whisper"
    voice: str = "Ryan"  # A voice of the TTS model
    language: Literal["ru", "en"] = "ru"  # The language that the user speaks
    detect_language: bool = True  # Use the other language if the model is sure
    phone_language: Literal["ru", "en"] = "ru"  # The language of the fixed phrases
    speech_speed: float = Field(default=1.25, ge=1, le=1.6)  # Tempo of the voice, after shorter pauses
    end_seconds: float = Field(default=1.2, ge=0.6, le=3)  # A pause of this length ends a recording.
    speech_threshold: int = Field(default=300, ge=100, le=3000)  # The level of speech at 300-3400 Hz
    vocabulary: str = Field(default="", max_length=600)  # Names and terms for the STT model
    ring_seconds: int = Field(default=30, ge=10, le=110)  # The station stops a ring after 120 s.
    do_not_disturb: bool = False
    hold_sound: Literal["canon", "elise", "tone"] = "canon"
    projects_dir: str = Field(default="~/work", min_length=1, max_length=1000)
    operator: OperatorChoice = Field(default_factory=OperatorChoice)
    projects: list[Project] = Field(default_factory=list, max_length=100)

    def numbers(self) -> dict[str, Project | OperatorChoice]:
        return {entry.number: entry for entry in (self.operator, *self.projects) if entry.number}

    def project_name(self, agent, folder) -> str | None:
        """Return the name that the user gave to the project."""
        projects = [project for project in self.projects if project.folder == folder]
        return next((project.name for project in projects if project.agent == agent),
                    projects[0].name if projects else None)

    def project(self, name: str) -> Project | None:
        return next((project for project in self.projects if project.name.casefold() == name.strip().casefold()), None)

    @model_validator(mode="before")
    @classmethod
    def read_old(cls, data):
        """An empty language meant automatic detection."""
        if isinstance(data, dict) and data.get("language") == "":
            data = {**data, "language": "ru", "detect_language": True}
        return data

    @model_validator(mode="after")
    def check(self):
        names = [project.name.casefold() for project in self.projects]
        if len(set(names)) < len(names):
            raise ValueError("Two projects have the same name.")
        # The phone starts the call after the last digit, so no number can be the start of another one.
        numbers = [entry.number for entry in (self.operator, *self.projects) if entry.number]
        for index, number in enumerate(numbers):
            if any(other.startswith(number) for position, other in enumerate(numbers) if position != index):
                raise ValueError(f"Number {number} is in use, or it is the start of another number.")
        return self


class Store(Log):
    def __init__(self, path=":memory:"):
        if path != ":memory:":
            path = Path(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            os.close(os.open(path, os.O_CREAT, 0o600))  # The history is private.
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.execute("DELETE FROM rings WHERE changed < ?", (time() - KEEP_RING_CHOICES,))
        # The Bridge keeps open events in memory only.
        self.db.execute("UPDATE history SET outcome = 'closed', closed = ? WHERE outcome IS NULL", (time(),))

    def close(self):
        self.db.close()

    # Settings

    def settings(self) -> Settings:
        row = self.db.execute("SELECT data FROM settings").fetchone()
        return Settings.model_validate_json(row["data"]) if row else Settings()

    def save_settings(self, settings: Settings):
        self.db.execute("INSERT OR REPLACE INTO settings VALUES (1, ?)", (settings.model_dump_json(),))

    # Devices

    def add_device(self, name, token_hash):
        self.db.execute("INSERT INTO devices (name, token_hash, created) VALUES (?, ?, ?)",
                        (name, token_hash, time()))

    def device(self, token_hash):
        row = self.db.execute("SELECT id FROM devices WHERE token_hash = ?", (token_hash,)).fetchone()
        return row and row["id"]

    def devices(self):
        return [dict(row) for row in self.db.execute("SELECT id, name, created FROM devices ORDER BY id")]

    def remove_device(self, device_id):
        self.db.execute("DELETE FROM devices WHERE id = ?", (device_id,))

    # History. The Bridge calls these methods.

    def add(self, session: Session, kind, content, event_id=None, status=None):
        text = " ".join([session.label, *strings(content)]).casefold()
        done = event_id is None
        self.db.execute(
            "INSERT INTO history (event_id, created, closed, agent, project, label, kind, content, outcome, status, search)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (event_id, time(), time() if done else None, session.agent, session.project, session.label, kind,
             json.dumps(content, ensure_ascii=False), "sent" if done else None, status, text))

    def opened(self, event: Event):
        self.add(event.session, event.kind, event.content(), event.id)

    def missed(self, event: Event):
        self.db.execute("UPDATE history SET missed = 1 WHERE event_id = ?", (event.id,))

    def closed(self, event: Event, outcome, reply=None):
        self.db.execute(
            "UPDATE history SET closed = ?, outcome = ?, reply = ?, search = search || ' ' || ? WHERE event_id = ?",
            (time(), outcome, None if reply is None else json.dumps(reply, ensure_ascii=False),
             " ".join(strings(reply)).casefold(), event.id))

    def delivered(self, event: Event, status):
        self.db.execute("UPDATE history SET status = ? WHERE event_id = ?", (status, event.id))

    def task(self, session: Session, text, status):
        self.add(session, "task", {"text": text}, status=status)

    def ring_choice(self, key):
        row = self.db.execute("SELECT rings FROM rings WHERE key = ?", (key,)).fetchone()
        return None if row is None else bool(row["rings"])

    def save_ring_choice(self, key, rings):
        self.db.execute("INSERT OR REPLACE INTO rings VALUES (?, ?, ?)", (key, int(rings), time()))

    def history(self, search="", before=None, missed=False):
        # SQLite ignores the case of ASCII letters only, so the search column has casefolded text.
        pattern = "%" + "".join("\\" + c if c in "\\%_" else c for c in search.casefold().strip()) + "%"
        rows = self.db.execute(
            "SELECT * FROM history WHERE search LIKE ? ESCAPE '\\' AND id < ? AND missed >= ?"
            " ORDER BY id DESC LIMIT ?",
            (pattern, before or 2 ** 62, int(missed), PAGE + 1)).fetchall()
        entries = [{
            **{key: row[key] for key in ("id", "created", "closed", "agent", "project", "label",
                                         "kind", "outcome", "status")},
            "missed": bool(row["missed"]), "content": json.loads(row["content"]),
            "reply": row["reply"] and json.loads(row["reply"]),
        } for row in rows[:PAGE]]
        return {"entries": entries, "more": len(rows) > PAGE}

    def delete_history(self, entry_id=None):
        if entry_id is None:
            self.db.execute("DELETE FROM history")
        else:
            self.db.execute("DELETE FROM history WHERE id = ?", (entry_id,))


def strings(value):
    """Yield all text in a JSON value."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)
