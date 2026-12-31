"""The conversation on the physical phone. It uses the same line as the virtual phone."""

import asyncio
from collections import deque
from contextlib import suppress
import logging
import re
from time import monotonic

from . import debug, music, phrases
from .calls import Bridge, CallConflict, Event, InvalidAnswer, LaunchError, reads_complete_action
from .phrases import AGENTS
from .sound import PhoneFilter, Recorder, speech_level, to_wav, tone
from .speech import Phrase, SpeechError
from .station import DIAL_TONE, FEED, FRAME_BYTES, LOW_SAMPLES, NO_TONE, RATE, RING, Station
from .store import OperatorChoice, Project

RING_TEST_SECONDS = 4
LIVE_PREFILL_BYTES = 8 * FRAME_BYTES  # 160 ms against gaps in the sound of another application
LIVE_LIMIT_SAMPLES = 20 * FRAME_BYTES // 2  # 400 ms. Then the clock of the Mac is faster.
LIVE_FIX_SECONDS = 0.6  # The status needs time to show a correction.
DIAL_SECONDS = 3  # The number is complete after this pause.
TONE_GAP_SECONDS = 0.3  # The station must see a pause before it starts the dial tone again.
ECHO_SECONDS = 0.15  # Ignore the end of our own sound.
MUSIC_DELAY_SECONDS = 1  # A short wait has no music.

NUMBERS = [
    ("1", "one", "first", "один", "первый", "первое", "первая"),
    ("2", "two", "second", "два", "второй", "второе", "вторая"),
    ("3", "three", "third", "три", "третий", "третье", "третья"),
    ("4", "four", "fourth", "четыре", "четвертый", "четвертое", "четвертая"),
    ("5", "five", "fifth", "пять", "пятый", "пятое", "пятая"),
    ("6", "six", "sixth", "шесть", "шестой", "шестое", "шестая"),
    ("7", "seven", "seventh", "семь", "седьмой", "седьмое", "седьмая"),
    ("8", "eight", "eighth", "восемь", "восьмой", "восьмое", "восьмая"),
]
FAILED = {
    "offline": "The session does not listen to the phone. Continue at the computer.",
    "busy": "The agent is still working.",
    "stale": "This question is no longer open.",
    "unknown": "The delivery status is unknown. Check the terminal.",
}


