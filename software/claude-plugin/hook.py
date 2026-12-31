"""Send one Claude Code hook to the RedPhone Bridge and print its answer.

`hook.py wait` runs in the background of an idle session. It waits for a task from the phone.
Exit code 2 then wakes the session with the text on stderr.
Without the Bridge, a hook has no effect.
"""

import json
import os
from pathlib import Path
import socket
import sys
import time

SOCKET = os.environ.get("REDPHONE_SOCKET") or str(
    Path.home() / "Library/Application Support/RedPhone/claude.sock")
RETRY_SECONDS = 5
REPORT_SECONDS = 5
HELD = ("PreToolUse", "PermissionRequest")  # These hooks wait for the user.
INTRO = "The user sent this message by phone. Do it now, as you do a message that the user types:\n\n"


def exchange(message, timeout, on_answer=lambda link, answer: None):
    with socket.socket(socket.AF_UNIX) as link:
        link.settimeout(REPORT_SECONDS)
        link.connect(SOCKET)
        link.sendall(json.dumps(message).encode() + b"\n")
        link.settimeout(timeout)
        answer = json.loads(link.makefile("rb").readline())
        on_answer(link, answer)
        return answer


def confirm(link, answer):
    if "task" in answer:
        link.sendall(b"ok\n")


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def main():
    # Other hosts of Claude Code have their own interface for questions.
    if os.environ.get("CLAUDE_CODE_ENTRYPOINT") != "cli" or not hasattr(socket, "AF_UNIX"):
        return
    payload = json.load(sys.stdin)
    payload.pop("tool_response", None)  # It can be large.
    pid = int(os.environ.get("CLAUDE_PID") or os.getppid())
    message = {"hook": payload, "pid": pid, "job": os.path.basename(os.environ.get("CLAUDE_JOB_DIR", "")),
               "terminal": os.environ.get("REDPHONE_TERMINAL", ""), "wait": sys.argv[1:] == ["wait"]}
    if not message["wait"]:
        try:
            answer = exchange(message, None if payload["hook_event_name"] in HELD else REPORT_SECONDS)
        except (OSError, ValueError):
            return
        if answer:
            print(json.dumps(answer))
        return
    while alive(pid):
        try:
            answer = exchange(message, None, confirm)
        except (OSError, ValueError):
            time.sleep(RETRY_SECONDS)
            message["again"] = True  # The Bridge can have a new process without this session.
            continue
        if "task" in answer:
            sys.stderr.write(INTRO + answer["task"])
            sys.exit(2)
        return


main()
