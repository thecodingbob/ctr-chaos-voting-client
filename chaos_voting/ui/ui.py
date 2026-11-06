"""Initial desktop interface; session and authentication are not connected yet."""

import logging
import tkinter as tk
from math import isfinite
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from chaos_voting.ui.ui_logs import LogPanel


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
        self.status = tk.StringVar(root, value="Not connected. Session controls are not available yet.")

        content = ttk.Frame(root, padding=16)
        content.grid(sticky="nsew")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        content.columnconfigure(0, weight=1)
        content.rowconfigure(2, weight=1)
        content.rowconfigure(3, weight=1)

        self._build_settings(content)
        self._build_twitch(content)
        self._build_session(content)
        LogPanel(content).grid(row=3, column=0, sticky="nsew", pady=(12, 0))

    def _build_settings(self, content: ttk.Frame) -> None:
        settings = ttk.LabelFrame(content, text="Configuration", padding=10)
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

    def _build_twitch(self, content: ttk.Frame) -> None:
        twitch = ttk.LabelFrame(content, text="Twitch", padding=10)
        twitch.grid(row=1, column=0, sticky="ew", pady=(12, 0))
        ttk.Label(twitch, text="Authentication is not connected yet.").grid(row=0, column=0, sticky="w")
        ttk.Button(twitch, text="Connect Twitch", state="disabled").grid(row=1, column=0, sticky="w", pady=(8, 0))

    def _build_session(self, content: ttk.Frame) -> None:
        session = ttk.LabelFrame(content, text="Session", padding=10)
        session.grid(row=2, column=0, sticky="nsew", pady=(12, 0))
        session.columnconfigure(0, weight=1)
        ttk.Label(session, textvariable=self.status, wraplength=460).grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Button(session, text="Start", state="disabled").grid(row=1, column=0, sticky="w", pady=(10, 0))
        ttk.Button(session, text="Stop", state="disabled").grid(row=1, column=1, sticky="w", pady=(10, 0))
        ttk.Label(session, text="Voting options and results will appear here.").grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(10, 0)
        )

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
