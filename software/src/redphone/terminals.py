"""Browser terminals. Each one runs a CLI in a pseudoterminal that the Bridge owns."""

import asyncio
from collections import deque
from contextlib import suppress
import fcntl
import os
from pathlib import Path
import pty
import signal
import struct
import subprocess
import sys
import termios
from time import time
from uuid import uuid4

from .calls import LaunchError

TERMINAL_ENV = "REDPHONE_TERMINAL"  # The hooks of Claude report this ID.
# Take the terminal as the controlling terminal to get size changes. Then become the CLI.
RUN = "import fcntl, os, sys, termios; fcntl.ioctl(0, termios.TIOCSCTTY, 0); os.execvp(sys.argv[1], sys.argv[1:])"
KEEP_BYTES = 512 * 1024  # Output that a new viewer gets
VIEWER_CHUNKS = 2000  # A viewer that does not read is disconnected.
STOP_SECONDS = 3  # Codex ignores SIGHUP.


def project_folders(root: str):
    """Return the names of the project folders."""
    try:
        return sorted((entry.name for entry in Path(root).expanduser().iterdir()
                       if entry.is_dir() and not entry.name.startswith(".")), key=str.casefold)
    except OSError:
        return []


def project_path(root: str, project: str):
    if project not in project_folders(root):
        raise LaunchError(f"The project folder {project} does not exist.")
    return Path(root).expanduser() / project


class Terminal:
    def __init__(self, agent, project, folder, command, attached=False, on_exit=lambda: None):
        self.id = uuid4().hex
        self.folder = str(folder)
        self.attached = attached  # It shows a session that continues without this terminal.
        self.agent = agent
        self.project = project
        self.created = time()
        self.on_exit = on_exit
        self.exit_code: int | None = None
        self.output = deque()
        self.kept = 0
        self.viewers: set[asyncio.Queue] = set()
        self.pending = bytearray()  # Input that the agent did not read yet
        self.size = (100, 30)
        self.loop = asyncio.get_running_loop()
        self.ended = asyncio.Event()

        self.master, slave = pty.openpty()
        self.resize(*self.size)
        try:
            self.process = subprocess.Popen(
                [sys.executable, "-P", "-c", RUN, *command],
                # -P: Do not import modules from the project folder.
                cwd=folder, stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
                env={**os.environ, "TERM": "xterm-256color", "COLORTERM": "truecolor", TERMINAL_ENV: self.id})
        except OSError:
            os.close(self.master)
            raise
        finally:
            os.close(slave)
        os.set_blocking(self.master, False)
        self.loop.add_reader(self.master, self.read)
        self.waiter = asyncio.create_task(self.wait())

    def public(self):
        return {"id": self.id, "agent": self.agent, "project": self.project,
                "created": self.created, "exit_code": self.exit_code, "attached": self.attached}

    async def wait(self):
        # A thread that waits for the process would stop the exit of the Bridge.
        while (code := self.process.poll()) is None:
            await asyncio.sleep(0.2)
        while self.master >= 0 and self.read():
            pass
        self.close_master()
        self.exit_code = code
        self.ended.set()
        for viewer in self.viewers:
            self.offer(viewer, None)
        self.on_exit()

    def close_master(self):
        if self.master >= 0:
            self.loop.remove_reader(self.master)
            self.loop.remove_writer(self.master)
            os.close(self.master)
            self.master = -1

    def read(self):
        """Read one block. Return False if there is no more output now."""
        try:
            data = os.read(self.master, 65536)
        except BlockingIOError:
            return False
        except OSError:
            data = b""
        if not data:
            self.close_master()
            return False
        self.output.append(data)
        self.kept += len(data)
        while self.kept > KEEP_BYTES and len(self.output) > 1:
            self.kept -= len(self.output.popleft())
        for viewer in self.viewers:
            self.offer(viewer, data)
        return True

    @staticmethod
    def offer(viewer, data):
        if viewer.full():
            while not viewer.empty():
                viewer.get_nowait()
            data = None
        viewer.put_nowait(data)

    def attach(self):
        """Return a queue of output blocks. None ends the stream."""
        viewer = asyncio.Queue(VIEWER_CHUNKS)
        viewer.put_nowait(b"".join(self.output))
        if self.ended.is_set():
            viewer.put_nowait(None)
        self.viewers.add(viewer)
        return viewer

    def detach(self, viewer):
        self.viewers.discard(viewer)

    def write(self, data: bytes):
        if self.master < 0:
            return
        if not self.pending:
            self.loop.add_writer(self.master, self.flush)
        self.pending += data

    def flush(self):
        try:
            del self.pending[:os.write(self.master, self.pending)]
        except BlockingIOError:
            return
        except OSError:
            self.pending.clear()
        if not self.pending:
            self.loop.remove_writer(self.master)

    def resize(self, columns, rows):
        self.size = (columns, rows)
        if self.master >= 0:
            with suppress(OSError):
                fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))

    async def stop(self):
        if self.exit_code is None:
            for sig in (signal.SIGHUP, signal.SIGKILL):
                with suppress(ProcessLookupError, PermissionError):
                    os.killpg(self.process.pid, sig)
                with suppress(TimeoutError):
                    await asyncio.wait_for(self.ended.wait(), STOP_SECONDS)
                    break


class Terminals:
    def __init__(self, on_change=lambda: None):
        self.on_change = on_change
        self.items: dict[str, Terminal] = {}

    def start(self, agent, project, folder, command, attached=False):
        def ended():
            if attached:
                self.items.pop(terminal.id, None)
            self.on_change()

        try:
            terminal = Terminal(agent, project, folder, command, attached, ended)
        except OSError as exc:
            raise LaunchError(f"Could not start the terminal: {exc.strerror}.") from exc
        self.items[terminal.id] = terminal
        self.on_change()
        return terminal

    async def remove(self, terminal_id):
        terminal = self.items.get(terminal_id)
        if terminal is not None:
            await terminal.stop()
            self.items.pop(terminal_id, None)
            self.on_change()

    def running(self, terminal_id):
        terminal = self.items.get(terminal_id)
        return terminal is not None and terminal.exit_code is None

    async def close(self):
        await asyncio.gather(*(terminal.stop() for terminal in self.items.values()))

    def public(self):
        return [terminal.public() for terminal in self.items.values()]
