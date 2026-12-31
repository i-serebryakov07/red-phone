import asyncio
import os

import numpy as np
import pytest

from redphone import voice
from redphone.calls import Approval, Bridge, EventIn, Hello, LaunchError, Question
from redphone.station import AUDIO, DIAL_TONE, FEED, RING, STATUS, STATUS_FORMAT, Parser, Status, display_text, pack
from redphone.sound import PhoneFilter, Recorder, tone
from redphone.speech import Phrase, SpeechError
from redphone.operator import Reply
from redphone.store import Project, Settings
from redphone.voice import RATE, PhoneCall, match_option


def test_parser_skips_damage_and_counts_lost_packets():
    packets = [pack(AUDIO, n, os.urandom(640)) for n in range(250, 270)]
    damaged = bytearray(packets[5])
    damaged[100] ^= 1
    stream = b"boot text \xa5\x5a\xff" + b"".join(packets[:5]) + damaged + b"".join(packets[6:9] + packets[11:])
    parser, found = Parser(), []
    for start in range(0, len(stream), 37):
        found += parser.feed(stream[start:start + 37])
    assert len(found) == 17
    assert parser.lost == 3
    assert [lost for _, _, lost in found if lost] == [1, 2]


def test_status_matches_the_firmware_layout():
    assert STATUS_FORMAT.size == 30
    payload = STATUS_FORMAT.pack(1, 1, 7, b"#", 2560, 1000, 1, 2, 3, 4, 5)
    [(kind, data, _)] = Parser().feed(pack(STATUS, 0, payload))
    assert kind == STATUS and Status(*STATUS_FORMAT.unpack(data)).key == b"#"