SPEAK_NOW = tone(880, 0.15)
SENT = tone(660, 0.07) + tone(990, 0.1)
WAITING = tone(330, 0.3, 0.06)
OTHER_CALL = tone(880, 0.08) + bytes(RATE // 8) + tone(880, 0.08)
ERROR = tone(300, 0.2) + bytes(RATE // 5) + tone(300, 0.2)


KINDS = {"question": "question", "approval": "permission", "result": "result"}


def match_option(text, options):
    """Return the option that the user named, or the text."""
    def plain(value):
        return re.sub(r"[^\w\s]", "", value.lower().replace("ё", "е")).strip()

    said = plain(text)
    for option in options:
        if said == plain(option):
            return option
    said = re.sub(r"^(option|number|вариант|номер)\s+", "", said)
    for option, names in zip(options, NUMBERS):
        if said in names:
            return option
    return text


class PhoneCall:
    """Connect the station to the Bridge.

    One step runs at a time: a message, a wait, or a question. A change of the line cancels the step.
    """

    def __init__(self, bridge: Bridge, station: Station, speech, settings, start_agent=None, operator=None, mac=None):
        self.bridge = bridge
        self.station = station
        self.speech = speech  # A SpeechWorker
        self.settings = settings  # Returns the current settings
        self.start_agent = start_agent  # async agent, folder, task, model, effort -> session
        self.operator = operator  # () -> an OperatorCall
        self.music_at = 0  # The next byte of the waiting music
        self.title = ""  # The first row of the display
        self.handset_up = False
        self.tone = NO_TONE  # The station plays it.
        self.mac = mac  # A MacAudio
        self.live_fixed_at = 0.0
        if mac is not None:
            mac.on_change = self.mac_changed
            mac.on_audio = self.add_mac_frame
        self.changed = asyncio.Event()
        self.keys: asyncio.Queue[str] = asyncio.Queue()
        self.frames: asyncio.Queue[bytes] | None = None
        self.notices = deque()
        self.deliveries = set()
        self.heard = None  # The event that the user heard to the end
        self.others = 0
        self.recorder: Recorder | None = None
        self.level = 0.0  # The loudest frame since the last look of the debug page
        self.ring_test_until = 0.0
        station.on_change = self.station_changed
        station.on_key = self.keys.put_nowait
        station.on_audio = self.add_frame

    def station_changed(self):
        self.changed.set()
        self.bridge.publish()  # The web application shows the station.

    def test_ring(self):
        if self.station.status is None or self.handset_up or self.bridge.line != "on_hook":
            raise CallConflict("Connect the station and put the handset down first.")
        self.ring_test_until = monotonic() + RING_TEST_SECONDS
        self.changed.set()
        asyncio.get_running_loop().call_later(RING_TEST_SECONDS + 0.05, self.changed.set)

    def test_sound(self):
        if not self.handset_up or self.bridge.line != "off_hook":
            raise CallConflict("Pick up the handset of the phone first.")
        self.notices.append("This is a sound test. One, two, three.")
        self.changed.set()

    def mac_changed(self):
        """Another application opened or closed the microphone of the phone."""
        if self.mac.active:
            debug.end_call()
            debug.paused = True  # Other people speak there.
        else:
            debug.paused = False
            if self.handset_up:
                debug.begin_call()
        self.notices.clear()
        self.clear_keys()
        self.station.stop()
        self.live_fixed_at = 0.0
        self.bridge.set_external(self.mac.active, self.handset_up)
        self.changed.set()

    def add_mac_frame(self, frame):
        """Play the sound of the other application in the handset."""
        status = self.station.status
        if not self.bridge.external or not self.handset_up or status is None:
            return
        now = monotonic()
        if now - self.live_fixed_at > LIVE_FIX_SECONDS:
            if not self.live_fixed_at or status.play_level < LOW_SAMPLES:
                frame = bytes(LIVE_PREFILL_BYTES) + frame
                self.live_fixed_at = now
            elif status.play_level > LIVE_LIMIT_SAMPLES:
                self.live_fixed_at = now - LIVE_FIX_SECONDS + 0.1
                return
        self.station.play(frame)

    def add_frame(self, frame):
        if self.bridge.external:
            if self.handset_up:
                self.mac.send(frame)
            return
        if debug.run is not None:
            debug.line_in(frame)
            self.level = max(self.level, float(speech_level(frame)))
        if self.frames is not None:
            self.frames.put_nowait(frame)

    # Line

    async def run(self):
        self.station.start()
        step, goal = None, None
        try:
            while True:
                self.changed.clear()
                bridge_changed = self.bridge.changed
                self.update_line()
                wanted = self.goal()
                if wanted != goal or (step is not None and step.done()):
                    if step is not None:
                        step.cancel()
                        await asyncio.gather(step, return_exceptions=True)
                        self.station.stop()
                        # The step can change the state before it ends.
                        wanted = self.goal()
                    goal = wanted
                    step = asyncio.create_task(self.step(goal)) if goal else None
                waits = [asyncio.create_task(bridge_changed.wait()), asyncio.create_task(self.changed.wait())]
                try:
                    await asyncio.wait([*waits, *([step] if step else [])], return_when=asyncio.FIRST_COMPLETED)
                finally:
                    for wait in waits:
                        wait.cancel()
        finally:
            if step is not None:
                step.cancel()
                await asyncio.gather(step, return_exceptions=True)
            await self.station.close()

    def update_line(self):
        status = self.station.status
        up = bool(status and status.handset_up)
        external = self.bridge.external
        if up != self.handset_up:
            self.handset_up = up
            if up and not external:
                debug.begin_call()
            debug.log("phone", "handset up" if up else "handset down")
            if not up:
                debug.end_call()
            self.heard = None
            self.live_fixed_at = 0.0
            self.ring_test_until = 0.0
            if not up:
                self.notices.clear()  # A later notice waits for the next pickup.
            self.station.stop()
            self.clear_keys()
            with suppress(CallConflict):  # The virtual phone can use the line at the same time.
                self.bridge.pickup() if up else self.bridge.hangup()
        if external:
            self.station.show("Mac audio", "" if up else "Lift the handset")
        elif not up:
            ringing = self.bridge.ringing
            if ringing:
                agent = ringing.session.agent
                self.station.show(f"{AGENTS.get(agent, agent)} {KINDS[ringing.kind]}", self.project_name(ringing.session))
            else:
                self.station.show()
        ring = self.bridge.line == "ringing" or monotonic() < self.ring_test_until
        self.station.request(RING if ring and not up else FEED, up, NO_TONE if external else self.tone)

    def goal(self):
        """Describe the step that the line needs now."""
        if not self.handset_up or self.bridge.line != "off_hook":
            return None
        if self.notices:
            return ("notice", self.notices[0])
        if self.deliveries:
            return ("wait",)
        session, event = self.bridge.bound, self.bridge.current()
        if event is not None:
            return ("event", event.id)
        if session is None:
            return ("nobody",)
        return ("task", session.id) if session.state == "idle" else ("wait", session.id)

    def project_name(self, session):
        """Return the name that the user gave to the project."""
        return self.settings().project_name(session.agent, session.project) or session.project

    def show(self, hint, title=None):
        """Show the keys of the current step."""
        self.title = self.title if title is None else title
        self.station.show(self.title, hint)

    def fixed(self, text):
        """Return a fixed text in the language of the phone."""
        return phrases.fixed(text, self.settings().phone_language)

    def digits(self, number):
        return phrases.digits(number, self.settings().phone_language)

    async def step(self, goal):
        debug.log("software", "step", step=goal[0], detail=goal[1:])
        session = self.bridge.bound
        self.title = self.project_name(session) if session else "RedPhone"
        self.station.show(self.title)
        try:
            if goal[0] == "notice":
                await self.say(self.fixed(goal[1]))
                self.notices.popleft()
            elif goal[0] == "event":
                await self.handle_event(self.bridge.event(goal[1]))
            elif goal[0] == "task":
                await self.ask_task()
            elif goal[0] == "nobody":
                key = await self.dial_tone()
                if not self.common_key(key):
                    await self.dial(key)
            else:
                key = None
                while not (key and self.common_key(key)):
                    key = await self.hold()
        except SpeechError:
            debug.log("speech", "error signal")
            await self.play(ERROR)
            await asyncio.sleep(2)
        except CallConflict:
            pass  # The event closed. The next goal is different.
        except Exception:
            logging.getLogger(__name__).exception("Phone step failed: %s", goal[0])
            await asyncio.sleep(2)

    # Steps

    async def dial_tone(self):
        """Return the first key. The station stops the tone at this key."""
        await asyncio.sleep(TONE_GAP_SECONDS)
        if self.keys.empty():
            self.set_tone(DIAL_TONE)
        number = self.settings().operator.number
        self.show(f"{number}: operator" if number else "", "Dial a number")
        try:
            while True:
                await self.signal_others()
                with suppress(TimeoutError):
                    return await asyncio.wait_for(self.keys.get(), 3)
        finally:
            self.set_tone(NO_TONE)

    def set_tone(self, tone):
        self.tone = tone
        self.update_line()

    async def dial(self, key):
        """Call the operator or a project."""
        self.bridge.dialing = True
        connected = False
        try:
            digits = await self.collect_number(key)
            if not digits:
                return
            entry = self.settings().numbers().get(digits)
            if isinstance(entry, OperatorChoice):
                connected = await self.call_operator()
            elif entry is not None:
                self.show("", entry.name)
                connected = await self.call_project(entry, entry.agent)
            else:
                await self.say([self.fixed("Number"), *self.digits(digits), self.fixed("is not in use.")])
        finally:
            if not connected:
                self.bridge.stop_dialing()

    async def call_operator(self):
        """Talk with the operator. Return True if it connects the user to a project."""
        operator, answer = self.operator(), None
        try:
            self.show("", "Operator")
            message = self.speech.speak(self.fixed("Operator. What can I do for you?"))
            while True:
                key = await self.play(message)
                while key == "*":
                    key = await self.play(message)
                if answer:
                    answer.cancel()  # A key can stop it early.
                text = None if key == "#" else await self.hear("Speak   # end")
                if text is None:
                    return False
                reply = await self.hold_until(operator.ask(text), self.settings().operator.agent)
                if reply.action != "route":
                    message = answer = self.speech.speak(reply.say)
                    self.show("#end *again", "Operator")
                    continue
                project = self.settings().project(reply.project)
                if project is None:  # The user removed it a moment ago.
                    return False
                agent = reply.agent or project.agent
                self.show("", project.name)
                self.show("2 cancel")
                key = await self.say([phrases.name(AGENTS[agent]), phrases.name(project.name)], "2#")
                if key == "#":
                    return False
                if key is None and await self.call_project(project, agent, reply.task, reply.session):
                    return True
                self.show("", "Operator")
                message = self.speech.speak(self.fixed("Not sent. What should I do?"))
        except LaunchError as exc:
            self.show("", "Operator")
            await self.say(self.fixed(str(exc)))
            return False
        finally:
            if answer:
                answer.cancel()
            operator.close()

    async def call_project(self, project: Project, agent, task=None, choice="unknown"):
        """Connect the user to the open session or to a new one. Return False if a key ended this."""
        name = [phrases.name(AGENTS[agent]), phrases.name(project.name)]
        session = self.bridge.latest(agent, project.folder)
        if session is not None and choice == "unknown":
            self.show("1 last  2 new")
            key = await self.say([*name, self.fixed("Press 1 for the last session. Press 2 for a new one.")],
                                 "12#", early=True)
            while key not in ("1", "2", "#"):
                key = await self.keys.get()
            if key == "#":
                return False
            choice = "current" if key == "1" else "new"
            name = []
        if session is not None and choice == "current" and session.id in self.bridge.sessions:
            self.bridge.stop_dialing(session)
            if task is not None:
                await self.play(SENT)
                self.deliver(self.bridge.task(session.id, task))
            return True
        if task is None:
            await self.say([*name, self.fixed("Say the task.")])
            task = await self.ask(None)
        if task is None:
            return False
        await self.play(SENT)
        own = agent == project.agent  # The model belongs to the default agent.
        self.deliver(self.launch(agent, project.folder, task, project.model if own else "",
                                 project.effort if own else ""))
        return True

    async def collect_number(self, key):
        """Read digits until they are a known number or the user stops. Return None after another key."""
        digits = ""
        while key.isdigit():
            digits += key
            if digits in self.settings().numbers():
                return digits
            try:
                key = await asyncio.wait_for(self.keys.get(), DIAL_SECONDS)
            except TimeoutError:
                return digits
        return None

    async def launch(self, *arguments):
        session = None
        try:
            session = await self.start_agent(*arguments)
        finally:
            self.bridge.stop_dialing(session)
        return "delivered"

    async def handle_event(self, event: Event):
        if event.kind == "approval":
            self.show("0 deny  *again" if event.approval.decidable else "See the Mac", event.approval.title)
        elif len(event.questions) == 1:
            self.show(self.option_hint(event.questions[0]))
        else:
            self.show("*again  #next")
        if self.heard != event.id:
            while event.speech is None:
                await self.beep_until(self.bridge.changed.wait())
            try:
                # The user must hear the complete action, so key 9 does not stop it.
                key = await self.play(event.speech, "0*#" if event.kind == "approval" else None)
            except SpeechError:
                key = await self.play(ERROR)
            self.heard = event.id
            if key and self.common_key(key):
                return
            if key == "0" and event.kind == "approval":
                self.keys.put_nowait(key)
            if key and len(event.questions) == 1 and self.pick(event.questions[0], key):
                self.keys.put_nowait(key)
        if event.kind == "approval":
            await self.ask_permission(event)
            return
        if event.kind == "result":
            while event.session.state != "idle":
                await self.hold_until(self.bridge.changed.wait(), event.session.agent)
            await self.ask_task()
            return
        answers = []
        for index, question in enumerate(event.questions):
            if len(event.questions) > 1:
                options = " ".join(f"{n}. {option}." for n, option in enumerate(question.options, 1))
                await self.say([*self.digits(index + 1), f"{question.text} {options}"])
            answer = await self.ask(question)
            if answer is None:
                return
            answers.append(answer)
        await self.play(SENT)
        self.deliver(self.bridge.answer(event.id, answers))

    @staticmethod
    def option_hint(question):
        count = len(question.options)
        return f"1-{count} pick *again" if count > 1 else "Speak   *again"

    async def ask_permission(self, event: Event):
        if not event.approval.decidable:
            keys, prompt = "*#", None  # The message says to decide on screen.
            self.show("See the Mac")
        elif event.speech.complete and reads_complete_action(event):
            keys, prompt = "90*#", "Press 9 to allow. Press 0 to deny."
            self.show("9 allow  0 deny")
        else:
            keys, prompt = "0*#", "Press 0 to deny."
            self.show("0 deny")
        key = None
        if self.keys.empty() and prompt and event.speech.complete:
            key = await self.play(self.speech.speak(self.fixed(prompt)), keys)
        while key is None or key not in keys:
            key = await self.keys.get()
        if not self.common_key(key):
            self.deliver(self.bridge.decide(event.id, key == "9"))

    async def ask_task(self):
        session = self.bridge.bound
        text = await self.ask(None)
        if text is not None:
            await self.play(SENT)
            self.deliver(self.bridge.task(session.id, text))

    async def ask(self, question):
        """Get one answer. Return None if a key changed the step."""
        while True:
            self.show(self.option_hint(question) if question and question.options else "Speak   # next")
            key, text = await self.recognize()
            if key:
                option = question and self.pick(question, key)
                if option:
                    return option
                if self.common_key(key):
                    return None
                continue
            return match_option(text, question.options) if question else text

    async def hear(self, hint):
        """Get a sentence for the operator. Return None after key #."""
        while True:
            self.show(hint)
            key, text = await self.recognize()
            if text or key == "#":
                return text

    async def recognize(self):
        """Return a key, or the text of one utterance."""
        while True:
            key, recording = await self.listen()
            if key:
                return key, None
            text, _ = await self.beep_until(self.speech.transcribe(to_wav(recording)))
            if text:
                return None, text
            self.station.show(self.title, "Say it again")

    @staticmethod
    def pick(question, key):
        if key.isdigit() and 1 <= int(key) <= len(question.options):
            return question.options[int(key) - 1]
        return None

    def common_key(self, key):
        """* repeats the message. # goes to the next call."""
        if key == "*":
            self.heard = None
            return True
        if key == "#":
            self.bridge.skip()
            return True
        return False

    def deliver(self, delivery):
        """Send in a separate task. A new step must not cancel it."""
        async def run():
            try:
                status = await delivery
            except (CallConflict, InvalidAnswer, LaunchError) as exc:
                self.notices.append(str(exc))
            else:
                if status != "delivered":
                    self.notices.append(FAILED.get(status, f"Not sent. {status}."))

        def finish(task):
            self.deliveries.discard(task)
            self.changed.set()

        task = asyncio.create_task(run())
        self.deliveries.add(task)
        task.add_done_callback(finish)

    # Sound

    async def play(self, sound: bytes | Phrase, keys=None, until=lambda: False):
        """Play to the end, or until the condition is true.

        A key stops the sound and is returned. With `keys`, ignore the others.
        """
        feed = None
        if isinstance(sound, Phrase):
            await self.beep_until(sound.started())
            feed = asyncio.create_task(self.feed(sound))
        else:
            self.station.play(sound)
        try:
            while self.station.playing or (feed and not feed.done()):
                if until():
                    self.station.stop()
                    return None
                with suppress(TimeoutError):
                    key = await asyncio.wait_for(self.keys.get(), 0.05)
                    if keys is None or key in keys:
                        if feed:
                            feed.cancel()
                        self.station.stop()
                        return key
            if feed:
                feed.result()  # The model can fail in the middle.
            return None
        finally:
            if feed:
                feed.cancel()

    async def feed(self, phrase: Phrase):
        """Play each block when the model has made it."""
        phone, played = None, []
        try:
            async for samples in phrase.stream():
                phone = phone or PhoneFilter(phrase.rate)
                if sound := phone.add(samples):
                    if not played:
                        debug.log("phone", "voice starts", number=phrase.number)
                    played.append(sound)
                    self.station.play(sound)
            if phone:
                played.append(phone.finish())
                self.station.play(played[-1])
        finally:
            if debug.run is not None and played:
                name = f"said-{phrase.number:02}-line"
                debug.log("phone", "voice sent", number=phrase.number,
                          sound=debug.save(debug.place(), name, b"".join(played)))

    async def say(self, text, keys=None, early=False):
        """Say a text. With `early`, a key from before the sound counts, because the display shows the keys."""
        phrase = self.speech.speak(text)
        try:
            await self.beep_until(phrase.started())
            if not early:
                self.clear_keys()  # A key from before the message must not answer it.
            return await self.play(phrase, keys)
        finally:
            phrase.cancel()

    def clear_keys(self):
        while not self.keys.empty():
            self.keys.get_nowait()

    async def hold(self, agent=None):
        """Play one part of the waiting music, and show the agent. Return a key."""
        session = self.bridge.bound
        self.station.show(self.title, agent=agent or (session.agent if session else ""), waits=True)
        await self.signal_others()
        name = self.settings().hold_sound
        if name == "tone":
            key = await self.play(WAITING)
            with suppress(TimeoutError):
                key = key or await asyncio.wait_for(self.keys.get(), 3)
            return key
        sound = music.loop(name)
        start, began = self.music_at % len(sound), monotonic()
        try:
            key = await self.play(sound[start:], until=lambda: self.others_waiting() > self.others)
            with suppress(TimeoutError):  # A lost station ends each sound at once.
                key = key or await asyncio.wait_for(self.keys.get(), 0.05)
            return key
        finally:
            # The next wait continues here.
            self.music_at = start + 2 * int(RATE * (monotonic() - began))
            if self.music_at >= len(sound):
                self.music_at = 0

    async def hold_until(self, awaitable, agent):
        """Play the waiting music during the work of an agent."""
        async def play():
            await asyncio.sleep(MUSIC_DELAY_SECONDS)
            while True:
                await self.hold(agent)

        self.station.show(self.title, agent=agent, waits=True)
        work, sound = asyncio.ensure_future(awaitable), asyncio.create_task(play())
        try:
            await asyncio.wait([work, sound], return_when=asyncio.FIRST_COMPLETED)
            if sound.done():
                sound.result()
            return await work
        finally:
            work.cancel()
            sound.cancel()
            await asyncio.gather(sound, return_exceptions=True)
            self.station.stop()

    async def beep_until(self, awaitable):
        """Play the waiting tone during slow work."""
        work = asyncio.ensure_future(awaitable)
        try:
            while True:
                done, _ = await asyncio.wait([work], timeout=1.5)
                if done:
                    return work.result()
                self.station.play(WAITING)
        finally:
            work.cancel()

    def others_waiting(self):
        return self.bridge.snapshot()["others_waiting"]

    async def signal_others(self):
        """Play a signal if one more call waits."""
        others, before = self.others_waiting(), self.others
        self.others = others
        if others > before:
            await self.play(OTHER_CALL)

    async def listen(self):
        """Return a key, or a recording of one utterance."""
        key = await self.play(SPEAK_NOW)
        if key:
            return key, None
        await asyncio.sleep(ECHO_SECONDS)
        recorder = self.recorder = Recorder(self.settings().speech_threshold, self.settings().end_seconds)
        debug.log("phone", "listening")
        self.frames = asyncio.Queue()
        key = asyncio.create_task(self.keys.get())
        try:
            while True:
                frame = asyncio.create_task(self.frames.get())
                await asyncio.wait([key, frame], return_when=asyncio.FIRST_COMPLETED)
                if key.done():
                    frame.cancel()
                    return key.result(), None
                recording = recorder.add(frame.result())
                if recording:
                    return None, recording
        finally:
            key.cancel()
            self.frames = self.recorder = None
