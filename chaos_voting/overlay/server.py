"""Read-only loopback browser source for OBS."""

import asyncio
import json
import logging
from concurrent.futures import Future
from http import HTTPStatus
from math import ceil
from pathlib import Path
from threading import Thread
from time import monotonic

from websockets.asyncio.server import ServerConnection, broadcast, serve
from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Request, Response

from chaos_voting.session import SessionSnapshot, SessionState
from chaos_voting.voting import RoundState

logger = logging.getLogger(__name__)
# Handshake logs can contain arbitrary request data.
_transport_log = logging.getLogger(f"{__name__}.transport")
_transport_log.disabled = True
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


class _Server:
    """One listener lifetime. Only the server loop touches connections and timers."""

    def __init__(self, snapshot: SessionSnapshot, winner: str | None) -> None:
        self.assets = {
            route: (mime, Path(__file__).with_name(filename).read_bytes())
            for route, (mime, filename) in _ASSETS.items()
        }
        self.snapshot = snapshot
        self.winner = winner
        self.clients: set[ServerConnection] = set()
        self.timer: asyncio.TimerHandle | None = None
        self.payload = ""
        self.ready: Future[str] = Future()

    def run(self, port: int) -> None:
        try:
            asyncio.run(self._listen(port))
        except Exception:  # noqa: BLE001 - always release the waiting UI without leaking request data
            if not self.ready.done():
                self.ready.set_exception(RuntimeError("OBS overlay could not start"))
            else:
                logger.error("OBS overlay server stopped unexpectedly")

    async def _listen(self, port: int) -> None:
        self.loop = asyncio.get_running_loop()
        self.stop = asyncio.Event()
        async with serve(
            self._stream, _HOST, port, process_request=self._request, logger=_transport_log,
            compression=None, max_size=1024, open_timeout=1, close_timeout=0.5,
            ping_interval=5, ping_timeout=5, server_header=None,
        ) as server:
            self.authority = f"{_HOST}:{server.sockets[0].getsockname()[1]}"
            self._publish()
            self.ready.set_result(f"http://{self.authority}/")
            await self.stop.wait()
            if self.timer:
                self.timer.cancel()

    def _request(self, connection: ServerConnection, request: Request) -> Response | None:
        if request.headers.get_all("Host") != [self.authority]:
            return connection.respond(HTTPStatus.FORBIDDEN, "Invalid host")
        if request.path == "/state":
            if request.headers.get_all("Origin") != [f"http://{self.authority}"]:
                return connection.respond(HTTPStatus.FORBIDDEN, "Invalid origin")
            return None
        if request.path not in self.assets:
            return connection.respond(HTTPStatus.NOT_FOUND, "Not found")
        mime, data = self.assets[request.path]
        headers = Headers()
        headers["Connection"] = "close"
        headers["Content-Type"] = f"{mime}; charset=utf-8"
        headers["Content-Length"] = str(len(data))
        headers["Cache-Control"] = "no-store"
        headers["X-Content-Type-Options"] = "nosniff"
        headers["Cross-Origin-Resource-Policy"] = "same-origin"
        headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self'; style-src 'self'; "
            f"connect-src ws://{self.authority}; frame-ancestors 'none'"
        )
        return Response(HTTPStatus.OK, "OK", headers, data)

    async def _stream(self, connection: ServerConnection) -> None:
        self.clients.add(connection)
        try:
            await connection.send(self.payload)
            await connection.recv()
            await connection.close(1008, "Read-only overlay")
        except ConnectionClosed:
            pass
        finally:
            self.clients.discard(connection)

    def update(self, snapshot: SessionSnapshot, winner: str | None) -> None:
        self.snapshot, self.winner = snapshot, winner
        if self.timer:
            self.timer.cancel()
        self._publish()

    def _publish(self) -> None:
        state = public_state(self.snapshot, self.winner, monotonic())
        payload = json.dumps(state)
        if payload != self.payload:
            self.payload = payload
            broadcast(self.clients, payload)
        # Wake at the next visible second even if no votes arrive.
        seconds = state["seconds"]
        if seconds:
            deadline = self.snapshot.round.deadline
            delay = deadline - monotonic() - (seconds - 1)
            self.timer = self.loop.call_later(delay, self._publish)


class Overlay:
    """Desktop-thread controls for the optional local browser source."""

    def __init__(self) -> None:
        self._snapshot = SessionSnapshot(SessionState.STOPPED, "Session stopped", None)
        self._winner: str | None = None
        self._server: _Server | None = None

    def update(self, snapshot: SessionSnapshot, winner: str | None) -> None:
        if (snapshot, winner) == (self._snapshot, self._winner):
            return
        self._snapshot, self._winner = snapshot, winner
        server = self._server
        if server is not None:
            try:
                server.loop.call_soon_threadsafe(server.update, snapshot, winner)
            except RuntimeError:
                # The listener exited unexpectedly. Keep the voting UI operational.
                self._server = None

    def start(self, port: int = _PORT) -> str:
        if self._server is None or not self._thread.is_alive():
            server = _Server(self._snapshot, self._winner)
            self._thread = Thread(target=server.run, args=(port,), name="OBS overlay", daemon=True)
            self._thread.start()
            self._url = server.ready.result()
            self._server = server
            logger.info("OBS overlay listening on %s", server.authority)
        return self._url

    def close(self) -> None:
        server = self._server
        if server is not None:
            try:
                server.loop.call_soon_threadsafe(server.stop.set)
            except RuntimeError:
                pass  # The server loop already closed.
            self._thread.join()
            self._server = None
            logger.info("OBS overlay stopped")
