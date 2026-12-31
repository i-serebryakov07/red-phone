import asyncio

import numpy as np
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from redphone.calls import Approval, Bridge, CallConflict, EventIn, Hello, InvalidAnswer, Log, Question
from redphone.server import create_app

URL = "http://127.0.0.1:8765"
ORIGIN = {"Origin": URL}
LOCAL = ("127.0.0.1", 50000)


class FakeSpeech:
    def stream(self, text, model, voice, *_):
        for _ in range(2):
            yield 24000, np.zeros(2400, np.float32), {"model": model, "first_sound_ms": 5}

    def transcribe(self, data, model, language, detect, words):
        return "  Run the integration tests.  ", {"device": "fake", "language": language}


class Agent:
    """Records messages and returns a fixed acknowledgement."""

    def __init__(self, ack=None):
        self.messages = []
        self.ack = ack or {"ok": True}

    async def send(self, message):
        self.messages.append(message)
        if self.ack == "hang":
            await asyncio.sleep(10)
        return self.ack


def question(event_id="q1", *texts):
    return EventIn(event_id=event_id, kind="question",
                   questions=[Question(text=t, options=["Locally", "CI"]) for t in texts or ["Where?"]])


def result(event_id="r1", text="Done."):
    return EventIn(event_id=event_id, kind="result", text=text)


def approval(event_id="a1", **fields):
    return EventIn(event_id=event_id, kind="approval",
                   approval=Approval(title="Run a command", subject="npm test", **fields))


def run(coroutine):
    return asyncio.run(coroutine)


def bridge_with(*agents, **kwargs):
    bridge = Bridge(**kwargs)
    sessions = [bridge.open_session(Hello(agent="codex", project="proj"), agent.send) for agent in agents]
    return bridge, sessions


def test_labels_distinguish_sessions_in_one_project():
    async def check():
        _, (a, b) = bridge_with(Agent(), Agent())
        assert (a.label, b.label) == ("Codex · proj", "Codex · proj #2")
    run(check())


def test_answer_routes_to_the_original_session_once():
    async def check():
        first, second = Agent(), Agent()
        bridge, (a, b) = bridge_with(first, second)
        event = bridge.add_event(a, question("q1", "Where?", "Name?"))
        bridge.add_event(b, question("q2"))
        assert bridge.ringing is event
        bridge.pickup()
        assert bridge.bound is a and bridge.current() is event
        with pytest.raises(InvalidAnswer):
            await bridge.answer(event.id, ["Locally"])
        assert await bridge.answer(event.id, ["Locally", "redphone"]) == "delivered"
        assert first.messages == [{"type": "answer", "event_id": "q1", "answers": ["Locally", "redphone"]}]
        assert second.messages == []
        with pytest.raises(CallConflict):
            await bridge.answer(event.id, ["Locally", "redphone"])
    run(check())


def test_task_only_when_idle_and_clears_result():
    async def check():
        agent = Agent()
        bridge, (a,) = bridge_with(agent)
        bridge.set_state(a, "working")
        bridge.pickup()
        assert bridge.bound is None
        with pytest.raises(CallConflict):
            await bridge.task(a.id, "Next")
        bridge.set_state(a, "idle")
        bridge.add_event(a, result())
        assert bridge.bound is a, "An idle off-hook line takes the new event."
        assert await bridge.task(a.id, "Run integration tests") == "delivered"
        assert agent.messages[-1] == {"type": "task", "text": "Run integration tests"}
        assert a.state == "working" and bridge.current() is None
        assert bridge.line == "off_hook" and bridge.bound is a
    run(check())


def test_unknown_delivery_is_not_repeated():
    async def check():
        agent = Agent(ack="hang")
        bridge, (a,) = bridge_with(agent, ack_seconds=0.05)
        bridge.set_state(a, "idle")
        bridge.add_event(a, result())
        bridge.pickup()
        assert await bridge.task(a.id, "Next") == "unknown"
        assert len(agent.messages) == 1
        assert a.state == "idle"
    run(check())


