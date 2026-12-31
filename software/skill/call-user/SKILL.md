---
name: call-user
description: Call the user on their desk phone, ask one question aloud, and get the answer in the same turn. Use when only the user can make a decision and the work cannot continue without it. Use when long work is complete and the user must select the next step. Use when the user asks you to call. Not for progress reports or for questions that you can answer yourself.
---

# Call the user

The phone rings, says your text, and records the spoken answer or a key. The command waits and prints the answer.

## When to call

You decide when a call is necessary. A call interrupts the user, so call only in these cases:

- You need a decision from the user, and no safe default exists.
- Long work is complete, and the next step depends on the user.
- The user asked you to call.

Do not call for progress, or for facts that you can find yourself.
Do not use a call to get permission for an action that the system blocked. The user must examine that at the computer.

## How to call

`call.py` is in the folder of this file. Use its absolute path.

```sh
/usr/bin/python3 <folder of this file>/call.py "The migration is ready. Do I start it on staging?" --option "Yes" --option "Later"
```

- Set the timeout of the command to 10 minutes (600000 ms).
- Write the text for the ear, in the language of the user. Use one to three short sentences and at most 600 characters, options included.
- Start with the context, because the user does not see your screen.
- Do not use Markdown, code, paths, links or secrets in the text.
- Ask one question in each call. Options are optional, and the maximum is 8. Without options, the user answers freely.
- In a sandbox, run the command with permission to leave the sandbox. The phone is a local socket.

## Result

The command prints one line of JSON.

| `status` | Meaning | What to do |
| --- | --- | --- |
| `answered` | `answer` has the option or the recognized speech. | Continue with the answer. If it makes no sense, ask again one time. |
| `missed` | Nobody answered. | Continue without the phone. |
| `hung_up` | The user heard the text and did not answer. | Continue without the phone. |
| `unavailable` | The phone cannot ring now. `reason` tells why. | Continue without the phone. |
| `invalid` | The text or the options break a limit. `reason` tells which one. | Correct the text and call one more time. |
| `sandbox` | The sandbox blocked the call. | Run the command one time outside of the sandbox. |

**Continue without the phone** means: do what you do without this skill. Ask in the chat, or use your usual question tool.
Do not repeat the call and do not try to repair the phone. Do not call again before the next message of the user.
