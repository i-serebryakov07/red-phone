"""Build the application: the access check, the routes, the WebSockets, and the web files."""

import asyncio
from contextlib import asynccontextmanager, suppress
import json
from pathlib import Path

import anyio
from fastapi import FastAPI, WebSocket
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from starlette.websockets import WebSocketDisconnect

from . import debug
from .access import Access
from .agent_calls import AgentCalls
from .api import Hub, create_router
from .calls import Bridge, CallConflict, Event, InvalidAnswer, LaunchError, spoken_text
from .claude import ClaudeHooks
from .codex import CodexClient
from .demo import DemoAgent, Theater
from .operator import Operator
from .skill import SkillError
from .speech import Speech, SpeechError, SpeechWorker
from .station import VirtualStation
from .store import Store
from .terminals import Terminals

STATIC = Path(__file__).with_name("static")
OPEN_PATHS = {"/api/me", "/api/pair"}  # A device without a token needs these.
ERRORS = {CallConflict: 409, InvalidAnswer: 422, LaunchError: 422, SpeechError: 503, SkillError: 409}


def create_app(port=8765, speech=None, bridge=None, station=None, store=None, remote_ip=None, agents=False,
               debug_folder=None, voice_folder=None, mac_audio=None):
    """Build the application. With `agents`, connect to the sessions of Codex and Claude Code.

    `voice_folder` gets the prepared phrases. With `debug_folder`, record the sound and a log there, and add the debug routes.
    """
    if debug_folder is not None and station is None:
        station = VirtualStation()
    store = store or Store()
    bridge = bridge or Bridge(log=store)
    access = Access(store, port, remote_ip)
    worker = SpeechWorker(speech or Speech(), lambda: hub.settings, voice_folder)

    def terminals_changed():
        for session in bridge.sessions.values():
            if session.terminal and session.terminal not in terminals.items:
                session.terminal = ""
        bridge.publish()

    def claim_terminal(folder):
        """Codex does not report its terminal. Find one that has no session."""
        used = {session.terminal for session in bridge.sessions.values()}
        return next((item.id for item in terminals.items.values() if item.agent == "codex" and item.folder == folder
                     and item.exit_code is None and item.id not in used), "")

    jobs = set()

    def start(coroutine):
        task = asyncio.create_task(coroutine)
        jobs.add(task)
        task.add_done_callback(jobs.discard)

    terminals = Terminals(terminals_changed)
    codex = CodexClient(bridge, claim_terminal=claim_terminal)

    def unavailable():
        """Tell an agent at once why the phone cannot ring."""
        if hub.station is None or hub.station.status is None:
            return "The phone is off or not connected."
        if hub.settings.do_not_disturb:
            return "The user turned on Do not disturb."
        return "The user is in another call." if bridge.external else ""

    def find_session(agent, session_id):
        item = (hub.claude.sessions if agent == "claude" else codex.threads).get(session_id)
        return item and item.session

    agent_calls = AgentCalls(bridge, unavailable, lambda: hub.settings.projects_dir, find_session)
    hub = Hub(bridge, store, worker, access, terminals, ClaudeHooks(bridge, agent_calls=agent_calls), codex, DemoAgent(bridge),
              Operator(bridge, codex, lambda: hub.settings, start), store.settings(), Theater(bridge, worker), background=start, debug_folder=debug_folder)

    async def present(event: Event):
        """Make speech for an event. It starts with the ring, so the voice is ready at the pickup."""
        if event.id not in bridge.events or event.speech is not None:
            return
        event.speech = worker.speak(spoken_text(
            event, hub.settings.phone_language, hub.settings.project_name(event.session.agent, event.session.project)))
        event.speech_state = "loading"
        bridge.publish()
        try:
            await event.speech.finished()
        except SpeechError as exc:
            event.speech_state, event.speech_error = "error", str(exc)
        else:
            event.speech_state = "ready"
            event.speech_metrics["tts"] = event.speech.metrics
        if event.id in bridge.events:
            bridge.publish()

    async def prepare():
        async def idle():
            while bridge.line != "on_hook" or bridge.external:
                await bridge.changed.wait()

        await worker.warm()
        await worker.prepare(idle)

    @asynccontextmanager
    async def lifespan(_app):
        if debug_folder is not None:
            debug.start(debug_folder)
            debug.log("software", "start", settings=hub.settings.model_dump())
        hub.apply(hub.settings)
        if station is not None:
            from .voice import PhoneCall

            hub.call = PhoneCall(bridge, station, worker, lambda: hub.settings, hub.start_agent, hub.operator.call, mac_audio)
            if mac_audio is not None:
                start(mac_audio.run())
            start(prepare())
            start(hub.call.run())
        if agents:
            start(hub.claude.run())
            start(hub.codex.run())
        yield
        hub.theater.stop()
        pending = list(jobs)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, hub.terminals.close(), return_exceptions=True)
        worker.close()
        store.close()
        debug.stop()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.hub = hub
    bridge.on_present = bridge.on_ring = lambda event: start(present(event))

    @app.middleware("http")
    async def check_access(request, call_next):
        if not access.known_host(request) or ("origin" in request.headers and not access.same_origin(request)):
            return JSONResponse({"detail": "Invalid request origin."}, 403)
        if request.method not in ("GET", "HEAD") and "origin" not in request.headers:
            return JSONResponse({"detail": "Use the web application."}, 403)
        path = request.url.path
        if path.startswith("/api/") and path not in OPEN_PATHS and not access.allowed(request):
            return JSONResponse({"detail": "Pair this device first."}, 401)
        response = await call_next(request)
        response.headers["Cache-Control"] = (
            "public, max-age=31536000, immutable" if path.startswith("/assets/") else "no-store")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        # The page shows text from agents. It must not load anything from other servers.
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; "
            f"media-src 'self' blob:; connect-src 'self' ws://{request.headers['host']}; "
            "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        return response

    def handler(status):
        async def handle(_request, exc):
            return JSONResponse({"detail": str(exc)}, status)
        return handle

    for error, status in ERRORS.items():
        app.add_exception_handler(error, handler(status))

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    app.include_router(create_router(hub), prefix="/api")

    # WebSockets

    @asynccontextmanager
    async def browser(socket: WebSocket):
        """Accept a browser that can use the Bridge. Give False for others."""
        if not (access.known_host(socket) and access.same_origin(socket) and access.allowed(socket)):
            await socket.close(code=1008)
            yield False
            return
        await socket.accept()
        device = None if access.is_local(socket) else access.device(socket)
        group = set() if device is None else hub.sockets.setdefault(device, set())
        group.add(socket)
        try:
            yield True
        except (WebSocketDisconnect, RuntimeError, OSError):
            pass  # The browser went away.
        finally:
            group.discard(socket)

    async def race(*coroutines):
        """Run until one coroutine ends or fails. Then stop the others."""
        async def run(coroutine):
            with suppress(WebSocketDisconnect, RuntimeError, OSError, ValueError, KeyError, TypeError):
                await coroutine
            group.cancel_scope.cancel()

        async with anyio.create_task_group() as group:
            for coroutine in coroutines:
                group.start_soon(run, coroutine)

    @app.websocket("/ws/phone")
    async def phone(socket: WebSocket):
        async def send_state():
            while True:
                changed = bridge.changed
                await socket.send_json(hub.snapshot())
                await changed.wait()

        async def until_closed():
            while (await socket.receive())["type"] != "websocket.disconnect":
                pass

        async with browser(socket) as allowed:
            if allowed:
                await race(send_state(), until_closed())

    @app.websocket("/ws/terminals/{terminal_id}")
    async def terminal_socket(socket: WebSocket, terminal_id: str):
        async with browser(socket) as allowed:
            if not allowed:
                return
            terminal = hub.terminals.items.get(terminal_id)
            if terminal is None:
                await socket.close(code=4404)
                return
            viewer = terminal.attach()

            async def send_output():
                while (data := await viewer.get()) is not None:
                    await socket.send_bytes(data)

            async def receive_input():
                while True:
                    message = json.loads(await socket.receive_text())
                    if message["type"] == "input":
                        terminal.write(str(message["data"]).encode())
                    elif message["type"] == "resize":
                        columns, rows = int(message["columns"]), int(message["rows"])
                        if 2 <= columns <= 500 and 2 <= rows <= 300:
                            terminal.resize(columns, rows)

            try:
                await race(send_output(), receive_input())
                await socket.close()
            finally:
                terminal.detach(viewer)

    if debug_folder is not None:
        from .debug_api import create_debug_router

        app.include_router(create_debug_router(hub, browser, race))

    if (STATIC / "index.html").exists():
        app.mount("/", StaticFiles(directory=STATIC, html=True))
    else:
        @app.get("/")
        async def missing():
            return PlainTextResponse("The web application is not built. Run npm ci and npm run build in software/web.",
                                     503)
    return app
