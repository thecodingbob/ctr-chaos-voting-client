"""Classify Helix failures without exposing response bodies."""

from email.utils import parsedate_to_datetime
from math import ceil
from threading import TIMEOUT_MAX
from time import time
from urllib.error import HTTPError

from chaos_voting.platform import PlatformIssue
from chaos_voting.twitch.access import TwitchAccess

_RATE_LIMIT_FALLBACK = 60


def _rate_limit_delay(error: HTTPError) -> int:
    headers = error.headers or {}
    now = time()
    delays = []
    for header in ("Ratelimit-Reset", "Retry-After"):
        value = headers.get(header)
        if not value:
            continue
        try:
            if header == "Ratelimit-Reset":
                delay = ceil(int(value) - now)
            elif value.strip().isdigit():
                delay = int(value)
            else:
                date = parsedate_to_datetime(value)
                if date.tzinfo is None:
                    continue
                delay = ceil(date.timestamp() - now)
        except (ValueError, OverflowError, OSError):
            continue
        if 0 < delay <= TIMEOUT_MAX:
            delays.append(delay)
    return max(delays, default=_RATE_LIMIT_FALLBACK)


def classify_http_error(error: HTTPError, access: str | TwitchAccess,
                        token: str) -> tuple[PlatformIssue, int | None]:
    if error.code == 401:
        if isinstance(access, TwitchAccess):
            access.invalidate(token)
            if access.current() is not None:
                return PlatformIssue.TOKEN_CHANGED, None
        return PlatformIssue.AUTHORIZATION, None
    if error.code == 403:
        return PlatformIssue.FORBIDDEN, None
    if error.code == 429:
        return PlatformIssue.RATE_LIMIT, _rate_limit_delay(error)
    if error.code in (408, 409) or 500 <= error.code < 600:
        return PlatformIssue.UNAVAILABLE, None
    return PlatformIssue.REJECTED, None
