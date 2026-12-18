"""Read-only loopback browser source for OBS."""

import json
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from math import ceil
from pathlib import Path
from threading import Event, Lock, Thread
from time import monotonic

from chaos_voting.session import SessionSnapshot, SessionState
from chaos_voting.voting import RoundState

logger = logging.getLogger(__name__)
_HOST = "127.0.0.1"
_PORT = 8765
_ASSETS = {
    "/": ("text/html", "overlay.html"),
    "/overlay.css": ("text/css", "overlay.css"),
    "/overlay.js": ("text/javascript", "overlay.js"),
    "/fonts.js": ("text/javascript", "fonts.js"),
}


def public_state(snapshot: SessionSnapshot, winner: str | None, now: float) -> dict:
    """Expose only viewer-facing fields. Never serialize the entire session."""
    current = snapshot.round
    state = {
        "status": snapshot.state.name,
        "message": snapshot.message,
        "winner": winner,
        "seconds": None,
        "options": [],
    }
    if current is None:
        return state
    if current.state is RoundState.CANCELLED:
        state["message"] = f"Vote cancelled. {snapshot.message}"
        return state
    if current.state is RoundState.OPEN and current.deadline is not None:
        state["seconds"] = max(0, ceil(current.deadline - now))
    state["options"] = [
        {"number": number, "name": option, "votes": count}
        for number, (option, count) in enumerate(zip(current.options, current.counts), 1)
    ]
    return state


class _Handler(BaseHTTPRequestHandler):
    timeout = 3

    def log_message(self, *args):
        # Request paths and headers are untrusted.
        pass

    def do_GET(self):
        if self.headers.get("Host") != self.server.authority:
            self.send_error(403)
        elif self.path in self.server.assets:
            self._send(*self.server.assets[self.path])
        elif self.path == "/state":
            self._send("application/json", json.dumps(self.server.read_state()).encode())
        else:
            self.send_error(404)

    def _send(self, content_type: str, data: bytes) -> None:
        # A browser may finish sending its request after this server was stopped.
        if self.server.closed.is_set():
            self.send_error(503)
            return
        self.send_response(200)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; "
                         "style-src 'self'; connect-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)


class _Server(ThreadingHTTPServer):
    allow_reuse_address = False
    allow_reuse_port = False

    def handle_error(self, request, client_address):
        logger.debug("Overlay request interrupted")


class Overlay:
    def __init__(self) -> None:
        self._lock = Lock()
        self._snapshot = SessionSnapshot(SessionState.STOPPED, "Session stopped", None)
        self._winner: str | None = None
        self._server: _Server | None = None

    def update(self, snapshot: SessionSnapshot, winner: str | None) -> None:
        with self._lock:
            self._snapshot, self._winner = snapshot, winner

    def _read_state(self) -> dict:
        with self._lock:
            return public_state(self._snapshot, self._winner, monotonic())

    def start(self, port: int = _PORT) -> str:
        if self._server is None:
            assets = {
                route: (mime, Path(__file__).with_name(filename).read_bytes())
                for route, (mime, filename) in _ASSETS.items()
            }
            server = _Server((_HOST, port), _Handler)
            server.closed = Event()
            server.authority = f"{_HOST}:{server.server_port}"
            server.assets = assets
            server.read_state = self._read_state
            self._thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05},
                                  name="OBS overlay", daemon=True)
            try:
                self._thread.start()
            except RuntimeError:
                server.server_close()
                raise
            self._server = server
            logger.info("OBS overlay listening on %s", server.authority)
        return f"http://{self._server.authority}/"

    def close(self) -> None:
        if self._server is not None:
            self._server.closed.set()
            self._server.shutdown()
            self._thread.join()
            self._server.server_close()
            self._server = None
            logger.info("OBS overlay stopped")
