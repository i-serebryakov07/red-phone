"""Compile the firmware files without hardware on the Mac, and compare them with the Bridge.

Run from software/: uv run --locked pytest -q ../hardware/firmware/station/test
"""

import ctypes
from pathlib import Path
import subprocess

import numpy as np
import pytest

from redphone.station import DIAL_TONE, FEED, NO_TONE, OFF, RING, SCREEN_FORMAT, Compressor, Parser, display_text, pack

MAIN = Path(__file__).parents[1] / "main"
BUSY_TONE = 2
IDLE, RINGS, SILENCED, RING_TEST, NO_MAC, DIALS, TALKS = range(7)  # call_phase_t
NOT_PAIRED, WAITING, CODE, REFUSED, CONNECTED = range(5)  # ble_state_t
TAP, HOLD = 1, 2
NONE, SILENCE, TEST_RING, BLUETOOTH, FORGET_MAC = range(5)  # menu_action_t
RATE = 16000


class Parser_t(ctypes.Structure):
    _fields_ = [("buffer", ctypes.c_uint8 * (2 * 1034)), ("used", ctypes.c_size_t), ("expected", ctypes.c_int),
                ("lost", ctypes.c_uint32), ("bad", ctypes.c_uint32)]


class Input(ctypes.Structure):
    _fields_ = [("connected", ctypes.c_bool), ("line", ctypes.c_int), ("tone", ctypes.c_int),
                ("handset_up", ctypes.c_bool), ("key_count", ctypes.c_uint8), ("ring_test", ctypes.c_bool),
                ("silence", ctypes.c_bool)]


class Output(ctypes.Structure):
    _fields_ = [("line", ctypes.c_int), ("tone", ctypes.c_int), ("phase", ctypes.c_int)]


class MenuInput(ctypes.Structure):
    _fields_ = [("now_us", ctypes.c_int64), ("phase", ctypes.c_int), ("line", ctypes.c_int),
                ("handset_up", ctypes.c_bool), ("key", ctypes.c_char), ("key_count", ctypes.c_uint8),
                ("link", ctypes.c_int), ("bluetooth_on", ctypes.c_bool), ("bluetooth", ctypes.c_int),
                ("paired", ctypes.c_bool), ("code", ctypes.c_uint), ("volume", ctypes.c_int),
                ("volume_turned", ctypes.c_bool), ("lost_packets", ctypes.c_uint32),
                ("bad_packets", ctypes.c_uint32), ("underruns", ctypes.c_uint32),
                ("lost_adc_blocks", ctypes.c_uint32), ("start_cause", ctypes.c_char_p),
                ("text", ctypes.c_uint8 * SCREEN_FORMAT.size), ("seed", ctypes.c_uint32)]


class Screen(ctypes.Structure):
    _fields_ = [("glyphs", ctypes.c_void_p), ("rows", ctypes.c_char * 17 * 2), ("light", ctypes.c_bool)]


HANDLER = ctypes.CFUNCTYPE(None, ctypes.c_uint8, ctypes.POINTER(ctypes.c_uint8), ctypes.c_size_t, ctypes.c_void_p)


@pytest.fixture
def firmware(tmp_path):
    library = tmp_path / "firmware.dylib"
    sources = [MAIN / name for name in ("packet.c", "adpcm.c", "call.c", "dtmf.c", "menu.c")]
    subprocess.run(["cc", "-dynamiclib", "-Wall", "-Werror", "-fsanitize=undefined", "-fno-sanitize-recover",
                    f"-I{Path(__file__).parent / 'include'}", *sources, "-lz", "-o", library], check=True)
    code = ctypes.CDLL(str(library))
    code.packet_pack.restype = code.adpcm_decode.restype = ctypes.c_size_t
    code.packet_feed.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t, HANDLER, ctypes.c_void_p]
    code.call_update.argtypes = [ctypes.c_void_p, ctypes.c_int64]
    code.call_update.restype = Output
    code.dtmf_process.restype = ctypes.c_char
    return code


