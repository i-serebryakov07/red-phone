# RedPhone architecture

The Bridge is one local process on the Mac. It connects the agents, the web application and the phone station.

```mermaid
flowchart LR
    TUI[Codex terminal] <--> AS[Shared Codex App Server]
    AS <-->|WebSocket on a Unix socket| Bridge[Bridge]
    Claude[Claude Code terminal or background session] <-->|Plugin hooks on a Unix socket| Bridge
    Bridge -->|claude --bg| Claude
    Bridge <-->|HTTP /api and WS /ws/phone| Web[Web application on the Mac or iPhone]
    Bridge <-->|WS /ws/terminals| Web
    Bridge <--> Speech[Local speech models]
    Bridge <--> DB[(SQLite)]
    Bridge <-->|USB serial or BLE| Station[Phone station and phone]
```

| Module | Responsibility |
| --- | --- |
| [`calls.py`](../software/src/redphone/calls.py) | The line, the sessions and the events |
| [`server.py`](../software/src/redphone/server.py) | The application, the access check and the WebSockets |
| [`api.py`](../software/src/redphone/api.py) | The HTTP routes |
| [`access.py`](../software/src/redphone/access.py) | Allowed hosts, pairing codes and device tokens |
| [`store.py`](../software/src/redphone/store.py) | The SQLite file with the history, the settings and the devices |
| [`codex.py`](../software/src/redphone/codex.py) | The client of the shared Codex App Server |
| [`claude.py`](../software/src/redphone/claude.py), [`claude-plugin/`](../software/claude-plugin/) | The hooks of Claude Code and the background sessions |
| [`agent_calls.py`](../software/src/redphone/agent_calls.py), [`skill/`](../software/skill/call-user/) | The calls that an agent starts itself |
| [`skill.py`](../software/src/redphone/skill.py) | The switch of this skill |
| [`terminals.py`](../software/src/redphone/terminals.py) | The browser terminals |
| [`operator.py`](../software/src/redphone/operator.py) | The operator, its rules, and the project summaries |
| [`sound.py`](../software/src/redphone/sound.py), [`music.py`](../software/src/redphone/music.py) | Tones, the telephone filter, the recorder, and the waiting music |
| [`speech.py`](../software/src/redphone/speech.py), [`models.py`](../software/src/redphone/models.py) | Local speech |
| [`phrases.py`](../software/src/redphone/phrases.py) | The fixed texts in both languages and their prepared sound |
| [`debug.py`](../software/src/redphone/debug.py), [`debug_api.py`](../software/src/redphone/debug_api.py) | The log, the recordings and the routes of the debug mode |
| [`pace.py`](../software/src/redphone/pace.py) | Shorter pauses and a faster tempo of the voice |
| [`demo.py`](../software/src/redphone/demo.py) | The demo agents and the stories |
| [`station.py`](../software/src/redphone/station.py), [`voice.py`](../software/src/redphone/voice.py) | The serial link and the conversation on the phone |
| [`mac_audio.py`](../software/src/redphone/mac_audio.py), [`mac-audio/`](../software/mac-audio/) | The phone as an audio device of the Mac |
| [`web/`](../software/web/) | The web application in React and TypeScript |

**Codex.** The Bridge is a second client of the shared App Server. It looks for new threads each 3 s and subscribes to them. It ignores temporary threads and subagents.

- With `default_mode_request_user_input`, a question is an `agentMessage` item with `questions`. The Bridge sends the answer with `turn/steer` and `expectedTurnId`.
- `turn/completed` ends a round. The last agent message becomes the result. `turn/start` sends a new task.
- The Bridge keeps a thread loaded, so the App Server does not report a closed terminal. After 10 minutes without work, the Bridge leaves the thread. The App Server closes the thread after 60 s without a client. If the thread stays loaded or starts to work, the Bridge returns.
- The Bridge does not leave a thread that the phone started. The field `threadSource` marks these threads.

**Claude Code.** The plugin runs one short script for each hook. The script sends the hook to the Bridge on a Unix socket. It handles only sessions of the CLI, not of other hosts.

- `PreToolUse` for `AskUserQuestion` waits for the phone answer and returns `updatedInput.answers`. A silent session, a missed call or a hangup returns the form to the terminal at once.
- `Stop` sends `last_assistant_message` as the result. `UserPromptSubmit` marks the session as working. `Interrupt` marks it as idle.
- One background hook with `asyncRewake` waits for a phone task in each session. It confirms the task to the Bridge and exits with code 2. Claude Code then wakes the session.
- After a restart of the Bridge, this hook connects again. The Bridge then reads the state from `claude agents --json`.
- The Bridge checks the process of each session. A stopped background session stays on the phone for 24 hours. A new task continues it with `claude --resume <session> --bg`.

