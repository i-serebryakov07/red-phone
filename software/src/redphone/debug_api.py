"""The routes of the debug mode. The server adds them only with --debug."""

import asyncio
import json
from typing import Literal

from fastapi import APIRouter, HTTPException, WebSocket
from fastapi.responses import FileResponse

from . import debug
from .demo import STORIES
from .station import FRAME_BYTES, SCREEN_FORMAT, VirtualStation

LEVEL_SECONDS = 0.1


def create_debug_router(hub, browser, race):
    """`browser` accepts a WebSocket, and `race` runs its two directions."""
    router = APIRouter()
    folder = hub.debug_folder

    @router.get("/api/debug/runs")
    async def runs():
        return {"current": debug.run and debug.run.name, "runs": await asyncio.to_thread(debug.runs, folder)}

    @router.get("/api/debug/runs/{run}")
    async def events(run: str):
        found = await asyncio.to_thread(debug.events, folder, run)
        if found is None:
            raise HTTPException(404, "This run does not exist.")
        return {"events": found}

    @router.delete("/api/debug/runs/{run}", status_code=204)
    async def delete(run: str):
        if not await asyncio.to_thread(debug.delete, folder, run):
            raise HTTPException(409, "This run does not exist or is still active.")

    @router.get("/api/debug/runs/{run}/{call}/{file}")
    async def sound(run: str, call: str, file: str):
        path = debug.sound(folder, run, call, file)
        if path is None:
            raise HTTPException(404, "This recording does not exist.")
        return FileResponse(path, media_type="audio/wav")

    @router.get("/api/demo")
    async def stories():
        return {name: {key: value for key, value in story.items() if key != "run"} for name, story in STORIES.items()}

    @router.post("/api/demo/story/{name}", status_code=204)
    async def start_story(name: Literal[tuple(STORIES)], language: Literal["ru", "en"] = "en", video: bool = False):
        hub.theater.start(name, language, video)

    @router.delete("/api/demo/story", status_code=204)
    async def stop_story():
        hub.theater.stop()

    @router.post("/api/demo/{action}", status_code=204)
    async def run_demo(action: Literal["question", "questions", "approval", "result", "resolve", "close"],
                       language: Literal["ru", "en"] = "en"):
        hub.demo.run(action, language)

    async def until_closed(socket):
        while (await socket.receive())["type"] != "websocket.disconnect":
            pass

    @router.websocket("/ws/debug")
    async def live(socket: WebSocket):
        """Send the level of the microphone and the number of log entries."""
        async def send():
            while True:
                call = hub.call
                recorder = call and call.recorder
                state = "off" if recorder is None else "listening" if recorder.frames is None else "recording"
                level = 0.0
                if call:
                    level, call.level = call.level, 0.0
                await socket.send_json({"level": round(level), "threshold": hub.settings.speech_threshold, "state": state,
                                        "events": debug.run.count if debug.run else 0})
                await asyncio.sleep(LEVEL_SECONDS)

        async with browser(socket) as allowed:
            if allowed:
                await race(send(), until_closed(socket))

    @router.websocket("/ws/debug/handset")
    async def handset(socket: WebSocket):
        """Connect the virtual handset. Binary messages are 16 kHz sound."""
        async with browser(socket) as allowed:
            if not allowed:
                return
            station = hub.station
            outbox = station.attach() if isinstance(station, VirtualStation) else None
            if outbox is None:
                await socket.close(code=4409)
                return

            async def send():
                while True:
                    kind, *values = await outbox.get()
                    if kind == "play":
                        await socket.send_json({"type": "play", "id": values[0]})
                        await socket.send_bytes(values[1])
                    elif kind == "stop":
                        await socket.send_json({"type": "stop"})
                    elif kind == "request":
                        await socket.send_json({"type": "line", "line": values[0], "tone": values[2]})
                    elif kind == "screen":
                        agent, waits, *rows = SCREEN_FORMAT.unpack(values[0])
                        await socket.send_json({"type": "screen", "agent": agent, "waits": bool(waits),
                                                "rows": [row.rstrip(b"\0").decode("ascii") for row in rows]})

            async def receive():
                up = False
                while True:
                    message = await socket.receive()
                    if message["type"] == "websocket.disconnect":
                        return
                    if data := message.get("bytes"):
                        if up and len(data) == FRAME_BYTES:
                            station.handle("audio", data)
                        continue
                    command = json.loads(message["text"])
                    if command["type"] == "hook":
                        up = bool(command["up"])
                        station.hook(up)
                    elif command["type"] == "key" and up and command["key"] in set("0123456789*#"):
                        station.handle("key", command["key"])
                    elif command["type"] == "played":
                        station.handle("played", int(command["id"]))

            try:
                await race(send(), receive())
            finally:
                station.detach()

    return router
