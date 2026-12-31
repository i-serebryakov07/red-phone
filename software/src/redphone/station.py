"""The USB or Bluetooth link to the phone station. See docs/protocol.md.

A separate process owns the port. It must read all the time, because the
Mac loses bytes if it does not read for about 190 ms. The speech models stop the
threads of the main process for a longer time.
"""

import asyncio
import audioop
from collections import namedtuple
import logging
import multiprocessing
import os
from queue import SimpleQueue
import signal
import struct
import threading
from time import monotonic
from typing import Callable
import unicodedata
from zlib import crc32

import serial
from serial.tools import list_ports

from . import debug

BAUD = 921600
CP2102 = (0x10C4, 0xEA60)
RATE = 16000
FRAME_BYTES = 640  # 20 ms of 16-bit samples
MAX_PAYLOAD = 1024
SYNC = b"\xa5\x5a"
AUDIO, CONTROL, STATUS, ADPCM, SCREEN = 1, 2, 3, 4, 5
OFF, FEED, RING = 0, 1, 2
NO_TONE, DIAL_TONE = 0, 1  # The station plays the busy tone (2) itself.
BLUETOOTH = "bluetooth"

CONTROL_SECONDS = 0.5
SILENT_SECONDS = 3  # Open the port again after this time without a valid packet.
PREFILL_FRAMES = 8  # 160 ms
BLUETOOTH_PREFILL_FRAMES = 12  # The radio has longer delays. The station holds 512 ms.
LOW_SAMPLES = RATE // 25  # 40 ms
REFILL_SECONDS = 0.3  # The status needs time to show a refill.

SCREEN_FORMAT = struct.Struct("<BB16s16s")  # Agent, activity, and two rows
AGENTS = {"": 0, "claude": 1, "codex": 2}
STATUS_FORMAT = struct.Struct("<BBBcHIIIIII")
Status = namedtuple("Status", "line handset_up key_count key play_level uptime_ms audio_packets "
                              "lost_packets bad_packets underruns lost_adc_blocks")


CYRILLIC = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя", (
    "a b v g d e e zh z i y k l m n o p r s t u f kh ts ch sh sch - y - e yu ya").replace("-", "").split(" ")))


def display_text(text):
    """Write a text with the characters that the display has."""
    text = "".join(CYRILLIC.get(c) or (CYRILLIC.get(c.lower(), c).capitalize() if c.isupper() else c) for c in text)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore")
    return bytes(c for c in text if 32 <= c < 127)[:16].ljust(16)


def pack(kind, sequence, payload):
    body = struct.pack("<BBH", kind, sequence & 0xFF, len(payload)) + payload
    return SYNC + body + struct.pack("<I", crc32(body))


class Parser:
    """Find valid packets in a byte stream. Skip damaged data."""

    def __init__(self):
        self.buffer = bytearray()
        self.expected = None
        self.lost = self.bad = 0

    def feed(self, data):
        """Yield the type, the payload, and the number of packets lost before it."""
        self.buffer += data
        while True:
            start = self.buffer.find(SYNC)
            if start < 0:
                del self.buffer[:-1]
                return
            del self.buffer[:start]
            if len(self.buffer) < 6:
                return
            kind, sequence, length = struct.unpack_from("<BBH", self.buffer, 2)
            if length <= MAX_PAYLOAD and len(self.buffer) < length + 10:
                return
            if (length > MAX_PAYLOAD or
                    crc32(self.buffer[2:length + 6]) != struct.unpack_from("<I", self.buffer, length + 6)[0]):
                self.bad += 1
                del self.buffer[:1]
                continue
            payload = bytes(self.buffer[6:length + 6])
            del self.buffer[:length + 10]
            lost = 0 if self.expected is None else (sequence - self.expected) & 0xFF
            self.expected = (sequence + 1) & 0xFF
            self.lost += lost
            yield kind, payload, lost


class Compressor:
    """Pack 16-bit samples into IMA ADPCM blocks. Each block starts with the decoder state."""

    HEADER = struct.Struct("<hBx")

    def __init__(self):
        self.state = (0, 0)

    def pack(self, samples):
        header = self.HEADER.pack(*self.state)
        data, self.state = audioop.lin2adpcm(samples, 2, self.state)
        return header + data

    @classmethod
    def unpack(cls, block):
        return audioop.adpcm2lin(block[cls.HEADER.size:], 2, cls.HEADER.unpack_from(block))[0]


def open_serial(port):
    # Set the final speed and timeout one time. pySerial changes the speed for a moment on each new setting.
    link = serial.Serial(None, BAUD, timeout=0.01, exclusive=True)
    link.dtr = link.rts = False  # Both lines active would hold the ESP32 in reset.
    link.port = port
    link.open()
    return link


def find_port():
    ports = [port.device for port in list_ports.comports() if (port.vid, port.pid) == CP2102]
    return ports[0] if len(ports) == 1 else None


class Closed(Exception):
    """The Bridge stopped."""


