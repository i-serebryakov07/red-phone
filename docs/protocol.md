# Bridge protocol

This page describes the Bridge protocol and the [station protocol](#station-protocol). See the [access boundaries](architecture.md#access-boundaries) for the network rules.

## Concepts

- A **session** is one Codex thread or one Claude Code session. Its label names the agent and the project. A number separates two sessions in one project.
- An **event** is a `question`, an `approval`, or a `result`. A question has one or more questions with optional options. An approval describes one action. A result has the last agent message of a round.
- The **line** is `on_hook`, `ringing`, or `off_hook`. An off-hook handset stays with one session until hangup or **Next call**.
- A session **rings** or is silent. The user selects this.

Session states are `starting`, `working`, and `idle`. The phone accepts a new task only in the `idle` state.

## Agent adapters

The [Codex client](../software/src/redphone/codex.py) and the [Claude hooks](../software/src/redphone/claude.py) run in the Bridge process. Both use the same functions of [`calls.py`](../software/src/redphone/calls.py).

| From the adapter | Meaning |
| --- | --- |
| `open_session`, `close_session` | A session appears or ends. The Bridge then removes its events. |
| `set_state` | The session is `working` or `idle`. |
| `add_event` | A new event. `event_id` is unique in the session. |
| `resolve` | The event is no longer open. For example, the user answered in the terminal. |

The Bridge sends one message at a time to `Session.send`. The adapter returns `ok` and an optional `reason`.

| Message | Fields | Meaning |
| --- | --- | --- |
| `answer` | `event_id`, `answers` | Answers in question order. |
| `decision` | `event_id`, `allow` | The decision for one approval. |
| `task` | `text` | The next task for an idle session. |
| `missed` | `event_id` | Nobody answered on the phone, or the session is silent. |

An approval has these fields:

| Field | Meaning |
| --- | --- |
| `title` | The type of the action, such as `Run a command` |
| `subject` | The command, the path, or the address. The phone reads it. |
| `detail` | More data for the screen, such as a diff |
| `reason` | The explanation of the agent |
| `decidable` | False if the user must decide in the terminal |

A rejection gives a reason: `busy`, `offline`, `stale`, or a message from the CLI. `offline` means that no Claude hook waits for a task. If no answer arrives in 20 seconds, the status is `unknown`. The Bridge never repeats a message with an unknown result.

### Claude hook socket

The plugin opens `~/Library/Application Support/RedPhone/claude.sock` for each hook. Each message is one line of JSON.

| Direction | Line |
| --- | --- |
| Hook to Bridge | `{"hook": <hook input>, "pid": 1, "job": "", "terminal": "", "wait": false}` |
| Bridge to hook | The hook output, or `{}` |
| Bridge to the hook with `wait` | `{"task": "…"}`, or `{}` if another hook waits or the session ended |
| Hook to Bridge | `ok` after a task |

`job` is the short ID of a background session. `terminal` is the ID of a browser terminal. The hook adds `again` after a lost connection.

### Agent call

The script of the skill [`call-user`](../software/skill/call-user/SKILL.md) uses the same socket. [`agent_calls.py`](../software/src/redphone/agent_calls.py) handles the call.

| Direction | Line |
| --- | --- |
| Script to Bridge | `{"call": {"text": "…", "options": [], "agent": "claude", "folder": "/…", "session": "…"}}` |
| Bridge to script | `{"status": "waiting"}` if the phone can ring |
| Bridge to script | The result |

| `status` | Meaning |
| --- | --- |
| `answered` | `answer` has the option or the text. |
| `missed` | Nobody picked up. This is also the result after 560 s without an answer. |
| `hung_up` | The user picked up and did not answer. |
| `unavailable` | The phone cannot ring now. `reason` tells why. |
| `invalid` | The text or the options break a limit. |
| `sandbox` | The script has no access to the socket. Only the script makes this status. |

If the script stops, the Bridge removes the question.

## Web application routes

The browser gets a state snapshot through `WS /ws/phone` on connect and after each change. Each change needs the page `Origin`. All routes except `/health`, `/api/me` and `/api/pair` need a browser on the Mac or a paired device.

| Route | Purpose |
| --- | --- |
| `GET /health` | Check Bridge availability. |
| `POST /api/line/pickup` | Pick up the handset. Without a ring, take the first waiting event. `session_id` calls one session, also during another call. |
| `POST /api/line/hangup` | Hang up. Heard results close. Open questions stay as missed calls. |
| `POST /api/line/skip` | Close the current result and move to the next session. |
| `POST /api/line/transcribe` | Get the text of a recording. Requires an off-hook handset. |
| `POST /api/events/{id}/answer` | Send `{"answers": [...]}`. Returns the delivery status. |
| `POST /api/events/{id}/decision` | Send `{"allow": true}` or `{"allow": false}`. Returns the delivery status. |
| `GET /api/events/{id}/audio` | Get WAV speech for the event. |
| `POST /api/sessions/{id}/task` | Send `{"text": "..."}` to the session on the line. Returns the delivery status. |
| `GET /api/projects` | List the projects and the project folders. `summary_state` is empty, `loading`, or an error. |
| `POST /api/projects`, `PUT /api/projects/{id}`, `DELETE /api/projects/{id}` | Add, change or remove a project. An empty summary of a new project starts the summary job. |
| `POST /api/projects/{id}/summary` | Write the summary again. |
| `GET /api/agents/models` | List the models and the efforts of each agent. |
| `PATCH /api/sessions/{id}` | Send `{"rings": true}` or `{"rings": false}`. |
| `POST /api/sessions/{id}/terminal` | Open the session in a browser terminal. |
| `POST /api/agents` | Start an agent with `agent`, `project` and `task`. `project` is a folder. `model` and `effort` are optional. The agent works without a terminal. |
| `GET /api/skill`, `PUT /api/skill` | Read or change the skill `call-user` with `{"on": true}`. |
| `POST /api/terminals` | Start `agent` in `project` in a browser terminal. |
| `DELETE /api/terminals/{id}` | Close the terminal. An agent without another process stops. |
| `GET /api/history` | Read 40 entries. The filters are `search`, `missed` and `before`. |
| `DELETE /api/history`, `DELETE /api/history/{id}` | Delete all entries or one entry. |
| `GET /api/settings`, `PATCH /api/settings` | Read or change the settings. |
| `GET /api/speech/models`, `POST /api/speech/models/{kind}/{id}` | List the speech models with their state, or download one. `kind` is `tts` or `stt`. |
| `POST /api/speech` | Get WAV speech for a text. |
| `GET /api/speech/phrases` | List the prepared phrases with their state. |
| `GET /api/speech/phrases/{id}`, `POST /api/speech/phrases/{id}` | Get the sound of one phrase, or make it again. |
| `GET /api/hold` | Get the waiting sound as a WAV loop. `name` selects another one. |
| `GET /api/station` | Read the last station status. |
| `POST /api/station/ring`, `POST /api/station/sound` | Test the ring or the handset sound. |
| `GET /api/me` | Check if this browser is on the Mac and if it has access. |
| `POST /api/pairing-code`, `POST /api/pair` | Make a code on the Mac. Use it on another device. |
| `GET /api/devices`, `DELETE /api/devices/{id}` | List or remove paired devices. |

`WS /ws/terminals/{id}` carries one browser terminal. The Bridge sends the output as binary messages. The first message repeats the last 512 KB. The browser sends JSON:

```json
{"type": "input", "data": "text"}
{"type": "resize", "columns": 100, "rows": 30}
```

With `--debug`, the Bridge also has these routes:

| Route | Purpose |
| --- | --- |
| `GET /api/debug/runs`, `GET /api/debug/runs/{run}` | List the runs, or read the events of one run. |
| `DELETE /api/debug/runs/{run}` | Delete the files of one run. |
| `GET /api/debug/runs/{run}/{call}/{file}` | Get one recording. |
| `GET /api/demo` | List the stories. |
| `POST /api/demo/story/{name}`, `DELETE /api/demo/story` | Start a story with `language` and `video`, or stop it. |
| `POST /api/demo/{action}` | Drive a demo session: `question`, `questions`, `approval`, `result`, `resolve`, `close`. |
| `WS /ws/debug` | Get the microphone level and the recorder state 10 times each second. |
| `WS /ws/debug/handset` | Use the virtual handset. Text messages carry the hook and the keys. Binary messages carry 20 ms of 16 kHz sound. |

Delivery statuses are `delivered`, `busy`, `offline`, `stale`, `unknown`, or a rejection reason. An action that does not match the line state returns HTTP 409. An invalid answer returns HTTP 422.

## Line rules

1. A new event of a ringing session rings when the handset is on the hook. An event of a silent session only appears on the screen. A ring stops after the ring time and marks the session events as missed. The default is 30 seconds.
2. An event of the session on the line appears without a ring. An event of another session waits. The phone plays a short signal.
3. Questions and approvals come before results. Each event rings at most one time.
4. After hangup, the oldest event that did not ring rings next.
5. The Bridge synthesizes speech when an event starts to ring or first appears on an off-hook line.
6. With do not disturb, an event does not ring. It is a missed call at once.
7. A pickup and **Next call** ignore silent sessions. Without another call, **Next call** leaves the session.
8. While the user dials or dictates a first task, a new event waits.
9. While another application uses the microphone of the phone, the line is on the hook and events wait. A pickup returns HTTP 409. The terminal shows a Claude question at once. The waiting events ring after the application closes the microphone and the handset is down.

## Dialing

1. The user dials during the dial tone. The number calls the operator or a project. A known number starts at its last digit.
2. After 3 seconds without a digit, an unknown number ends with a message.
3. No number can be the start of another number. This rule includes the number of the operator.
4. Key `*` or `#` cancels the number or the first task.
5. If the project has an open session of the selected agent, the user selects that session or a new one.
6. The phone sends a recognized text at once. A hangup before the end of the speech sends nothing.
7. Before a transfer, the operator says the agent and the project. Key `2` or `#` during this phrase cancels the transfer.

## Operator

The [operator](../software/src/redphone/operator.py) has one temporary conversation for each call. It ends at the hangup or at a transfer.
The operator returns JSON:

| Field | Meaning |
| --- | --- |
| `action` | `answer`, `ask` or `route` |
| `say` | The text for the user |
| `project` | The name of a project |
| `agent` | `claude`, `codex`, or empty for the default agent |
| `task` | The complete request |
| `session` | `new`, `current` or `unknown` |

The Bridge checks each reply. An unknown project or an empty task becomes a question. After 30 s without a reply, the call ends with a message.

## Station protocol

The [firmware](../hardware/firmware/station/main/link.c) and the [Bridge](../software/src/redphone/station.py) exchange packets through USB or Bluetooth.
USB uses UART0 at 921600 baud (8N1, no flow control). [Bluetooth](#bluetooth) uses one BLE service. Both carry the same packets.

| Field | Size | Content |
| --- | --- | --- |
| Sync | 2 bytes | `A5 5A` |
| Type | 1 byte | 1 audio, 2 control, 3 status, 4 compressed audio, 5 screen |
| Sequence | 1 byte | Increases by one for each packet. Each direction has its own count. |
| Length | 2 bytes | Payload length, 1024 bytes at most |
| Payload | 0–1024 bytes | See below |
| CRC-32 | 4 bytes | Type, sequence, length and payload |

All numbers are little-endian. The receiver drops a damaged packet and counts it. There are no repeats.

| Type | Direction | Payload |
| --- | --- | --- |
| Audio | Both, USB | 640 bytes. This is 20 ms of 16 kHz, 16-bit mono PCM. |
| Compressed audio | Both, Bluetooth | 164 bytes. This is the same sound as an IMA ADPCM block: predictor (int16), step index, 0, then 160 bytes. The first sample is in the upper four bits. |
| Control | Mac to station | Line state (0 off, 1 feed, 2 ring), send audio (0 or 1), stop count, tone (0 none, 1 dial, 2 busy) |
| Screen | Mac to station | 34 bytes: agent (0 none, 1 Claude, 2 Codex), wait (0 or 1), and two rows of 16 ASCII characters |
| Status | Station to Mac | Line state, handset up, key count, last key, play level in samples, uptime in ms, and five counters |

The five counters give the audio packets, lost packets, bad packets, playback underruns and lost ADC blocks.

1. The Mac sends the wanted state each 0.5 s and at each change. A lost control packet thus has no lasting effect.
2. The connection ends 3 s after the last control packet. The station then stops a ring and keeps the line voltage on.
   With the handset up it plays the busy tone.
3. The station sends its status each 100 ms and at each change. The Mac connects again after 3 s without a packet.
4. The station detects a pickup during a ring and stops the ring itself. It also stops a ring after 120 s.
   The ring test in the station menu rings the phone for 5 s. The station then reports the ring state without a request from the Mac.
   A press of the button during a ring silences it. The station then reports the feed state while the Mac still requests a ring.
5. The Mac sends one audio frame for each frame that it receives. The station clock thus sets the speed.
6. The Mac first sends 8 more frames, so the station holds about 160 ms of sound. With Bluetooth it sends 12 frames, or 240 ms. The station buffer holds 512 ms.
7. A new stop count clears the sound in the station.
8. A new key count reports a DTMF key.
9. The station makes the dial tone and the busy tone itself. Sound from the Mac replaces a tone for a time.
   The first key stops the dial tone. The Mac must send tone 0 before it can start the dial tone again.
10. The first connection that sends a control packet is active. The station ignores the other connection until the active one ends.
    Both connections get the status. Only the active one gets sound.
11. The station also accepts a control packet without the tone.
12. The Mac sends the screen packet after each control packet. The station shows this text during a ring and a call.
    With the wait value 1, the figure of the agent runs in the second row. If the first row starts with a 0 byte, the station shows its own screens.
    During dialing, the digits replace the text until the text changes. Older firmware ignores this packet.

A separate process on the Mac owns the serial port. The speech models can stop the threads of the Bridge process for a short time.
A read delay of more than about 190 ms loses data from the USB serial chip.

### Bluetooth

The station is a BLE peripheral with the name `RedPhone`. It accepts one connection.

| UUID | Use |
| --- | --- |
| `2f1b0001-6d0e-4c57-9a35-5245d0f0e001` | Service |
| `2f1b0002-6d0e-4c57-9a35-5245d0f0e001` | Input. The Mac writes one packet without a response. |
| `2f1b0003-6d0e-4c57-9a35-5245d0f0e001` | Output. The station sends one packet in each notification. |

- **Pairing.** The input and the output need LE Secure Connections and a six-digit code. The display shows the code.
- **One Mac.** The station keeps the key of one Mac and refuses other pairings. The user removes the key on the `Paired Mac` screen.
- **Known phone.** The Bridge stores the ID of the first phone. It then connects only to this phone. macOS does not tell the Bridge if the connection is encrypted.
- **Interval.** The station asks for a connection interval of 15 ms. A sound packet has 174 bytes and fits into one radio packet.
- **Load.** Sound needs about 70 kbit/s in each direction.
