"""Contracts for voting platform announcements and vote collection."""

from typing import Protocol

from chaos_voting.voting import RoundResult


class PlatformError(Exception):
    """An announcement failed or its delivery could not be determined."""


class ReceiverError(Exception):
    """Vote collection was interrupted. The receiver can be reopened."""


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
