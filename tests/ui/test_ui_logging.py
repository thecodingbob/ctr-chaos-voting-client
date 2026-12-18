import logging
from types import SimpleNamespace
from unittest.mock import Mock

from chaos_voting.ui.ui_logs import LogHandler, LogPanel


def test_log_handler_formats_records():
    handler = LogHandler()
    record = logging.LogRecord("chaos_voting.test", logging.INFO, "", 0, "Started %s", ("session",), None)
    handler.emit(record)
    assert "INFO Started session" in handler.messages.get_nowait()


def test_display_drains_queue_and_schedules_next_update():
    handler = LogHandler()
    handler.messages.put_nowait("First")
    handler.messages.put_nowait("Second")
    app = SimpleNamespace(log_handler=handler, log_view=Mock(), after=Mock(), _show_logs=Mock())
    LogPanel._show_logs(app)
    app.log_view.insert.assert_called_once_with("end", "First\nSecond\n")
    assert handler.messages.empty()
    app.after.assert_called_once()


def test_destroy_removes_handler():
    logger = Mock()
    app = SimpleNamespace(after_cancel=Mock(), log_poll="timer", app_logger=logger,
                          log_handler=Mock())
    LogPanel._on_destroy(app, SimpleNamespace(widget=object()))
    logger.removeHandler.assert_not_called()
    LogPanel._on_destroy(app, SimpleNamespace(widget=app))
    app.after_cancel.assert_called_once_with("timer")
    logger.removeHandler.assert_called_once_with(app.log_handler)
    logger.setLevel.assert_not_called()


def test_display_limits_work_per_update():
    handler = LogHandler()
    for _ in range(101):
        handler.messages.put_nowait("message")
    app = SimpleNamespace(log_handler=handler, log_view=Mock(), after=Mock(), _show_logs=Mock())
    LogPanel._show_logs(app)
    assert handler.messages.qsize() == 1
