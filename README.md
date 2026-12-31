# RedPhone

**Give your AI a phone number.** RedPhone connects Claude Code and Codex to a real desk phone.
Pick up the handset, say a task and hang up. When the agent needs a decision, the phone rings.

https://github.com/user-attachments/assets/667b93be-1915-4c83-838a-60f56eed0c64

The demo film is 50 seconds long and has sound. If the player does not show, open the [video file](docs/media/red-phone.mp4).

## What it does

- **Agents call you.** The phone rings when an agent has a question, needs permission or completes a task.
- **You answer by key or voice.** The answer goes to the agent session that asked.
- **You call agents.** Dial the number of a project, or dial `0` and tell the operator what you need.
- **Speech stays on your Mac.** Local models speak and recognize English and Russian. The agents use their own cloud services as usual.
- **No hardware is necessary to start.** The web application replaces the handset and the keypad.
- **The phone works in other applications.** Use the handset as a microphone and a speaker, for example in Teams.

## How it works

```mermaid
flowchart LR
    Phone["Desk phone<br/>original, not modified"] <-->|"Telephone line<br/>30 V DC"| Station["Station<br/>ESP32"]
    Station <-->|"USB or<br/>Bluetooth LE"| Bridge["Bridge<br/>on the Mac"]
    Web["Web application<br/>Mac or iPhone"] <--> Bridge
    Bridge <--> Speech["Local speech<br/>models"]
    Bridge <--> Claude["Claude Code"]
    Bridge <--> Codex["Codex"]
```

The **station** replaces the telephone exchange. It powers the line, rings the phone, reads the keys and carries the sound.
The **Bridge** is a local service. It connects the phone, the speech models and the agent sessions.

## Start without hardware

You need a Mac with Apple silicon, [uv](https://docs.astral.sh/uv/getting-started/installation/), Node.js 22 or later, and [Claude Code](https://code.claude.com/docs) or [Codex CLI](https://developers.openai.com/codex/cli).

```sh
git clone https://github.com/i-serebryakov07/red-phone.git
cd red-phone/software
npm --prefix web ci
npm --prefix web run build
uv run --locked --extra speech redphone download-models   # about 3.4 GB
uv run --locked --extra speech redphone serve
```

Open <http://127.0.0.1:8765>. To try calls without an agent, start the Bridge with `--debug` and open **Debug**.
Then [connect your agents](software/README.md#connect-an-agent).

## Build the phone

The station uses common modules: an ESP32 DevKit, an L298N motor driver, an XL6009 boost converter, an LM358 amplifier and an LCD1602 display.
A single-sided 70 × 90 mm board and a 3D-printed case hold the parts.

| Station | Inside |
| --- | --- |
| ![Printed station with a red button and a display](hardware/station/photos/station.jpg) | ![Model of the modules in the case](hardware/cad/renders/inside.jpg) |

Follow the [hardware guide](hardware/README.md) from the parts list to the first call.

> [!WARNING]
> The station makes 30 V for a phone on your desk. Never connect it to a public telephone line.

## Documentation

| Page | Content |
| --- | --- |
| [Software](software/README.md) | Setup, daily use, speech models, iPhone and debug mode |
| [Hardware](hardware/README.md) | Parts list and build order |
| [Circuit](hardware/station/build.md) | Wiring scheme, pins and how the line works |
| [Assembly](hardware/station/assembly.md) | Solder board, wires and checks |
| [Enclosure](hardware/cad/README.md) | CAD model and print settings |
| [Firmware](hardware/firmware/README.md) | ESP32 code, build and flash |
| [Architecture](docs/architecture.md) | Software modules, agent connections and access rules |
| [Protocol](docs/protocol.md) | Bridge API and station packets |
| [Design decisions](docs/decisions.md) | The main choices and their reasons |

## Status

RedPhone is a personal project. One complete device exists, with a VEF TAp-01LX phone from Latvia.
The voice calls, the keys, the ring, USB and Bluetooth work on this device.

- The software runs only on macOS with Apple silicon.
- Other phones are not tested. The phone must use tone dialing (DTMF). See [the phone requirements](hardware/README.md#select-a-phone).
- The Bridge uses the shared App Server of Codex and the hooks of Claude Code. An update of these tools can break the connection.
- A paired device can start agents and allow actions. Read the [access rules](docs/architecture.md#access-boundaries) before you pair one.

## License

The code, the circuit, the CAD models and the documentation use the [MIT License](LICENSE).

Two optional components use GPL-3.0 and are not in this repository: the TinyASR speech model and the [BlackHole](https://github.com/ExistentialAudio/BlackHole) audio driver.
Claude is a trademark of Anthropic. Codex is a trademark of OpenAI. This project is not affiliated with either company.
