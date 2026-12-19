import runpy
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from chaos_voting.twitch.audience import VoteAudience
from chaos_voting.ui.ui import DesktopApp, validate_settings


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    app = DesktopApp.__new__(DesktopApp)
    app.root = Mock()
    app.overlay = Mock()
    app.auth = Mock()
    app.auth.audience_box.get.return_value = "VIPs only"
    app.platforms, app.simulation, app.disconnect_button = Mock(), Mock(), Mock()
    app.game_directory = Mock()
    app.game_directory.get.return_value = str(tmp_path)
    app.duration = Mock()
    app.duration.get.return_value = "20"
    app.start_button, app.stop_button = Mock(), Mock()
    app.status, app.details = Mock(), Mock()
    app._closing, app._worker = False, None
    app._lock_settings = Mock()
    app._save_preferences = Mock()
    worker = Mock(stop=Event())
    worker.read.return_value = (SimpleNamespace(message="Stopped", round=None), None)
    worker.is_alive.return_value = True
    monkeypatch.setattr("chaos_voting.ui.ui.SessionWorker", lambda: worker)
    return app, worker


@pytest.mark.parametrize("expire", [True, False])
def test_session_controls_wait_for_worker_before_closing(desktop, expire):
    app, worker = desktop
    app._start()
    app._start()
    worker.start.assert_called_once()
    assert worker.start.call_args.kwargs["audience"] is VoteAudience.VIPS
    app._lock_settings.assert_called_once_with(True)
    if expire:
        app.auth.credentials = None
        app._poll_session()
        assert worker.stop.is_set()
    app._close()
    app._poll_session()
    assert worker.stop.is_set()
    app.root.destroy.assert_not_called()
    worker.is_alive.return_value = False
    app._poll_session()
    app.root.destroy.assert_called_once()
    app._save_preferences.assert_called_once()
    app.overlay.close.assert_called_once()
    assert app._worker is None


@pytest.mark.parametrize("use_files", [False, True])
def test_simulation_file_access_is_opt_in(desktop, tmp_path, use_files):
    app, worker = desktop
    app.auth.credentials = None
    app.platforms.select.return_value = str(app.simulation)
    app.simulation.use_files.get.return_value = use_files
    worker.read.return_value = (Mock(message="Open", round=None), None)
    app._start()
    worker.start.assert_not_called()
    worker.start_simulation.assert_called_once_with(
        app.simulation.settings.return_value, 20, tmp_path if use_files else None
    )
    app._poll_session()
    assert not worker.stop.is_set()
    app._disconnect()
    worker.disconnect.set.assert_called_once()
    app._stop()
    assert worker.stop.is_set()


def test_package_entry_point(monkeypatch):
    main = Mock()
    monkeypatch.setattr("chaos_voting.ui.ui.main", main)
    runpy.run_module("chaos_voting.ui", run_name="__main__")
    main.assert_called_once_with()


def test_validate_settings(tmp_path):
    assert validate_settings(str(tmp_path), "20.5") == (tmp_path, 20.5)


@pytest.mark.parametrize("duration", ["", "no", "0", "-1", "inf", "nan"])
def test_invalid_duration(tmp_path, duration):
    with pytest.raises(ValueError, match="duration"):
        validate_settings(str(tmp_path), duration)


def test_missing_game_folder(tmp_path):
    with pytest.raises(ValueError, match="Chaos files folder"):
        validate_settings("", "20")
    with pytest.raises(ValueError, match="does not exist"):
        validate_settings(str(tmp_path / "missing"), "20")


def test_browse_cancel_and_selection(monkeypatch):
    directory = Mock()
    app = SimpleNamespace(root=object(), game_directory=directory)
    dialog = Mock(side_effect=["", "selected"])
    monkeypatch.setattr("chaos_voting.ui.ui.filedialog.askdirectory", dialog)
    DesktopApp._browse(app)
    directory.set.assert_not_called()
    DesktopApp._browse(app)
    directory.set.assert_called_once_with("selected")


def test_check_settings_reports_partial_validation(tmp_path, monkeypatch):
    app = SimpleNamespace(root=object(), game_directory=Mock(), duration=Mock(),
                          preview=False, simulating=False)
    app.game_directory.get.return_value = str(tmp_path)
    app.duration.get.return_value = "20"
    info, error = Mock(), Mock()
    monkeypatch.setattr("chaos_voting.ui.ui.messagebox.showinfo", info)
    monkeypatch.setattr("chaos_voting.ui.ui.messagebox.showerror", error)
    DesktopApp._check_settings(app)
    assert "catalog was not checked" in info.call_args.args[1]
    app.duration.get.return_value = "invalid"
    DesktopApp._check_settings(app)
    error.assert_called_once()


def test_overlay_toggle_is_independent_of_session(monkeypatch):
    app = DesktopApp.__new__(DesktopApp)
    app.root = Mock()
    app.overlay = Mock()
    app.overlay_enabled, app.overlay_url, app.copy_button = Mock(), Mock(), Mock()
    app.overlay_enabled.get.return_value = True
    app.overlay.start.return_value = "http://127.0.0.1:8765/"
    app._toggle_overlay()
    app.overlay_url.set.assert_called_once_with(app.overlay.start.return_value)
    app.overlay_enabled.get.return_value = False
    app._toggle_overlay()
    app.overlay.close.assert_called_once()
    app.overlay_url.set.assert_called_with("")
    error = Mock()
    monkeypatch.setattr("chaos_voting.ui.ui.messagebox.showerror", error)
    app.overlay_enabled.get.return_value = True
    app.overlay.start.side_effect = OSError("address in use")
    app._toggle_overlay()
    app.overlay_enabled.set.assert_called_once_with(False)
    assert app._overlay_requested is True
    error.assert_called_once()
