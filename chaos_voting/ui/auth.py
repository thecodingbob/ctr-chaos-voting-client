"""Twitch device authorization controls for the desktop application."""

import logging
import tkinter as tk
from queue import Empty, Queue
from threading import Event, Thread
from time import monotonic
from tkinter import ttk

from chaos_voting.twitch.access import TwitchAccess, maintain_access
from chaos_voting.twitch.audience import VoteAudience
from chaos_voting.twitch.auth import AuthenticationError, TwitchDeviceAuth

logger = logging.getLogger(__name__)
_POLL_SECONDS = 1.0
_UI_POLL_MS = 200


def authorize(client_id: str, events: Queue, stop: Event, *, auth_factory=TwitchDeviceAuth) -> None:
    """Run the network portion on a worker; never put secrets into logs."""
    access = None
    try:
        auth = auth_factory(client_id)
        device = auth.start()
        if stop.is_set():
            return
        events.put(("device", (device.verification_uri, device.user_code)))
        while not stop.wait(_POLL_SECONDS):
            started = monotonic()
            credentials = auth.poll()
            if credentials is not None:
                if stop.is_set():
                    return
                access = TwitchAccess(credentials, started)
                events.put(("credentials", (access, credentials.login)))
                maintain_access(auth, access, credentials, started, stop)
                return
    except AuthenticationError:
        logger.warning("Twitch authorization failed")
        if access is None and not stop.is_set():
            events.put(("error", "Twitch authorization failed. Check the client ID and try again."))
    except Exception:  # noqa: BLE001 - do not expose exceptions from network boundaries
        logger.error("Unexpected Twitch authorization failure")
        if access is None and not stop.is_set():
            events.put(("error", "Unexpected Twitch authorization failure."))
    finally:
        if access is not None:
            access.invalidate()


class AuthPanel(ttk.LabelFrame):
    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent, text="Twitch", padding=10)
        self.columnconfigure(1, weight=1)
        self.client_id = tk.StringVar(self)
        self.status = tk.StringVar(self, value="Not connected")
        self.verification_uri = tk.StringVar(self)
        self.credentials: TwitchAccess | None = None
        self.client_id.trace_add("write", self._client_id_changed)
        self._events: Queue = Queue()
        self._stop = Event()
        self._worker: Thread | None = None
        ttk.Label(self, text="Client ID").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.client_entry = ttk.Entry(self, textvariable=self.client_id, show="•")
        self.client_entry.grid(row=0, column=1, sticky="ew")
        self.connect_button = ttk.Button(self, text="Connect Twitch", command=self._connect)
        self.connect_button.grid(row=1, column=0, sticky="w", pady=(8, 0))
        voting = ttk.Frame(self)
        voting.grid(row=1, column=1, sticky="e", pady=(8, 0))
        ttk.Label(voting, text="Who can vote?").pack(side="left", padx=(0, 8))
        self.audience_box = ttk.Combobox(
            voting, values=[group.value for group in VoteAudience], state="readonly", width=22
        )
        self.audience_box.set(VoteAudience.EVERYONE.value)
        self.audience_box.pack(side="left")
        ttk.Label(self, textvariable=self.status, wraplength=460).grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(8, 0)
        )
        ttk.Entry(self, textvariable=self.verification_uri, state="readonly").grid(
            row=3, column=0, columnspan=2, sticky="ew", pady=(8, 0)
        )
        self.bind("<Destroy>", self._on_destroy, add="+")
        self._timer = self.after(_UI_POLL_MS, self._drain_events)

    def _connect(self) -> None:
        client_id = self.client_id.get().strip()
        if not client_id:
            self.status.set("Enter a Twitch application Client ID.")
            return
        if self.credentials is None and self._worker is not None and self._worker.is_alive():
            return
        self._disconnect()
        self.verification_uri.set("")
        self._stop = Event()
        self._events = Queue()
        self.connect_button.configure(state="disabled")
        self.client_entry.configure(state="disabled")
        self.status.set("Requesting Twitch authorization…")
        self._worker = Thread(target=authorize, args=(client_id, self._events, self._stop), daemon=True)
        self._worker.start()

    def _drain_events(self) -> None:
        while True:
            try:
                kind, value = self._events.get_nowait()
            except Empty:
                break
            if kind == "device":
                uri, code = value
                self.verification_uri.set(uri)
                self.status.set(f"Open the address below and enter code: {code}")
            elif kind == "credentials":
                self.credentials, login = value
                self.verification_uri.set("")
                self.status.set(f"Authorized as {login}. Automatic renewal enabled.")
                self.connect_button.configure(state="normal")
                self.client_entry.configure(state="normal")
            elif kind == "error":
                self.verification_uri.set("")
                self.status.set(value)
                self.connect_button.configure(state="normal")
                self.client_entry.configure(state="normal")
        if self.credentials is not None and self.credentials.current() is None:
            self._disconnect()
            self.status.set("Twitch authorization lost. Reconnect to Twitch.")
        self._timer = self.after(_UI_POLL_MS, self._drain_events)

    def _disconnect(self) -> None:
        self._stop.set()
        if self.credentials is not None:
            self.credentials.invalidate()
            self.credentials = None
        self._worker = None

    def _client_id_changed(self, *_args: object) -> None:
        if self.credentials is not None:
            self._disconnect()
            self.status.set("Client ID changed; reconnect to Twitch.")

    def _on_destroy(self, event: tk.Event) -> None:
        if event.widget is self:
            self._disconnect()
            self.after_cancel(self._timer)
