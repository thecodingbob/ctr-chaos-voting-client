import io
import json
import logging
import traceback
from datetime import UTC, datetime
from urllib.error import HTTPError

import pytest

from chaos_voting.clock import Clock
from chaos_voting.game.files import GameFiles
from chaos_voting.platform import PlatformIssue
from chaos_voting.session import Session, SessionState
from chaos_voting.twitch.access import TwitchAccess
from chaos_voting.twitch.audience import VoteAudience
from chaos_voting.twitch.auth import TwitchCredentials
from chaos_voting.twitch.eventsub import EventSubClock, EventSubError, TwitchEventSub
from chaos_voting.voting import RoundState


def message(kind, payload=None, **metadata):
    return json.dumps({"metadata": {"message_type": kind, **metadata}, "payload": payload or {}})


WELCOME = message("session_welcome", {"session": {"id": "session", "keepalive_timeout_seconds": 10}},
                  message_timestamp="2026-11-06T10:00:00Z")


class Socket:
    def __init__(self, *messages):
        self.messages = list(messages)
        self.closed = False

    def recv(self, *, timeout):
        if not self.messages:
            raise TimeoutError
        return self.messages.pop(0)

    def close(self):
        self.closed = True


def notification(event_id="event", text="1", user="private-user", **fields):
    return message("notification", {"event": {"broadcaster_user_id": "123",
                   "chatter_user_id": user, "message": {"text": text}, **fields}},
                   message_id=event_id, message_timestamp="2026-11-06T10:00:00Z",
                   subscription_type="channel.chat.message")


def setup(*messages, response=None, clock=lambda: 0, audience=VoteAudience.EVERYONE,
          token="secret-token", event_clock=None):
    socket = Socket(WELCOME, *messages)
    events, requests = [], []

    def subscribe(request, *, timeout):
        requests.append(request)
        return io.BytesIO(json.dumps(response or {"data": [{"status": "enabled"}]}).encode())

    receiver = TwitchEventSub("client", token, "123", on_connection=events.append,
                              audience=audience, event_clock=event_clock,
                              on_message=lambda user, text, event_id, timestamp:
                              events.append((user, text, event_id, timestamp)),
                              connector=lambda *args, **kwargs: socket, opener=subscribe, clock=clock)
    return receiver, socket, events, requests


def test_reconnect_uses_rotated_access_and_revocation_invalidates_it():
    access = TwitchAccess(TwitchCredentials("123", "login", 60, "old", "first"), 0, clock=lambda: 0)
    revoked = message("revocation", {"subscription": {"status": "authorization_revoked"}})
    receiver, _, events, requests = setup(WELCOME, revoked, token=access)
    receiver.open()
    access.update(TwitchCredentials("123", "login", 60, "new", "second"), 0)
    receiver.close()
    receiver.open()
    assert [r.get_header("Authorization") for r in requests] == ["Bearer old", "Bearer new"]
    with pytest.raises(EventSubError):
        receiver.receive()
    assert access.current() is None
    assert events == [True, False, True, False]


@pytest.mark.parametrize(("audience", "accepted"), [
    (VoteAudience.SUBSCRIBERS, ["subscriber", "founder", "both"]),
    (VoteAudience.VIPS, ["vip", "both"]),
    (VoteAudience.SUBSCRIBERS_OR_VIPS, ["subscriber", "founder", "vip", "both"]),
])
def test_badges_checked_for_each_message_from_same_user(audience, accepted):
    messages = [
        notification(name, badges=[{"set_id": name, "id": "1"}])
        for name in ("subscriber", "founder", "vip", "moderator", "broadcaster", "sub-gifter")
    ]
    messages.extend([
        notification("missing"),
        notification("empty", badges=[], source_badges=[{"set_id": "subscriber"}]),
        notification("invalid", badges={"set_id": "vip"}),
        notification("bad-entry", badges=[None, {}, {"set_id": []}]),
        notification("both", badges=[{"set_id": "vip"}, {"set_id": "subscriber"}]),
    ])
    receiver, _, events, _ = setup(*messages, audience=audience)
    receiver.open()
    for _ in messages:
        assert receiver.receive()
    assert events[0] is True
    assert [event[2] for event in events[1:]] == accepted
    receiver.close()


