# RedPhone software

The software runs on a Mac with Apple silicon. The Bridge connects agents, the web application and the phone station.

See the [architecture](../docs/architecture.md) and the [protocol](../docs/protocol.md).

## Get started

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and Node.js 22 or later. Run the commands in this document from `software/`.

1. Build the web application. Repeat this step after a change in `web/`.

   ```sh
   npm --prefix web ci
   npm --prefix web run build
   ```

2. [Install the speech models](#speech) if you want the voice.
3. Start the Bridge.

   ```sh
   uv run --locked --extra speech redphone serve
   ```

4. Open [RedPhone](http://127.0.0.1:8765).

| Option | Result |
| --- | --- |
| `--station` | Connect the [phone station](#phone-station). |
| `--tailscale` | Accept [paired devices](#use-an-iphone). |
| `--port` | Use another port. |
| `--debug` | Record the calls and show the page [**Debug**](#debug-mode). |

To try the phone without an agent, use the demos of the debug mode.

## Connect an agent

The phone sees the sessions of `codex` and `claude` that you start in a terminal.

- **Codex** needs no setup. The Bridge connects to the shared Codex App Server.
- **Claude Code** needs the RedPhone plugin. Install it one time. Then start new sessions.

  ```sh
  ln -s "$PWD/claude-plugin" ~/.claude/skills/redphone
  ```

  To remove the plugin, delete this link. The plugin has no effect when the Bridge does not run.

A new session does not ring. Select the bell next to its name to change this. The Bridge keeps your choice for this session.

### Let agents call you

The skill `call-user` lets an agent call you when it needs a decision. The agent waits for your answer and continues in the same round. This works in each host that has a shell, also in T3 Code. It needs no plugin.

```sh
uv run --locked redphone skill on
uv run --locked redphone skill off
```

The switch **Agents can call you** in **Settings** does the same. It adds or removes links in `~/.claude/skills` and `~/.agents/skills`. If an open session does not see the change, start a new one.

- The Bridge must run with `--station`, and the phone must be connected. If not, the call ends at once and the agent asks in the chat.
- **Do not disturb** and a call in another application also end the call at once.
- If nobody picks up, the agent gets this result after the ring time.
- Codex must run the script outside of its sandbox. The skill tells it to do this.

### Use the phone with a session

- A session with its bell on rings when the agent asks a question, needs permission, or ends a round.
- Pick up the handset. Select an option, or record or type an answer.
- For several questions, answer each one. The answers go out after the last one.
- For a permission, read the action. Select **Allow once** or **Deny**. You can also answer in the terminal.
- After a result, record or type the next task. It appears in the Codex terminal as a normal message and in the Claude terminal as `Stop hook feedback`.
- With the handset off the hook, you hear music. The next update of the same session plays without a ring.
- Hang up to let the agent work alone. The next result rings again.
- Select an idle agent to call it and give it a task.

### Add a project

1. Open **Projects** and select **Add a project**.
2. Select the folder. Change the name if a different name is easier to say.
3. Type a phone number if you want to dial the project directly. An example is 123.
4. Select the agent, the model and the effort. `Default` uses the setting of the CLI.
5. Leave the summary empty. The operator model reads the project and writes it. You can also write it yourself.

Two projects can use the same folder with different agents.

### Call the operator

The operator is a fast agent. It answers short questions or sends your task to the agent of a project.

1. Pick up the handset. If a missed call plays, press `#`.
2. Dial `0`.
3. Say what you need. The operator asks a question if the project or the task is not clear.
4. Before a transfer, the phone says the agent and the project. Press `2` during this phrase to cancel.

The operator uses the default agent of the project. Name `Claude` or `Codex` to use the other one.
It sees the project settings, the summaries and the states of the agents, and it can search the web. It cannot read your files.
Its default is Codex with `gpt-6-luna`. Change its number, agent, model and effort in **Settings**.

### Call a project

1. Dial the number of the project.
2. If the project has an open session, press `1` to continue it or `2` to start a new one.
3. Say the task after the tone. The phone then starts the agent.

You can stay on the line or hang up. An agent that you start from the phone rings.
The web application has a button for each project. **Start an agent** also accepts a folder without a project.

- With a task, the agent works in the background. It continues when the Bridge stops.
- Without a task, a browser terminal opens. This agent stops when the Bridge stops.

To open a background agent on the Mac, run `claude attach <id>` or `codex resume <id>`. The terminal button in the web application does the same.

### Limits

- The phone gets only the permission requests that the CLI shows to you. Claude in auto mode and Codex with automatic review decide most actions themselves.
- A `codex` run with a `-c` override did not appear on the phone in two tests.
- Only agents from the phone have the Codex feature `default_mode_request_user_input`. Other Codex sessions need it in the Codex configuration to ask questions with options. The feature has the status `under development`.
- Claude starts in the background only in a folder that you trust. Run `claude` there one time first.
- A background Claude session makes a Git worktree in `.claude/worktrees/` before it changes files.
- While a Claude question rings, the terminal waits up to 30 seconds. If nobody answers, the question form appears in the terminal.
- The Bridge removes a closed Codex terminal from the list after about 11 minutes without work.

## Use an iPhone

1. Connect the Mac and the iPhone to the same Tailscale network.
2. Start the Bridge with `--tailscale`. It prints the address for the iPhone.
3. Open this address on the iPhone.
4. On the Mac, open **Settings** and select **Get a code**. Enter the code on the iPhone.

The iPhone then stays connected until you remove it in the settings on the Mac. A paired device can start agents and allow actions.
Safari does not give the microphone to a page without HTTPS. Use the dictation key of the iPhone keyboard.

## Data

The history, the settings and the device list are in `~/Library/Application Support/RedPhone/redphone.db`. The history contains the text of the calls and no recordings. Only the [debug mode](#debug-mode) stores recordings. The folder `voice` contains the [prepared phrases](#prepared-phrases). Delete entries in **History**. To use another file, set `REDPHONE_DB`. The hooks of Claude use `claude.sock` in the same folder. To use another socket, set `REDPHONE_SOCKET` for the Bridge and for Claude.

## Speech

Install the optional dependencies and download the models:

```sh
uv sync --locked --extra speech
uv run --locked --extra speech redphone download-models
uv run --locked --extra speech redphone serve
```

The model download uses about 3.4 GB. It contains the two default models. The models go to `software/.redphone-models/`. To use another directory, set `HF_HOME`.

### Select a model

Select the models and the voice in **Settings**. **Download** gets a missing model.

| Model | Task | Notes |
| --- | --- | --- |
| Qwen3-TTS 0.6B | Speaks | Default. It uses the GPU. |
| Supertonic 3 | Speaks | It uses the CPU and works much faster than Qwen. Its first sound comes after the first sentence is complete. |
| Whisper large v3 turbo | Recognizes speech | Default. It is the most reliable model in our checks. |
| TinyASR | Recognizes speech | It needs about 0.1 s for a phrase. It lost short phrases and project names in our checks. |

The package `tinyasr` is an unofficial binding. The library and its models use GPL-3.0. Check the license before you publish a build with it.

To add a model, write a class in [`models.py`](src/redphone/models.py) with the same methods. Add it to `TTS` or `STT`. Add its library to the `speech` extra in `pyproject.toml`.

### Set the languages and the recording

| Setting | Effect |
| --- | --- |
| **Speed of the voice** | The tempo after shorter pauses. The default is ×1.25. |
| **Language of the phone** | The language of the fixed phrases of the phone |
| **Language that you speak** | The default language of your speech |
| **Detect the other language** | Whisper selects the other language only if it is sure. |
| The pause that ends a recording | A longer pause gives you more time to think. A shorter one sends the answer earlier. |
| The level that starts a recording | Increase it if noise starts a recording. Decrease it if the phone does not hear you. |
| The vocabulary | Names and terms that help Whisper. It also gets the names of the projects. |

### Prepared phrases

The phone has a prepared sound for its fixed phrases, the digits, and the names of the agents and the projects. These sounds start without a model.
The Bridge makes the missing sounds after its start, while nobody uses the phone. A new model, voice or language needs new sounds.
**Settings** shows the progress. Open **Prepared phrases** to play a phrase or to make it again.

## Debug mode

Start the Bridge with `--debug`. The page **Debug** then has these tools:

- **Virtual handset.** Without `--station`, the browser replaces the station phone. It has the hook, the keys, the display and the sound.
- **Microphone.** The live level and the level that starts a recording.
- **Demos.** Two stories and single events, in Russian and English. In the video mode, a story is the same each time.
- **Calls.** Each step of a call with its time. You can play each sound.

Each start makes a folder in `software/.redphone-debug/`. The Bridge keeps the last 20 folders. You can delete one on the page.

| File | Content |
| --- | --- |
| `events.jsonl` | All events of the phone and the software |
| `line-in.wav` | The complete sound from the handset |
| `heard-NN.wav` | The sound that the recognition model gets |
| `said-NN-model.wav`, `said-NN-line.wav` | The voice before and after the telephone filter |

The recordings and the log contain your calls. Do not publish them.

## Phone station

The [station](../hardware/station/build.md) uses a USB cable or Bluetooth. It must contain the [station firmware](../hardware/firmware/station/). Start the Bridge with speech:

```sh
uv run --locked --extra speech redphone serve --station
```

The Bridge uses the CP2102 port if the cable is there. Otherwise it searches for the phone on Bluetooth. To select a port, add its name after `--station`.

To connect a phone on Bluetooth for the first time:

1. Supply the station from a charger, or remove the cable from the Mac.
2. Start the Bridge with `--station bluetooth`. This also replaces a known phone.
3. Allow Bluetooth for the terminal application if macOS asks.
4. Type the code from the station display.
5. After that, use `--station` without a value.

If the display shows `New Mac found`, hold the station button. Hold it again to confirm. Also remove `RedPhone` in the Bluetooth settings of the Mac.

Pick up the handset when the phone rings. After the message, a short tone tells you to speak. The Bridge sends your answer at once and plays a second tone.
The display shows the keys for each step.

| Key | Action |
| --- | --- |
| A digit after a question | Select the option with this number |
| `9` / `0` after a permission request | Allow the action once / deny the action |
| `*` | Repeat the message |
| `#` | Go to the next call. Without one, get the dial tone. |
| Digits during the dial tone | [Call the operator](#call-the-operator) or [a project](#call-a-project) |

- Key `9` works only after the phone reads the complete action. The phone reads the path of a changed file, but not the change. The change is on screen.
- For a command with more than 200 characters, key `9` does not work. Decide on screen.
- For several questions, the answers go out after the last one.
- The phone must use tone dialing. The station does not decode pulse dialing.
- Hang up while you speak to send nothing.
- The models load when the Bridge starts with `--station`. A message during this time comes later.

To build the station, see the [hardware guide](../hardware/README.md). To build and flash the firmware, see the [firmware README](../hardware/firmware/README.md#build-and-flash).

### Use the phone in Teams and other applications

The phone can be a microphone and a speaker of the Mac. This needs two audio drivers and Xcode to build them.

1. Run `uv run --locked redphone mac-audio install`. It builds the drivers and prints a command with `sudo`.
2. Run the printed command. All sound on the Mac stops for a moment.
3. Start the Bridge with `--station` or `--debug`.
4. In the application, select **RedPhone Microphone** and **RedPhone Speaker**.

- While an application uses the microphone, the lifted handset belongs to it. The display shows `Mac audio`, and the keys do nothing.
- Agents do not ring during this time. Their calls come after the application closes the microphone.
- An agent call ends when an application opens the microphone.
- The phone does not ring for a call in Teams. Answer it on the Mac.
- With the handset down, the application gets silence.
- The debug mode does not record these calls.
- Use the USB cable for calls with people. Bluetooth adds more delay.

To remove the drivers, run `redphone mac-audio uninstall` and then the printed command.

The drivers use [BlackHole](https://github.com/ExistentialAudio/BlackHole) with the license GPL-3.0. Its source and the built drivers are not in this repository. Check the license before you publish a build.

## Develop the web application

Start the Bridge on port 8765. Then run `npm --prefix web run dev` and open the address that it prints.

## Checks

```sh
uv run --locked pytest -q
npm --prefix web run check
uv run --locked --extra speech redphone benchmark \
  --stt-input /path/to/short-recording.wav \
  --tts-output /tmp/redphone-tts.wav \
  --tts supertonic --stt tinyasr
```
