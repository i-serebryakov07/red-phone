"""Agents inside the Bridge, for checks and demonstrations without a real CLI. Only the debug mode shows them.

A story is a coroutine. It talks to a Scene. A Rehearsal runs the same coroutine without a phone and collects
its lines, so the video mode can prepare all speech before the start.
"""

import asyncio
from itertools import count

from .calls import Approval, Bridge, Event, EventIn, Hello, Question, Session, spoken_text
from .phrases import Fixed

WORK_SECONDS = 2

SINGLE = {
    "en": {
        "question": Question(text="The checkout tests fail on Safari. What should I do?",
                             options=["Fix them now", "Skip them today"]),
        "name": Question(text="What should the branch be called?"),
        "command": "git push origin checkout-fix", "reason": "Publish the branch for the review.",
        "result": "All 214 tests passed. The branch is ready for the review.",
        "done": "Done: {}", "allowed": "The branch is on the server.", "denied": "I did not push the branch.",
    },
    "ru": {
        "question": Question(text="Тесты оформления заказа падают в Safari. Что делать?",
                             options=["Чинить сейчас", "Пропустить сегодня"]),
        "name": Question(text="Как назвать ветку?"),
        "command": "git push origin checkout-fix", "reason": "Опубликовать ветку для ревью.",
        "result": "Все двести четырнадцать тестов прошли. Ветка готова к ревью.",
        "done": "Готово: {}", "allowed": "Ветка на сервере.", "denied": "Ветку не отправляю.",
    },
}


class DemoAgent:
    """One agent with single events."""

    def __init__(self, bridge: Bridge):
        self.bridge = bridge
        self.session: Session | None = None
        self.ids = count(1)
        self.text = SINGLE["en"]

    async def send(self, message):
        if message["type"] == "missed":
            return {"ok": True}
        self.bridge.set_state(self.session, "working")
        text = {"task": lambda: self.text["done"].format(message["text"]),
                "answer": lambda: self.text["done"].format("; ".join(message["answers"])),
                "decision": lambda: self.text["allowed" if message["allow"] else "denied"],
                }[message["type"]]()
        asyncio.get_running_loop().call_later(WORK_SECONDS, self.finish, text)
        return {"ok": True}

    def finish(self, text):
        if self.session is not None and self.session.id in self.bridge.sessions:
            self.result(text)

    def ensure(self):
        if self.session is None or self.session.id not in self.bridge.sessions:
            self.session = self.bridge.open_session(Hello(agent="demo", project="RedPhone"), self.send)
            self.bridge.set_state(self.session, "working")
        return self.session

    def run(self, action, language):
        self.text = SINGLE[language]
        getattr(self, action)()

    def add(self, kind, **content):
        self.bridge.add_event(self.ensure(), EventIn(event_id=f"{kind}-{next(self.ids)}", kind=kind, **content))

    def question(self):
        self.add("question", questions=[self.text["question"]])

    def questions(self):
        self.add("question", questions=[self.text["question"], self.text["name"]])

    def approval(self):
        self.add("approval", approval=Approval(title="Run a command", subject=self.text["command"],
                                               reason=self.text["reason"]))

    def result(self, text=None):
        self.bridge.set_state(self.ensure(), "idle")
        self.add("result", text=text or self.text["result"])

    def resolve(self):
        """Act as if the user answered in the terminal."""
        for event in self.bridge.pending(self.ensure()):
            if event.kind != "result":
                self.bridge.resolve(self.session, event.source_id)
                return

    def close(self):
        if self.session is not None:
            self.bridge.close_session(self.session)
            self.session = None


# Stories

