"""Twitch chat announcements through the Helix Send Chat Message API.

The caller supplies an authenticated user token with the required permissions.
Receiving messages, token management, and connection monitoring are separate.
"""

import json
import logging
from collections.abc import Callable
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from chaos_voting.platform import PlatformError, PlatformIssue, VotingPlatform
from chaos_voting.twitch.access import TwitchAccess
from chaos_voting.twitch.audience import VoteAudience
from chaos_voting.twitch.errors import classify_http_error
from chaos_voting.voting import RoundResult

logger = logging.getLogger(__name__)
_CHAT_URL = "https://api.twitch.tv/helix/chat/messages"


def _effect_name(slug: str) -> str:
    return " ".join(slug.replace("-", " ").split()) or slug


class TwitchPlatform(VotingPlatform):
    """Send round announcements as the authenticated channel owner.

    No automatic retries: an HTTP failure can have an ambiguous outcome.
    """

    def __init__(
        self, client_id: str, access_token: str | TwitchAccess, user_id: str, *,
        audience: VoteAudience = VoteAudience.EVERYONE,
        opener: Callable = urlopen,
    ) -> None:
        if not all((client_id, access_token, user_id)):
            raise ValueError("Twitch client ID, user token and user ID are required")
        self._client_id = client_id
        self._access_token = access_token
        self._user_id = user_id
        self._audience = audience
        self._opener = opener

    def announce_options(self, options: tuple[str, ...]) -> None:
        if not 2 <= len(options) <= 3:
            raise ValueError("A round must have two or three options")
        choices = " | ".join(
            f"{number}: {_effect_name(option)}" for number, option in enumerate(options, 1)
        )
        if self._audience is not VoteAudience.EVERYONE:
            choices = f"[{self._audience.value}] {choices}"
        self._send(choices)
        logger.info("Twitch voting options sent")

    def announce_result(self, result: RoundResult) -> None:
        unit = "vote" if result.total_votes == 1 else "votes"
        message = (
            f"Voting closed. Winner: {_effect_name(result.winner)} "
            f"({result.winner_votes}/{result.total_votes} {unit})."
        )
        if result.random_selection:
            reason = "after a tie" if result.total_votes else "because nobody voted"
            message += f" Chosen at random {reason}."
        self._send(message)
        logger.info("Twitch voting result sent")

    def _send(self, message: str) -> None:
        if len(message) > 500:
            logger.warning("Twitch announcement exceeds the message length limit")
            raise PlatformError("Twitch announcement exceeds the message length limit")
        body = json.dumps({
            "broadcaster_id": self._user_id,
            "sender_id": self._user_id,
            "message": message,
        }).encode("utf-8")
        access = self._access_token
        token = access.current() if isinstance(access, TwitchAccess) else access
        if not token:
            raise PlatformError("Twitch authorization unavailable", issue=PlatformIssue.AUTHORIZATION)
        request = Request(_CHAT_URL, data=body, headers={
            "Authorization": f"Bearer {token}",
            "Client-Id": self._client_id,
            "Content-Type": "application/json",
        }, method="POST")
        try:
            with self._opener(request, timeout=10) as response:
                payload = json.load(response)
        except HTTPError as exc:
            logger.warning("Twitch chat request failed with HTTP status %d", exc.code)
            issue, delay = classify_http_error(exc, access, token)
            raise PlatformError("Twitch chat request failed", issue=issue, retry_after=delay) from None
        except (URLError, OSError, HTTPException, ValueError, UnicodeError):
            logger.warning("Twitch chat request failed or returned an invalid response")
            raise PlatformError("Twitch chat request failed", issue=PlatformIssue.UNCONFIRMED) from None
        if not isinstance(payload, dict):
            raise PlatformError("Twitch chat returned an invalid response", issue=PlatformIssue.UNCONFIRMED)
        data = payload.get("data")
        if (not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict)
                or data[0].get("is_sent") is not True):
            logger.warning("Twitch chat did not confirm message delivery")
            raise PlatformError("Twitch chat did not confirm message delivery", issue=PlatformIssue.UNCONFIRMED)
