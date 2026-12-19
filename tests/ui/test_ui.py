import runpy
from dataclasses import replace
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from chaos_voting.session import SessionSnapshot, SessionState
from chaos_voting.twitch.audience import VoteAudience
from chaos_voting.ui.ui import DesktopApp, validate_settings
from chaos_voting.voting import RoundSnapshot, RoundState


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
    app._displayed = (SessionSnapshot(SessionState.STOPPED, "Stopped", None), None, None)
    app._start_enabled = None
    app._lock_settings = Mock()
    app._save_preferences = Mock()
    worker = Mock(stop=Event())
    worker.read.return_value = (app._displayed[0], None)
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


def test_idle_start_button_changes_only_with_authorization(desktop):
    app, _ = desktop
    app.auth.credentials = None
    app._poll_session()
    app._poll_session()
    app.start_button.configure.assert_called_once_with(state="disabled")
    app.auth.credentials = object()
    app._poll_session()
    app._poll_session()
    assert app.start_button.configure.call_count == 2
    app.start_button.configure.assert_called_with(state="normal")


def test_poll_updates_only_changed_session_and_countdown(desktop, monkeypatch):
    app, worker = desktop
    current = RoundSnapshot(RoundState.OPEN, ("a", "b"), (0, 0), 20, None, None)
    snapshot = SessionSnapshot(SessionState.VOTING, "Open", current)
    worker.read.return_value = (snapshot, None)
    clock = Mock(return_value=10.1)
    monkeypatch.setattr("chaos_voting.ui.ui.monotonic", clock)
    app._start()
    for _ in range(10):
        app._poll_session()
    app.details.set.assert_called_once()
    assert "10 s remaining" in app.details.set.call_args.args[0]
    clock.return_value = 11
    app._poll_session()
    assert "9 s remaining" in app.details.set.call_args.args[0]
    app.overlay.update.assert_called_once()
    worker.read.return_value = (replace(snapshot, round=replace(current, counts=(1, 0))), None)
    app._poll_session()
    assert "1. a  —  1 vote" in app.details.set.call_args.args[0]
    assert app.overlay.update.call_count == 2
    app.status.set.assert_called_once_with("Open")
    clock.return_value = 20
    app._poll_session()
    assert "Closing voting" in app.details.set.call_args.args[0]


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


def test_check_settings_reports_partial_validation(desktop, monkeypatch):
    app, _ = desktop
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
    assert app._overlay_requested is False
    error.assert_called_once()
    app._overlay_requested = True
    app._toggle_overlay()
    assert app._overlay_requested is True
