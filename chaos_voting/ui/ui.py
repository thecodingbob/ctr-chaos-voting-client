"""Desktop configuration and session controls."""

import logging
import tkinter as tk
from math import ceil, isfinite
from pathlib import Path
from time import monotonic
from tkinter import filedialog, messagebox, ttk

from chaos_voting.overlay import Overlay
from chaos_voting.session import SessionSnapshot, SessionState
from chaos_voting.ui.auth import AuthPanel
from chaos_voting.ui.ui_logs import LogPanel
from chaos_voting.ui.worker import SessionWorker
from chaos_voting.voting import RoundState

_SESSION_POLL_MS = 100


def round_details(snapshot: SessionSnapshot, winner: str | None, now: float) -> str:
    current = snapshot.round
    lines = []
    if current:
        if current.state is RoundState.OPEN and current.deadline is not None:
            remaining = max(0, ceil(current.deadline - now))
            lines.append(f"{remaining} s remaining" if remaining else "Closing voting…")
        if current.cancellation_reason:
            lines.append(f"Cancelled — {current.cancellation_reason}")
        for number, (option, count) in enumerate(zip(current.options, current.counts), 1):
            unit = "vote" if count == 1 else "votes"
            lines.append(f"{number}. {option}  —  {count} {unit}")
    if winner:
        lines.append(f"Last voting winner — {winner}")
    return "\n".join(lines)


def validate_settings(game_directory: str, duration: str) -> tuple[Path, float]:
    """Validate the values entered in the desktop form."""
    if not game_directory.strip():
        raise ValueError("Select the Chaos files folder.")
    directory = Path(game_directory.strip())
    if not directory.is_dir():
        raise ValueError("The selected Chaos files folder does not exist.")
    try:
        seconds = float(duration)
    except ValueError:
        raise ValueError("Voting duration must be a number of seconds.") from None
    if not isfinite(seconds) or seconds <= 0:
        raise ValueError("Voting duration must be a positive finite number.")
    return directory, seconds


class DesktopApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        root.title("CTR Chaos Voting")
        root.minsize(520, 400)

        self.game_directory = tk.StringVar(root)
        self.duration = tk.StringVar(root, value="20")
        self.status = tk.StringVar(root, value="Session stopped")
        self.details = tk.StringVar(root)
        self.overlay = Overlay()
        self.overlay_enabled = tk.BooleanVar(root)
        self.overlay_url = tk.StringVar(root)
        self._worker: SessionWorker | None = None
        self._closing = False

        content = ttk.Frame(root, padding=16)
        content.grid(sticky="nsew")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        content.columnconfigure(0, weight=1)
        content.rowconfigure(3, weight=1)

        self._build_settings(content)
        self._build_twitch(content)
        self._build_session(content)
        LogPanel(content).grid(row=3, column=0, sticky="nsew", pady=(12, 0))
        root.protocol("WM_DELETE_WINDOW", self._close)
        self._poll_session()

    def _build_settings(self, content: ttk.Frame) -> None:
        settings = ttk.LabelFrame(content, text="Configuration", padding=10)
        self.settings = settings
        settings.grid(row=0, column=0, sticky="ew")
        settings.columnconfigure(1, weight=1)
        ttk.Label(settings, text="Chaos files folder").grid(row=0, column=0, sticky="w", padx=(0, 8))
        ttk.Entry(settings, textvariable=self.game_directory).grid(row=0, column=1, sticky="ew")
        ttk.Button(settings, text="Browse…", command=self._browse).grid(row=0, column=2, padx=(8, 0))
        ttk.Label(settings, text="Voting duration (seconds)").grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Entry(settings, textvariable=self.duration, width=12).grid(row=1, column=1, sticky="w", pady=(8, 0))
        ttk.Button(settings, text="Check configuration", command=self._check_settings).grid(
            row=2, column=1, sticky="w", pady=(10, 0)
        )
        overlay = ttk.Frame(settings)
        overlay.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        overlay.columnconfigure(1, weight=1)
        ttk.Checkbutton(overlay, text="OBS overlay", variable=self.overlay_enabled,
                        command=self._toggle_overlay).grid(row=0, column=0)
        ttk.Entry(overlay, textvariable=self.overlay_url, state="readonly").grid(
            row=0, column=1, sticky="ew", padx=8
        )
        self.copy_button = ttk.Button(overlay, text="Copy URL", command=self._copy_url,
                                      state="disabled")
        self.copy_button.grid(row=0, column=2)

    def _toggle_overlay(self) -> None:
        if self.overlay_enabled.get():
            try:
                self.overlay_url.set(self.overlay.start())
            except (OSError, RuntimeError):
                logging.getLogger(__name__).error("Could not start the OBS overlay")
                self.overlay_enabled.set(False)
                messagebox.showerror("OBS overlay", "Could not start the local overlay. "
                                     "Check for another running client and retry.", parent=self.root)
                return
            self.copy_button.configure(state="normal")
        else:
            self.overlay.close()
            self.overlay_url.set("")
            self.copy_button.configure(state="disabled")

    def _copy_url(self) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(self.overlay_url.get())

    def _build_twitch(self, content: ttk.Frame) -> None:
        self.auth = AuthPanel(content)
        self.auth.grid(row=1, column=0, sticky="ew", pady=(12, 0))

    def _build_session(self, content: ttk.Frame) -> None:
        session = ttk.LabelFrame(content, text="Session", padding=10)
        session.grid(row=2, column=0, sticky="nsew", pady=(12, 0))
        session.columnconfigure(0, weight=1)
        ttk.Label(session, textvariable=self.status, wraplength=460).grid(row=0, column=0, columnspan=2, sticky="w")
        session.rowconfigure(2, minsize=96)
        controls = ttk.Frame(session)
        controls.grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.start_button = ttk.Button(controls, text="Start", command=self._start)
        self.start_button.grid(row=0, column=0)
        self.stop_button = ttk.Button(controls, text="Stop", command=self._stop, state="disabled")
        self.stop_button.grid(row=0, column=1, padx=8)
        ttk.Label(session, textvariable=self.details, wraplength=540).grid(
            row=2, column=0, sticky="ew", pady=(8, 0)
        )

    def _lock_settings(self, locked: bool) -> None:
        state = "disabled" if locked else "normal"
        for widget in self.settings.winfo_children():
            if isinstance(widget, (ttk.Entry, ttk.Button)):
                widget.configure(state=state)
        self.auth.client_entry.configure(state=state)
        self.auth.connect_button.configure(state=state)

    def _start(self) -> None:
        credentials = self.auth.credentials
        if self._worker or self._closing or credentials is None:
            return
        try:
            directory, duration = validate_settings(self.game_directory.get(), self.duration.get())
        except ValueError as exc:
            messagebox.showerror("Invalid configuration", str(exc), parent=self.root)
            return
        self._worker = SessionWorker()
        self._worker.start(directory, duration, self.auth.client_id.get().strip(), credentials)
        self._lock_settings(True)
        self.start_button.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self.status.set("Starting session…")
        self.details.set("")
        self.overlay.update(*self._worker.read())

    def _stop(self) -> None:
        if self._worker:
            self._worker.stop.set()
            self.stop_button.configure(state="disabled")
            self.status.set("Stopping… Any submitted command may still be consumed later.")
            self.overlay.update(SessionSnapshot(SessionState.STOPPED, "Stopping session…", None), None)

    def _close(self) -> None:
        self._closing = True
        self._stop()

    def _poll_session(self) -> None:
        if self._worker:
            if self.auth.credentials is None and not self._worker.stop.is_set():
                self._stop()
            running = self._worker.is_alive()
            snapshot, winner = self._worker.read()
            if not running or not self._worker.stop.is_set():
                self.status.set(snapshot.message)
                self.details.set(round_details(snapshot, winner, monotonic()))
                self.overlay.update(snapshot, winner)
            if not running:
                self._worker = None
                self.stop_button.configure(state="disabled")
                self._lock_settings(False)
        if self._worker is None:
            if self._closing:
                self.overlay.close()
                self.root.destroy()
                return
            self.start_button.configure(state="normal" if self.auth.credentials else "disabled")
        self.root.after(_SESSION_POLL_MS, self._poll_session)

    def _browse(self) -> None:
        directory = filedialog.askdirectory(parent=self.root, title="Select the Chaos files folder")
        if directory:
            self.game_directory.set(directory)

    def _check_settings(self) -> None:
        try:
            validate_settings(self.game_directory.get(), self.duration.get())
        except ValueError as exc:
            messagebox.showerror("Invalid configuration", str(exc), parent=self.root)
        else:
            messagebox.showinfo(
                "Configuration", "Folder and duration look valid. The effects catalog was not checked.",
                parent=self.root,
            )


def main() -> None:
    logging.getLogger("chaos_voting").setLevel(logging.INFO)
    root = tk.Tk()
    DesktopApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
