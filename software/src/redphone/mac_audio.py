"""The phone as a microphone and a speaker of the Mac.

Two audio drivers give the devices to other applications. A small helper program connects their hidden sides
to the Bridge. See software/mac-audio/.
"""

import asyncio
from contextlib import suppress
import logging
from pathlib import Path
import subprocess
from typing import Callable

from . import debug
from .station import FRAME_BYTES

SOURCE = Path(__file__).parents[2] / "mac-audio"
BUILD = SOURCE.parent / ".redphone-audio"
PLUG_INS = Path("/Library/Audio/Plug-Ins/HAL")
DRIVERS = [PLUG_INS / f"RedPhone{name}.driver" for name in ("Microphone", "Speaker")]
DEVICES = ("RedPhoneMicrophone_UID", "RedPhoneMicrophone_2_UID", "RedPhoneSpeaker_2_UID")
RESTART_SECONDS = 5


def installed():
    return all(driver.exists() for driver in DRIVERS)


def build_helper():
    """Compile the helper after a change. Return its path."""
    source, helper = SOURCE / "helper.c", BUILD / "helper"
    if not helper.exists() or helper.stat().st_mtime < source.stat().st_mtime:
        BUILD.mkdir(exist_ok=True)
        subprocess.run(["clang", "-O2", "-framework", "AudioToolbox", "-framework", "CoreAudio",
                        "-framework", "CoreFoundation", str(source), "-o", str(helper)], check=True)
    return helper


def install():
    """Build all parts. The user runs the last command, because it needs sudo."""
    build_helper()
    subprocess.run([str(SOURCE / "build-drivers.sh"), str(BUILD)], check=True, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)
    print("The drivers are ready. The next command installs them. It stops all sound on the Mac for a moment:\n\n"
          f"  sudo '{SOURCE / 'install-drivers.sh'}' '{BUILD}'\n")


def uninstall():
    print("This command removes the drivers. It stops all sound on the Mac for a moment:\n\n"
          f"  sudo rm -rf {' '.join(map(str, DRIVERS))} && sudo killall coreaudiod\n")


class MacAudio:
    """The connection to the helper."""

    def __init__(self, command=None):
        self.command = command  # Without it, build and use the helper.
        self.active = False  # Another application uses the microphone.
        self.process = None
        self.on_change: Callable[[], None] = lambda: None
        self.on_audio: Callable[[bytes], None] = lambda frame: None

    async def run(self):
        """Keep the helper alive."""
        try:
            command = self.command or [str(await asyncio.to_thread(build_helper)), *DEVICES]
        except (OSError, subprocess.CalledProcessError) as exc:
            logging.getLogger(__name__).error("The audio helper does not compile: %s", exc)
            return
        while True:
            self.process = await asyncio.create_subprocess_exec(
                *command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
            try:
                await self.read(self.process.stdout)
            except asyncio.IncompleteReadError:
                pass
            finally:
                process, self.process = self.process, None
                with suppress(ProcessLookupError):
                    process.kill()
            self.set_active(False)
            await asyncio.sleep(RESTART_SECONDS)

    async def read(self, stream):
        while True:
            if await stream.readexactly(1) == b"S":
                self.set_active(await stream.readexactly(1) == b"\1")
            else:
                self.on_audio(await stream.readexactly(FRAME_BYTES))

    def set_active(self, active):
        if active != self.active:
            self.active = active
            debug.log("software", "mac audio", active=active)
            self.on_change()

    def send(self, frame):
        """Give one frame of the handset to the application."""
        if self.process is not None:
            with suppress(OSError, RuntimeError):
                self.process.stdin.write(frame)
