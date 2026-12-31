"""Decide who can use the Bridge: a browser on this Mac, or a paired device."""

from hashlib import sha256
import secrets
import subprocess
from time import monotonic

from starlette.requests import HTTPConnection

LOOPBACK = "127.0.0.1"
COOKIE = "redphone_device"
CODE_SECONDS = 300
CODE_ATTEMPTS = 5


def tailscale_ip():
    """Return the Tailscale address of this Mac, or None if Tailscale does not run."""
    try:
        done = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=5)
        up = subprocess.run(["tailscale", "status"], capture_output=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    address = done.stdout.strip().splitlines()
    return address[0] if done.returncode == 0 and up.returncode == 0 and address else None


def digest(token):
    return sha256(token.encode()).hexdigest()


class Access:
    def __init__(self, store, port, remote_ip=None):
        self.store = store
        self.port = port
        self.remote_ip = remote_ip
        self.local_hosts = {f"{LOOPBACK}:{port}", f"localhost:{port}"}
        self.hosts = self.local_hosts | ({f"{remote_ip}:{port}"} if remote_ip else set())
        self.code: str | None = None
        self.code_until = 0.0
        self.attempts = 0

    def known_host(self, connection: HTTPConnection):
        """A fixed list of hosts stops DNS rebinding."""
        return connection.headers.get("host") in self.hosts

    def same_origin(self, connection: HTTPConnection):
        return connection.headers.get("origin") == f"http://{connection.headers.get('host')}"

    def is_local(self, connection: HTTPConnection):
        # The peer address is the proof. A remote client can send any Host header.
        client = connection.client
        return client is not None and client.host == LOOPBACK and connection.headers.get("host") in self.local_hosts

    def device(self, connection: HTTPConnection):
        token = connection.cookies.get(COOKIE)
        return self.store.device(digest(token)) if token else None

    def allowed(self, connection: HTTPConnection):
        return self.is_local(connection) or self.device(connection) is not None

    # Pairing

    def new_code(self):
        self.code = f"{secrets.randbelow(10 ** 6):06}"
        self.code_until = monotonic() + CODE_SECONDS
        self.attempts = 0
        return self.code

    def pair(self, code, name):
        """Return a token for a correct code. The code works one time."""
        if self.code is None or monotonic() > self.code_until:
            self.code = None
            return None
        if not secrets.compare_digest(self.code.encode(), code.encode()):
            self.attempts += 1
            if self.attempts >= CODE_ATTEMPTS:
                self.code = None
            return None
        self.code = None
        token = secrets.token_urlsafe(32)
        self.store.add_device(name, digest(token))
        return token


def device_name(user_agent):
    for part, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
                       ("Macintosh", "Mac"), ("Windows", "Windows"), ("Linux", "Linux")):
        if part in user_agent:
            return name
    return "Browser"
