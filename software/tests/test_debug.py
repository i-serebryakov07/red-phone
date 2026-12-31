"""The debug mode: its log, its recordings, its routes, and the virtual handset."""

import io
import json
import time
import wave

from fastapi.testclient import TestClient
import numpy as np
import pytest

from redphone import debug
from redphone.access import COOKIE
from redphone.server import create_app
from redphone.station import FRAME_BYTES
from test_bridge import LOCAL, ORIGIN, URL, FakeSpeech


def client(**options):
    return TestClient(create_app(speech=FakeSpeech(), **options), base_url=URL, client=LOCAL, headers=ORIGIN)


@pytest.fixture
def mac(tmp_path):
    with client(debug_folder=tmp_path / "debug") as mac:
        yield mac


def wait(condition):
    end = time.monotonic() + 5
    while not (found := condition()):
        assert time.monotonic() < end, "The condition did not become true."
        time.sleep(0.02)
    return found


def handset(mac):
    return mac.websocket_connect("ws://127.0.0.1:8765/ws/debug/handset")


def test_nothing_exists_without_the_flag(tmp_path, monkeypatch):
    monkeypatch.setattr(debug, "FOLDER", tmp_path / "debug")
    with client() as mac:
        assert mac.app.state.hub.snapshot()["debug"] is False and mac.app.state.hub.call is None
        for path in ("/api/debug/runs", "/api/debug/runs/20260101-000000"):
            # Without a built page, the server has no route at all.
            assert mac.get(path).status_code == 404
        assert mac.post("/api/demo/question").status_code in (404, 405)
        mac.post("/api/line/pickup", json={})
        mac.post("/api/line/transcribe", content=b"x")
    assert debug.run is None and not (tmp_path / "debug").exists()


def test_a_call_on_the_virtual_handset_is_recorded(mac):
    with handset(mac) as phone:
        phone.send_json({"type": "hook", "up": True})
        wait(lambda: mac.app.state.hub.bridge.line == "off_hook")
        assert handset_is_busy(mac)
        phone.send_bytes(np.full(FRAME_BYTES // 2, 1000, "<i2").tobytes())
        mac.post("/api/line/transcribe", content=wav())
        for key in "99":
            phone.send_json({"type": "key", "key": key})
        run = mac.get("/api/debug/runs").json()["current"]

        def events(name):
            return [e for e in mac.get(f"/api/debug/runs/{run}").json()["events"] if e["name"] == name]
        said = wait(lambda: events("said"))[0]
        assert said["call"] == "call-001" and said["text"] and said["sound"]
        line = wait(lambda: events("voice sent"))[0]
        phone.send_json({"type": "hook", "up": False})
        wait(lambda: events("handset down"))
    assert [e["key"] for e in events("key")] == ["9", "9"]
    heard = events("heard")[0]
    for name, sound in (("in", "line-in.wav"), ("heard", heard["sound"]), ("model", said["sound"]), ("line", line["sound"])):
        response = mac.get(f"/api/debug/runs/{run}/call-001/{sound}")
        with wave.open(io.BytesIO(response.content)) as source:
            assert source.getnframes(), name
    assert (mac.app.state.hub.debug_folder / run).stat().st_mode & 0o777 == 0o700
    assert mac.delete(f"/api/debug/runs/{run}").status_code == 409, "The current run stays."


def handset_is_busy(mac):
    with handset(mac) as second:
        return second.receive()["code"] == 4409


def wav():
    from redphone.sound import to_wav

    return to_wav(np.full(1600, 1000, "<i2").tobytes())


def test_live_level(mac):
    with mac.websocket_connect("ws://127.0.0.1:8765/ws/debug") as socket:
        state = socket.receive_json()
        assert state["state"] == "off" and state["threshold"] == 300


def test_the_log_has_no_secrets(mac):
    code = mac.post("/api/pairing-code").json()["code"]
    mac.post("/api/pair", json={"code": code})
    folder = mac.app.state.hub.debug_folder / debug.run.name
    text = (folder / "events.jsonl").read_text()
    assert code not in text and mac.cookies[COOKIE] not in text


def test_paths_and_old_runs(tmp_path):
    for day in range(1, 26):
        (tmp_path / f"202601{day:02}-000000").mkdir()
    (tmp_path / "notes").mkdir()
    debug.start(tmp_path)
    try:
        found = debug.runs(tmp_path)
        assert len(found) == debug.KEEP_RUNS and found[0] == debug.run.name
        assert (tmp_path / "notes").exists()
        (tmp_path / "secret.wav").write_bytes(b"x")
        assert debug.sound(tmp_path, debug.run.name, "..", "secret.wav") is None
        assert debug.sound(tmp_path, debug.run.name, "run", "../secret.wav") is None
        assert not debug.delete(tmp_path, "../notes") and debug.delete(tmp_path, found[1])
        debug.log("software", "text", value="Привет")
        assert json.loads((debug.run.path / "events.jsonl").read_text())["value"] == "Привет"
        debug.begin_call()
        debug.paused = True
        debug.line_in(b"\0" * 640)
        assert not list((debug.run.path / debug.run.call).iterdir()), "Another application uses the phone."
    finally:
        debug.stop()
