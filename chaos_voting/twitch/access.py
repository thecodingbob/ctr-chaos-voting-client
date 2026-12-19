"""Maintain one in-memory Twitch grant independently of the voting loop."""

import logging
from collections.abc import Callable
from threading import Event, Lock
from time import monotonic

from chaos_voting.twitch.auth import (
    VALIDATION_RETRY_SECONDS,
    AuthenticationError,
    TwitchCredentials,
    TwitchDeviceAuth,
)

logger = logging.getLogger(__name__)
_VALIDATION_INTERVAL = 3600
_REFRESH_MARGIN = 300
_MAX_WAIT_SECONDS = 30


class TwitchAccess:
    """Share only the validated access token with the chat and EventSub adapters."""

    def __init__(self, credentials: TwitchCredentials, checked_at: float,
                 *, clock: Callable[[], float] = monotonic) -> None:
        self.user_id = credentials.user_id
        self._clock = clock
        self._lock = Lock()
        self._token: str | None = credentials.access_token
        self._expires_at = checked_at + credentials.expires_in

    def current(self) -> str | None:
        with self._lock:
            return self._token if self._clock() < self._expires_at else None

    def invalidate(self, rejected: str | None = None) -> None:
        with self._lock:
            # A late 401 for a previous token must not revoke its replacement.
            if rejected is None or self._token == rejected:
                self._token = None

    def update(self, credentials: TwitchCredentials, checked_at: float) -> None:
        with self._lock:
            if self._token is None or credentials.user_id != self.user_id:
                raise AuthenticationError("Twitch authorization changed")
            self._token = credentials.access_token
            self._expires_at = checked_at + credentials.expires_in


def maintain_access(auth: TwitchDeviceAuth, access: TwitchAccess, credentials: TwitchCredentials,
                    checked_at: float, stop: Event, *, clock: Callable[[], float] = monotonic) -> None:
    """Run on the authorization thread. Never repeat a refresh exchange."""
    while not stop.is_set():
        lifetime = credentials.expires_in
        refresh_at = checked_at + lifetime - min(_REFRESH_MARGIN, lifetime / 2)
        validate_at = checked_at + _VALIDATION_INTERVAL
        # Windows relative waits may pause during sleep. Recheck the monotonic deadline.
        deadline = min(refresh_at, validate_at)
        while (remaining := deadline - clock()) > 0:
            if stop.wait(min(remaining, _MAX_WAIT_SECONDS)):
                return
        if access.current() is None:
            raise AuthenticationError("Twitch authorization expired or was revoked")
        started = clock()
        if started >= refresh_at:
            logger.info("Refreshing Twitch authorization")
            updated = auth.refresh(credentials)
        else:
            updated = auth.validate(credentials)
        while updated is None:
            if stop.wait(VALIDATION_RETRY_SECONDS):
                return
            if access.current() is None:
                raise AuthenticationError("Twitch authorization expired during validation")
            started = clock()
            updated = auth.poll()
        if stop.is_set():
            return
        access.update(updated, started)
        credentials, checked_at = updated, started
