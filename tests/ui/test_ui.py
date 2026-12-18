import runpy
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from chaos_voting.ui.ui import DesktopApp, validate_settings


@pytest.mark.parametrize("expire", [True, False])
def test_session_controls_wait_for_worker_before_closing(tmp_path, monkeypatch, expire):
    app = DesktopApp.__new__(DesktopApp)
    app.root = Mock()
    app.auth = Mock()
    app.game_directory = Mock()
    app.game_directory.get.return_value = str(tmp_path)
    app.duration = Mock()
    app.duration.get.return_value = "20"
    app.start_button, app.stop_button = Mock(), Mock()
    app.status, app.details = Mock(), Mock()
    app._closing, app._worker = False, None
    app._lock_settings = Mock()
    worker = Mock(stop=Event())
    worker.read.return_value = (SimpleNamespace(message="Stopped", round=None), None)
    worker.is_alive.return_value = True
    monkeypatch.setattr("chaos_voting.ui.ui.SessionWorker", lambda: worker)
    app._start()
    app._start()
    worker.start.assert_called_once()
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
    assert app._worker is None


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
    app = SimpleNamespace(root=object(), game_directory=Mock(), duration=Mock())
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
