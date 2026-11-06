"""Read-only Tk log panel for application messages."""

import logging
import tkinter as tk
from queue import Empty, Full, Queue
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText

_LOG_POLL_MS = 200
_LOG_QUEUE_LIMIT = 1000
_LOG_LINE_LIMIT = 500
_LOG_BATCH_LIMIT = 100
_LOG_MESSAGE_LIMIT = 4096


class LogHandler(logging.Handler):
    """Transfer log records to Tk without touching widgets from workers."""

    def __init__(self) -> None:
        super().__init__()
        self.messages: Queue[str] = Queue(maxsize=_LOG_QUEUE_LIMIT)
        self.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.messages.put_nowait(self.format(record)[:_LOG_MESSAGE_LIMIT])
        except Full:
            pass


class LogPanel(ttk.LabelFrame):
    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent, text="Application logs", padding=10)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.log_view = ScrolledText(self, height=8, state="disabled", wrap="word")
        self.log_view.grid(sticky="nsew")
        self.log_handler = LogHandler()
        self.log_handler.setLevel(logging.INFO)
        self.app_logger = logging.getLogger("chaos_voting")
        self.app_logger.addHandler(self.log_handler)
        self.bind("<Destroy>", self._on_destroy, add="+")
        self.log_poll = self.after(_LOG_POLL_MS, self._show_logs)

    def _show_logs(self) -> None:
        messages = []
        for _ in range(_LOG_BATCH_LIMIT):
            try:
                messages.append(self.log_handler.messages.get_nowait())
            except Empty:
                break
        if messages:
            self.log_view.configure(state="normal")
            self.log_view.insert("end", "\n".join(messages) + "\n")
            self.log_view.delete("1.0", f"end-{_LOG_LINE_LIMIT + 1} lines")
            self.log_view.see("end")
            self.log_view.configure(state="disabled")
        self.log_poll = self.after(_LOG_POLL_MS, self._show_logs)

    def _on_destroy(self, event: tk.Event) -> None:
        if event.widget is self:
            self.after_cancel(self.log_poll)
            self.app_logger.removeHandler(self.log_handler)
            self.log_handler.close()
