"""Access, history, settings, and terminals of the web application."""

import json
import sys
import time

from fastapi.testclient import TestClient
import pytest
from starlette.websockets import WebSocketDisconnect

from redphone.calls import LaunchError
from redphone.server import create_app
from redphone.store import Store
from test_bridge import LOCAL, ORIGIN, URL, FakeSpeech

IP = "100.64.0.5"
REMOTE_URL = f"http://{IP}:8765"
REMOTE = {"Origin": REMOTE_URL}


@pytest.fixture
def app():
    return create_app(speech=FakeSpeech(), remote_ip=IP)


@pytest.fixture
def mac(app):
    with TestClient(app, base_url=URL, client=LOCAL, headers=ORIGIN) as client:
        yield client


@pytest.fixture
def iphone(app, mac):
    return TestClient(app, base_url=REMOTE_URL, client=("100.64.0.9", 50000),
                      headers={**REMOTE, "User-Agent": "Mozilla/5.0 (iPhone)"})


def pair(mac, iphone):
    code = mac.post("/api/pairing-code").json()["code"]
    assert iphone.post("/api/pair", json={"code": code}).status_code == 204
    return code


def test_remote_device_needs_pairing(mac, iphone):
    assert iphone.get("/api/me").json() == {"local": False, "allowed": False}
    assert iphone.get("/api/settings").status_code == 401
    with pytest.raises(WebSocketDisconnect):
        with iphone.websocket_connect(f"ws://{IP}:8765/ws/phone") as socket:
            socket.receive_json()

    code = pair(mac, iphone)
    assert iphone.get("/api/settings").status_code == 200
    assert iphone.post("/api/pair", json={"code": code}).status_code == 403, "A code works one time."
    # Only the Mac can pair devices or change the project folder.
    assert iphone.post("/api/pairing-code").status_code == 403
    assert iphone.patch("/api/settings", json={"projects_dir": "/"}).status_code == 403

    [device] = mac.get("/api/devices").json()["devices"]
    assert device["name"] == "iPhone"
    with iphone.websocket_connect(f"ws://{IP}:8765/ws/phone") as socket:
        assert socket.receive_json()["line"] == "on_hook"
        assert mac.delete(f"/api/devices/{device['id']}").status_code == 204
        with pytest.raises(WebSocketDisconnect):
            socket.receive_json()
    assert iphone.get("/api/settings").status_code == 401


def test_a_remote_client_cannot_claim_to_be_local(app, mac):
    fake = TestClient(app, base_url=URL, client=("100.64.0.9", 50000), headers=ORIGIN)
    assert fake.get("/api/settings").status_code == 401
    with pytest.raises(WebSocketDisconnect):
        with TestClient(app, base_url=URL, client=("100.64.0.9", 1)).websocket_connect("ws://127.0.0.1:8765/ws/phone", headers=ORIGIN) as s:
            s.receive_json()
    assert mac.get("/api/settings", headers={"Host": "evil.test:8765"}).status_code == 403


def test_wrong_codes_cancel_the_code(mac, iphone):
    code = mac.post("/api/pairing-code").json()["code"]
    wrong = f"{(int(code) + 1) % 10 ** 6:06}"
    for _ in range(5):
        assert iphone.post("/api/pair", json={"code": wrong}).status_code == 403
    assert iphone.post("/api/pair", json={"code": code}).status_code == 403


