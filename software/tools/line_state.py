"""Hold one line state for a bench measurement. The Bridge must not run.

Usage, from software/: uv run --locked python tools/line_state.py off|feed|ring [port]

After Ctrl+C the station works without the Bridge: the line voltage is on. The script reports each handset change and each ESP32 restart.
"""

import asyncio
import sys

from redphone.station import FEED, OFF, RING, Station

LINES = {OFF: "off", FEED: "feed", RING: "ring"}


async def main(line, port=None):
    station = Station(port)
    last = uptime = None
    station.start()
    station.request(line, False)
    print("Waiting for the station. Press Ctrl+C to stop.", flush=True)
    try:
        while True:
            status = station.status
            if status and uptime is not None and status.uptime_ms < uptime:
                print("WARNING: the ESP32 restarted", flush=True)
            if status:
                uptime = status.uptime_ms
            now = (LINES.get(status.line), "up" if status.handset_up else "down") if status else None
            if now != last:
                print(f"Line: {now[0]}, handset: {now[1]}" if now else "WARNING: no connection", flush=True)
                last = now
            await asyncio.sleep(0.05)
    finally:
        await station.close()


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3) or sys.argv[1] not in LINES.values():
        sys.exit(__doc__)
    try:
        asyncio.run(main(next(k for k, name in LINES.items() if name == sys.argv[1]), *sys.argv[2:]))
    except KeyboardInterrupt:
        pass
