"""Contracts for voting platform announcements and vote collection."""

from enum import Enum
from typing import Protocol

from chaos_voting.voting import RoundResult


class PlatformIssue(Enum):
    """Only these descriptions may be included in public session status."""

    AUTHORIZATION = "Authorization lost. Reconnect your account."
    TOKEN_CHANGED = "Authorization changed during the request."
    FORBIDDEN = "Access denied. Check account permissions."
    REJECTED = "Request rejected. Check the configuration."
    RATE_LIMIT = "Rate limit reached."
    UNAVAILABLE = "Service temporarily unavailable."
    CONNECTION = "Connection interrupted."
    UNCONFIRMED = "Message delivery unconfirmed."


class PlatformError(Exception):
    """A platform operation failed or its outcome could not be determined."""

    def __init__(self, message: str, *, issue: PlatformIssue | None = None,
                 retry_after: int | None = None) -> None:
        super().__init__(message)
        self.issue = issue
        self.retry_after = retry_after


class ReceiverError(PlatformError):
    """Vote collection was interrupted."""

    @property
    def retryable(self) -> bool:
        return self.issue not in (
            PlatformIssue.AUTHORIZATION, PlatformIssue.FORBIDDEN, PlatformIssue.REJECTED,
        )


class VoteReceiver(Protocol):
    """Forward connection changes and votes on the session thread."""

    def open(self) -> None: ...

    def receive(self) -> bool:
        """Return True while there are more messages to drain."""
        ...

    def close(self) -> None: ...


class VotingPlatform(Protocol):
    """Announce rounds and results, raising PlatformError on failure."""

    def announce_options(self, options: tuple[str, ...]) -> None: ...
    def announce_result(self, result: RoundResult) -> None: ...
