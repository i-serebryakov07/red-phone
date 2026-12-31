"""The Bluetooth path of the station process, with a fake phone in place of the radio."""

from collections import namedtuple
import multiprocessing
import threading
from time import monotonic

import numpy as np

from redphone import ble
from redphone.station import (ADPCM, AUDIO, BLUETOOTH, CONTROL, DIAL_TONE, FEED, STATUS, STATUS_FORMAT, Compressor,
                              Parser, Port, pack)

Device = namedtuple("Device", "address")


class Scanner:
    @staticmethod
    async def find_device_by_filter(accept, timeout, service_uuids):
        return next((phone for phone in (Device("stranger"), Device("phone")) if accept(phone, None)), None)


class Phone:
    """Answers each control packet with a status, and each sound with the same sound."""

    last = None

    def __init__(self, device, disconnected, services):
        self.device, self.disconnected = device, disconnected
        self.parser, self.controls, self.sound = Parser(), [], b""
        Phone.last = self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        pass

    async def start_notify(self, output, receive):
        self.receive = receive

    async def write_gatt_char(self, characteristic, data, response):
        assert characteristic == ble.INPUT and len(data) <= 244, "One packet fits into one radio packet."
        for kind, payload, _ in self.parser.feed(data):
            assert kind != AUDIO, "The radio carries only compressed sound."
            if kind == CONTROL:
                self.controls.append(tuple(payload))
                status = STATUS_FORMAT.pack(FEED, 1, 0, b"\0", 0, 1, 0, 0, 0, 0, 0)
                self.receive(None, pack(STATUS, 0, status))
                self.receive(None, pack(ADPCM, 1, Compressor().pack(bytes(640))))
            elif kind == ADPCM:
                self.sound += Compressor.unpack(payload)


def wait(condition):
    end = monotonic() + 5
    while not condition():
        assert monotonic() < end
        threading.Event().wait(0.01)


def test_connection_through_bluetooth(monkeypatch, tmp_path):
    monkeypatch.setattr(ble, "BleakScanner", Scanner)
    monkeypatch.setattr(ble, "BleakClient", Phone)
    monkeypatch.setattr(ble, "KNOWN_PHONE", tmp_path / "phone")
    ble.KNOWN_PHONE.write_text("phone\n")
    monkeypatch.setattr("redphone.station.find_port", lambda: None)
    bridge, child = multiprocessing.Pipe()
    process = threading.Thread(target=Port(child, None).run)
    process.start()
    bridge.send(("request", FEED, True, DIAL_TONE))
    wait(lambda: Phone.last and (FEED, 1, 0, DIAL_TONE) in Phone.last.controls)
    assert Phone.last.device.address == "phone", "The Bridge ignores an unknown phone."

    messages = {}
    while not {"status", "audio"} <= messages.keys():
        assert bridge.poll(5)
        kind, value = bridge.recv()
        messages[kind] = value
    assert messages["status"].handset_up == 1 and messages["audio"] == bytes(640)

    samples = (8000 * np.sin(np.arange(640) / 5)).astype("<i2")
    bridge.send(("play", 1, samples.tobytes()))
    wait(lambda: len(Phone.last.sound) == samples.nbytes)
    assert np.abs(np.frombuffer(Phone.last.sound, "<i2")[100:] - samples[100:].astype(int)).max() < 1500

    first = Phone.last
    first.disconnected(first)
    wait(lambda: Phone.last is not first and Phone.last.controls)
    bridge.close()
    process.join(5)
    assert not process.is_alive()
    assert Phone.last.controls[-1] == (FEED, 0, 0, 0), "The ring stops when the Bridge stops."


def test_new_phone_replaces_the_known_phone(monkeypatch, tmp_path):
    monkeypatch.setattr(ble, "BleakScanner", Scanner)
    monkeypatch.setattr(ble, "BleakClient", Phone)
    monkeypatch.setattr(ble, "KNOWN_PHONE", tmp_path / "phone")
    ble.KNOWN_PHONE.write_text("phone")
    port = Port(None, BLUETOOTH)
    try:
        wait(port.find)
        assert ble.KNOWN_PHONE.read_text() == "stranger"
    finally:
        port.close_radio()
