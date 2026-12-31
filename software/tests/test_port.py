import asyncio
import time

import pytest
import uvloop

from redphone import station


def flood(bridge, port):
    """Replace the port process: send much data, and answer each sound."""
    class Flood(station.Port):
        def talk(self, port):
            for _ in range(2000):
                self.tell("audio", bytes(640))
            while True:
                self.obey()
                if self.sound_id is not None:
                    self.tell("played", self.sound_id)
                    self.sound_id = None
                time.sleep(0.01)
    Flood(bridge, port).run()


# uvicorn runs the Bridge on uvloop.
@pytest.mark.parametrize("new_loop", [asyncio.new_event_loop, uvloop.new_event_loop])
def test_a_stalled_bridge_does_not_block_the_port(monkeypatch, new_loop):
    monkeypatch.setattr(station, "run_port", flood)

    async def run():
        link, frames = station.Station("fake"), []
        link.on_audio = frames.append
        link.start()
        time.sleep(1)  # The event loop does not read, and the pipe becomes full.
        link.play(bytes(1_000_000))
        async with asyncio.timeout(5):
            while link.playing or len(frames) < 2000:
                await asyncio.sleep(0.01)
        await link.close()
        assert link.process.exitcode == 0

    with asyncio.Runner(loop_factory=new_loop) as runner:
        runner.run(run())
