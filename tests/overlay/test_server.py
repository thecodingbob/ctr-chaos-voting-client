import json
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from threading import Event
from urllib.parse import urlsplit

import pytest

from chaos_voting.overlay import Overlay, public_state
from chaos_voting.overlay.server import _Handler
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
    assert request(url, "/state", "POST")[0] == 501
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


def test_inflight_request_cannot_read_after_shutdown(source, monkeypatch):
    overlay, url = source
    ready, resume = Event(), Event()
    get = _Handler.do_GET

    def delayed_get(handler):
        ready.set()
        resume.wait(5)
        get(handler)

    monkeypatch.setattr(_Handler, "do_GET", delayed_get)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(request, url, "/state")
        try:
            assert ready.wait(5)
            overlay.close()
            overlay.update(SessionSnapshot(SessionState.STOPPED, "New session", None), None)
            overlay.start(0)
        finally:
            resume.set()
        status, _, body = pending.result()
        assert status == 503
        assert b"New session" not in body


def test_overlay_exposes_only_display_fields(source):
    overlay, url = source
    assert json.loads(request(url, "/state")[2])["status"] == "STOPPED"
    current = RoundSnapshot(RoundState.CLOSED, ("one", "two"), (1, 4), 123, "two", None)
    snapshot = SessionSnapshot(SessionState.WAITING_COMMAND, "Waiting for consumption", current)
    overlay.update(snapshot, "two")
    status, headers, body = request(url, "/state")
    assert status == 200 and headers.get_content_type() == "application/json"
    assert headers["Cache-Control"] == "no-store"
    assert "Access-Control-Allow-Origin" not in headers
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