def test_history_keeps_the_conversation(tmp_path):
    path = tmp_path / "data" / "redphone.db"
    app = create_app(speech=FakeSpeech(), store=Store(path), debug_folder=tmp_path / "debug")
    with TestClient(app, base_url=URL, client=LOCAL, headers=ORIGIN) as mac:
        mac.post("/api/demo/question")
        mac.post("/api/line/pickup", json={})
        event = app.state.hub.bridge.current()
        assert mac.post(f"/api/events/{event.id}/answer", json={"answers": ["Локально"]}).json() == {"status": "delivered"}
        mac.post("/api/demo/approval")
        event = app.state.hub.bridge.current()
        assert mac.post(f"/api/events/{event.id}/decision", json={"allow": False}).json() == {"status": "delivered"}
        mac.post("/api/demo/result")
        session = app.state.hub.bridge.bound
        assert mac.post(f"/api/sessions/{session.id}/task", json={"text": "100% done"}).json() == {"status": "delivered"}
        mac.post("/api/demo/question")
    assert path.stat().st_mode & 0o777 == 0o600

    app = create_app(speech=FakeSpeech(), store=Store(path), debug_folder=tmp_path / "debug")
    with TestClient(app, base_url=URL, client=LOCAL, headers=ORIGIN) as mac:
        entries = mac.get("/api/history").json()["entries"]
        assert [(e["kind"], e["outcome"]) for e in entries] == [
            ("question", "closed"), ("task", "sent"), ("result", "heard"), ("approval", "denied"), ("question", "answered")]
        assert entries[-1]["reply"] == ["Локально"] and entries[-1]["status"] == "delivered"

        def found(text):
            return [e["kind"] for e in mac.get("/api/history", params={"search": text}).json()["entries"]]
        assert found("ЛОКАЛЬНО") == ["question"]
        assert found("100%") == ["task"] and found("100_") == []
        assert mac.delete(f"/api/history/{entries[1]['id']}").status_code == 204
        assert found("100%") == []
        mac.delete("/api/history")
        assert mac.get("/api/history").json() == {"entries": [], "more": False}


def test_settings_apply_and_persist(tmp_path):
    path = tmp_path / "redphone.db"
    app = create_app(speech=FakeSpeech(), store=Store(path), debug_folder=tmp_path / "debug")
    with TestClient(app, base_url=URL, client=LOCAL, headers=ORIGIN) as mac:
        changed = mac.patch("/api/settings", json={"ring_seconds": 45, "do_not_disturb": True, "voice": "Serena"}).json()
        assert changed["voice"] == "Serena" and app.state.hub.bridge.ring_seconds == 45
        mac.post("/api/demo/question")
        assert app.state.hub.bridge.line == "on_hook"
        for bad in ({"ring_seconds": 500}, {"voice": "Nobody"}, {"projects_dir": str(tmp_path / "none")}):
            assert mac.patch("/api/settings", json=bad).status_code == 422
    assert Store(path).settings().ring_seconds == 45


def test_terminal_runs_in_the_project_folder(mac, tmp_path, monkeypatch):
    (tmp_path / "proj").mkdir()
    # The folder must not replace the modules of the Bridge.
    (tmp_path / "proj" / "json.py").write_text("raise SystemExit('wrong module')")
    script = tmp_path / "agent"
    script.write_text(
        f"#!{sys.executable} -P\nimport json, os, signal, sys\n"
        "signal.signal(signal.SIGWINCH, lambda *a: print('size', os.get_terminal_size(), flush=True))\n"
        "print('args', json.dumps(sys.argv[1:]), os.getcwd(), flush=True)\n"
        "while True:\n    line = input()\n    print('got', line, flush=True)\n    if line == 'end': break\n")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:/usr/bin:/bin")
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "claude").symlink_to(script)
    assert mac.patch("/api/settings", json={"projects_dir": str(tmp_path)}).status_code == 200
    assert mac.get("/api/projects").json()["folders"] == ["bin", "proj"]
    for project in ("..", "proj/..", "none"):
        assert mac.post("/api/terminals", json={"agent": "claude", "project": project}).status_code == 422

    terminal = mac.post("/api/terminals", json={"agent": "claude", "project": "proj"}).json()
    address = f"ws://127.0.0.1:8765/ws/terminals/{terminal['id']}"
    seen = ""

    def until(socket, text):
        nonlocal seen
        while text not in seen:
            seen += socket.receive_bytes().decode()

    with mac.websocket_connect(address) as socket:
        until(socket, "args [] " + str((tmp_path / "proj").resolve()))
        socket.send_text(json.dumps({"type": "resize", "columns": 77, "rows": 20}))
        until(socket, "columns=77")
        socket.send_text(json.dumps({"type": "input", "data": "hello\r"}))
        until(socket, "got hello")
    with mac.websocket_connect(address) as socket:
        seen = ""
        until(socket, "got hello")
        socket.send_text(json.dumps({"type": "input", "data": "end\r"}))
        with pytest.raises(WebSocketDisconnect):
            while True:
                socket.receive_bytes()
    deadline = time.time() + 3
    while mac.app.state.hub.terminals.public()[0]["exit_code"] is None and time.time() < deadline:
        time.sleep(0.05)
    assert mac.app.state.hub.terminals.public()[0]["exit_code"] == 0
    assert mac.delete(f"/api/terminals/{terminal['id']}").status_code == 204

    running = mac.post("/api/terminals", json={"agent": "claude", "project": "proj"}).json()
    process = mac.app.state.hub.terminals.items[running["id"]].process
    assert mac.delete(f"/api/terminals/{running['id']}").status_code == 204
    assert process.returncode is not None