def test_packets_match_the_bridge(firmware):
    out = ctypes.create_string_buffer(1034)
    size = firmware.packet_pack(out, 3, 7, b"status", 6)
    assert out.raw[:size] == pack(3, 7, b"status")
    assert [packet[:2] for packet in Parser().feed(out.raw[:size])] == [(3, b"status")]

    received = []
    handler = HANDLER(lambda kind, payload, length, _: received.append((kind, bytes(payload[:length]))))
    parser = Parser_t(expected=-1)
    full = bytes(range(256)) * 4
    damaged = bytearray(pack(1, 1, full))
    damaged[500] ^= 1
    stream = b"boot text \xa5" + pack(1, 0, full) + damaged + pack(2, 2, b"") + pack(1, 5, full)
    for start in range(0, len(stream), 700):
        part = stream[start:start + 700]
        firmware.packet_feed(ctypes.byref(parser), part, len(part), handler, None)
    assert received == [(1, full), (2, b""), (1, full)]
    assert parser.lost == 3 and parser.bad >= 1


def test_compression_matches_the_bridge(firmware):
    time = np.arange(3200) / RATE
    noise = np.random.default_rng(1).normal(0, 300, len(time))
    samples = (12000 * np.sin(2 * np.pi * 700 * time) + noise).astype("<i2")
    samples[1000:1010] = [32767, -32768] * 5
    state, compressor = (ctypes.c_int * 2)(), Compressor()
    for frame in samples.reshape(-1, 320):
        block = ctypes.create_string_buffer(164)
        firmware.adpcm_encode(state, frame.tobytes(), 320, block)
        assert block.raw == compressor.pack(frame.tobytes())
        decoded = ctypes.create_string_buffer(640)
        assert firmware.adpcm_decode(block, 164, decoded, 512) == 320
        assert decoded.raw == Compressor.unpack(block.raw)
    assert firmware.adpcm_decode(b"\0\0\x59\0" + bytes(160), 164, decoded, 512) == 0, "The index is too large."
    assert firmware.adpcm_decode(bytes(600), 600, decoded, 512) == 0, "The block is too long."