def test_rejected_task_keeps_the_result():
    async def check():
        bridge, (a,) = bridge_with(Agent(ack={"ok": False, "reason": "draft"}))
        bridge.set_state(a, "idle")
        event = bridge.add_event(a, result())
        bridge.pickup()
        assert await bridge.task(a.id, "Next") == "draft"
        assert bridge.current() is event
    run(check())


def test_events_of_bound_session_arrive_without_ring():
    async def check():
        bridge, (a, b) = bridge_with(Agent(), Agent())
        bridge.add_event(a, result("r1"))
        bridge.pickup()
        bridge.add_event(b, question("q2"))
        assert bridge.line == "off_hook" and bridge.bound is a
        assert bridge.snapshot()["others_waiting"] == 1
        later = bridge.add_event(a, question("q3"))
        assert bridge.current() is later, "Questions come before results."
        bridge.hangup()
        assert bridge.ringing is not None and bridge.ringing.session is b
    run(check())


def test_hangup_drops_heard_results_and_releases_questions():
    async def check():
        agent = Agent()
        bridge, (a,) = bridge_with(agent)
        heard = bridge.add_event(a, result("r1"))
        bridge.pickup()
        q = bridge.add_event(a, question("q1"))
        assert heard.presented and bridge.current() is q, "A question comes before a result."
        bridge.hangup()
        await asyncio.sleep(0)
        assert {"type": "missed", "event_id": "q1"} in agent.messages
        assert bridge.line == "on_hook" and bridge.ringing is None
        assert list(bridge.events.values()) == [q] and q.missed
    run(check())


def test_ring_timeout_marks_missed_without_repeat():
    async def check():
        bridge, (a,) = bridge_with(Agent(), ring_seconds=0.01)
        event = bridge.add_event(a, question())
        await asyncio.sleep(0.05)
        assert bridge.line == "on_hook" and event.missed
        bridge.ring_next()
        assert bridge.ringing is None
        bridge.pickup()
        assert bridge.current() is event
    run(check())


def test_resolve_and_close_remove_stale_events():
    async def check():
        bridge, (a, b) = bridge_with(Agent(), Agent())
        bridge.add_event(a, question("q1"))
        bridge.add_event(b, result("r2"))
        bridge.resolve(a, "q1")
        assert bridge.ringing is not None and bridge.ringing.session is b
        bridge.close_session(b)
        assert bridge.events == {} and bridge.line == "on_hook"
    run(check())


def test_permission_needs_the_line_and_goes_out_once():
    async def check():
        agent = Agent()
        bridge, (a,) = bridge_with(agent)
        event = bridge.add_event(a, approval())
        with pytest.raises(CallConflict):
            await bridge.decide(event.id, True)
        bridge.pickup()
        with pytest.raises(CallConflict):
            await bridge.answer(event.id, ["yes"])
        assert await bridge.decide(event.id, True) == "delivered"
        assert agent.messages == [{"type": "decision", "event_id": "a1", "allow": True}]
        with pytest.raises(CallConflict):
            await bridge.decide(event.id, True)
        complex_one = bridge.add_event(a, approval("a2", decidable=False))
        with pytest.raises(CallConflict):
            await bridge.decide(complex_one.id, True)
        bridge.hangup()
        await asyncio.sleep(0)
        assert [m["type"] for m in agent.messages] == ["decision", "missed"]
    run(check())


def test_the_log_gets_each_outcome():
    class Outcomes(Log):
        def __init__(self):
            self.found = []

        def closed(self, event, outcome, reply=None):
            self.found.append((event.source_id, outcome))

    async def check():
        log = Outcomes()
        bridge, (a,) = bridge_with(Agent(), log=log)
        bridge.add_event(a, result("r1"))
        bridge.add_event(a, result("r2"))
        bridge.pickup()
        bridge.resolve(a, "r2")
        bridge.add_event(a, approval("a1"))
        bridge.resolve(a, "a1")
        bridge.add_event(a, question("q1"))
        bridge.close_session(a)
        assert log.found == [("r1", "replaced"), ("r2", "heard"), ("a1", "terminal"), ("q1", "closed")]
    run(check())


