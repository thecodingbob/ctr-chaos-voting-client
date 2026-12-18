"""Local chat simulation and optional in-memory game for desktop previews."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from random import Random
from threading import Event
from time import monotonic

from chaos_voting.platform import ReceiverError
from chaos_voting.session import Session, SessionState
from chaos_voting.voting import RoundResult

logger = logging.getLogger(__name__)
MAX_VIEWERS = 1000
_VOTE_WINDOW_FRACTION = 0.8
_TICKS_PER_ROUND = 20
_MIN_TICK_SECONDS = 0.005
_MAX_TICK_SECONDS = 0.1
_PREVIEW_WAIT = 3.0
_SAMPLE_EFFECTS = (
    "moon-gravity", "infinite-turbo", "inverted-controls", "random-weapons",
    "giant-karts", "slippery-road",
)


@dataclass(frozen=True)
class Simulation:
    viewers: int = 50
    tie: bool = False

    def __post_init__(self) -> None:
        if not 0 <= self.viewers <= MAX_VIEWERS:
            raise ValueError(f"Choose between 0 and {MAX_VIEWERS} simulated viewers.")
        if self.tie and (not self.viewers or self.viewers % 2):
            raise ValueError("A tie requires a positive even number of viewers.")

    @staticmethod
    def tick_interval(duration: float) -> float:
        return max(_MIN_TICK_SECONDS, min(_MAX_TICK_SECONDS, duration / _TICKS_PER_ROUND))


class PreviewGame:
    """Hold each result on screen briefly before allowing the next round."""

    def __init__(self, clock: Callable[[], float] = monotonic) -> None:
        self._clock = clock
        self._pending_until = float("-inf")

    def read_effects(self) -> tuple[str, ...]:
        return _SAMPLE_EFFECTS

    def command_pending(self) -> bool:
        return self._clock() < self._pending_until

    def submit(self, slug: str) -> None:
        self._pending_until = self._clock() + _PREVIEW_WAIT
        logger.info("Preview result recorded in memory")


class SimulatedChat:
    def announce_options(self, options: tuple[str, ...]) -> None:
        logger.info("Simulated chat opened a vote with %d options", len(options))

    def announce_result(self, result: RoundResult) -> None:
        logger.info("Simulated chat announced the result")


class SimulatedReceiver:
    """Distribute one vote per viewer across the open round on the runner thread."""

    def __init__(self, session: Session, settings: Simulation, duration: float,
                 disconnect: Event, *, clock: Callable[[], float] = monotonic,
                 random: Random | None = None) -> None:
        self._session = session
        self._settings = settings
        self._duration = duration
        self._disconnect = disconnect
        self._clock = clock
        self._random = random if random is not None else Random()
        self._sent = 0

    def open(self) -> None:
        self._session.connection_changed(True)
        logger.info("Simulated chat connected")

    def close(self) -> None:
        self._session.connection_changed(False)

    def receive(self) -> bool:
        if self._disconnect.is_set():
            self._disconnect.clear()
            self.close()
            raise ReceiverError("Simulated chat disconnected")
        snapshot = self._session.snapshot()
        if snapshot.state is not SessionState.VOTING:
            self._sent = 0
            return False

        current = snapshot.round
        assert current is not None and current.deadline is not None
        remaining = current.deadline - self._clock()
        if remaining <= 0:
            return False
        # Leave time for the final batch before the deadline. Deliver ties in pairs.
        fraction = min(1.0, (1 - remaining / self._duration) / _VOTE_WINDOW_FRACTION)
        due = int(self._settings.viewers * fraction)
        if self._settings.tie:
            due -= due % 2
        while self._sent < due:
            if self._settings.tie:
                choice = 1 + self._sent % 2
            else:
                choice = self._random.randint(1, len(current.options))
            self._session.vote(str(self._sent), str(choice))
            self._sent += 1
        return False
