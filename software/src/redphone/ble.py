"""The Bluetooth connection to the phone station. See docs/protocol.md."""

import asyncio
import logging
import threading

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError

from .store import DEFAULT_PATH

SERVICE = "2f1b0001-6d0e-4c57-9a35-5245d0f0e001"
INPUT = "2f1b0002-6d0e-4c57-9a35-5245d0f0e001"
OUTPUT = "2f1b0003-6d0e-4c57-9a35-5245d0f0e001"

# The ID that macOS gives to the phone. The Bridge connects only to this phone.
KNOWN_PHONE = DEFAULT_PATH.with_name("bluetooth-phone")

SCAN_SECONDS = 10
PAIRING_SECONDS = 60  # The user types the code from the display.
RETRY_SECONDS = 3
READ_SECONDS = 0.01

log = logging.getLogger(__name__)


class BluetoothPort:
    """Looks like an open serial port to the station process. A thread finds the phone and connects."""

    def __init__(self, new_phone=False):
        self.new_phone = new_phone
        self.connected = False
        self.received = bytearray()
        self.arrived = threading.Condition()
        self.loop = asyncio.new_event_loop()
        self.outbox = asyncio.Queue()
        self.last_error = None
        self.task = self.loop.create_task(self.serve())
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        try:
            self.loop.run_until_complete(self.task)
        except asyncio.CancelledError:
            pass

    # The station process calls these methods.

    @property
    def in_waiting(self):
        return len(self.received)

    def read(self, size=1):
        with self.arrived:
            if not self.received:
                if not self.connected:
                    raise OSError("The Bluetooth connection ended.")
                self.arrived.wait(READ_SECONDS)
            data = bytes(self.received[:size])
            del self.received[:size]
            return data

    def write(self, data):
        self.loop.call_soon_threadsafe(self.outbox.put_nowait, data)

    def flush(self):
        try:
            asyncio.run_coroutine_threadsafe(self.outbox.join(), self.loop).result(1)
        except TimeoutError:
            pass

    def close(self):
        if self.thread.is_alive():
            self.loop.call_soon_threadsafe(self.task.cancel)
            self.thread.join(3)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    # The thread runs these methods.

    async def serve(self):
        """Connect one time. The station process makes a new object for the next connection."""
        while True:
            try:
                phone = await self.find()
                if phone is not None and await self.talk(phone):
                    return
            except (BleakError, OSError, TimeoutError) as exc:
                reason = str(exc) or "The phone did not answer."
                if reason != self.last_error:
                    self.last_error = reason
                    log.warning("Bluetooth: %s", reason)
                await asyncio.sleep(RETRY_SECONDS)

    async def find(self):
        known = None if self.new_phone or not KNOWN_PHONE.exists() else KNOWN_PHONE.read_text().strip()
        try:
            async with asyncio.timeout(SCAN_SECONDS + 5):
                return await BleakScanner.find_device_by_filter(
                    lambda device, _: known in (None, device.address), SCAN_SECONDS, service_uuids=[SERVICE])
        except TimeoutError:
            raise BleakError("macOS does not answer. In System Settings, allow Bluetooth for the application "
                             "that runs the Bridge.") from None

    async def talk(self, phone):
        """Return True after a connection that worked."""
        ended = asyncio.Event()
        async with BleakClient(phone, lambda _: ended.set(), services=[SERVICE]) as client:
            async with asyncio.timeout(PAIRING_SECONDS):
                await client.start_notify(OUTPUT, self.receive)  # This starts the pairing.
            if ended.is_set():
                return False
            KNOWN_PHONE.parent.mkdir(parents=True, exist_ok=True)
            KNOWN_PHONE.write_text(phone.address)
            self.connected = True
            sender, waiter = asyncio.create_task(self.send(client)), asyncio.create_task(ended.wait())
            try:
                await asyncio.wait([sender, waiter], return_when=asyncio.FIRST_COMPLETED)
            finally:
                self.connected = False
                sender.cancel()
                waiter.cancel()
                await asyncio.gather(sender, waiter, return_exceptions=True)
        return True

    def receive(self, _, data):
        with self.arrived:
            self.received += data
            self.arrived.notify()

    async def send(self, client):
        while True:
            data = await self.outbox.get()
            await client.write_gatt_char(INPUT, data, response=False)
            self.outbox.task_done()
