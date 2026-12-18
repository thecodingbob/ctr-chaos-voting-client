from datetime import UTC, datetime
from functools import partial
from threading import Event
from unittest.mock import Mock

from chaos_voting.runner import SessionRunner
from chaos_voting.session import Session, SessionState
from chaos_voting.twitch.auth import TwitchCredentials
from chaos_voting.ui.ui import round_details
from chaos_voting.ui.worker import SessionWorker

CREDENTIALS = TwitchCredentials("id", "login", 60, "access", "refresh")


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

        def __init__(self, *args, on_connection, on_message):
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

    monkeypatch.setattr("chaos_voting.ui.worker.TwitchPlatform", Mock(return_value=chat))
    monkeypatch.setattr("chaos_voting.ui.worker.Session", partial(Session, clock=clock))
    monkeypatch.setattr("chaos_voting.ui.worker.SessionRunner",
                        partial(SessionRunner, receiver_factory=Receiver, tick_interval=0.001))
    worker.start(tmp_path, 20, "client", CREDENTIALS)
    try:
        assert voted.wait(5)
        snapshot, winner = worker.read()
        assert snapshot.state is SessionState.VOTING
        assert snapshot.round.counts == (0, 1, 0)
        choice = snapshot.round.options[1]
        details = round_details(snapshot, winner, 12.5)
        assert "18 s remaining" in details
        assert f"2. {choice}" in details
        advance.set()
        assert submitted.wait(5)
        snapshot, winner = worker.read()
        assert snapshot.state is SessionState.WAITING_COMMAND
        assert winner == choice
        chat.announce_result.assert_called_once_with(choice)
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
