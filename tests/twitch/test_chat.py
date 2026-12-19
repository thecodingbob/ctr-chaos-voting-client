import io
import json
import logging
from http.client import IncompleteRead
from urllib.error import HTTPError, URLError

import pytest

from chaos_voting.platform import PlatformError, PlatformIssue
from chaos_voting.twitch.access import TwitchAccess
from chaos_voting.twitch.audience import VoteAudience
from chaos_voting.twitch.auth import TwitchCredentials
from chaos_voting.twitch.chat import TwitchPlatform
from chaos_voting.voting import RoundResult


class Response(io.BytesIO):
    pass


def test_announcements_use_latest_grant_and_stop_on_401():
    access = TwitchAccess(TwitchCredentials("123", "login", 60, "old", "first"), 0, clock=lambda: 0)
    headers = []

    def send(request, *, timeout):
        headers.append(request.get_header("Authorization"))
        if len(headers) == 2:
            raise HTTPError("url", 401, "unauthorized", {}, None)
        return Response(b'{"data":[{"is_sent":true}]}')

    platform = TwitchPlatform("client", access, "123", opener=send)
    platform.announce_options(("first", "second"))
    access.update(TwitchCredentials("123", "login", 60, "new", "second"), 0)
    with pytest.raises(PlatformError):
        platform.announce_result(RoundResult("first", 1, 1, False))
    assert access.current() is None
    with pytest.raises(PlatformError):
        platform.announce_options(("first", "second"))
    assert headers == ["Bearer old", "Bearer new"]


@pytest.mark.parametrize("audience", list(VoteAudience))
def test_announcements_use_authenticated_channel_and_number_options(caplog, audience):
    requests = []

    def open_request(request, *, timeout):
        requests.append((request, timeout))
        return Response(b'{"data":[{"is_sent":true}]}')

    platform = TwitchPlatform("client", "secret-token", "123", opener=open_request, audience=audience)
    with caplog.at_level(logging.INFO, logger="chaos_voting.twitch.chat"):
        platform.announce_options(("moon-gravity", "giant--karts"))
        platform.announce_result(RoundResult("moon-gravity", 3, 5, False))
    request, timeout = requests[0]
    assert timeout == 10
    assert request.full_url == "https://api.twitch.tv/helix/chat/messages"
    assert request.get_header("Authorization") == "Bearer secret-token"
    prefix = "" if audience is VoteAudience.EVERYONE else f"[{audience.value}] "
    assert json.loads(request.data) == {
        "broadcaster_id": "123", "sender_id": "123",
        "message": prefix + "1: moon gravity | 2: giant karts",
    }
    assert "3:" not in json.loads(request.data)["message"]
    assert json.loads(requests[1][0].data)["message"] == (
        "Voting closed. Winner: moon gravity (3/5 votes)."
    )
    assert "secret-token" not in caplog.text


@pytest.mark.parametrize(("result", "ending"), [
    (RoundResult("moon-gravity", 1, 1, False), "(1/1 vote)."),
    (RoundResult("moon-gravity", 2, 4, True), "(2/4 votes). Chosen at random after a tie."),
    (RoundResult("moon-gravity", 0, 0, True), "(0/0 votes). Chosen at random because nobody voted."),
])
def test_result_explains_random_selection(result, ending):
    messages = []

    def open_request(request, *, timeout):
        messages.append(json.loads(request.data)["message"])
        return Response(b'{"data":[{"is_sent":true}]}')

    platform = TwitchPlatform("client", "token", "123", opener=open_request)
    platform.announce_result(result)
    assert messages == [f"Voting closed. Winner: moon gravity {ending}"]


@pytest.mark.parametrize("body", [
    b'{"data":[{"is_sent":false}]}', b'{"data":[]}', b'{}', b'[]', b'not json',
])
def test_unconfirmed_or_invalid_responses_fail(body):
    platform = TwitchPlatform("client", "token", "123", opener=lambda *a, **k: Response(body))
    with pytest.raises(PlatformError):
        platform.announce_result(RoundResult("effect", 1, 1, False))


@pytest.mark.parametrize("error", [
    HTTPError("https://example.com/secret-token", 429, "secret-token", {}, None),
    URLError("secret-token"),
])
def test_transport_errors_do_not_leak_secrets_or_retry(error, caplog):
    calls = []

    def fail(*args, **kwargs):
        calls.append(1)
        raise error

    platform = TwitchPlatform("client", "secret-token", "123", opener=fail)
    with caplog.at_level(logging.WARNING, logger="chaos_voting.twitch.chat"), \
            pytest.raises(PlatformError) as exc:
        platform.announce_result(RoundResult("effect", 1, 1, False))
    assert len(calls) == 1
    assert "secret-token" not in caplog.text
    assert "secret-token" not in str(exc.value)


def test_late_401_does_not_require_reauthorization_or_resend():
    access = TwitchAccess(TwitchCredentials("123", "login", 60, "old", "first"), 0, clock=lambda: 0)
    requests = []

    def fail(request, **kwargs):
        requests.append(request)
        access.update(TwitchCredentials("123", "login", 60, "new", "second"), 0)
        raise HTTPError("url", 401, "private", {}, None)

    platform = TwitchPlatform("client", access, "123", opener=fail)
    with pytest.raises(PlatformError) as error:
        platform.announce_options(("first", "second"))
    assert error.value.issue is PlatformIssue.TOKEN_CHANGED
    assert access.current() == "new"
    assert len(requests) == 1


@pytest.mark.parametrize(("headers", "delay"), [
    ({"Retry-After": "45"}, 45),
    ({"Retry-After": "Thu, 01 Jan 1970 00:05:00 GMT", "Ratelimit-Reset": "150"}, 200),
    ({"Ratelimit-Reset": "invalid"}, 60),
    ({"Retry-After": "9" * 100}, 60),
])
def test_rate_limited_chat_reports_delay_without_retry(headers, delay, monkeypatch):
    monkeypatch.setattr("chaos_voting.twitch.errors.time", lambda: 100.25)
    requests = []

    def fail(request, **kwargs):
        requests.append(request)
        raise HTTPError("url", 429, "private", headers, None)

    platform = TwitchPlatform("client", "token", "123", opener=fail)
    with pytest.raises(PlatformError) as error:
        platform.announce_options(("first", "second"))
    assert error.value.issue is PlatformIssue.RATE_LIMIT
    assert error.value.retry_after == delay
    assert len(requests) == 1


def test_long_announcement_fails_without_sending():
    platform = TwitchPlatform("client", "token", "123", opener=lambda *a, **k: pytest.fail())
    with pytest.raises(PlatformError):
        platform.announce_options(("a" * 491, "b"))


def test_incomplete_response_is_a_platform_error():
    class TruncatedResponse(Response):
        def read(self, *args):
            raise IncompleteRead(b"partial", 10)

    platform = TwitchPlatform(
        "client", "token", "123", opener=lambda *a, **k: TruncatedResponse()
    )
    with pytest.raises(PlatformError):
        platform.announce_result(RoundResult("effect", 1, 1, False))
