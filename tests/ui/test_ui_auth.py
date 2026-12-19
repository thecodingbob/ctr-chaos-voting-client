from queue import Queue
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

from chaos_voting.twitch.auth import AuthenticationError, TwitchCredentials
from chaos_voting.ui.auth import AuthPanel, authorize


def test_authorization_sends_device_and_credentials(monkeypatch):
    monkeypatch.setattr("chaos_voting.ui.auth._POLL_SECONDS", 0)
    maintenance = Mock()
    monkeypatch.setattr("chaos_voting.ui.auth.maintain_access", maintenance)
    credentials = TwitchCredentials("id", "login", 60, "access", "refresh")

    class Auth:
        def __init__(self, client_id):
            assert client_id == "client"

        def start(self):
            return SimpleNamespace(verification_uri="https://example.test", user_code="code")

        def poll(self):
            return credentials

    events = Queue()
    authorize("client", events, Event(), auth_factory=Auth)
    assert events.get_nowait() == ("device", ("https://example.test", "code"))
    kind, (access, login) = events.get_nowait()
    assert kind == "credentials"
    assert login == credentials.login
    assert maintenance.call_args.args[1] is access
    assert maintenance.call_args.args[2] == credentials
    assert access.current() is None


def test_authorization_failure_does_not_expose_exception(caplog):
    class Auth:
        def __init__(self, client_id):
            pass

        def start(self):
            raise AuthenticationError("secret value")

    events = Queue()
    authorize("client", events, Event(), auth_factory=Auth)
    assert "secret value" not in repr(events.get_nowait())
    assert "secret value" not in caplog.text


def test_cancelled_authorization_does_not_publish_device():
    stop = Event()
    stop.set()

    class Auth:
        def __init__(self, client_id):
            pass

        def start(self):
            return SimpleNamespace(verification_uri="uri", user_code="code")

    events = Queue()
    authorize("client", events, stop, auth_factory=Auth)
    assert events.empty()


def panel():
    app = AuthPanel.__new__(AuthPanel)
    app._events, app._stop = Queue(), Event()
    app.credentials, app.status, app.after = Mock(), Mock(), Mock()
    return app


def test_client_id_change_discards_credentials():
    app = panel()
    access = app.credentials
    AuthPanel._client_id_changed(app)
    assert app.credentials is None
    assert app._stop.is_set()
    access.invalidate.assert_called_once()
    app.status.set.assert_called_once_with("Client ID changed; reconnect to Twitch.")


def test_expired_credentials_are_discarded():
    app = panel()
    app.credentials.current.return_value = None
    AuthPanel._drain_events(app)
    assert app.credentials is None
    assert app._stop.is_set()
    app.status.set.assert_called_once_with("Twitch authorization lost. Reconnect to Twitch.")