**Agent calls.** An agent runs the script of the skill `call-user` and waits. The Bridge opens a short session with one question and returns the answer to the script. The script finds out in at most 3 s if the phone cannot ring.
If the phone already follows the session of this agent and its bell is on, the question comes to that line.

**Permissions** use the same connections. The phone can allow or deny one action. It never gives a lasting permission.

- Codex sends an approval request to both clients. The first `accept` or `decline` applies. The terminal then closes its form.
- Claude shows its dialog and runs the `PermissionRequest` hook at the same time. The first decision applies.
- After a denial in the terminal, Claude stops the hook. After an approval there, `PostToolUse` removes the request from the phone. The request thus stays until the command ends.
- A request that needs more than yes or no stays in the terminal. Examples are a Claude plan, Codex network access and a Codex permission profile.

**Ring selection.** Each session has a bell. It is off for sessions from a terminal and on for agents from the phone or the browser. The database keeps the choice for each session. A silent session shows its events only on the screen.

**New agents.** A phone number, the operator and a web button use the same function. Codex starts with `thread/start` and `turn/start`. Claude starts with `claude --bg`.
The project gives the model and the effort. They apply only to its default agent.

**Operator.** The operator is not a session on the phone. With Codex it is a temporary thread in the shared App Server. With Claude it is one `claude -p` process for each question.
The Bridge gives it the projects, their summaries and the open sessions as text. The operator only returns a decision. The Bridge starts the agent.

- **Codex:** `environments: []` removes the shell and the files. The Bridge turns off each MCP server by name and stops the call if a tool stays available.
- **Claude:** `--safe-mode` and `--strict-mcp-config` remove the user settings and the MCP servers. `--tools WebSearch` leaves only the web search.
- **Summary:** This job can read files. It starts in the project folder. The read-only sandbox of Codex prevents changes, but it does not limit reads to this folder. Only the instruction does.

**Speech.** A model gives the sound in blocks, and the phone plays the first block at once. The browser waits for the complete WAV file. One worker thread runs all models. A key or a hangup stops the synthesis at the next block.

**Prepared phrases.** A message is a list of parts. A fixed part has a WAV file for the model, its options and the voice. The first fixed parts start at once, and the model makes the free text during this time. The files are in the folder `voice` next to the database. A result that is too long for its text gets up to three more tries, because Qwen sometimes adds sounds.

**Debug mode.** Only `--debug` adds its routes, its page and its files. Without it, the log functions do nothing. The log never contains pairing codes, tokens or cookies. `VirtualStation` replaces the station link, so the browser uses the same conversation code as the phone.

**Bridge** keeps sessions, events, and the line in memory. See the [protocol](protocol.md). It writes questions, results, answers and tasks to the history. It stores recordings only in the debug mode.

**Web application** shows the line, the sessions and the events. It also has the history, the station state and the settings. FastAPI serves the built files, so one process runs.

**Browser terminals** belong to the Bridge. A terminal runs `claude attach` or `codex resume` for a session that also works without it. A start without a task runs `claude` or `codex` in the terminal. That agent stops with the Bridge.

**Phone station** is optional. `redphone serve --station` connects it. [`station.py`](../software/src/redphone/station.py) runs the [link](protocol.md#station-protocol) in a separate process. It uses the USB cable, or Bluetooth through [`ble.py`](../software/src/redphone/ble.py) if there is no cable. [`voice.py`](../software/src/redphone/voice.py) runs the conversation and uses the same line as the web application. The [firmware](../hardware/firmware/station/) controls the line voltage, the ring, the audio and the DTMF decoder.

**Mac audio.** Two BlackHole drivers with RedPhone names give a microphone and a speaker to other applications. Each driver also has a hidden device for the Bridge. Two drivers prevent a loop from the speaker to the microphone.
A small C program opens the hidden devices and exchanges 20 ms frames with the Bridge. It converts the sample rate, because a change of the device rate interrupts the application. It reports if an application uses the visible microphone. The Bridge does not open the visible devices, so its own use does not count.

## Access boundaries

A paired device can start agents and allow actions. It thus has the same power as a person at the Mac.

- The Bridge listens on `127.0.0.1`. The option `--tailscale` adds the Tailscale address. It never listens on the local Wi-Fi address.
- The server accepts a fixed list of hosts. It requires the page `Origin` for each change and each browser WebSocket.
- The hook socket of Claude is a file that only the owner can use.
- A connection from `127.0.0.1` needs no code. The Bridge trusts local processes on the Mac.
- Another device needs a pairing code from the Mac. Its token is in an `HttpOnly` cookie. The database contains only the hash.
- Only the Mac can make codes, remove devices and change the projects folder.
- The Tailscale address uses HTTP. WireGuard encrypts the traffic. Safari gives no microphone to such a page.
- The page policy blocks content from other servers. The application shows agent text without HTML and images.
- The database is in `~/Library/Application Support/RedPhone/`. Only the owner can read it.