class Actor:
    """An agent of a story."""

    def __init__(self, scene, agent, project):
        self.scene = scene
        self.replies = asyncio.Queue()
        self.ids = count(1)
        self.session = scene.bridge.open_session(Hello(agent=agent, project=project), self.send)
        scene.bridge.set_state(self.session, "working")

    async def send(self, message):
        if message["type"] != "missed":
            self.scene.bridge.set_state(self.session, "working")
            self.replies.put_nowait(message)
        return {"ok": True}

    def add(self, **content):
        self.scene.bridge.add_event(self.session, EventIn(event_id=f"story-{next(self.ids)}", **content))

    async def ask(self, text, *options):
        """Return the answer. The video mode always continues with the first option."""
        self.add(kind="question", questions=[Question(text=text, options=list(options))])
        answer = (await self.replies.get())["answers"][0]
        return options[0] if self.scene.video else answer

    async def permit(self, command, reason):
        self.add(kind="approval", approval=Approval(title="Run a command", subject=command, reason=reason))
        allowed = (await self.replies.get())["allow"]
        return self.scene.video or allowed

    def tell(self, text):
        self.scene.bridge.set_state(self.session, "idle")
        self.add(kind="result", text=text)

    async def task(self, example):
        """Return the next task of the user."""
        text = (await self.replies.get())["text"]
        return example if self.scene.video else text


class Scene:
    def __init__(self, bridge, language, video, on_step):
        self.bridge = bridge
        self.language = language
        self.video = video
        self.on_step = on_step
        self.actors = []

    def text(self, english, russian):
        return russian if self.language == "ru" else english

    def actor(self, agent, project):
        self.actors.append(Actor(self, agent, project))
        return self.actors[-1]

    def step(self, number):
        self.on_step(number)

    async def work(self, seconds=WORK_SECONDS):
        await asyncio.sleep(seconds)

    async def on_the_line(self, actor):
        """Wait until the user talks with this agent."""
        while self.bridge.bound is not actor.session:
            await self.bridge.changed.wait()

    async def end(self):
        """Wait until the user hangs up after the last message."""
        while self.bridge.events and any(event.session in [a.session for a in self.actors]
                                         for event in self.bridge.events.values()) or self.bridge.line == "off_hook":
            await self.bridge.changed.wait()

    def close(self):
        for actor in self.actors:
            if actor.session.id in self.bridge.sessions:
                self.bridge.close_session(actor.session)


class Rehearsal(Scene):
    """Collects the lines of a story in the video mode."""

    def __init__(self, language):
        super().__init__(None, language, True, lambda number: None)
        self.lines = []

    def actor(self, agent, project):
        return Reader(self, agent, project)

    async def work(self, seconds=0):
        pass

    async def on_the_line(self, actor):
        pass

    async def end(self):
        pass


class Reader:
    def __init__(self, scene, agent, project):
        self.scene = scene
        self.session = Session("", agent, project, project, None)

    def read(self, **content):
        event = EventIn(event_id="line", **content)
        event = Event("", self.session, "", event.kind, event.questions, event.text, 0, event.approval)
        self.scene.lines += [part for part in spoken_text(event, self.scene.language) if not isinstance(part, Fixed)]

    async def ask(self, text, *options):
        self.read(kind="question", questions=[Question(text=text, options=list(options))])
        return options[0]

    async def permit(self, command, reason):
        self.read(kind="approval", approval=Approval(title="Run a command", subject=command, reason=reason))
        return True

    def tell(self, text):
        self.read(kind="result", text=text)

    async def task(self, example):
        return example


async def release(scene):
    text = scene.text
    claude = scene.actor("claude", "storefront")
    await scene.work(3)
    scene.step(0)
    staging, production = text("Staging", "Стейджинг"), text("Production", "Прод")
    target = await claude.ask(text("Version 2.4 is ready. Where should I deploy it?",
                                   "Версия два четыре готова. Куда её выкатить?"), staging, production)
    await scene.work()
    scene.step(1)
    where = "production" if target == production else "staging"
    allowed = await claude.permit(f"deploy {where}", text("Start the deployment.", "Начать выкладку."))
    await scene.work(4)
    scene.step(2)
    if not allowed:
        claude.tell(text("I did not deploy anything. The version waits for you. What is next?",
                         "Ничего не выкатил. Версия ждёт вас. Что дальше?"))
    elif where == "production":
        claude.tell(text("Version 2.4 is in production. There are no errors. What is next?",
                         "Версия два четыре в проде. Ошибок нет. Что дальше?"))
    else:
        claude.tell(text("Version 2.4 is on staging, and all checks passed. What is next?",
                         "Версия два четыре на стейджинге, все проверки прошли. Что дальше?"))
    scene.step(3)
    task = await claude.task(text("Write the release notes", "Напиши список изменений"))
    await scene.work(4)
    scene.step(4)
    claude.tell(text(f"Done. Your task was: {task}. The team can see the result.",
                     f"Готово. Задача была такая: {task}. Команда уже видит результат."))
    await scene.end()


