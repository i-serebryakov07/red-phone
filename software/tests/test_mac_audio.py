"""The connection to the audio helper."""

import asyncio
import sys

from redphone.mac_audio import MacAudio

HELPER = """
import sys
out, frames = sys.stdout.buffer, sys.stdin.buffer
out.write(b"S\\1"); out.flush()
while frame := frames.read(640):
    out.write(b"A" + frame[::-1]); out.flush()
    if frame[0] == 9:
        break
"""


def test_frames_and_state():
    async def main():
        mac = MacAudio([sys.executable, "-c", HELPER])
        states, frames, changed = [], [], asyncio.Event()

        def on_change():
            states.append(mac.active)
            changed.set()

        mac.on_change = on_change
        mac.on_audio = frames.append
        mac.send(bytes(640))  # Without a helper, nothing happens.
        task = asyncio.create_task(mac.run())
        async with asyncio.timeout(5):
            await changed.wait()
            changed.clear()
            mac.send(b"\1" * 320 + b"\2" * 320)
            mac.send(b"\11" * 640)  # The helper stops after this frame.
            await changed.wait()
        assert states == [True, False], "A stopped helper gives the phone back."
        assert frames == [b"\2" * 320 + b"\1" * 320, b"\11" * 640]
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    asyncio.run(main())
