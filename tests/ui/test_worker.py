from datetime import UTC, datetime
from functools import partial
from threading import Event
from unittest.mock import Mock

from chaos_voting.runner import SessionRunner
from chaos_voting.session import SessionState
from chaos_voting.twitch.access import TwitchAccess
from chaos_voting.twitch.audience import VoteAudience
from chaos_voting.twitch.auth import TwitchCredentials
from chaos_voting.ui.ui import round_details
from chaos_voting.ui.worker import SessionWorker
from chaos_voting.voting import RoundResult

CREDENTIALS = TwitchAccess(TwitchCredentials("id", "login", 60, "access", "refresh"), 0,
                           clock=lambda: 0)


def test_worker_round_to_pending_command(tmp_path, monkeypatch):
    (tmp_path / "effects").write_text("one\ntwo\nthree")
    worker = SessionWorker()
    clock = Mock()
    clock.monotonic.return_value = 10
    clock.utc_now.return_value = datetime.now(UTC)
    chat = Mock()
    voted, submitted, advance = Event(), Event(), Event()

    class Receiver:
        calls = 0

        def __init__(self, *args, audience, on_connection, on_message, event_clock):
            assert event_clock is clock
            assert args[1] is CREDENTIALS
            assert audience is VoteAudience.SUBSCRIBERS
            self.open = lambda: on_connection(True)
            self.vote = on_message

        def receive(self):
            self.calls += 1
            if self.calls == 2:
                self.vote("viewer", "2", "message", clock.utc_now())
            elif self.calls == 3:
                voted.set()
                advance.wait(5)
                clock.monotonic.return_value = 30
            elif self.calls == 4:
                submitted.set()
                worker.stop.wait(5)
            return False

        def close(self):
            pass

    platform = Mock(return_value=chat)
    monkeypatch.setattr("chaos_voting.ui.worker.TwitchPlatform", platform)
    monkeypatch.setattr("chaos_voting.ui.worker.EventSubClock", lambda: clock)
    monkeypatch.setattr("chaos_voting.ui.worker.TwitchEventSub", Receiver)
    monkeypatch.setattr("chaos_voting.ui.worker.SessionRunner", partial(SessionRunner, tick_interval=0.001))
    worker.start(tmp_path, 20, "client", CREDENTIALS, audience=VoteAudience.SUBSCRIBERS)
    try:
        assert voted.wait(5)
        assert platform.call_args.kwargs["audience"] is VoteAudience.SUBSCRIBERS
        assert platform.call_args.args[1] is CREDENTIALS
        snapshot, winner = worker.read()
        assert snapshot.state is SessionState.VOTING
        assert snapshot.round.counts == (0, 1, 0)
        choice = snapshot.round.options[1]
        details = round_details(snapshot, winner, snapshot.round.remaining_seconds(12.5))
        assert "18 s remaining" in details
        assert f"2. {choice}" in details
        advance.set()
        assert submitted.wait(5)
        snapshot, winner = worker.read()
        assert snapshot.state is SessionState.WAITING_COMMAND
        assert winner == choice
        chat.announce_result.assert_called_once_with(RoundResult(choice, 1, 1, False))
    finally:
        worker.stop.set()
        advance.set()
        worker._thread.join(5)
    assert not worker.is_alive()
    assert worker.read()[0].state is SessionState.STOPPED
    assert (tmp_path / "command").read_text() == choice


def test_worker_redacts_unexpected_errors(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr("chaos_voting.ui.worker.SessionRunner", Mock(side_effect=RuntimeError("secret")))
    worker = SessionWorker()
    worker.start(tmp_path, 20, "client", CREDENTIALS)
    worker._thread.join(5)
    snapshot, _ = worker.read()
    assert snapshot.state is SessionState.ERROR
    assert "secret" not in snapshot.message + caplog.text


def test_preview_worker_requires_neither_twitch_nor_files(monkeypatch):
    from chaos_voting.simulation import Simulation

    worker = SessionWorker()
    adapters = Mock(side_effect=AssertionError("External adapter used during preview"))
    for name in ("GameFiles", "TwitchPlatform", "TwitchEventSub"):
        monkeypatch.setattr("chaos_voting.ui.worker." + name, adapters)
    publish = worker._publish
    results = []

    def observe(snapshot):
        publish(snapshot)
        if snapshot.state is SessionState.WAITING_COMMAND:
            results.append(worker.read())
            worker.stop.set()

    monkeypatch.setattr(worker, "_publish", observe)
    worker.start_simulation(Simulation(0), 0.1)
    try:
        worker._thread.join(3)
    finally:
        worker.stop.set()
    adapters.assert_not_called()
    assert not worker.is_alive()
    assert len(results) == 1
    snapshot, winner = results[0]
    assert winner in snapshot.round.options
    assert "Preview" in snapshot.message
    assert worker.read()[0].message == "Preview stopped"