def test_round_clock_tracks_twitch_time_across_reconnect(monkeypatch):
    clock = EventSubClock()
    now = 15
    monkeypatch.setattr(clock, "monotonic", lambda: now)
    welcome = json.loads(WELCOME)
    welcome["metadata"]["message_timestamp"] = "2026-11-06T10:01:00Z"
    receiver, _, _, _ = setup(json.dumps(welcome), event_clock=clock)
    receiver.open()
    now += 3
    assert clock.utc_now() == datetime(2026, 11, 6, 10, 0, 3, tzinfo=UTC)
    receiver.close()
    receiver.open()
    assert clock.utc_now() == datetime(2026, 11, 6, 10, 1, tzinfo=UTC)
    receiver.close()


def test_subscribe_receive_and_disconnect(caplog):
    receiver, socket, events, requests = setup(notification(), notification())
    with caplog.at_level(logging.DEBUG):
        receiver.open()
        assert receiver.receive()
        assert receiver.receive()
        assert not receiver.receive()
        receiver.close()
    body = json.loads(requests[0].data)
    assert body["condition"] == {"broadcaster_user_id": "123", "user_id": "123"}
    assert body["transport"]["session_id"] == "session"
    event = ("private-user", "1", "event", datetime(2026, 11, 6, 10, tzinfo=UTC))
    assert events == [True, event, event, False]
    assert socket.closed
    assert "secret-token" not in caplog.text
    assert "private-user" not in caplog.text


@pytest.mark.parametrize("bad", [
    "not json", message("revocation"), message("session_reconnect"),
    notification(user=""), message("notification", {}, subscription_type="channel.chat.message"),
    message("notification", {"event": {"broadcaster_user_id": "123", "chatter_user_id": "u",
                                       "message": {"text": "1"}}}, message_id="id",
            message_timestamp="2026-11-06T10:00:00", subscription_type="channel.chat.message"),
])
def test_interruption_notifies_before_error(bad):
    receiver, socket, events, _ = setup(bad)
    receiver.open()
    with pytest.raises(EventSubError):
        receiver.receive()
    assert events == [True, False]
    assert socket.closed


def test_disconnect_callback_failure_is_reported_and_socket_closed():
    socket = Socket(WELCOME)

    def connection(connected):
        if not connected:
            raise RuntimeError("private payload")

    receiver = TwitchEventSub("client", "token", "123", on_connection=connection,
                              on_message=lambda *_: None, connector=lambda *a, **k: socket,
                              opener=lambda *a, **k: io.BytesIO(b'{"data":[{"status":"enabled"}]}'))
    receiver.open()
    with pytest.raises(EventSubError, match="disconnect callback failed") as error:
        receiver.close()
    assert "private payload" not in "".join(traceback.format_exception(error.value))
    assert socket.closed


@pytest.mark.parametrize("frame", [message("session_keepalive"), notification()])
def test_queued_frame_at_keepalive_boundary_resets_deadline(frame):
    now = [0.0]
    receiver, socket, events, _ = setup(clock=lambda: now[0])
    receiver.open()
    for delay in (10, 10.1, 10.05):
        now[0] += delay
        socket.messages.append(frame)
        assert receiver.receive()
        assert not receiver.receive()
    assert False not in events
    assert not socket.closed


def test_receive_crossing_deadline_waits_for_delayed_keepalive():
    now = [0.0]
    receiver, socket, events, _ = setup(clock=lambda: now[0])
    receiver.open()
    now[0] = 9.5
    waits = []

    def delayed_frame(*, timeout):
        waits.append(timeout)
        if len(waits) == 1:
            now[0] += timeout
            raise TimeoutError
        now[0] += 0.3
        return message("session_keepalive")

    socket.recv = delayed_frame
    assert receiver.receive(timeout=1)
    assert waits == [0.5, 2.0]
    assert events == [True]


def test_keepalive_grace_is_bounded_even_with_queued_frames():
    now = [0.0]
    receiver, socket, events, _ = setup(notification(), clock=lambda: now[0])
    receiver.open()
    now[0] = 12.1
    with pytest.raises(EventSubError, match="keepalive timed out"):
        receiver.receive()
    assert events == [True, False]
    assert socket.closed


