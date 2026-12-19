import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from chaos_voting.simulation import Simulation
from chaos_voting.twitch.audience import VoteAudience
from chaos_voting.ui.preferences import Preferences, preferences_path
from chaos_voting.ui.ui import DesktopApp


@pytest.fixture
def path(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    return tmp_path / "CTRE Chaos Voting" / "preferences.json"


def test_round_trip_and_clear(path):
    assert preferences_path() == path
    assert Preferences.load(path) == Preferences()
    prefs = Preferences(
        game_directory="C:/Giochi/Modalità caos", duration="12.5", client_id="my-app",
        audience=VoteAudience.SUBSCRIBERS_OR_VIPS, overlay_enabled=True,
        simulating=True, simulation=Simulation(24, True),
    )
    prefs.save(path)
    assert Preferences.load(path) == prefs
    assert "my-app" not in repr(prefs)
    assert json.loads(path.read_text())["client_id"] == "my-app"
    Preferences().save(path)
    assert Preferences.load(path) == Preferences()
    assert "my-app" not in path.read_text()


@pytest.mark.parametrize("contents", [b"{", b"[]", b"\xff", b"null"])
def test_malformed_preferences_use_defaults(path, contents):
    path.parent.mkdir()
    path.write_bytes(contents)
    assert Preferences.load(path) == Preferences()


def test_invalid_fields_do_not_discard_valid_settings(path):
    path.parent.mkdir()
    path.write_text(json.dumps({
        "duration": "nan", "client_id": "client", "audience": "unknown",
        "viewers": 3, "tie": True, "overlay_enabled": "false", "simulating": 1,
        "game_directory": "bad\x00path", "use_files": True, "access_token": "secret",
    }))
    prefs = Preferences.load(path)
    assert prefs == Preferences(client_id="client")
    prefs.save(path)
    assert "secret" not in path.read_text()
    assert "use_files" not in path.read_text()


def test_failed_replace_preserves_previous_file(path, monkeypatch):
    Preferences(duration="30").save(path)
    monkeypatch.setattr(Path, "replace", Mock(side_effect=PermissionError))
    with pytest.raises(PermissionError):
        Preferences().save(path)
    assert Preferences.load(path).duration == "30"
    assert list(path.parent.iterdir()) == [path]


def test_desktop_restores_preview_and_saves_only_preferences(path):
    prefs = Preferences(duration="15", audience=VoteAudience.VIPS, client_id="app",
                        overlay_enabled=True, simulating=True, simulation=Simulation(8, True))
    prefs.save(path)
    app = DesktopApp.__new__(DesktopApp)
    app.auth, app.platforms, app.simulation = Mock(), Mock(), Mock()
    app.game_directory, app.duration, app.overlay_enabled = Mock(), Mock(), Mock()
    app.overlay, app.overlay_url, app.copy_button = Mock(), Mock(), Mock()
    app.overlay_enabled.get.return_value = True
    app._restore_preferences()
    app.auth.client_id.set.assert_called_once_with("app")
    app.auth.audience_box.set.assert_called_once_with("VIPs only")
    app.platforms.select.assert_called_once_with(app.simulation)
    app.simulation.use_files.set.assert_not_called()
    app.simulation.tie.set.assert_called_once_with(True)
    app.overlay.start.assert_called_once()

    app.auth.client_id.get.return_value = ""
    app.auth.audience_box.get.return_value = "Subscribers only"
    app.auth.credentials = "secret"
    app.game_directory.get.return_value = "folder"
    app.duration.get.return_value = "invalid"
    app.simulation.settings.side_effect = ValueError
    app.overlay_enabled.get.return_value = False
    app._toggle_overlay()
    app.platforms.select.return_value = str(app.simulation)
    app._save_preferences()
    assert Preferences.load(path) == Preferences(
        duration="15", audience=VoteAudience.SUBSCRIBERS, game_directory="folder",
        simulating=True, simulation=Simulation(8, True),
    )
    assert "secret" not in path.read_text()
