"""Desktop configuration and session controls."""

import logging
import tkinter as tk
from pathlib import Path
from time import monotonic
from tkinter import filedialog, messagebox, ttk

from chaos_voting.overlay import Overlay
from chaos_voting.session import SessionSnapshot, SessionState
from chaos_voting.simulation import Simulation
from chaos_voting.twitch.audience import VoteAudience
from chaos_voting.ui.auth import AuthPanel
from chaos_voting.ui.preferences import Preferences, parse_duration, preferences_path
from chaos_voting.ui.simulation import SimulationPanel
from chaos_voting.ui.ui_logs import LogPanel
from chaos_voting.ui.worker import SessionWorker

_SESSION_POLL_MS = 100


def round_details(snapshot: SessionSnapshot, winner: str | None, remaining: int | None) -> str:
    current = snapshot.round
    lines = []
    if current:
        if remaining is not None:
            lines.append(f"{remaining} s remaining" if remaining else "Closing voting…")
        if current.cancellation_reason:
            lines.append(f"Cancelled — {current.cancellation_reason}")
        for number, (option, count) in enumerate(zip(current.options, current.counts), 1):
            unit = "vote" if count == 1 else "votes"
            lines.append(f"{number}. {option}  —  {count} {unit}")
    if winner:
        lines.append(f"Last voting winner — {winner}")
    return "\n".join(lines)


def validate_settings(game_directory: str | None, duration: str) -> tuple[Path | None, float]:
    """Validate the values entered in the desktop form."""
    directory = None
    if game_directory is not None:
        if not game_directory.strip():
            raise ValueError("Select the Chaos files folder.")
        directory = Path(game_directory.strip())
        if not directory.is_dir():
            raise ValueError("The selected Chaos files folder does not exist.")
    return directory, parse_duration(duration)


class DesktopApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        root.title("CTRE Chaos Voting")
        if root.tk.call("tk", "windowingsystem") == "win32":
            root.iconbitmap(str(Path(__file__).with_name("chaos.ico")))
        root.minsize(520, 400)

        self.game_directory = tk.StringVar(root)
        self.duration = tk.StringVar(root)
        self.status = tk.StringVar(root, value="Session stopped")
        self.details = tk.StringVar(root)
        self.overlay = Overlay()
        self.overlay_enabled = tk.BooleanVar(root)
        self.overlay_url = tk.StringVar(root)
        self._worker: SessionWorker | None = None
        self._displayed = (SessionSnapshot(SessionState.STOPPED, self.status.get(), None), None, None)
        self._start_enabled: bool | None = None
        self._closing = False

        content = ttk.Frame(root, padding=16)
        content.grid(sticky="nsew")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        content.columnconfigure(0, weight=1)
        content.rowconfigure(3, weight=1)

        self._build_settings(content)
        self._build_platforms(content)
        self._build_session(content)
        LogPanel(content).grid(row=3, column=0, sticky="nsew", pady=(12, 0))
        self._restore_preferences()
        root.protocol("WM_DELETE_WINDOW", self._close)
        self._poll_session()

    def _restore_preferences(self) -> None:
        self._preferences = prefs = Preferences.load(preferences_path())
        self.game_directory.set(prefs.game_directory)
        self.duration.set(prefs.duration)
        self.auth.client_id.set(prefs.client_id)
        self.auth.audience_box.set(prefs.audience.value)
        self.simulation.viewers.set(str(prefs.simulation.viewers))
        self.simulation.tie.set(prefs.simulation.tie)
        if prefs.simulating:
            self.platforms.select(self.simulation)
        self._overlay_requested = prefs.overlay_enabled
        if prefs.overlay_enabled:
            self.overlay_enabled.set(True)
            self._toggle_overlay()

    def _save_preferences(self) -> None:
        duration = self.duration.get().strip()
        try:
            parse_duration(duration)
        except ValueError:
            duration = self._preferences.duration
        try:
            simulation = self.simulation.settings()
        except ValueError:
            simulation = self._preferences.simulation
        prefs = Preferences(
            game_directory=self.game_directory.get().strip(),
            duration=duration,
            client_id=self.auth.client_id.get().strip(),
            audience=VoteAudience(self.auth.audience_box.get()),
            overlay_enabled=self._overlay_requested,
            simulating=self.simulating,
            simulation=simulation,
        )
        try:
            prefs.save(preferences_path())
        except OSError:
            logging.getLogger(__name__).warning("Could not save preferences")
            messagebox.showwarning("Preferences", "Could not save preferences. Check access to "
                                   "your local application data folder.", parent=self.root)

    def _build_settings(self, content: ttk.Frame) -> None:
        settings = ttk.LabelFrame(content, text="Configuration", padding=10)
        self.settings = settings
        settings.grid(row=0, column=0, sticky="ew")
        settings.columnconfigure(1, weight=1)
        ttk.Label(settings, text="Chaos files folder").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.folder = ttk.Entry(settings, textvariable=self.game_directory)
        self.folder.grid(row=0, column=1, sticky="ew")
        self.browse = ttk.Button(settings, text="Browse…", command=self._browse)
        self.browse.grid(row=0, column=2, padx=(8, 0))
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
        enabled = self.overlay_enabled.get()
        if enabled:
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
        # Preserve the last successful choice if the port is temporarily unavailable.
        self._overlay_requested = enabled

    def _copy_url(self) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(self.overlay_url.get())

    def _build_platforms(self, content: ttk.Frame) -> None:
        self.platforms = ttk.Notebook(content)
        self.platforms.grid(row=1, column=0, sticky="ew", pady=(12, 0))
        self.auth = AuthPanel(self.platforms)
        self.simulation = SimulationPanel(self.platforms)
        self.platforms.add(self.auth, text="Twitch")
        self.platforms.add(self.simulation, text="Simulation")
        self.platforms.bind("<<NotebookTabChanged>>", self._mode_changed)
        self.simulation.files_box.configure(command=self._mode_changed)

    @property
    def simulating(self) -> bool:
        return self.platforms.select() == str(self.simulation)

    @property
    def preview(self) -> bool:
        return self.simulating and not self.simulation.use_files.get()

    def _mode_changed(self, event=None) -> None:
        if self._worker:
            return
        if not self.simulating:
            self.simulation.use_files.set(False)
        state = "disabled" if self.preview else "normal"
        self.folder.configure(state=state)
        self.browse.configure(state=state)
        if self.simulating:
            self.disconnect_button.grid()
        else:
            self.disconnect_button.grid_remove()
        self.start_button.configure(text="Start preview" if self.preview else "Start")
        self._update_start_button()

    def _update_start_button(self) -> None:
        enabled = self._worker is None and (self.simulating or self.auth.credentials is not None)
        if self._start_enabled != enabled:
            self.start_button.configure(state="normal" if enabled else "disabled")
            self._start_enabled = enabled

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
        self.disconnect_button = ttk.Button(controls, text="Simulate disconnect", state="disabled",
                                             command=self._disconnect)
        self.disconnect_button.grid(row=0, column=2)
        self.disconnect_button.grid_remove()
        ttk.Label(session, textvariable=self.details, wraplength=540).grid(
            row=2, column=0, sticky="ew", pady=(8, 0)
        )

    def _lock_settings(self, locked: bool) -> None:
        state = "disabled" if locked else "normal"
        for widget in self.settings.winfo_children():
            if isinstance(widget, (ttk.Entry, ttk.Button)):
                widget.configure(state=state)
        self.platforms.tab(self.auth if self.simulating else self.simulation, state=state)
        if self.simulating:
            self.simulation.lock(locked)
        else:
            self.auth.set_busy(locked)
            self.auth.audience_box.configure(state="disabled" if locked else "readonly")
        if not locked:
            self._mode_changed()

    def _disconnect(self) -> None:
        if self.simulating and self._worker:
            self._worker.disconnect.set()
            self.disconnect_button.configure(state="disabled")

    def _read_settings(self) -> tuple[Path | None, float, Simulation | None] | None:
        try:
            folder = None if self.preview else self.game_directory.get()
            directory, duration = validate_settings(folder, self.duration.get())
            return directory, duration, self.simulation.settings() if self.simulating else None
        except ValueError as exc:
            messagebox.showerror("Invalid configuration", str(exc), parent=self.root)
            return None

    def _start(self) -> None:
        credentials = self.auth.credentials
        if self._worker or self._closing or (not self.simulating and credentials is None):
            return
        settings = self._read_settings()
        if settings is None:
            return
        directory, duration, simulation = settings
        self._worker = SessionWorker()
        if simulation:
            self._worker.start_simulation(simulation, duration, directory)
        else:
            assert directory is not None and credentials is not None
            self._worker.start(
                directory, duration, self.auth.client_id.get().strip(), credentials,
                audience=VoteAudience(self.auth.audience_box.get()),
            )
        self._lock_settings(True)
        self._update_start_button()
        self.stop_button.configure(state="normal")
        self._show_session(*self._worker.read())

    def _stop(self) -> None:
        if not self._worker or self._worker.stop.is_set():
            return
        self._worker.stop.set()
        self.stop_button.configure(state="disabled")
        message = ("Stopping preview…" if self.preview else
                   "Stopping… Any submitted command may still be consumed later.")
        self._show_session(SessionSnapshot(SessionState.STOPPED, message, None), None)

    def _close(self) -> None:
        self._closing = True
        self._stop()

    def _show_session(self, snapshot: SessionSnapshot, winner: str | None) -> None:
        remaining = snapshot.round.remaining_seconds(monotonic()) if snapshot.round else None
        current = snapshot, winner, remaining
        if current == self._displayed:
            return
        previous, old_winner, _ = self._displayed
        if previous.message != snapshot.message:
            self.status.set(snapshot.message)
        if previous.state != snapshot.state and self.simulating:
            enabled = snapshot.state is SessionState.VOTING
            self.disconnect_button.configure(state="normal" if enabled else "disabled")
        if snapshot != previous or winner != old_winner:
            self.overlay.update(snapshot, winner)
        self.details.set(round_details(snapshot, winner, remaining))
        self._displayed = current

    def _poll_session(self) -> None:
        if self._worker:
            if self.auth.credentials is None and not self.simulating:
                self._stop()
            running = self._worker.is_alive()
            if not running or not self._worker.stop.is_set():
                self._show_session(*self._worker.read())
            if not running:
                self._worker = None
                self.stop_button.configure(state="disabled")
                self._lock_settings(False)
        if self._worker is None:
            if self._closing:
                self.overlay.close()
                self._save_preferences()
                self.root.destroy()
                return
            self._update_start_button()
        self.root.after(_SESSION_POLL_MS, self._poll_session)

    def _browse(self) -> None:
        directory = filedialog.askdirectory(parent=self.root, title="Select the Chaos files folder")
        if directory:
            self.game_directory.set(directory)

    def _check_settings(self) -> None:
        if self._read_settings() is not None:
            messagebox.showinfo(
                "Configuration", "Preview settings look valid." if self.preview else
                "Folder and duration look valid. The effects catalog was not checked.",
                parent=self.root,
            )


def main() -> None:
    logging.getLogger("chaos_voting").setLevel(logging.INFO)
    root = tk.Tk()
    DesktopApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
