"""Voting round rules, independent of the game and chat platform."""

import logging
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import Enum, auto
from math import isfinite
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
        self._duration = duration
        self._deadline: float | None = None
        self._votes: dict[str, int] = {}
        self._state = RoundState.PREPARED
        self._result: RoundResult | None = None
        self._cancellation_reason: str | None = None
        logger.info("Voting round prepared with %d options", len(self._options))

    def open(self) -> None:
        """Open voting after the options have been announced."""
        if self._state is not RoundState.PREPARED:
            raise RuntimeError("Only a prepared round can be opened")
        self._deadline = self._clock() + self._duration
        self._state = RoundState.OPEN
        logger.info("Voting round opened for %s seconds", self._duration)

    def vote(self, user_id: str, message: str) -> bool:
        """Record the latest valid vote; reject messages outside the voting window."""
        if self._state is not RoundState.OPEN:
            return False
        assert self._deadline is not None
        if self._clock() >= self._deadline:
            return False
        if not user_id or message not in ("1", "2", "3"):
            return False
        index = int(message) - 1
        if index >= len(self._options):
            return False
        self._votes[user_id] = index
        return True

    def close(self) -> RoundResult:
        """Close an expired round and return the same result on retries."""
        if self._state is RoundState.CLOSED:
            assert self._result is not None
            return self._result
        if self._state is not RoundState.OPEN:
            raise RuntimeError("Only an open round can be closed")
        assert self._deadline is not None
        if self._clock() < self._deadline:
            raise RuntimeError("The voting window is still open")
        counts = Counter(self._votes.values())
        highest = max(counts.values(), default=0)
        candidates = [
            option for index, option in enumerate(self._options) if counts[index] == highest
        ]
        self._result = RoundResult(
            winner=self._random.choice(candidates),
            winner_votes=highest,
            total_votes=len(self._votes),
            random_selection=len(candidates) > 1,
        )
        self._state = RoundState.CLOSED
        logger.info("Voting round closed with %d votes", len(self._votes))
        return self._result

    def cancel(self, reason: str) -> None:
        """Cancel a prepared or open round, including after the deadline."""
        if self._state not in (RoundState.PREPARED, RoundState.OPEN):
            raise RuntimeError("Only a prepared or open round can be cancelled")
        if not reason:
            raise ValueError("A cancellation reason is required")
        self._cancellation_reason = reason
        self._state = RoundState.CANCELLED
        logger.info("Voting round cancelled")

    def snapshot(self) -> RoundSnapshot:
        counts = Counter(self._votes.values())
        return RoundSnapshot(
            state=self._state,
            options=self._options,
            counts=tuple(counts[index] for index in range(len(self._options))),
            deadline=self._deadline,
            winner=self._result.winner if self._result else None,
            cancellation_reason=self._cancellation_reason,
        )
