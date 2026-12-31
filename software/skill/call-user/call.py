"""Call the user through the RedPhone Bridge and print the result as one line of JSON.

It needs only the Python of macOS. Without the Bridge or the phone, it ends at once.
"""

import argparse
import json
import os
from pathlib import Path
import socket

SOCKET = os.environ.get("REDPHONE_SOCKET") or str(
    Path.home() / "Library/Application Support/RedPhone/claude.sock")
START_SECONDS = 3  # The Bridge confirms at once that the phone can ring.
WAIT_SECONDS = 580  # The Bridge ends the call before this.


def call(request):
    with socket.socket(socket.AF_UNIX) as link:
        link.settimeout(START_SECONDS)
        try:
            link.connect(SOCKET)
        except PermissionError:
            return {"status": "sandbox", "reason": "Run this command outside of the sandbox."}
        except OSError:
            return {"status": "unavailable", "reason": "RedPhone does not run."}
        try:
            link.sendall(json.dumps({"call": request}).encode() + b"\n")
            lines = link.makefile("rb")
            answer = json.loads(lines.readline())
            if answer["status"] == "waiting":
                link.settimeout(WAIT_SECONDS)
                answer = json.loads(lines.readline())
            return answer
        except (OSError, ValueError, KeyError, TypeError):
            return {"status": "unavailable", "reason": "RedPhone stopped, or it is an old version."}


def main():
    parser = argparse.ArgumentParser(description="Call the user and wait for the answer.")
    parser.add_argument("text", help="The question. The phone says it.")
    parser.add_argument("--option", action="append", default=[], help="One answer to select. Repeat it for more.")
    options = parser.parse_args()
    codex = os.environ.get("CODEX_THREAD_ID", "")
    claude = "" if codex else os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    print(json.dumps(call({
        "text": options.text, "options": options.option, "folder": os.getcwd(),
        "agent": "claude" if claude else "codex", "session": claude or codex}), ensure_ascii=False))


main()