def test_keepalive_timeout_disconnects():
    now = [0]
    receiver, _, events, _ = setup(message("session_keepalive"), clock=lambda: now[0])
    receiver.open()
    now[0] = 9
    receiver.receive()
    now[0] = 18
    assert not receiver.receive()
    now[0] = 19
    with pytest.raises(EventSubError):
        receiver.receive()
    assert events == [True, False]


@pytest.mark.parametrize(("code", "issue", "retryable"), [
    (400, PlatformIssue.REJECTED, False),
    (401, PlatformIssue.AUTHORIZATION, False),
    (403, PlatformIssue.FORBIDDEN, False),
    (429, PlatformIssue.RATE_LIMIT, True),
    (503, PlatformIssue.UNAVAILABLE, True),
])
def test_subscription_failure_does_not_report_connected(code, issue, retryable, monkeypatch):
    monkeypatch.setattr("chaos_voting.twitch.errors.time", lambda: 100.25)
    socket = Socket(WELCOME)
    events = []

    def fail(*args, **kwargs):
        raise HTTPError("url", code, "secret", {"Ratelimit-Reset": "142"}, None)

    receiver = TwitchEventSub("client", "token", "123", on_connection=events.append,
                              on_message=lambda *_: None, connector=lambda *a, **k: socket,
                              opener=fail)
    with pytest.raises(EventSubError) as error:
        receiver.open()
    assert error.value.issue is issue
    assert error.value.retryable is retryable
    assert error.value.retry_after == (42 if code == 429 else None)
    assert "secret" not in str(error.value)
    assert events == []
    assert socket.closed


def test_message_callback_failure_disconnects():
    socket = Socket(WELCOME, notification())
    events = []

    def fail(*args):
        raise RuntimeError("private payload")

    receiver = TwitchEventSub("client", "token", "123", on_connection=events.append,
                              on_message=fail, connector=lambda *a, **k: socket,
                              opener=lambda *a, **k: io.BytesIO(b'{"data":[{"status":"enabled"}]}'))
    receiver.open()
    with pytest.raises(EventSubError):
        receiver.receive()
    assert events == [True, False]
    assert socket.closed


def test_connection_callback_failure_closes_socket():
    socket = Socket(WELCOME)

    def fail(connected):
        raise RuntimeError("private")

    receiver = TwitchEventSub("client", "token", "123", on_connection=fail,
                              on_message=lambda *_: None, connector=lambda *a, **k: socket,
                              opener=lambda *a, **k: io.BytesIO(b'{"data":[{"status":"enabled"}]}'))
    with pytest.raises(EventSubError):
        receiver.open()
    assert socket.closed


def test_receiver_and_session_round_transition_and_disconnect(tmp_path, monkeypatch):
    (tmp_path / "effects").write_text("one\ntwo\n", encoding="utf-8")
    now = [0.0]
    fast_pc = datetime(2026, 11, 6, 10, 0, 5, tzinfo=UTC)
    monkeypatch.setattr(Clock, "utc_now", lambda self: fast_pc)

    class Platform:
        def announce_options(self, options):
            pass

        def announce_result(self, winner):
            pass

    clock = EventSubClock()
    monkeypatch.setattr(clock, "monotonic", lambda: now[0])
    session = Session(GameFiles(tmp_path), Platform(), 10, clock=clock)
    replay = json.loads(notification())
    replay["metadata"]["message_timestamp"] = "2026-11-06T10:00:10Z"
    socket = Socket(WELCOME, notification(), notification(), json.dumps(replay), message("revocation"))
    receiver = TwitchEventSub("client", "token", "123", event_clock=clock,
                              on_connection=session.connection_changed,
                              on_message=session.vote_event, connector=lambda *a, **k: socket,
                              opener=lambda *a, **k: io.BytesIO(b'{"data":[{"status":"enabled"}]}'))
    session.start()
    receiver.open()
    session.tick()
    receiver.receive()
    receiver.receive()
    assert session.snapshot().round.counts == (1, 0)
    now[0] = 10
    session.tick()
    (tmp_path / "command").unlink()
    session.tick()
    receiver.receive()
    assert session.snapshot().round.counts == (0, 0)
    with pytest.raises(EventSubError):
        receiver.receive()
    assert session.snapshot().state is SessionState.WAITING_CONNECTION
    assert session.snapshot().round.state is RoundState.CANCELLED
