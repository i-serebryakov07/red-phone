"""The debug log and the recordings. Without `start`, each function does nothing.

One run of the Bridge has one folder. Each pickup of the handset has a folder in it.
Never log pairing codes, tokens, or cookies.
"""

import json
import logging
import os
from pathlib import Path
import re
import shutil
import threading
from time import time
import wave

FOLDER = Path(__file__).resolve().parents[2] / ".redphone-debug"
KEEP_RUNS = 20
RATE = 16000
RUN = re.compile(r"\d{8}-\d{6}(-\d+)?")
CALL = re.compile(r"call-\d{3}")
SOUND = re.compile(r"[a-z]+(-[a-z0-9]+)*\.wav")


class Run:
    def __init__(self, folder: Path):
        from datetime import datetime

        folder.mkdir(parents=True, exist_ok=True)
        folder.chmod(0o700)  # The recordings are private.
        for old in runs(folder)[KEEP_RUNS - 1:]:
            shutil.rmtree(folder / old, ignore_errors=True)
        name = base = datetime.now().strftime("%Y%m%d-%H%M%S")
        number = 1
        while (folder / name).exists():
            number += 1
            name = f"{base}-{number}"
        self.root, self.name, self.path = folder, name, folder / name
        self.path.mkdir(mode=0o700)
        self.lock = threading.RLock()  # The speech thread also writes.
        self.events = open(self.path / "events.jsonl", "a", buffering=1, encoding="utf-8")
        self.calls = 0
        self.call = ""
        self.line = None  # The WAV file with the sound from the handset
        self.numbers = {}
        self.count = 0


class Warnings(logging.Handler):
    def emit(self, record):
        log("software", "warning", text=self.format(record))


run: Run | None = None
paused = False  # Another application uses the phone. Other people speak there.
handler = Warnings(logging.WARNING)


def start(folder: Path):
    global run, paused
    stop()
    run, paused = Run(Path(folder)), False
    logging.getLogger().addHandler(handler)


def stop():
    global run
    if run is None:
        return
    end_call()
    logging.getLogger().removeHandler(handler)
    run.events.close()
    run = None


def log(source, name, **data):
    """Write one event. The source is `phone`, `software`, or `speech`."""
    current = run
    if current is None:
        return
    with current.lock:
        if current.events.closed:
            return
        current.count += 1
        current.events.write(json.dumps({"time": round(time(), 3), "call": current.call, "source": source,
                                         "name": name, **data}, ensure_ascii=False, default=str) + "\n")


def begin_call():
    if run is None:
        return
    end_call()
    with run.lock:
        run.calls += 1
        run.call = f"call-{run.calls:03}"
        run.numbers = {}
        (run.path / run.call).mkdir(mode=0o700)


def end_call():
    if run is None or not run.call:
        return
    with run.lock:
        if run.line is not None:
            run.line.close()
        run.line, run.call = None, ""


def number(kind):
    """Return the next number for a recording of this call."""
    if run is None:
        return 0
    with run.lock:
        run.numbers[kind] = run.numbers.get(kind, 0) + 1
        return run.numbers[kind]


def place():
    """Return the folder of the current call. Speech can end after the call."""
    return run and run.path / run.call


def open_wav(path, rate):
    target = wave.open(os.fdopen(os.open(path, os.O_CREAT | os.O_RDWR | os.O_TRUNC, 0o600), "wb"), "wb")
    target.setnchannels(1)
    target.setsampwidth(2)
    target.setframerate(rate)
    return target


def save(folder: Path | None, name, samples: bytes, rate=RATE):
    """Write 16-bit samples to a WAV file. Return its name for the log."""
    if run is None or folder is None or paused or not folder.exists():
        return ""
    with open_wav(folder / f"{name}.wav", rate) as target:
        target.writeframes(samples)
    return f"{name}.wav"


def line_in(frame: bytes):
    """Add a frame from the handset to the recording of the call."""
    if run is None or not run.call or paused:
        return
    with run.lock:
        if run.line is None:
            run.line = open_wav(run.path / run.call / "line-in.wav", RATE)
            log("phone", "recording starts", sound="line-in.wav")
        run.line.writeframes(frame)


# Reading. The web application shows it.

def runs(folder: Path):
    """Return the names of the runs, newest first."""
    if not folder.exists():
        return []
    return sorted((item.name for item in folder.iterdir() if item.is_dir() and RUN.fullmatch(item.name)), reverse=True)


def events(folder: Path, name):
    if not RUN.fullmatch(name) or not (folder / name / "events.jsonl").exists():
        return None
    found = []
    for line in (folder / name / "events.jsonl").read_text(encoding="utf-8").splitlines():
        try:
            found.append(json.loads(line))
        except ValueError:
            pass  # The Bridge stopped in the middle of a line.
    return found


def sound(folder: Path, name, call, file) -> Path | None:
    if not (RUN.fullmatch(name) and SOUND.fullmatch(file) and (call == "run" or CALL.fullmatch(call))):
        return None
    path = folder / name / ("" if call == "run" else call) / file
    return path if path.is_file() else None


def delete(folder: Path, name):
    """Delete one run. The current run stays. Return False if this is not possible."""
    if not RUN.fullmatch(name) or not (folder / name).is_dir() or (run and run.name == name):
        return False
    shutil.rmtree(folder / name)
    return True
