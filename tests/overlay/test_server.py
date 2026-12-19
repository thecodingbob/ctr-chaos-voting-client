import asyncio
import json
from http.client import HTTPConnection, RemoteDisconnected
from time import monotonic
from urllib.parse import urlsplit

import pytest
from websockets.asyncio.client import connect as async_connect
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import connect

from chaos_voting.overlay import Overlay, public_state
from chaos_voting.session import SessionSnapshot, SessionState
from chaos_voting.voting import RoundSnapshot, RoundState


def request(url, path, method="GET", headers=None):
    connection = HTTPConnection(urlsplit(url).netloc, timeout=3)
    try:
        connection.request(method, path, headers=headers or {})
        response = connection.getresponse()
        return response.status, response.headers, response.read()
    finally:
        connection.close()


@pytest.fixture
def source():
    overlay = Overlay()
    try:
        yield overlay, overlay.start(0)
    finally:
        overlay.close()


def test_local_source_is_read_only_and_restarts(source):
    overlay, url = source
    assert urlsplit(url).hostname == "127.0.0.1"
    assert overlay.start() == url
    status, headers, page = request(url, "/")
    assert status == 200 and headers.get_content_type() == "text/html"
    assert b'/overlay.css' in page and b'/overlay.js' in page
    assert "unsafe-inline" not in headers["Content-Security-Policy"]
    assert request(url, "/server.py")[0] == 404
    with pytest.raises((RemoteDisconnected, ConnectionResetError)):
        request(url, "/state", "POST")
    assert request(url, "/state")[0] == 403
    assert headers["Cache-Control"] == "no-store"
    assert "Access-Control-Allow-Origin" not in headers
    assert request(url, "/state", headers={"Host": "example.org"})[0] == 403
    assert request(url, "/../README.md")[0] == 404
    assert request(url, "/start")[0] == 404
    overlay.close()
    overlay.close()
    with pytest.raises(OSError):
        request(url, "/state")
    assert overlay.start(urlsplit(url).port) == url


def test_overlay_assets(source):
    _, url = source
    for path, mime, marker in [
        ("/overlay.css", "text/css", b"pixelated"),
        ("/overlay.js", "text/javascript", b"/state"),
        ("/fonts.js", "text/javascript", b"export const large"),
    ]:
        status, headers, body = request(url, path)
        assert status == 200 and headers.get_content_type() == mime
        assert marker in body


def stream(url):
    return connect(f"ws://{urlsplit(url).netloc}/state", origin=url.rstrip("/"),
                   proxy=None, open_timeout=3, close_timeout=1)


@pytest.mark.parametrize("origin", [None, "https://example.org", "null"])
def test_foreign_origins_are_rejected(source, origin):
    _, url = source

    # Avoid a Windows race between the sync client's reader and failed handshake cleanup.
    async def handshake():
        async with async_connect(f"ws://{urlsplit(url).netloc}/state", origin=origin, proxy=None):
            pytest.fail("Unexpected WebSocket connection")

    with pytest.raises(InvalidStatus) as exc:
        asyncio.run(handshake())
    assert exc.value.response.status_code == 403


def test_read_only_stream_and_restart(source):
    overlay, url = source
    with stream(url) as old:
        assert json.loads(old.recv(3))["status"] == "STOPPED"
        overlay.close()
        overlay.update(SessionSnapshot(SessionState.STOPPED, "New session", None), None)
        assert overlay.start(urlsplit(url).port) == url
        with pytest.raises(ConnectionClosed):
            old.recv(3)
    with stream(url) as new:
        assert json.loads(new.recv(3))["message"] == "New session"
        new.send("start")
        with pytest.raises(ConnectionClosed):
            new.recv(3)
        assert new.close_code == 1008


def test_closed_server_loop_cannot_break_desktop_updates(source):
    overlay, url = source
    server = overlay._server
    server.loop.call_soon_threadsafe(server.stop.set)
    overlay._thread.join(3)
    assert not overlay._thread.is_alive()
    overlay.update(SessionSnapshot(SessionState.STOPPED, "Recovered", None), None)
    overlay.close()
    overlay.start(urlsplit(url).port)
    with stream(url) as client:
        assert json.loads(client.recv(3))["message"] == "Recovered"


def test_busy_port_does_not_prevent_later_start(source):
    _, url = source
    other = Overlay()
    try:
        with pytest.raises(RuntimeError):
            other.start(urlsplit(url).port)
        with stream(other.start(0)) as client:
            assert json.loads(client.recv(3))["status"] == "STOPPED"
    finally:
        other.close()


def test_countdown_without_votes(source):
    overlay, url = source
    with stream(url) as client:
        client.recv(3)
        current = RoundSnapshot(RoundState.OPEN, ("a", "b"), (0, 0), monotonic() + 0.5, None, None)
        overlay.update(SessionSnapshot(SessionState.VOTING, "Open", current), None)
        assert json.loads(client.recv(3))["seconds"] == 1
        assert json.loads(client.recv(3))["seconds"] == 0


def test_overlay_exposes_only_display_fields(source):
    overlay, url = source
    current = RoundSnapshot(RoundState.CLOSED, ("one", "two"), (1, 4), 123, "two", None)
    snapshot = SessionSnapshot(SessionState.WAITING_COMMAND, "Waiting for consumption", current)
    with stream(url) as first, stream(url) as second:
        assert first.recv(3) == second.recv(3)
        overlay.update(snapshot, "two")
        body = first.recv(3)
        assert body == second.recv(3)
        overlay.update(snapshot, "two")
        overlay.update(SessionSnapshot(SessionState.STOPPED, "Stopped", None), "two")
        assert json.loads(first.recv(3))["status"] == "STOPPED"
    assert json.loads(body) == {
        "status": "WAITING_COMMAND", "message": snapshot.message, "winner": "two",
        "seconds": None, "options": [
            {"number": 1, "name": "one", "votes": 1},
            {"number": 2, "name": "two", "votes": 4},
        ],
    }


def test_countdown_and_cancellation():
    current = RoundSnapshot(RoundState.OPEN, ("a", "b", "c"), (1, 0, 0), 10, None, None)
    snapshot = SessionSnapshot(SessionState.VOTING, "Open", current)
    assert public_state(snapshot, None, 7.5)["seconds"] == 3
    assert public_state(snapshot, None, 11)["seconds"] == 0
    cancelled = RoundSnapshot(RoundState.CANCELLED, ("a", "b"), (1, 0), 10, None, "Lost chat")
    snapshot = SessionSnapshot(SessionState.WAITING_CONNECTION, "Reconnecting", cancelled)
    state = public_state(snapshot, "previous", 9)
    assert "cancelled" in state["message"] and "Reconnecting" in state["message"]
    assert state["options"] == [] and state["seconds"] is None
    assert state["winner"] == "previous"
