from datetime import UTC, datetime
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from chaos_voting.platform import PlatformIssue
from chaos_voting.runner import SessionRunner
from chaos_voting.session import Session as VotingSession
from chaos_voting.session import SessionState
from chaos_voting.twitch.eventsub import EventSubError
from chaos_voting.voting import RoundState


class Session:
    def __init__(self, calls, stop=None):
        self.calls = calls
        self.state = SessionState.STOPPED
        self.stop_event = stop

    def start(self, *, stop_requested):
        self.calls.append("start")
        self.state = SessionState.WAITING_CONNECTION

    def stop(self):
        self.calls.append("stop")
        self.state = SessionState.STOPPED

    def snapshot(self):
        return SimpleNamespace(state=self.state)

    def connection_changed(self, connected):
        pass

    def receiver_failed(self, error, delay):
        pass

    def vote_event(self, *args):
        pass

    def tick(self):
        self.calls.append("tick")
        if self.stop_event:
            self.stop_event.set()


class Receiver:
    def __init__(self, calls):
        self.calls = calls
        self.fail_connect = False
        self.fail_receive = False

    def open(self):
        self.calls.append("connect")
        if self.fail_connect:
            self.fail_connect = False
            raise EventSubError("failed")

    def receive(self):
        if self.fail_receive:
            self.fail_receive = False
            raise EventSubError("failed")
        return False

    def close(self):
        self.calls.append("disconnect")


def runner_for(session, receiver, **kwargs):
    return SessionRunner(session, receiver, **kwargs)


def test_retries_connection_and_collection_interruptions():
    calls, stop = [], Event()
    session = Session(calls, stop)
    receiver = Receiver(calls)
    receiver.fail_connect = receiver.fail_receive = True
    runner = runner_for(session, receiver, tick_interval=0.001, reconnect_interval=0.001)
    runner.run(stop)
    assert calls == ["start", "connect", "connect", "connect", "tick", "stop", "disconnect"]


def test_already_stopped_does_not_start():
    calls, stop = [], Event()
    stop.set()
    session = Session(calls)
    runner_for(session, Receiver(calls)).run(stop)
    assert not calls


@pytest.mark.parametrize("interval", [0, -1, float("inf"), float("nan")])
def test_invalid_intervals(interval):
    session = Session([])
    with pytest.raises(ValueError):
        runner_for(session, Receiver([]), tick_interval=interval)


def test_terminal_error_is_preserved():
    calls, stop = [], Event()
    session = Session(calls)
    receiver = Receiver(calls)

    def fail_tick():
        calls.append("tick")
        session.state = SessionState.ERROR

    session.tick = fail_tick
    runner_for(session, receiver).run(stop)
    assert calls == ["start", "connect", "tick", "disconnect"]
    assert session.state is SessionState.ERROR


def test_terminal_error_during_receive_is_not_hidden_by_disconnect():
    calls, stop = [], Event()
    session = Session(calls)
    receiver = Receiver(calls)

    def fail_receive():
        session.state = SessionState.ERROR
        raise EventSubError("interrupted")

    receiver.receive = fail_receive
    runner_for(session, receiver).run(stop)
    assert calls == ["start", "connect", "disconnect"]
    assert session.state is SessionState.ERROR


def test_start_failure_runs_cleanup():
    calls, stop = [], Event()
    session = Session(calls)

    def fail_start(*, stop_requested):
        calls.append("start")
        raise RuntimeError("startup failed")

    session.start = fail_start
    with pytest.raises(RuntimeError, match="startup failed"):
        runner_for(session, Receiver(calls)).run(stop)
    assert calls == ["start", "stop", "disconnect"]

def test_stop_during_receive_prevents_tick_and_publishes_final_state():
    calls, stop, states = [], Event(), []
    session = Session(calls)
    receiver = Receiver(calls)
    receiver.receive = stop.set
    runner_for(session, receiver, on_update=lambda snapshot: states.append(snapshot.state)).run(stop)
    assert calls == ["start", "connect", "stop", "disconnect"]
    assert states == [SessionState.WAITING_CONNECTION, SessionState.STOPPED]


@pytest.mark.parametrize("during_result", [False, True])
def test_stop_during_announcement_prevents_next_operation(during_result):
    stop, game, platform, receiver = Event(), Mock(), Mock(), Mock()
    game.command_pending.return_value = False
    game.read_effects.return_value = ("one", "two")
    clock = Mock()
    clock.monotonic.return_value = 0
    clock.utc_now.return_value = datetime(2026, 1, 1, tzinfo=UTC)
    session = VotingSession(game, platform, 20, clock=clock)

    def advance(delay):
        clock.monotonic.return_value += 20
        assert clock.monotonic.return_value <= 20

    stop.wait = advance
    receiver.open.side_effect = lambda: session.connection_changed(True)
    receiver.receive.return_value = False
    announcement = platform.announce_result if during_result else platform.announce_options
    announcement.side_effect = lambda _: stop.set()
    snapshots = []
    SessionRunner(session, receiver, on_update=snapshots.append).run(stop)
    final = snapshots[-1]
    assert final.state is SessionState.STOPPED
    game.submit.assert_not_called()
    platform.announce_options.assert_called_once()
    if during_result:
        platform.announce_result.assert_called_once()
        assert final.round.state is RoundState.CLOSED
        assert "no command submitted" in final.message
    else:
        assert final.round.state is RoundState.CANCELLED
        platform.announce_result.assert_not_called()
    receiver.close.assert_called_once()


def test_permanent_subscription_error_stops_without_retry():
    stop, receiver = Event(), Mock()
    session = VotingSession(Mock(), Mock(), 20)
    receiver.open.side_effect = EventSubError("private", issue=PlatformIssue.FORBIDDEN)
    stop.wait = Mock(side_effect=stop.set)
    SessionRunner(session, receiver).run(stop)
    assert session.state is SessionState.ERROR
    assert "permissions" in session.snapshot().message
    assert "private" not in session.snapshot().message
    receiver.open.assert_called_once()
    stop.wait.assert_not_called()


def test_rate_limit_wait_is_interruptible_and_visible():
    stop, receiver = Event(), Mock()
    session = VotingSession(Mock(), Mock(), 20)
    receiver.open.side_effect = EventSubError("private", issue=PlatformIssue.RATE_LIMIT, retry_after=42)
    stop.wait = Mock(side_effect=lambda delay: stop.set())
    snapshots = []
    SessionRunner(session, receiver, on_update=snapshots.append).run(stop)
    stop.wait.assert_called_once_with(42)
    assert snapshots[-2].state is SessionState.WAITING_CONNECTION
    assert "42 seconds" in snapshots[-2].message
    assert snapshots[-1].state is SessionState.STOPPED
    receiver.open.assert_called_once()
