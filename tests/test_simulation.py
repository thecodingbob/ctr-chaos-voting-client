from datetime import UTC, datetime
from random import Random
from threading import Event

import pytest

from chaos_voting.game.files import GameFiles
from chaos_voting.platform import ReceiverError
from chaos_voting.session import Session, SessionState
from chaos_voting.simulation import (
    MAX_VIEWERS,
    PreviewGame,
    SimulatedChat,
    SimulatedReceiver,
    Simulation,
)
from chaos_voting.voting import RoundState


class Clock:
    now = 0

    def monotonic(self):
        return self.now

    def utc_now(self):
        return datetime.fromtimestamp(self.now, UTC)


@pytest.mark.parametrize(("viewers", "tie"), [(-1, False), (MAX_VIEWERS + 1, False),
                                             (0, True), (3, True)])
def test_invalid_settings(viewers, tie):
    with pytest.raises(ValueError):
        Simulation(viewers, tie)


def setup_session(settings, directory=None, duration=10):
    clock = Clock()
    game = PreviewGame(clock.monotonic) if directory is None else GameFiles(directory)
    session = Session(game, SimulatedChat(), duration, clock=clock, random=Random(1))
    disconnect = Event()
    receiver = SimulatedReceiver(session, settings, duration, disconnect, clock=clock.monotonic,
                                 random=Random(2))
    session.start()
    receiver.open()
    session.tick()
    return clock, session, receiver, disconnect


@pytest.mark.parametrize("duration", [0.1, 0.5, 1, 20])
def test_short_and_normal_rounds_finish_tied(duration):
    settings = Simulation(50, tie=True)
    clock, session, receiver, _ = setup_session(settings, duration=duration)
    while clock.now < duration:
        clock.now += settings.tick_interval(duration)
        receiver.receive()
        session.tick()
    result = session.snapshot().round
    assert result.counts == (25, 25, 0)
    assert result.winner in result.options[:2]


@pytest.mark.parametrize("viewers", [0, 50, MAX_VIEWERS])
def test_preview_repeats_and_resets(viewers):
    clock, session, receiver, _ = setup_session(Simulation(viewers))
    for start in [0, 13]:
        assert session.snapshot().state is SessionState.VOTING
        assert session.snapshot().round.counts == (0, 0, 0)
        clock.now = start + 5
        receiver.receive()
        count = sum(session.snapshot().round.counts)
        assert 0 < count < viewers if viewers else count == 0
        clock.now = start + 9.5
        receiver.receive()
        receiver.receive()
        assert sum(session.snapshot().round.counts) == viewers
        clock.now = start + 10
        session.tick()
        result = session.snapshot()
        assert result.state is SessionState.WAITING_COMMAND
        assert result.round.winner in result.round.options
        clock.now = start + 12
        receiver.receive()
        session.tick()
        assert session.snapshot().state is SessionState.WAITING_COMMAND
        clock.now += 1
        session.tick()


def test_simulated_tie_uses_game_files_and_respects_pending_command(tmp_path):
    (tmp_path / "effects").write_text("one\ntwo")
    command = tmp_path / "command"
    command.write_text("pending")
    clock, session, receiver, _ = setup_session(Simulation(10, tie=True), tmp_path)
    assert session.snapshot().state is SessionState.WAITING_COMMAND
    assert command.read_text() == "pending"
    command.unlink()
    clock.now = 0.25
    session.tick()
    clock.now = 9.5
    receiver.receive()
    assert session.snapshot().round.counts == (5, 5)
    clock.now = 10.25
    session.tick()
    winner = session.snapshot().round.winner
    assert winner in ("one", "two")
    clock.now = 20
    session.tick()
    assert session.snapshot().state is SessionState.WAITING_COMMAND
    session.stop()
    assert command.read_text() == winner


def test_disconnect_discards_votes_and_recovers(tmp_path):
    (tmp_path / "effects").write_text("one\ntwo")
    clock, session, receiver, disconnect = setup_session(Simulation(), tmp_path)
    clock.now = 5
    receiver.receive()
    assert sum(session.snapshot().round.counts) > 0
    disconnect.set()
    with pytest.raises(ReceiverError):
        receiver.receive()
    assert session.snapshot().round.state is RoundState.CANCELLED
    clock.now = 15
    receiver.open()
    receiver.receive()
    session.tick()
    assert session.snapshot().round.counts == (0, 0)
    assert not (tmp_path / "command").exists()
    clock.now = 24.5
    receiver.receive()
    assert sum(session.snapshot().round.counts) == 50
