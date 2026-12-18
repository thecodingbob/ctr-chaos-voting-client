"""Configuration for a local audience without Twitch."""

import tkinter as tk
from tkinter import ttk

from chaos_voting.simulation import MAX_VIEWERS, Simulation


class SimulationPanel(ttk.Frame):
    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent, padding=10)
        self.viewers = tk.StringVar(self, value=str(Simulation().viewers))
        self.tie = tk.BooleanVar(self)
        self.use_files = tk.BooleanVar(self)
        ttk.Label(self, text="Simulated viewers").grid(row=0, column=0, sticky="w")
        self.count = ttk.Spinbox(self, from_=0, to=MAX_VIEWERS, textvariable=self.viewers, width=8)
        self.count.grid(row=0, column=1, padx=8)
        self.tie_box = ttk.Checkbutton(self, text="Tie between 1 and 2", variable=self.tie)
        self.tie_box.grid(row=0, column=2, sticky="w")
        ttk.Label(self, text="Each viewer votes once at random. Set 0 for no votes.").grid(
            row=1, column=0, columnspan=3, sticky="w", pady=6
        )
        self.files_box = ttk.Checkbutton(self, text="Use real CTR files and send winning commands",
                                         variable=self.use_files)
        self.files_box.grid(row=2, column=0, columnspan=3, sticky="w")
        ttk.Label(self, text="Leave unchecked to preview sample effects without writing files.").grid(
            row=3, column=0, columnspan=3, sticky="w", pady=6
        )

    def settings(self) -> Simulation:
        try:
            viewers = int(self.viewers.get())
        except ValueError:
            raise ValueError("Simulated viewers must be a whole number.") from None
        return Simulation(viewers, self.tie.get())

    def lock(self, locked: bool) -> None:
        for widget in self.count, self.tie_box, self.files_box:
            widget.configure(state="disabled" if locked else "normal")
