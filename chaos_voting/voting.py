"""Voting round rules, independent of the game and chat platform."""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import Enum, auto
from math import ceil, isfinite
from random import Random
from time import monotonic

logger = logging.getLogger(__name__)


class RoundState(Enum):
    PREPARED = auto()
    OPEN = auto()
    CLOSED = auto()
    CANCELLED = auto()


@dataclass(frozen=True)
class RoundResult:
    winner: str
    winner_votes: int
    total_votes: int
    random_selection: bool


@dataclass(frozen=True)
class RoundSnapshot:
    state: RoundState
    options: tuple[str, ...]
    counts: tuple[int, ...]
    deadline: float | None
    winner: str | None
    cancellation_reason: str | None

    def remaining_seconds(self, now: float) -> int | None:
        if self.state is not RoundState.OPEN or self.deadline is None:
            return None
        return max(0, ceil(self.deadline - now))


class VotingRound:
    """A single round; callers are responsible for scheduling and synchronization."""

    def __init__(
        self,
        catalog: Sequence[str],
        duration: float,
        *,
        clock: Callable[[], float] = monotonic,
        random: Random | None = None,
    ) -> None:
        if not isfinite(duration) or duration <= 0:
            raise ValueError("Voting duration must be a positive finite number")
        effects = tuple(dict.fromkeys(catalog))
        if len(effects) < 2:
            raise ValueError("At least two distinct effects are required")
        self._random = random if random is not None else Random()
        self._clock = clock
        self._options = tuple(self._random.sample(effects, min(3, len(effects))))
        self._choices = tuple(str(i + 1) for i in range(len(self._options)))
        self._duration = duration
        self._deadline: float | None = None
        self._votes: dict[str, int] = {}
        self._counts = [0] * len(self._options)
        self._snapshot: RoundSnapshot | None = None
        self._state = RoundState.PREPARED
        self._result: RoundResult | None = None
        self._cancellation_reason: str | None = None
        logger.info("Voting round prepared with %d options", len(self._options))

    @property
    def options(self) -> tuple[str, ...]:
        return self._options

    @property
    def cancellable(self) -> bool:
        return self._state in (RoundState.PREPARED, RoundState.OPEN)

    @property
    def expired(self) -> bool:
        return self._deadline is not None and self._clock() >= self._deadline

    def open(self) -> None:
        """Open voting after the options have been announced."""
        if self._state is not RoundState.PREPARED:
            raise RuntimeError("Only a prepared round can be opened")
        self._deadline = self._clock() + self._duration
        self._state = RoundState.OPEN
        self._snapshot = None
        logger.info("Voting round opened for %s seconds", self._duration)

    def is_choice(self, message: str) -> bool:
        return message in self._choices

    def accepts_vote(self, user_id: str, message: str) -> bool:
        return (
            self._state is RoundState.OPEN and bool(user_id)
            and self.is_choice(message) and not self.expired
        )

    def vote(self, user_id: str, message: str) -> bool:
        """Record the latest valid vote; reject messages outside the voting window."""
        if not self.accepts_vote(user_id, message):
            return False
        index = int(message) - 1
        previous = self._votes.get(user_id)
        if previous == index:
            return True
        if previous is not None:
            self._counts[previous] -= 1
        self._counts[index] += 1
        self._votes[user_id] = index
        self._snapshot = None
        return True

    def close(self) -> RoundResult:
        """Close an expired round and return the same result on retries."""
        if self._state is RoundState.CLOSED:
            assert self._result is not None
            return self._result
        if self._state is not RoundState.OPEN:
            raise RuntimeError("Only an open round can be closed")
        if not self.expired:
            raise RuntimeError("The voting window is still open")
        highest = max(self._counts)
        candidates = [
            option for option, count in zip(self._options, self._counts) if count == highest
        ]
        self._result = RoundResult(
            winner=self._random.choice(candidates),
            winner_votes=highest,
            total_votes=len(self._votes),
            random_selection=len(candidates) > 1,
        )
        self._state = RoundState.CLOSED
        self._snapshot = None
        logger.info("Voting round closed with %d votes", len(self._votes))
        return self._result

    def cancel(self, reason: str) -> None:
        """Cancel a prepared or open round, including after the deadline."""
        if not self.cancellable:
            raise RuntimeError("Only a prepared or open round can be cancelled")
        if not reason:
            raise ValueError("A cancellation reason is required")
        self._cancellation_reason = reason
        self._state = RoundState.CANCELLED
        self._snapshot = None
        logger.info("Voting round cancelled")

    def snapshot(self) -> RoundSnapshot:
        if self._snapshot is None:
            self._snapshot = RoundSnapshot(
                state=self._state,
                options=self._options,
                counts=tuple(self._counts),
                deadline=self._deadline,
                winner=self._result.winner if self._result else None,
                cancellation_reason=self._cancellation_reason,
            )
        return self._snapshot