class Port:
    """The process that owns the port. It obeys the messages from Station.

    Without a selected port it uses the USB cable, or Bluetooth if there is no cable.
    """

    def __init__(self, bridge, port):
        self.bridge = bridge
        self.port = port
        self.radio = None
        self.compressor = None  # Only for Bluetooth
        self.prefill = PREFILL_FRAMES
        self.status: Status | None = None
        self.parser = Parser()
        self.line = FEED
        self.send_audio = False
        self.tone = NO_TONE
        self.stop_count = 0
        self.screen = SCREEN_FORMAT.pack(0, 0, b"", b"")
        self.sound = bytearray()  # It waits for the station.
        self.sound_id = None  # The last sound, until it ends
        self.sequence = 0
        self.control_due = self.sent_at = self.filled_at = 0.0
        self.outbox = SimpleQueue()

    def run(self):
        threading.Thread(target=self.deliver, daemon=True).start()
        try:
            while True:
                port = self.find()
                if port is not None:
                    try:
                        self.talk(port)
                    except (OSError, serial.SerialException):
                        pass
                    if self.status is not None:
                        self.status = None
                        self.tell("status", None)
                if self.bridge.poll(1):
                    self.obey()
        except Closed:
            pass
        finally:
            self.close_radio()

    def find(self):
        """Return the name of a serial port, or the connected radio, or None."""
        port = None if self.port == BLUETOOTH else self.port or find_port()
        if port is not None:
            self.close_radio()
            return port
        if self.radio is None or not self.radio.thread.is_alive():
            from .ble import BluetoothPort  # Only this path needs the permission for Bluetooth.

            self.radio = BluetoothPort(new_phone=self.port == BLUETOOTH and self.radio is None)
        return self.radio if self.radio.connected else None

    def close_radio(self):
        if self.radio is not None:
            self.radio.close()
            self.radio = None

    def tell(self, *message):
        self.outbox.put(message)

    def deliver(self):
        """Send from a thread. A full pipe must not stop the serial port."""
        try:
            while True:
                self.bridge.send(self.outbox.get())
        except OSError:
            pass  # obey() finds the closed pipe.

    def obey(self):
        """Handle the messages from Station."""
        try:
            while self.bridge.poll():
                kind, *values = self.bridge.recv()
                if kind == "request":
                    self.line, self.send_audio, self.tone = values
                    self.control_due = 0
                elif kind == "screen":
                    self.screen, = values
                    self.control_due = 0
                elif kind == "play":
                    self.sound_id, samples = values
                    self.sound += samples
                elif kind == "stop":
                    self.sound.clear()
                    self.sound_id = None
                    self.stop_count = (self.stop_count + 1) & 0xFF
                    self.control_due = 0
        except (EOFError, OSError) as exc:
            raise Closed from exc

    def talk(self, port):
        serial_port = isinstance(port, str)
        self.compressor = None if serial_port else Compressor()
        self.prefill = PREFILL_FRAMES if serial_port else BLUETOOTH_PREFILL_FRAMES
        with open_serial(port) if serial_port else port as link:
            self.parser = Parser()
            self.control_due = 0
            heard = monotonic()
            while monotonic() - heard < SILENT_SECONDS:
                for kind, payload, lost in self.parser.feed(link.read(link.in_waiting or 1)):
                    heard = monotonic()
                    if kind in (AUDIO, ADPCM):
                        # The station played one frame while it recorded this one.
                        self.send_sound(link, 1 + min(lost, PREFILL_FRAMES))
                        self.tell("audio", payload if kind == AUDIO else Compressor.unpack(payload))
                    elif kind == STATUS and len(payload) >= STATUS_FORMAT.size:
                        self.handle_status(Status(*STATUS_FORMAT.unpack_from(payload)))
                try:
                    self.obey()
                except Closed:
                    # Stop a ring at once.
                    self.line, self.send_audio, self.tone = FEED, False, NO_TONE
                    self.send_control(link)
                    link.flush()
                    raise
                if monotonic() >= self.control_due:
                    self.send_control(link)

    def send(self, link, kind, payload):
        link.write(pack(kind, self.sequence, payload))
        self.sequence += 1

    def send_control(self, link):
        self.send(link, CONTROL, bytes((self.line, self.send_audio, self.stop_count, self.tone)))
        self.send(link, SCREEN, self.screen)
        self.control_due = monotonic() + CONTROL_SECONDS

    def send_sound(self, link, frames):
        if not self.sound:
            return
        now = monotonic()
        low = self.status is not None and self.status.play_level < LOW_SAMPLES
        if low and now - self.filled_at > REFILL_SECONDS:
            # Start a sound, or continue it after a delay.
            frames += self.prefill
            self.filled_at = now
        for _ in range(frames):
            if self.sound:
                frame = bytes(self.sound[:FRAME_BYTES])
                if self.compressor:
                    self.send(link, ADPCM, self.compressor.pack(frame))
                else:
                    self.send(link, AUDIO, frame)
                del self.sound[:FRAME_BYTES]
        self.sent_at = now

    def handle_status(self, status):
        previous, self.status = self.status, status
        if (self.sound_id is not None and not self.sound and not status.play_level
                and monotonic() - self.sent_at > 0.2):
            self.tell("played", self.sound_id)
            self.sound_id = None
        restarted = previous is None or status.uptime_ms < previous.uptime_ms
        if not restarted and status.key_count != previous.key_count:
            self.tell("key", status.key.decode("ascii", "replace"))
        self.tell("status", status)