def dtmf(keys, dial_level=0.0):
    """Return the keys that the detector finds. The dial tone starts at the same time."""
    rows, columns = (697, 770, 852, 941), (1209, 1336, 1477, 1633)
    parts = []
    for key in keys:
        place = "123A456B789C*0#D".index(key)
        time = np.arange(RATE * 80 // 1000) / RATE
        parts += [8000 * (np.sin(2 * np.pi * rows[place // 4] * time) + np.sin(2 * np.pi * columns[place % 4] * time)),
                  np.zeros(RATE * 80 // 1000)]
    sound = np.concatenate(parts)
    sound += dial_level * np.sin(2 * np.pi * 425 * np.arange(len(sound)) / RATE)
    return sound.astype("<i2")


@pytest.mark.parametrize("dial_level", [0, 4000])
def test_keys_with_and_without_the_dial_tone(firmware, dial_level):
    keys = "1234567890*#1123"
    sound = dtmf(keys, dial_level)
    found = b"".join(firmware.dtmf_process(frame.tobytes())
                     for frame in sound[:len(sound) // 320 * 320].reshape(-1, 320))
    assert found.replace(b"\0", b"").decode() == keys


def test_call_rules(firmware):
    state, now = Input(line=FEED), 0

    def update(**changes):
        nonlocal now
        now += 10_000
        for name, value in changes.items():
            setattr(state, name, value)
        output = firmware.call_update(ctypes.byref(state), now)
        return output.line, output.tone

    # No connection
    assert update() == (FEED, NO_TONE)
    assert update(handset_up=True) == (FEED, BUSY_TONE)
    assert update(handset_up=False) == (FEED, NO_TONE)

    # Dial tone and the first key
    assert update(connected=True, handset_up=True) == (FEED, NO_TONE)
    assert update(tone=DIAL_TONE) == (FEED, DIAL_TONE)
    assert update(key_count=1) == (FEED, NO_TONE)
    assert update() == (FEED, NO_TONE)
    assert update(tone=NO_TONE) == (FEED, NO_TONE)
    assert update(tone=DIAL_TONE) == (FEED, DIAL_TONE)

    # The connection ends during a ring.
    assert update(handset_up=False, tone=NO_TONE, line=RING) == (RING, NO_TONE)
    assert update(connected=False) == (FEED, NO_TONE)
    assert update(connected=True, line=OFF) == (OFF, NO_TONE)

    # Ring test
    assert update(line=FEED, ring_test=True) == (RING, NO_TONE)
    assert update() == (RING, NO_TONE)
    now += 5_000_000
    assert update() == (FEED, NO_TONE)
    assert update(ring_test=True) == (RING, NO_TONE)
    assert update(handset_up=True) == (FEED, NO_TONE)
    assert update(handset_up=False) == (FEED, NO_TONE)

    # The button ends a ring test.
    assert update(ring_test=True) == (RING, NO_TONE)
    assert update(silence=True) == (FEED, NO_TONE)

    # The button silences one call. The next call rings.
    assert update(line=RING) == (RING, NO_TONE)
    assert update(silence=True) == (FEED, NO_TONE)
    assert update() == (FEED, NO_TONE)
    assert update(line=FEED) == (FEED, NO_TONE)
    assert update(line=RING) == (RING, NO_TONE)


def test_call_phases(firmware):
    state, now = Input(line=FEED), 0

    def update(seconds=0.01, **changes):
        nonlocal now
        now += int(seconds * 1e6)
        for name, value in changes.items():
            setattr(state, name, value)
        return firmware.call_update(ctypes.byref(state), now).phase

    assert update() == IDLE
    assert update(handset_up=True) == NO_MAC
    assert update(connected=True) == TALKS
    assert update(tone=DIAL_TONE) == DIALS
    assert update(key_count=1) == DIALS
    assert update(tone=NO_TONE) == DIALS, "The Bridge ends the tone at the first key."
    assert update(2.9) == DIALS
    assert update(key_count=2) == DIALS
    assert update(2.9) == DIALS
    assert update(0.2) == TALKS
    assert update(key_count=3) == TALKS
    assert update(tone=DIAL_TONE) == DIALS
    assert update(tone=NO_TONE) == TALKS, "A message ends the dial tone without a key."
    assert update(handset_up=False) == IDLE
    assert update(line=RING) == RINGS
    assert update(silence=True) == SILENCED
    assert update(line=FEED) == IDLE
    assert update(ring_test=True) == RING_TEST


class Panel:
    def __init__(self, firmware):
        self.firmware = firmware
        self.state = MenuInput(line=FEED, link=2, bluetooth_on=True, bluetooth=CONNECTED, paired=True,
                               volume=10, start_cause=b"power on")

    def update(self, press=0, seconds=0.01, **changes):
        self.state.now_us += int(seconds * 1e6)
        for name, value in changes.items():
            setattr(self.state, name, value)
        return self.firmware.menu_update(ctypes.byref(self.state), press)

    def show(self, first="", second="", agent=0, waits=False):
        """Set the text as the Bridge does."""
        text = SCREEN_FORMAT.pack(agent, waits, display_text(first) if first else b"",
                                  display_text(second) if second else b"")
        self.update(text=type(self.state.text)(*text))

    @property
    def screen(self):
        screen = Screen()
        self.firmware.menu_render(ctypes.byref(self.state), ctypes.byref(screen))
        rows = [bytes(row.value) for row in screen.rows]
        self.glyphs = screen.glyphs
        assert all(len(row) == 16 for row in rows)
        return *(row.decode("latin-1").rstrip(" ") for row in rows), screen.light

    @property
    def rows(self):
        return self.screen[:2]


def test_menu(firmware):
    panel = Panel(firmware)
    assert panel.update() == NONE
    assert panel.rows == ("Ready         BT", "Pick up to dial")
    assert panel.update(HOLD) == NONE

    panel.update(TAP)
    assert panel.rows == ("Bluetooth     ON", "Hold: turn off")
    assert panel.update(HOLD) == BLUETOOTH
    panel.update(bluetooth_on=False, link=0)
    assert panel.rows == ("Bluetooth    OFF", "Hold: turn on")
    panel.update(TAP)
    assert panel.rows == ("Ring test", "Hold: ring 5 s")
    assert panel.update(HOLD) == TEST_RING
    panel.update(phase=RING_TEST)
    assert panel.rows == ("Ring test", "Tap: stop")
    assert panel.update(TAP) == SILENCE
    panel.update(phase=IDLE)
    assert panel.rows == ("Ring test", "Hold: ring 5 s"), "The page stays."

    panel.update(TAP)
    assert panel.rows == ("Paired Mac   YES", "Hold: forget")
    assert panel.update(HOLD) == NONE
    assert panel.rows == ("Forget the Mac?", "Hold=yes  Tap=no")
    assert panel.update(TAP) == NONE
    assert panel.rows[0] == "Paired Mac   YES"
    panel.update(HOLD)
    assert panel.update(HOLD) == FORGET_MAC
    panel.update(paired=False)
    assert panel.rows == ("Paired Mac    NO", "Start RedPhone")
    assert panel.update(HOLD) == NONE
    assert panel.rows[0] == "Paired Mac    NO"

    panel.update(TAP)
    assert panel.rows == ("System info", "Hold: open")
    panel.update(HOLD)
    assert panel.rows == ("Feed  phone down", "No Mac    key: -")
    panel.update(TAP, lost_packets=5000)
    assert panel.rows == ("Lost 999 Bad   0", "Gaps   0 ADC   0")
    panel.update(TAP)
    assert panel.rows[1] == "Start: power on"
    panel.update(TAP)
    assert panel.rows[0] == "Feed  phone down"
    panel.update(HOLD)
    assert panel.rows[0] == "System info"
    panel.update(TAP)
    assert panel.rows == ("Bluetooth is off", "Connect USB")
    panel.update(bluetooth_on=True)
    assert panel.rows == ("Mac not found", "Start RedPhone")

    panel.update(TAP)
    panel.update(seconds=14.9)
    assert panel.rows[0] == "Bluetooth     ON"
    panel.update(seconds=0.2)
    assert panel.rows[0] == "Mac not found"


def test_screens_during_a_call(firmware):
    panel = Panel(firmware)
    panel.update(TAP)
    panel.update(phase=RINGS)
    assert panel.rows == ("Incoming call", "Tap: silence")
    assert panel.update(TAP) == SILENCE
    panel.update(phase=SILENCED)
    assert panel.rows == ("Incoming call", "Pick up to hear")

    panel.update(phase=DIALS, handset_up=True)
    assert panel.rows == ("Dial a number", "_")
    for count, key in enumerate(b"12*456", 1):
        panel.update(key_count=count, key=key)
    assert panel.rows == ("Dial a number", "456_")
    for count in range(7, 40):
        panel.update(key_count=count)
    assert panel.rows[1] == "456" + "6" * 12 + "_"

    panel.update(phase=TALKS)
    panel.update(seconds=135)
    assert panel.rows == ("On call    02:15", "Key: 6        BT")
    panel.update(TAP)
    assert panel.rows == ("Bluetooth     ON", "Hang up first")
    assert panel.update(HOLD) == NONE


def test_pairing_screens(firmware):
    panel = Panel(firmware)
    panel.update(bluetooth=CODE, code=1234)
    assert panel.rows == ("Code for the Mac", "001234")
    panel.update(TAP)
    panel.update(bluetooth=REFUSED)
    assert panel.rows == ("New Mac found", "Hold: replace")
    assert panel.update(HOLD) == NONE
    assert panel.rows == ("Forget the Mac?", "Hold=yes  Tap=no")
    assert panel.update(HOLD) == FORGET_MAC


def test_text_from_the_bridge(firmware):
    panel = Panel(firmware)
    panel.show("Claude question", "Мой сайт", agent=1)
    assert panel.rows == ("Ready         BT", "Pick up to dial"), "The text is only for calls."
    panel.update(phase=RINGS)
    assert panel.rows == ("Claude question", "Moy sayt")
    panel.update(phase=DIALS, handset_up=True)
    panel.show("Dial a number", "0: operator")
    assert panel.rows == ("Dial a number", "0: operator")
    panel.update(key_count=1, key=b"1")
    assert panel.rows == ("Dial a number", "1_")
    panel.show("Site", "1 last  2 new")
    assert panel.rows == ("Site", "1 last  2 new"), "The Bridge has the number."
    panel.update(phase=TALKS)
    assert panel.rows == ("Site", "1 last  2 new")

    figures = []
    for agent in (1, 2):
        panel.show("Site", agent=agent, waits=True)
        places = set()
        for _ in range(40):
            panel.update(seconds=0.3)
            first, second = panel.rows
            assert first == "Site" and len(second.lstrip(" ")) == 3
            places.add(len(second) - 3)
        assert places == set(range(14)), "The figure runs in the complete row."
        figures.append(panel.glyphs)
    assert figures[0] != figures[1]

    panel.update(link=0)
    assert panel.rows[0].startswith("On call"), "A lost Mac has no text."
    panel.update(link=2)
    panel.show()
    assert panel.rows[0].startswith("On call")


def saver_frames(firmware, seed):
    """Return the time, the rows and the glyph set of each change until the display goes off."""
    panel = Panel(firmware)
    panel.state.seed = seed
    panel.state.now_us = 1000 * 1_000_000
    panel.update(volume_turned=True)  # Start the time again. The library keeps its state.
    panel.update(volume_turned=False, seconds=59.99)
    assert panel.rows[0] == "Ready         BT"
    frames = []
    while True:
        panel.update()
        first, second, light = panel.screen
        if not light:
            return frames
        frame = (first, second), panel.glyphs
        if not frames or frames[-1][1:] != frame:
            frames.append((panel.state.now_us, *frame))


def test_screensaver_scenes(firmware):
    scenes, texts = set(), ""
    for seed in range(1, 6):
        frames = saver_frames(firmware, seed)
        steps = np.diff([time for time, _, _ in frames]) / 1e6
        assert steps.min() >= 0.54, "The figure moves slowly."
        assert len(set(steps.round(2))) > 10, "The time of a step is random."
        for (_, before, old), (_, after, new) in zip(frames, frames[1:]):
            assert old == new or (before == after == ("", "")), "A visible figure cannot change its set."
        for _, rows, glyphs in frames:
            scenes.add(glyphs)
            texts += "".join(rows)
            assert not (rows[0] and rows[1]), "One row stays empty."
    assert len(scenes) == 4 and "zZz" in texts and "\x0f\x0f" in texts  # Sleep, and two hearts
    assert saver_frames(firmware, 7) == saver_frames(firmware, 7) != saver_frames(firmware, 8)


def test_screensaver_wakes(firmware):
    panel = Panel(firmware)
    panel.update(seconds=61)
    assert panel.rows == ("", "")
    panel.update(TAP)
    assert panel.rows[0] == "Ready         BT", "The first press only wakes the display."
    panel.update(seconds=359.9)
    assert panel.screen[2]
    panel.update(seconds=0.1)
    assert panel.screen == ("", "", False)
    panel.update(phase=RINGS)
    assert panel.screen == ("Incoming call", "Tap: silence", True)
    assert panel.update(TAP) == SILENCE
    panel.update(phase=IDLE)
    panel.update(seconds=60)
    assert panel.rows == ("", "")
    panel.update(volume_turned=True)
    assert panel.rows == ("Volume 10", "\xff" * 10)
