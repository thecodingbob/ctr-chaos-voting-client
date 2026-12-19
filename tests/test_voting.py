from random import Random

import pytest

from chaos_voting.voting import RoundResult, RoundState, VotingRound


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


def make_round(clock: Clock, effects: tuple[str, ...] = ("a", "b", "c")) -> VotingRound:
    return VotingRound(effects, 10, clock=clock, random=Random(1))


def test_options_are_distinct_and_limited(clock: Clock) -> None:
    round_ = make_round(clock, ("a", "a", "b", "c", "d"))
    assert len(set(round_.snapshot().options)) == 3
    assert len(make_round(clock, ("a", "b")).snapshot().options) == 2


@pytest.mark.parametrize("effects", [(), ("a",), ("a", "a")])
def test_insufficient_effects(clock: Clock, effects: tuple[str, ...]) -> None:
    with pytest.raises(ValueError):
        make_round(clock, effects)


@pytest.mark.parametrize("duration", [0, -1, float("inf"), float("nan")])
def test_invalid_duration(clock: Clock, duration: float) -> None:
    with pytest.raises(ValueError):
        VotingRound(("a", "b"), duration, clock=clock)


def test_latest_valid_vote_and_exact_messages(clock: Clock) -> None:
    round_ = make_round(clock, ("a", "b"))
    round_.open()
    assert round_.vote("user", "1")
    assert round_.vote("user", "2")
    for message in ("3", " 1", "1 ", "01", "1\n", ""):
        assert not round_.vote("user", message)
    assert not round_.vote("", "1")
    assert round_.snapshot().counts == (0, 1)
    clock.now = 10
    assert not round_.vote("another", "1")
    result = round_.close()
    assert result == RoundResult(round_.snapshot().options[1], 1, 1, False)
    assert result.winner == round_.snapshot().winner
    assert round_.close() == result


def test_snapshot_reuse_and_vote_changes(clock: Clock) -> None:
    round_ = make_round(clock)
    prepared = round_.snapshot()
    round_.open()
    opened = round_.snapshot()
    assert prepared.state is RoundState.PREPARED
    assert opened.state is RoundState.OPEN
    assert round_.vote("one", "1")
    first = round_.snapshot()
    assert round_.vote("one", "1")
    assert not round_.vote("one", "invalid")
    assert round_.snapshot() is first
    assert round_.vote("two", "3")
    assert round_.vote("one", "2")
    assert round_.vote("two", "2")
    assert opened.counts == (0, 0, 0)
    assert first.counts == (1, 0, 0)
    assert round_.snapshot().counts == (0, 2, 0)
    clock.now = 10
    assert round_.close() == RoundResult(opened.options[1], 2, 2, False)
    closed = round_.snapshot()
    assert closed.state is RoundState.CLOSED
    assert closed.winner == opened.options[1]
    assert round_.snapshot() is closed


def test_tie_for_second_place_does_not_require_random_selection(clock: Clock) -> None:
    round_ = make_round(clock)
    round_.open()
    for viewer, vote in enumerate(("1", "1", "2", "3")):
        round_.vote(str(viewer), vote)
    clock.now = 10
    assert round_.close() == RoundResult(round_.snapshot().options[0], 2, 4, False)


def test_ties_and_no_votes_choose_only_eligible_options(clock: Clock) -> None:
    tied = make_round(clock)
    tied.open()
    tied.vote("one", "1")
    tied.vote("two", "2")
    empty = make_round(clock)
    empty.open()
    clock.now = 10
    result = tied.close()
    assert result.winner in tied.snapshot().options[:2]
    assert result == RoundResult(result.winner, 1, 2, True)
    assert tied.close() == result
    result = empty.close()
    assert result.winner in empty.snapshot().options
    assert result == RoundResult(result.winner, 0, 0, True)


def test_close_before_deadline_and_cancellation(clock: Clock) -> None:
    round_ = make_round(clock)
    round_.open()
    with pytest.raises(RuntimeError):
        round_.close()
    round_.cancel("Connection lost")
    assert round_.snapshot().state is RoundState.CANCELLED
    assert round_.snapshot().cancellation_reason == "Connection lost"
    assert not round_.vote("user", "1")
    with pytest.raises(RuntimeError):
        round_.close()


def test_timer_starts_only_after_announcement(clock: Clock) -> None:
    round_ = make_round(clock)
    assert round_.snapshot().state is RoundState.PREPARED
    assert round_.snapshot().deadline is None
    assert not round_.vote("user", "1")
    with pytest.raises(RuntimeError):
        round_.close()
    clock.now = 100
    round_.open()
    assert round_.snapshot().deadline == 110
    assert round_.vote("user", "1")
    with pytest.raises(RuntimeError):
        round_.open()
    clock.now = 110
    assert not round_.vote("user", "1")
    round_.close()


def test_prepared_round_can_be_cancelled(clock: Clock) -> None:
    round_ = make_round(clock)
    round_.cancel("Announcement failed")
    assert round_.snapshot().state is RoundState.CANCELLED
    with pytest.raises(RuntimeError):
        round_.open()