def run_port(bridge, port):
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # The Bridge closes the pipe on Ctrl+C.
    Port(bridge, port).run()


class Station:
    """The Bridge side. It uses the event loop of start()."""

    def __init__(self, port=None):
        self.port = port
        self.status: Status | None = None  # None without a connection
        self.playing = False
        self.on_change: Callable[[], None] = lambda: None
        self.on_key: Callable[[str], None] = lambda key: None
        self.on_audio: Callable[[bytes], None] = lambda frame: None
        self.wanted = (FEED, False, NO_TONE)
        self.screen = None
        self.sound_id = 0
        self.pipe = None
        self.process = None

    def start(self):
        context = multiprocessing.get_context("spawn")
        self.pipe, child = context.Pipe()
        self.process = context.Process(target=run_port, args=(child, self.port), daemon=True)
        self.process.start()
        child.close()
        asyncio.get_running_loop().add_reader(self.pipe.fileno(), self.receive)
        # uvloop makes the pipe non-blocking. A long sound would then be cut in the middle of a message.
        os.set_blocking(self.pipe.fileno(), True)

    async def close(self):
        asyncio.get_running_loop().remove_reader(self.pipe.fileno())
        self.pipe.close()
        await asyncio.to_thread(self.process.join, 3)

    def request(self, line, send_audio, tone=NO_TONE):
        """Set the state that the station must have. The port process repeats it.

        The first key stops the dial tone. To start it again, request NO_TONE for a moment.
        """
        if (line, send_audio, tone) != self.wanted:
            self.wanted = (line, send_audio, tone)
            debug.log("phone", "line", state=("off", "feed", "ring")[line], tone=("none", "dial")[tone])
            self.tell("request", line, send_audio, tone)

    def show(self, first="", second="", agent="", waits=False):
        """Set the text of the display. During a wait, the figure of the agent runs in the second row.

        Without a text, the station shows its own screens.
        """
        screen = SCREEN_FORMAT.pack(AGENTS.get(agent, 0), waits, display_text(first) if first else b"",
                                    display_text(second) if second else b"")
        if screen != self.screen:
            self.screen = screen
            debug.log("phone", "display", first=first, second=second, agent=agent, waits=waits)
            self.tell("screen", screen)

    def play(self, samples):
        """Play 16 kHz 16-bit samples. The station must send audio, because its clock sets the speed."""
        self.sound_id += 1
        self.playing = True
        self.tell("play", self.sound_id, samples + bytes(-len(samples) % FRAME_BYTES))

    def stop(self):
        if self.playing:
            self.playing = False
            debug.log("phone", "sound stopped")
            self.tell("stop")

    def tell(self, *message):
        try:
            self.pipe.send(message)
        except OSError:
            pass  # receive() reports the end of the process.

    def receive(self):
        try:
            while self.pipe.poll():
                self.handle(*self.pipe.recv())
        except (EOFError, OSError):
            logging.getLogger(__name__).error("The station process stopped. Restart the Bridge.")
            asyncio.get_running_loop().remove_reader(self.pipe.fileno())
            self.handle("status", None)

    def handle(self, kind, value):
        if kind == "audio":
            self.on_audio(value)
        elif kind == "key":
            debug.log("phone", "key", key=value)
            self.on_key(value)
        elif kind == "played":
            if value == self.sound_id:
                self.playing = False
        elif kind == "status":
            previous, self.status = self.status, value
            if (previous is None) != (value is None):
                debug.log("phone", "link lost" if value is None else "link ready")
            if value and previous and (value.lost_packets, value.bad_packets, value.lost_adc_blocks) != (
                    previous.lost_packets, previous.bad_packets, previous.lost_adc_blocks):
                debug.log("phone", "link error", lost_packets=value.lost_packets, bad_packets=value.bad_packets,
                          lost_adc_blocks=value.lost_adc_blocks)
            if (previous and previous[:2]) != (value and value[:2]):
                self.on_change()


class VirtualStation(Station):
    """A handset in the browser, for the debug mode. It obeys the same messages as the port process."""

    def __init__(self):
        super().__init__()
        self.outbox: asyncio.Queue | None = None  # The messages for the browser

    def start(self):
        pass

    async def close(self):
        pass

    def attach(self) -> asyncio.Queue | None:
        """Connect a browser. Return None if another one is connected."""
        if self.outbox is not None:
            return None
        self.outbox = asyncio.Queue()
        self.tell("request", *self.wanted)
        self.tell("screen", self.screen or SCREEN_FORMAT.pack(0, 0, b"", b""))
        self.hook(False)
        return self.outbox

    def detach(self):
        self.outbox = None
        self.playing = False
        self.handle("status", None)

    def hook(self, up):
        self.handle("status", Status(self.wanted[0], int(up), 0, b"\0", LOW_SAMPLES, 0, 0, 0, 0, 0, 0))

    def tell(self, *message):
        if self.outbox is not None:
            self.outbox.put_nowait(message)
