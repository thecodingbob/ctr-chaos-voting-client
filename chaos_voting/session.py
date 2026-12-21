"""Explicitly driven session orchestration, independent of transport and scheduling.

All calls must be serialized by the caller. The platform must notify the session
of every loss of message collection, even if it reconnects between ticks.
"""

import logging
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum, auto
from math import isfinite
from random import Random

from chaos_voting.clock import Clock
from chaos_voting.game.files import GameFileError, GameProvider
from chaos_voting.platform import PlatformError, ReceiverError, VotingPlatform
from chaos_voting.voting import RoundSnapshot, VotingRound

logger = logging.getLogger(__name__)
_MAX_ROUND_MESSAGE_IDS = 10_000
_COMMAND_POLL_SECONDS = 0.25
_CATALOG_RETRY_SECONDS = 1.0
_WAITING_COMMAND = "Waiting for the game to consume the command"


class SessionState(Enum):
    STOPPED = auto()
    WAITING_CONNECTION = auto()
    WAITING_COMMAND = auto()
    WAITING_CATALOG = auto()
    VOTING = auto()
    ERROR = auto()


@dataclass(frozen=True)
class SessionSnapshot:
    state: SessionState
    message: str
    round: RoundSnapshot | None


class Session:
    """One session; the application drives ticks and forwards platform events.

    A platform announcement must raise PlatformError on failure. An ambiguous send failure
    stops the session rather than retrying a potentially delivered message.
    An injected clock supplies monotonic() and timezone-aware utc_now() methods.
    """

    def __init__(
        self, game: GameProvider, platform: VotingPlatform, duration: float, *,
        clock: Clock | None = None, random: Random | None = None,
    ) -> None:
        if not isfinite(duration) or duration <= 0:
            raise ValueError("Voting duration must be a positive finite number")
        self._game = game
        self._platform = platform
        self._duration = duration
        self._clock = clock if clock is not None else Clock()
        self._random = random if random is not None else Random()
        self._state = SessionState.STOPPED
        self._message = "Session stopped"
        self._round: VotingRound | None = None
        self._snapshot = SessionSnapshot(self._state, self._message, None)
        self._connected = False
        self._next_game_check: float | None = None
        self._round_opened_at: datetime | None = None
        self._current_message_ids: set[str] = set()
        self._previous_message_ids: set[str] = set()
        self._latest_vote_at: dict[str, datetime] = {}
        self._ignored: Counter[str] = Counter()

    @property
    def state(self) -> SessionState:
        return self._state

    def snapshot(self) -> SessionSnapshot:
        current = self._round.snapshot() if self._round else None
        cached = self._snapshot
        if (cached.state is not self._state or cached.message != self._message
                or cached.round is not current):
            self._snapshot = SessionSnapshot(self._state, self._message, current)
        return self._snapshot

    def start(self, *, stop_requested: Callable[[], bool] = lambda: False) -> None:
        """Check the caller's stop signal between blocking operations."""
        if self._state not in (SessionState.STOPPED, SessionState.ERROR):
            return
        self._stop_requested = stop_requested
        self._round = None
        self._state = SessionState.WAITING_CONNECTION
        self._message = "Waiting for the voting platform"
        logger.info("Session started")

    def stop(self, *, result_announced: bool = False) -> None:
        if self._state is SessionState.STOPPED:
            return
        if self._round is not None and self._round.cancellable:
            self._round.cancel("Session stopped")
        self._state = SessionState.STOPPED
        self._message = (
            "Session stopped. Result announced, no command submitted."
            if result_announced else "Session stopped; any submitted command may still be consumed later"
        )
        logger.info("%s", self._message)

    def connection_changed(self, connected: bool) -> None:
        if connected != self._connected:
            logger.info("Voting platform %s", "connected" if connected else "disconnected")
        self._connected = connected
        if not connected and self._state not in (SessionState.STOPPED, SessionState.ERROR):
            if self._round and self._round.cancellable:
                self._round.cancel("Voting platform disconnected; votes may be incomplete")
                logger.warning("Voting round cancelled because the platform disconnected")
            self._state = SessionState.WAITING_CONNECTION
            self._message = "Voting platform disconnected; waiting for reconnection"

    def receiver_failed(self, error: ReceiverError, delay: float) -> None:
        """Report a receiver failure after the interruption has been recorded."""
        if self._state is SessionState.ERROR or error.issue is None:
            return
        if not error.retryable:
            self._fail(error.issue.value)
        else:
            self._message = f"{error.issue.value} Retrying in {delay:g} seconds."

    def vote(self, user_id: str, message: str) -> bool:
        return bool(self._state is SessionState.VOTING and self._round
                    and self._round.vote(user_id, message))

    def vote_event(self, user_id: str, message: str, message_id: str,
                   timestamp: datetime) -> bool:
        """Accept an identified notification only once and not before round opening.

        Timestamp is the provider notification time, not the chat publication time.
        """
        if not message_id or timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("A message ID and timezone-aware timestamp are required")
        timestamp = timestamp.astimezone(UTC)
        if self._state is not SessionState.VOTING or self._round_opened_at is None:
            return False
        assert self._round is not None
        if not user_id or not self._round.is_choice(message):
            return False
        if timestamp < self._round_opened_at:
            self._ignored["before opening"] += 1
            return False
        if message_id in self._current_message_ids or message_id in self._previous_message_ids:
            self._ignored["duplicate"] += 1
            return False
        if timestamp < self._latest_vote_at.get(user_id, self._round_opened_at):
            self._ignored["out of order"] += 1
            return False
        if (len(self._current_message_ids) >= _MAX_ROUND_MESSAGE_IDS
                and self._round.accepts_vote(user_id, message)):
            self._round.cancel("Message deduplication capacity reached")
            self._fail("Message deduplication capacity reached; voting cancelled")
            return False
        if not self._round.vote(user_id, message):
            self._ignored["deadline passed"] += 1
            return False
        self._current_message_ids.add(message_id)
        self._latest_vote_at[user_id] = timestamp
        return True

    def tick(self) -> None:
        if self._state in (SessionState.STOPPED, SessionState.ERROR):
            return
        if self._stop_requested():
            self.stop()
            return
        if not self._connected:
            self._state = SessionState.WAITING_CONNECTION
            self._message = "Waiting for the voting platform"
            return
        match self._state:
            case SessionState.VOTING:
                assert self._round is not None
                if self._round.expired:
                    self._close_round()
            case (SessionState.WAITING_CONNECTION | SessionState.WAITING_COMMAND
                  | SessionState.WAITING_CATALOG):
                self._advance_waiting()

    def _advance_waiting(self) -> None:
        # A new session or reconnection always checks the game immediately.
        if (self._state is not SessionState.WAITING_CONNECTION
                and self._next_game_check is not None
                and self._clock.monotonic() < self._next_game_check):
            return
        try:
            if self._game.command_pending():
                if self._state is not SessionState.WAITING_COMMAND:
                    logger.info("Waiting for the game to consume the pending command")
                self._state = SessionState.WAITING_COMMAND
                self._message = _WAITING_COMMAND
                self._next_game_check = self._clock.monotonic() + _COMMAND_POLL_SECONDS
                return
            catalog = self._game.read_effects()
        except GameFileError as exc:
            self._wait_for_catalog(str(exc), logging.WARNING)
            return
        if not catalog or all(effect == catalog[0] for effect in catalog):
            self._wait_for_catalog("At least two distinct effects are required", logging.INFO)
            return
        self._next_game_check = None
        if not self._stop_requested():
            self._start_round(catalog)

    def _wait_for_catalog(self, reason: str, level: int) -> None:
        if self._state is not SessionState.WAITING_CATALOG or self._message != reason:
            logger.log(level, "%s. Waiting to retry.", reason)
        self._state = SessionState.WAITING_CATALOG
        self._message = reason
        self._next_game_check = self._clock.monotonic() + _CATALOG_RETRY_SECONDS

    def _start_round(self, catalog: Sequence[str]) -> None:
        self._round = VotingRound(catalog, self._duration, clock=self._clock.monotonic,
                                  random=self._random)
        try:
            self._platform.announce_options(self._round.options)
        except PlatformError as error:
            self._round.cancel("Could not announce options")
            self._announcement_failed("options", error)
            return
        if self._stop_requested():
            self.stop()
            return
        opened_at = self._clock.utc_now()
        if opened_at.tzinfo is None or opened_at.utcoffset() is None:
            self._round.cancel("Invalid voting clock")
            self._fail("Cannot open voting: clock must include a timezone")
            return
        self._round.open()
        self._round_opened_at = opened_at.astimezone(UTC)
        self._latest_vote_at.clear()
        self._ignored.clear()
        self._previous_message_ids, self._current_message_ids = self._current_message_ids, set()
        self._state = SessionState.VOTING
        self._message = "Voting is open"

    def _close_round(self) -> None:
        assert self._round is not None
        result = self._round.close()
        if self._ignored:
            logger.info("Ignored vote notifications: %s", ", ".join(
                f"{reason}={count}" for reason, count in self._ignored.items()
            ))
        try:
            self._platform.announce_result(result)
        except PlatformError as error:
            self._announcement_failed("the result", error)
            return
        if self._stop_requested():
            self.stop(result_announced=True)
            return
        try:
            self._game.submit(result.winner)
        except GameFileError as exc:
            self._fail(f"Could not submit the result: {exc}")
            return
        self._state = SessionState.WAITING_COMMAND
        self._message = _WAITING_COMMAND

    def _announcement_failed(self, announcement: str, error: PlatformError) -> None:
        message = f"Could not announce {announcement}. Session stopped."
        if error.issue is not None:
            message += f" {error.issue.value}"
        if error.retry_after is not None:
            message += f" Wait {error.retry_after} seconds before restarting."
        self._fail(message)

    def _fail(self, message: str) -> None:
        self._state = SessionState.ERROR
        self._message = message
        logger.error("Session entered an error state")
