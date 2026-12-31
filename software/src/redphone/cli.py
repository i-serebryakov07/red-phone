"""Commands for the Bridge and speech diagnostics."""

import argparse
from importlib.metadata import version
import json
import os
from pathlib import Path
import sys

from .models import STT, TTS

BRIDGE_HOST = "127.0.0.1"
DEFAULT_PORT = 8765


def port_number(value):
    port = int(value)
    if not 1024 <= port <= 65535:
        raise argparse.ArgumentTypeError("Use a port between 1024 and 65535.")
    return port


def serve(port, station, tailscale, debug):
    import socket

    import uvicorn

    from .access import tailscale_ip
    from .server import create_app
    from .store import DEFAULT_PATH, Store

    remote_ip = tailscale_ip() if tailscale else None
    if tailscale and remote_ip is None:
        sys.exit("Tailscale does not run. Run tailscale up, or start without --tailscale.")
    sockets = []
    for host in filter(None, (BRIDGE_HOST, remote_ip)):
        listener = socket.socket()
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind((host, port))
        except OSError as exc:
            sys.exit(f"Cannot use {host}:{port}: {exc.strerror}.")
        sockets.append(listener)
        print(f"RedPhone: http://{host}:{port}", flush=True)
    if station:
        from .station import Station

        station = Station(None if station == "auto" else station)
    debug_folder = None
    if debug:
        from .debug import FOLDER as debug_folder

        print(f"Debug mode: recordings and a log go to {debug_folder}", flush=True)
    mac_audio = None
    if station or debug:
        from .mac_audio import MacAudio, installed

        mac_audio = MacAudio() if installed() else None
    path = os.environ.get("REDPHONE_DB") or DEFAULT_PATH
    app = create_app(port, station=station or None, store=Store(path), remote_ip=remote_ip, agents=True,
                     debug_folder=debug_folder, voice_folder=DEFAULT_PATH.parent / "voice",
                     mac_audio=mac_audio)
    uvicorn.Server(uvicorn.Config(
        app, proxy_headers=False, access_log=False, timeout_graceful_shutdown=2, log_level="warning",
    )).run(sockets=sockets)


def main():
    parser = argparse.ArgumentParser(prog="redphone", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    bridge = commands.add_parser("serve")
    bridge.add_argument("--port", type=port_number, default=DEFAULT_PORT)
    bridge.add_argument("--tailscale", action="store_true",
                        help="Also accept paired devices on the Tailscale address of this Mac.")
    bridge.add_argument("--station", nargs="?", const="auto", metavar="DEVICE",
                       help="Connect the phone station. Without DEVICE, use the USB cable or the known phone on "
                            "Bluetooth. With bluetooth, connect a new phone.")
    bridge.add_argument("--debug", action="store_true",
                        help="Record the sound and a log, and show the debug page. Without --station, the page "
                             "has a virtual handset.")
    skill = commands.add_parser("skill", help="Let agents call you with the skill call-user.")
    skill.add_argument("action", choices=("on", "off", "status"))
    audio = commands.add_parser("mac-audio", help="Use the phone as a microphone and a speaker of the Mac.")
    audio.add_argument("action", choices=("install", "uninstall"))
    download = commands.add_parser("download-models")
    download.add_argument("models", nargs="*", metavar="MODEL", help="For example tinyasr. Default: the default models.")
    bench = commands.add_parser("benchmark")
    bench.add_argument("--stt-input", type=Path, required=True)
    bench.add_argument("--tts-output", type=Path, required=True)
    bench.add_argument("--text", default="What should we name the test branch?")
    bench.add_argument("--language", choices=("ru", "en"))
    bench.add_argument("--tts", choices=list(TTS), default="qwen")
    bench.add_argument("--stt", choices=list(STT), default="whisper")
    args = parser.parse_args()

    if args.command == "serve":
        serve(args.port, args.station, args.tailscale, args.debug)
    elif args.command == "skill":
        from .skill import SkillError, is_on, switch

        try:
            if args.action != "status":
                switch(args.action == "on")
        except SkillError as exc:
            sys.exit(str(exc))
        print(f"The skill call-user is {'on' if is_on() else 'off'}.")
    elif args.command == "mac-audio":
        from . import mac_audio

        getattr(mac_audio, args.action)()
    elif args.command == "download-models":
        from .speech import download_model

        known = {**TTS, **STT}
        if unknown := set(args.models) - set(known):
            sys.exit(f"Unknown model: {', '.join(unknown)}. Use {', '.join(known)}.")
        for name in args.models or ("qwen", "whisper"):
            download_model(known[name])
    elif args.command == "benchmark":
        from .speech import benchmark, SpeechError

        try:
            measurements = benchmark(args.tts_output, args.stt_input, args.text, args.language, args.tts, args.stt)
        except SpeechError as exc:
            sys.exit(str(exc))
        print(json.dumps({
            "versions": {name: version(name) for name in {TTS[args.tts].package, STT[args.stt].package, "mlx"}},
            "measurements": measurements,
        }, ensure_ascii=False, indent=2))