def test_do_not_disturb_turns_calls_into_missed_calls():
    async def check():
        agent = Agent()
        bridge, (a, b) = bridge_with(agent, Agent())
        first = bridge.add_event(a, question("q1"))
        assert bridge.line == "ringing"
        bridge.set_do_not_disturb(True)
        second = bridge.add_event(b, result("r1"))
        await asyncio.sleep(0)
        assert bridge.line == "on_hook" and first.missed and second.missed
        assert agent.messages == [{"type": "missed", "event_id": "q1"}]
        bridge.pickup()
        assert bridge.current() is first
        waiting = bridge.add_event(b, question("q2"))
        bridge.hangup()
        assert bridge.line == "on_hook" and waiting.missed
    run(check())


def test_call_an_idle_session_and_switch():
    async def check():
        agent = Agent()
        bridge, (a, b) = bridge_with(agent, Agent())
        bridge.set_state(a, "idle")
        bridge.pickup(a.id)
        assert await bridge.task(a.id, "Next") == "delivered"
        bridge.pickup(b.id)
        assert bridge.bound is b and bridge.line == "off_hook"
        with pytest.raises(CallConflict):
            bridge.pickup("unknown")
    run(check())


def test_silent_session_only_rings_after_the_user_selects_it():
    class Choices(Log):
        saved = {"codex:2": True}

        def ring_choice(self, key):
            return self.saved.get(key)

        def save_ring_choice(self, key, rings):
            self.saved[key] = rings

    async def check():
        agent = Agent()
        bridge = Bridge(log=Choices())
        hello = Hello(agent="codex", project="proj")
        silent = bridge.open_session(hello, agent.send, key="codex:1", rings=False)
        loud = bridge.open_session(hello, agent.send, key="codex:2", rings=False)
        assert not silent.rings and loud.rings, "The saved choice applies."
        event = bridge.add_event(silent, question())
        await asyncio.sleep(0)
        assert bridge.line == "on_hook" and not event.missed
        assert agent.messages == [{"type": "missed", "event_id": "q1"}]
        assert bridge.snapshot()["others_waiting"] == 0
        bridge.pickup()
        assert bridge.bound is None, "The handset does not take a silent session."
        bridge.pickup(silent.id)
        assert bridge.current() is event, "The user can call it."
        bridge.hangup()
        bridge.set_rings(silent, True)
        assert bridge.line == "on_hook" and Choices.saved["codex:1"]
        bridge.add_event(silent, result())
        assert bridge.line == "ringing"
        bridge.set_rings(silent, False)
        assert bridge.line == "on_hook"
    run(check())


def test_skip_leaves_the_last_session():
    async def check():
        bridge, (a, b) = bridge_with(Agent(), Agent())
        first, second = bridge.add_event(a, question("q1")), bridge.add_event(b, question("q2"))
        bridge.pickup()
        bridge.skip()
        assert bridge.current() is second
        bridge.skip()
        assert bridge.bound is None and bridge.line == "off_hook"
        bridge.hangup()
        assert first.missed and second.missed and bridge.line == "on_hook"
    run(check())


@pytest.fixture
def client():
    with TestClient(create_app(speech=FakeSpeech()), base_url=URL, client=LOCAL) as client:
        yield client


def test_browser_origin_boundary(client):
    assert client.post("/api/line/pickup").status_code == 403
    assert client.post("/api/line/pickup", headers={"Origin": "http://evil.test"}).status_code == 403
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("ws://127.0.0.1:8765/ws/phone") as phone:
            phone.receive_json()


def test_transcription_requires_off_hook(client):
    assert client.post("/api/line/transcribe", headers=ORIGIN, content=b"x").status_code == 409
    client.post("/api/line/pickup", headers=ORIGIN, json={})
    response = client.post("/api/line/transcribe", headers=ORIGIN, content=b"x")
    assert response.json()["text"] == "Run the integration tests."
