# Design decisions

This page gives the current design choices and their reasons.

## Phone and station

| Decision | Reason |
| --- | --- |
| Do not modify the phone. Connect an external station to its line cord. | The phone keeps its original parts, and the station can work with a different phone. |
| Use a discrete line circuit in place of a telephone line chip (SLIC). | The parts are common and cheap. The line needs only 30 V, not a ring voltage of 60 V RMS. |
| Ring by polarity reversal at 35 Hz. | An L298N bridge does this without a transformer. The ringer of the VEF accepts 23–54 Hz. |
| Use the DAC and the ADC of the ESP32. | Their quality is sufficient for the telephone band of 300–3400 Hz. No codec board is necessary. |
| Use USB, or Bluetooth LE with compressed 16 kHz sound. | One BLE connection carries the control messages and the sound. No Wi-Fi setup is necessary. |
| Keep the line voltage on without the Mac. Play the busy tone. | The phone gives a clear sign that the Bridge does not run. |
| Use one button and one display for the menu. | A short press shows the next screen. A hold changes the value. |

## Agents and calls

| Decision | Reason |
| --- | --- |
| Connect to sessions that the user starts as usual. | No special command is necessary. |
| Connect to Codex as a second client of its shared App Server. | The terminal and the phone see the same session. |
| Connect to Claude Code with a plugin that uses hooks. | The interactive terminal stays intact. A phone task appears there as `Stop hook feedback`. |
| Show all sessions, but ring only for selected ones. | Several agents can work without constant calls. |
| Let agents call the user with the skill `call-user`. | The agent knows when it needs a decision. The user can turn the skill off. |
| Send a spoken answer at once, without a readback. | The conversation is faster. |
| Allow an action only with key `9`, after the phone reads the complete action. | A voice, a timeout or a hangup must never give a permission. |
| Never give a lasting permission by phone. | Complex permissions need the screen. |
| Use a fast operator agent that cannot read project files. | It only selects a project and transfers the task. |

## Data and speech

| Decision | Reason |
| --- | --- |
| Run speech models on the Mac. | Recordings do not leave the computer. |
| Use Qwen3-TTS 0.6B and Whisper large v3 turbo by default. | Whisper was the most reliable model in our checks, and this voice sounded best to us. The user can select other models. |
| Prepare the sound of fixed phrases in advance. | A message starts without a delay. |
| Keep the text of calls in SQLite. Record sound only with `--debug`. | The history is useful, and recordings are sensitive. |
| Require a pairing code for each device that is not the Mac. | A paired device has the same power as a person at the Mac. |

## Planned changes

- Decide permissions only at the computer, not on the phone.
- Limit automatic results to sessions that started from the phone. Other agents use the skill `call-user`.
- Continue an earlier agent session with a new call.