def test_recorder_ignores_clicks_and_finds_one_utterance():
    noise = np.random.default_rng(1).normal(0, 200, RATE * 5)
    noise[RATE] = noise[2 * RATE] = 32000  # Clicks
    # Handling of the handset
    noise += 1200 * np.sin(2 * np.pi * 80 * np.arange(len(noise)) / RATE)
    speech = noise.copy()
    speech[RATE * 3 // 2:RATE * 3] += np.random.default_rng(2).normal(0, 1600, RATE * 3 // 2)

    def record(samples):
        recorder = Recorder()
        for start in range(0, len(samples) - 319, 320):
            recording = recorder.add(samples[start:start + 320].astype("<i2").tobytes())
            if recording:
                return len(recording) / 2 / RATE
        return None

    assert record(noise) is None
    assert 2.7 < record(speech) < 3.2


@pytest.mark.parametrize("text, expected", [
    ("Locally.", "Locally"), ("Number two.", "CI"), ("Второй", "CI"), ("1", "Locally"),
    ("Neither of them.", "Neither of them."),
])
def test_match_option(text, expected):
    assert match_option(text, ["Locally", "CI"]) == expected


class FakeStation:
    """Plays each sound at once and records it."""

    def __init__(self):
        self.status = None
        self.line = None
        self.sounds = []
        self.playing = False
        self.hold = False  # True: a sound does not end by itself
        self.screens = [()]

    def start(self):
        pass

    async def close(self):
        pass

    def request(self, line, send_audio, tone=0):
        self.line = line
        self.tone = tone

    def show(self, first="", second="", agent="", waits=False):
        if self.screens[-1] != (first, second, agent, waits):
            self.screens.append((first, second, agent, waits))

    def play(self, samples):
        self.playing = self.hold
        self.sounds.append(samples)

    def stop(self):
        self.playing = False

    def hook(self, up):
        self.status = Status(FEED, up, 0, b"\0", 0, 0, 0, 0, 0, 0, 0)
        self.on_change()

    def say(self, end=True):
        """Send an utterance and the silence after it."""
        frame = np.random.default_rng(3).normal(0, 2000, 320).astype("<i2").tobytes()
        for sound in [frame] * 50 + [bytes(640)] * (70 if end else 0):
            self.on_audio(sound)


class FakeMac:
    """Another application on the Mac."""

    def __init__(self):
        self.active = False
        self.sent = []

    def use(self, active):
        self.active = active
        self.on_change()

    def send(self, frame):
        self.sent.append(frame)


def phrase():
    return Phrase.of(np.sin(np.arange(2400) / 8).astype(np.float32), 24000)


class Phone:
    def __init__(self, monkeypatch, texts=()):
        monkeypatch.setattr(voice, "ECHO_SECONDS", 0)
        monkeypatch.setattr(voice, "TONE_GAP_SECONDS", 0)
        monkeypatch.setattr(voice, "DIAL_SECONDS", 0.05)
        self.said = []
        self.prompts = 0
        self.texts = list(texts)
        self.messages = []
        self.bridge = Bridge()
        self.bridge.on_present = self.present
        self.station = FakeStation()
        self.started = []
        self.settings = Settings(phone_language="en", projects=[Project(agent="claude", model="opus", name="Site", folder="web", number="123")])
        self.mac = FakeMac()
        self.call = PhoneCall(self.bridge, self.station, self, lambda: self.settings, self.start_agent, lambda: self,
                              self.mac)
        self.replies = []
        self.asked = []
        self.session = self.bridge.open_session(Hello(agent="codex", project="p"), self.send)

    def present(self, event):
        event.speech = phrase()

    async def start_agent(self, *arguments):
        self.started.append(arguments)
        if len(self.started) > 1:
            raise LaunchError("Claude did not start.")
        return self.bridge.open_session(Hello(agent="claude", project="web"), self.send)

    async def send(self, message):
        self.messages.append(message)
        return {"ok": True}

    def speak(self, parts):
        text = parts if isinstance(parts, str) else " ".join(parts)
        if text.startswith("Press"):
            self.prompts += 1
        else:
            self.said.append(text)
        return phrase()

    async def transcribe(self, wav):
        return self.texts.pop(0), {}

    # The operator

    async def ask(self, text):
        self.asked.append(text)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def close(self):
        self.closed = True

    def dial(self, keys):
        for key in keys:
            self.station.on_key(key)

    async def dial_tone(self):
        await self.until(lambda: self.station.tone == DIAL_TONE and not self.bridge.dialing)

    async def speak_now(self):
        await self.listening()
        count = len(self.texts)
        self.station.say()
        await self.until(lambda: len(self.texts) < count)

    async def until(self, condition):
        async with asyncio.timeout(3):
            while not condition():
                await asyncio.sleep(0.005)

    async def listening(self):
        await self.until(lambda: self.call.frames is not None)


def run(check, phone):
    async def main():
        call = asyncio.create_task(phone.call.run())
        try:
            await asyncio.sleep(0.01)
            await check()
            assert not call.done()
        finally:
            call.cancel()
            await asyncio.gather(call, return_exceptions=True)

    asyncio.run(main())


def ask(*texts):
    return EventIn(event_id="q", kind="question",
                   questions=[Question(text=t, options=["Locally", "CI"]) for t in texts])


def make(monkeypatch, *texts):
    async def create():
        return Phone(monkeypatch, texts)
    return asyncio.run(create())


def test_ring_pickup_voice_answer_and_next_task(monkeypatch):
    phone = make(monkeypatch, "", "Second.", "Run the tests")

    async def check():
        phone.bridge.add_event(phone.session, ask("Where?"))
        await phone.until(lambda: phone.station.line == RING)
        phone.station.hook(True)
        await phone.until(lambda: phone.station.line == FEED)
        await phone.speak_now()  # The model hears nothing, so the phone asks again.
        await phone.speak_now()
        await phone.until(lambda: phone.messages)
        assert phone.messages == [{"type": "answer", "event_id": "q", "answers": ["CI"]}]
        assert not phone.said, "Nothing reads the answer back."
        phone.bridge.set_state(phone.session, "idle")
        phone.bridge.add_event(phone.session, EventIn(event_id="r", kind="result", text="Done."))
        await phone.speak_now()
        await phone.until(lambda: len(phone.messages) == 2)
        assert phone.messages[1] == {"type": "task", "text": "Run the tests"}
        phone.station.hook(False)
        await phone.until(lambda: phone.bridge.line == "on_hook")

    run(check, phone)


def test_key_selects_an_option_and_hangup_sends_nothing(monkeypatch):
    phone = make(monkeypatch)

    async def check():
        phone.bridge.add_event(phone.session, ask("Where?"))
        phone.station.hook(True)
        await phone.listening()
        phone.station.hook(False)
        await phone.until(lambda: phone.bridge.line == "on_hook")
        await phone.until(lambda: phone.messages == [{"type": "missed", "event_id": "q"}])
        phone.station.hook(True)
        await phone.listening()
        phone.station.on_key("2")
        await phone.until(lambda: any(m["type"] == "answer" for m in phone.messages))
        assert phone.messages[-1]["answers"] == ["CI"]

    run(check, phone)


def test_several_questions_go_out_after_the_last_answer(monkeypatch):
    phone = make(monkeypatch)

    async def check():
        phone.bridge.add_event(phone.session, ask("Where?", "And then?"))
        phone.station.hook(True)
        for key in "12":
            await phone.listening()
            assert not phone.messages
            phone.station.on_key(key)
            await phone.until(lambda: phone.call.frames is None)
        await phone.until(lambda: phone.messages)
        assert phone.messages[0]["answers"] == ["Locally", "CI"]
        assert len(phone.said) == 2, "The phone reads the questions only."

    run(check, phone)


def test_failed_delivery_is_spoken(monkeypatch):
    phone = make(monkeypatch, "Go on")

    async def refuse(message):
        return {"ok": False, "reason": "offline"}

    async def check():
        phone.session.send = refuse
        phone.bridge.set_state(phone.session, "idle")
        phone.bridge.add_event(phone.session, EventIn(event_id="r", kind="result", text="Done."))
        phone.station.hook(True)
        await phone.speak_now()
        await phone.until(lambda: voice.FAILED["offline"] in phone.said)

    run(check, phone)


def permission(**fields):
    return EventIn(event_id="p", kind="approval",
                   approval=Approval(title="Run a command", **{"subject": "npm test", **fields}))


def test_key_9_allows_only_after_the_complete_action(monkeypatch):
    phone = make(monkeypatch)

    async def check():
        phone.station.hold = True
        phone.bridge.add_event(phone.session, permission())
        phone.station.hook(True)
        await phone.until(lambda: phone.station.playing)
        phone.station.on_key("9")
        await asyncio.sleep(0.1)
        assert not phone.messages and phone.station.playing
        phone.station.hold = phone.station.playing = False
        await phone.until(lambda: phone.prompts)
        phone.station.on_key("1")
        await asyncio.sleep(0.02)
        assert not phone.messages
        phone.station.on_key("9")
        await phone.until(lambda: phone.messages)
        assert phone.messages == [{"type": "decision", "event_id": "p", "allow": True}]

    run(check, phone)


@pytest.mark.parametrize("event, speech, denied", [
    (permission(), "ready", True),
    (permission(subject="x" * 300), "ready", True),
    (permission(), "error", True),
    (permission(decidable=False), "ready", False),
])
def test_permission_that_the_user_cannot_hear_is_never_allowed(monkeypatch, event, speech, denied):
    phone = make(monkeypatch)

    def present(item):
        Phone.present(phone, item)
        if speech == "error":
            item.speech = Phrase()
            item.speech.finish(SpeechError("No model."))
    phone.bridge.on_present = present
    can_allow = speech == "ready" and event.approval.decidable and len(event.approval.subject) < 200

    async def check():
        phone.bridge.add_event(phone.session, event)
        phone.station.hook(True)
        await phone.until(lambda: phone.call.heard)
        await asyncio.sleep(0.05)
        if not can_allow:
            phone.station.on_key("9")
            await asyncio.sleep(0.05)
            assert not phone.messages
        phone.station.on_key("0")
        await asyncio.sleep(0.05)
        assert phone.messages == ([{"type": "decision", "event_id": "p", "allow": False}] if denied else [])

    run(check, phone)


def test_ring_test_needs_a_free_line(monkeypatch):
    phone = make(monkeypatch)

    async def check():
        with pytest.raises(voice.CallConflict):
            phone.call.test_ring()
        phone.station.hook(False)
        phone.call.test_ring()
        await phone.until(lambda: phone.station.line == RING)
        phone.station.hook(True)
        await phone.until(lambda: phone.station.line == FEED)
        phone.call.test_sound()
        await phone.until(lambda: phone.said and phone.said[-1].startswith("This is a sound test"))

    run(check, phone)


def test_a_hangup_before_the_end_of_the_speech_sends_nothing(monkeypatch):
    phone = make(monkeypatch, "Go on")

    async def check():
        phone.bridge.set_state(phone.session, "idle")
        phone.bridge.pickup(phone.session.id)
        phone.station.hook(True)
        await phone.listening()
        phone.station.say(end=False)
        phone.station.hook(False)
        await asyncio.sleep(0.05)
        assert not phone.messages and phone.texts == ["Go on"]

    monkeypatch.setattr(Bridge, "pickup", lambda self, session_id=None: vars(self).update(
        line="off_hook", bound=phone.session))
    run(check, phone)


def test_project_number_starts_or_continues_a_session(monkeypatch):
    phone = make(monkeypatch, "Fix the bug", "Fix it again", "And now?")

    async def check():
        phone.station.hook(True)
        await phone.dial_tone()
        assert phone.station.screens[-1][:2] == ("Dial a number", "0: operator")
        phone.dial("12*")  # Another key cancels the number.
        await asyncio.sleep(0.05)
        await phone.dial_tone()
        phone.dial("124")
        await phone.until(lambda: phone.said == ["Number One. Two. Four. is not in use."])
        await asyncio.sleep(0.05)
        await phone.dial_tone()
        phone.dial("123")
        await phone.listening()
        assert phone.said[-1] == "Claude. Site. Say the task."
        event = phone.bridge.add_event(phone.session, ask("Where?"))
        await asyncio.sleep(0.02)
        assert phone.bridge.bound is None, "A call does not interrupt the user."
        await phone.speak_now()
        await phone.until(lambda: phone.bridge.bound)
        assert phone.started == [("claude", "web", "Fix the bug", "opus", "")]
        session = phone.bridge.bound
        assert session.label == "Claude · web" and not phone.bridge.dialing
        await phone.until(lambda: phone.station.screens[-1] == ("Site", "", "claude", True))

        phone.station.on_key("#")
        await phone.until(lambda: phone.bridge.current() is event)
        await phone.listening()
        assert phone.station.screens[-1][:2] == ("p", "1-2 pick *again")
        phone.station.on_key("#")
        await phone.dial_tone()
        phone.dial("123")
        await phone.until(lambda: phone.station.screens[-1][:2] == ("Site", "1 last  2 new"))
        phone.station.on_key("2")
        await phone.speak_now()
        await phone.until(lambda: phone.said[-1] == "Claude did not start.")
        await asyncio.sleep(0.05)

        await phone.dial_tone()
        phone.bridge.set_state(session, "idle")
        phone.dial("1231")
        await phone.until(lambda: phone.bridge.bound is session)
        await phone.speak_now()
        await phone.until(lambda: phone.messages and phone.messages[-1] == {"type": "task", "text": "And now?"})

    run(check, phone)


def test_operator_answers_asks_and_routes(monkeypatch):
    phone = make(monkeypatch, "What time is it?", "Fix the test", "On the site", "Yes, do it")
    route = Reply(action="route", project="site", task="Fix the test", session="new")
    phone.replies = [Reply(action="answer", say="Noon."), Reply(action="ask", say="Which project?"), route, route]

    async def check():
        phone.station.hook(True)
        await phone.dial_tone()
        phone.dial("0")
        for said in ("Noon.", "Which project?", "Claude. Site."):
            await phone.listening()
            phone.station.hold = said == "Claude. Site."  # The phrase must still play at the key.
            await phone.speak_now()
            await phone.until(lambda: phone.said[-1] == said)
        await phone.until(lambda: phone.station.playing)
        await asyncio.sleep(0.02)
        phone.station.hold = False
        phone.station.on_key("2")  # Cancel the transfer.
        await phone.until(lambda: phone.said[-1].startswith("Not sent"))
        assert not phone.started
        await phone.speak_now()
        await phone.until(lambda: phone.started)
        assert phone.started == [("claude", "web", "Fix the test", "opus", "")]
        assert phone.asked == ["What time is it?", "Fix the test", "On the site", "Yes, do it"]
        await phone.until(lambda: phone.bridge.bound)
        assert phone.closed

    run(check, phone)


def test_operator_uses_another_agent_and_reports_a_failure(monkeypatch):
    phone = make(monkeypatch, "Ask Codex to fix it", "Hello")
    phone.replies = [Reply(action="route", project="Site", agent="codex", task="Fix it"),
                     LaunchError("The operator does not answer.")]

    async def check():
        phone.station.hook(True)
        await phone.dial_tone()
        phone.dial("0")
        await phone.speak_now()
        await phone.until(lambda: phone.started)
        assert phone.started == [("codex", "web", "Fix it", "", "")], "The model is for the default agent."
        await phone.until(lambda: phone.bridge.bound)
        phone.station.hook(False)
        await phone.until(lambda: phone.bridge.line == "on_hook")
        phone.station.hook(True)
        await phone.dial_tone()
        phone.dial("0")
        await phone.speak_now()
        await phone.until(lambda: phone.said[-1] == "The operator does not answer.")
        await asyncio.sleep(0.05)
        await phone.dial_tone()

    run(check, phone)


def test_permission_hint_shows_only_the_keys_that_work(monkeypatch):
    for event, hint in ((permission(), "9 allow  0 deny"), (permission(subject="x" * 300), "0 deny"),
                        (permission(decidable=False), "See the Mac")):
        phone = make(monkeypatch)

        async def check():
            phone.bridge.add_event(phone.session, event)
            assert phone.bridge.line == "ringing"
            await phone.until(lambda: phone.station.screens[-1][:2] == ("Codex permission", "p"))
            phone.station.hook(True)
            await phone.until(lambda: phone.call.heard)
            await phone.until(lambda: phone.station.screens[-1][:2] == ("Run a command", hint))

        run(check, phone)


def test_text_for_the_display():
    assert display_text("Мой Проект · ёж") == b"Moy Proekt  ezh "
    assert display_text("a long project name") == b"a long project n"


def result(number=1):
    return EventIn(event_id=f"r{number}", kind="result", text="Done.")


def test_another_application_gets_the_handset(monkeypatch):
    phone = make(monkeypatch)
    frame, sound = b"\1\0" * 320, b"\2\0" * 320

    async def check():
        phone.station.hook(False)
        phone.mac.use(True)
        await phone.until(lambda: phone.station.screens[-1][:2] == ("Mac audio", "Lift the handset"))
        phone.station.on_audio(frame)
        phone.mac.on_audio(sound)
        assert not phone.mac.sent and not phone.station.sounds, "Nothing goes out while the handset is down."

        event = phone.bridge.add_event(phone.session, ask("Where?"))
        assert phone.bridge.line == "on_hook" and not event.missed
        await phone.until(lambda: phone.messages)
        assert phone.messages[0]["type"] == "missed", "The terminal shows the question at once."

        phone.station.hook(True)
        await phone.until(lambda: phone.station.screens[-1][:2] == ("Mac audio", ""))
        assert phone.bridge.line == "on_hook"
        phone.station.on_audio(frame)
        phone.mac.on_audio(sound)
        phone.mac.on_audio(sound)
        assert phone.mac.sent == [frame]
        assert phone.station.sounds[0] == bytes(voice.LIVE_PREFILL_BYTES) + sound, "A buffer comes first."
        phone.dial("0")
        await asyncio.sleep(0.03)
        assert not phone.said and phone.station.tone == 0

        phone.station.hook(False)
        await asyncio.sleep(0.02)
        phone.mac.use(False)
        await phone.until(lambda: phone.station.line == RING)
        assert phone.bridge.ringing is event

    run(check, phone)


def test_another_application_ends_an_agent_call(monkeypatch):
    phone = make(monkeypatch)

    async def check():
        phone.bridge.add_event(phone.session, result())
        await phone.until(lambda: phone.station.line == RING)
        phone.station.hook(True)
        await phone.until(lambda: phone.bridge.line == "off_hook")
        phone.mac.use(True)
        await phone.until(lambda: phone.station.screens[-1][0] == "Mac audio")
        assert phone.bridge.line == "on_hook" and phone.call.frames is None
        phone.mac.use(False)
        await phone.dial_tone()
        assert phone.bridge.line == "off_hook" and phone.bridge.bound is None

    run(check, phone)


def test_a_ring_stops_and_comes_back(monkeypatch):
    phone = make(monkeypatch)

    async def check():
        event = phone.bridge.add_event(phone.session, result())
        await phone.until(lambda: phone.station.line == RING)
        phone.mac.use(True)
        await phone.until(lambda: phone.station.line == FEED)
        assert not event.missed
        phone.mac.use(False)
        await phone.until(lambda: phone.station.line == RING)

    run(check, phone)