async def night(scene):
    text = scene.text
    codex = scene.actor("codex", "payments")
    await scene.work(3)
    scene.step(0)
    back, search = text("Roll back", "Откатить"), text("Find the cause", "Искать причину")
    question = asyncio.ensure_future(codex.ask(
        text("One payment of twenty fails since the last release. Should I roll it back?",
             "После релиза не проходит каждый двадцатый платёж. Откатить релиз?"), back, search))
    try:
        await scene.on_the_line(codex)
        await scene.work()
        scene.step(1)
        claude = scene.actor("claude", "catalog")
        claude.tell(text("The new catalog page is ready for the review.", "Новая страница каталога готова к ревью."))
        answer = await question
    finally:
        question.cancel()
    await scene.work()
    scene.step(2)
    if answer == back:
        allowed = await codex.permit("rollback payments", text("Restore the last version.", "Вернуть прошлую версию."))
        await scene.work(4)
        codex.tell(text("The rollback is complete. All payments pass again.",
                        "Откат выполнен. Все платежи снова проходят.") if allowed else
                   text("I did not change anything. Payments still fail.", "Ничего не менял. Платежи всё ещё падают."))
    else:
        await scene.work(3)
        codex.tell(text("I found the cause: the bank answers too slowly, and we wait only two seconds.",
                        "Причина найдена: банк отвечает медленно, а мы ждём только две секунды."))
    scene.step(3)
    await scene.end()


STORIES = {
    "release": {
        "run": release,
        "title": {"en": "Release", "ru": "Релиз"},
        "description": {"en": "Claude finishes a version and needs you to deploy it.",
                        "ru": "Claude закончил версию и выкатывает её вместе с вами."},
        "steps": {"en": ["Select where to deploy", "Allow the command with key 9, or deny it with 0", "Listen to the result",
                         "Say the next task", "Listen to the second result"],
                  "ru": ["Выберите, куда выкатить", "Разрешите команду клавишей 9 или запретите клавишей 0",
                         "Послушайте результат", "Скажите следующую задачу", "Послушайте второй результат"]},
    },
    "night": {
        "run": night,
        "title": {"en": "Failure at night", "ru": "Ночной сбой"},
        "description": {"en": "Codex reports failed payments. A second agent calls during the call.",
                        "ru": "Codex сообщает о сбое платежей. Во время разговора звонит второй агент."},
        "steps": {"en": ["Pick up and listen", "Hear the signal of the second call, then answer",
                         "Allow the rollback, or wait for the cause", "Press # for the next call"],
                  "ru": ["Снимите трубку и слушайте", "Услышьте сигнал второго звонка и ответьте",
                         "Разрешите откат или дождитесь причины", "Нажмите #, чтобы принять второй звонок"]},
    },
}


async def lines(name, language):
    """Return the lines that the video mode needs."""
    rehearsal = Rehearsal(language)
    await STORIES[name]["run"](rehearsal)
    return list(dict.fromkeys(rehearsal.lines))


class Theater:
    """Runs one story at a time."""

    def __init__(self, bridge, speech):
        self.bridge = bridge
        self.speech = speech  # A SpeechWorker
        self.task = None
        self.state = None  # It goes to the browser.

    def public(self):
        return self.state

    def start(self, name, language, video):
        self.stop()
        self.state = {"story": name, "language": language, "video": video, "step": -1, "preparing": video, "error": ""}
        self.task = asyncio.create_task(self.play(name, language, video, self.state))
        self.bridge.publish()

    def stop(self):
        if self.task is not None:
            self.task.cancel()
        self.task = self.state = None
        self.bridge.publish()

    async def play(self, name, language, video, state):
        def show(number):
            state["step"] = number
            self.bridge.publish()

        scene = Scene(self.bridge, language, video, show)
        try:
            if video:
                await self.speech.prepare_lines(await lines(name, language))
                state["preparing"] = False
                self.bridge.publish()
            await STORIES[name]["run"](scene)
        except Exception as exc:
            state["error"] = str(exc) or type(exc).__name__
        finally:
            scene.close()
            if self.state is state and not state["error"]:
                self.state = None
            self.bridge.publish()