def test_projects_get_a_number_and_a_summary(mac, tmp_path, monkeypatch):
    for name in ("proj", "other"):
        (tmp_path / name).mkdir()
    hub = mac.app.state.hub
    summaries = ["A phone.", LaunchError("Codex did not answer.")]

    async def summarize(project, folder):
        assert folder == tmp_path / "proj"
        result = summaries.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def project():
        return mac.get("/api/projects").json()["projects"][0]

    def wait(condition):
        deadline = time.time() + 3
        while not condition(project()):
            assert time.time() < deadline
            time.sleep(0.01)

    monkeypatch.setattr(hub.operator, "summarize", summarize)
    assert mac.patch("/api/settings", json={"projects_dir": str(tmp_path)}).status_code == 200
    new = {"name": "Phone", "folder": "proj", "agent": "codex", "number": "123"}
    address = f"/api/projects/{mac.post('/api/projects', json=new).json()['id']}"
    wait(lambda item: item["summary"] == "A phone." and not item["summary_state"])

    other = {**new, "name": "Other", "summary": "Mine.", "number": "45"}
    for bad in ({"number": "12"}, {"number": "1234"}, {"number": "12a"}, {"number": "0"}, {"name": "phone"},
                {"folder": ".."}, {"folder": "none"}, {"model": "--help x"}):
        assert mac.post("/api/projects", json={**other, **bad}).status_code == 422, bad
    assert mac.patch("/api/settings", json={"operator": {"number": "1"}}).status_code == 422
    for name in ("", "?name=tone"):
        assert mac.get(f"/api/hold{name}").content.startswith(b"RIFF")
    assert mac.post("/api/projects", json=other).json()["summary"] == "Mine."

    assert mac.post(f"{address}/summary").status_code == 202
    wait(lambda item: item["summary_state"] == "Codex did not answer.")
    assert project()["summary"] == "A phone.", "A failure keeps the old text."
    assert mac.put(address, json={**new, "model": "gpt-6-luna", "summary": "New."}).json()["model"] == "gpt-6-luna"
    assert mac.delete(address).status_code == 204
    assert mac.delete(address).status_code == 404
    assert [item.name for item in hub.settings.projects] == ["Other"]


def test_agents_start_and_sessions_open_in_a_terminal(mac, tmp_path, monkeypatch):
    (tmp_path / "proj").mkdir()
    hub = mac.app.state.hub
    assert mac.patch("/api/settings", json={"projects_dir": str(tmp_path)}).status_code == 200

    async def start(folder, *arguments):
        assert folder == tmp_path / "proj" and arguments == ("Go", "gpt-6-luna", "low")
        return hub.demo.ensure()

    monkeypatch.setattr(hub.codex, "start", start)
    assert mac.post("/api/agents", json={"agent": "codex", "project": "proj", "task": " "}).status_code == 422
    assert mac.post("/api/agents", json={"agent": "codex", "project": "..", "task": "Go"}).status_code == 422
    session = mac.post("/api/agents", json={"agent": "codex", "project": "proj", "task": "Go",
                                            "model": "gpt-6-luna", "effort": "low"}).json()
    assert mac.get("/api/history").json()["entries"][0]["content"] == {"text": "Go"}

    assert mac.patch(f"/api/sessions/{session['id']}", json={"rings": False}).status_code == 204
    assert not hub.demo.session.rings
    address = f"/api/sessions/{session['id']}/terminal"
    assert mac.post(address).status_code == 409
    monkeypatch.setattr(hub.codex, "open_command", lambda _: (["/bin/cat"], str(tmp_path)))
    terminal = mac.post(address).json()
    assert terminal["attached"] and mac.post(address).json()["id"] == terminal["id"]
    assert mac.delete(f"/api/terminals/{terminal['id']}").status_code == 204
    assert hub.demo.session.terminal == "" and hub.demo.session.id in hub.bridge.sessions
