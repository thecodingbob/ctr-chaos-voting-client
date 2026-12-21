"""Run one session off the Tk thread and share immutable display data."""

import logging
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from threading import Event, Lock, Thread

from chaos_voting.game.files import GameFiles
from chaos_voting.runner import SessionRunner
from chaos_voting.session import Session, SessionSnapshot, SessionState
from chaos_voting.simulation import PreviewGame, SimulatedChat, SimulatedReceiver, Simulation
from chaos_voting.twitch.access import TwitchAccess
from chaos_voting.twitch.audience import VoteAudience
from chaos_voting.twitch.chat import TwitchPlatform
from chaos_voting.twitch.eventsub import EventSubClock, TwitchEventSub

logger = logging.getLogger(__name__)


class SessionWorker:
    def __init__(self) -> None:
        self.stop = Event()
        self.disconnect = Event()
        self._preview = False
        self._thread: Thread | None = None
        self._lock = Lock()
        self._snapshot = SessionSnapshot(SessionState.WAITING_CONNECTION, "Starting session…", None)
        self._winner: str | None = None

    def start(self, directory: Path, duration: float, client_id: str,
              credentials: TwitchAccess, *, audience: VoteAudience = VoteAudience.EVERYONE) -> None:
        def twitch() -> SessionRunner:
            account = client_id, credentials, credentials.user_id
            logger.info("Twitch voting audience: %s", audience.value)
            platform = TwitchPlatform(*account, audience=audience)
            clock = EventSubClock()
            session = Session(GameFiles(directory), platform, duration, clock=clock)
            receiver = TwitchEventSub(*account, audience=audience, event_clock=clock,
                                      on_connection=session.connection_changed,
                                      on_message=session.vote_event)
            return SessionRunner(session, receiver, on_update=self._publish)

        self._start(twitch)

    def start_simulation(self, settings: Simulation, duration: float,
                         directory: Path | None = None) -> None:
        def simulate() -> SessionRunner:
            self._preview = directory is None
            game = PreviewGame() if directory is None else GameFiles(directory)
            source = "sample effects" if self._preview else "real game files"
            logger.info("Starting simulation with %s", source)
            session = Session(game, SimulatedChat(), duration)
            receiver = SimulatedReceiver(session, settings, duration, self.disconnect)
            return SessionRunner(session, receiver, on_update=self._publish,
                                 tick_interval=settings.tick_interval(duration))

        self._start(simulate)

    def _start(self, factory: Callable[[], SessionRunner]) -> None:
        if self._thread is not None:
            raise RuntimeError("Session worker already started")
        self._thread = Thread(target=self._run, args=(factory,))
        self._thread.start()

    def is_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def read(self) -> tuple[SessionSnapshot, str | None]:
        with self._lock:
            return self._snapshot, self._winner

    def _publish(self, snapshot: SessionSnapshot) -> None:
        if self._preview:
            if snapshot.state is SessionState.WAITING_COMMAND:
                snapshot = replace(snapshot, message="Preview result. Next vote starts shortly.")
            elif snapshot.state is SessionState.STOPPED:
                snapshot = replace(snapshot, message="Preview stopped")
        with self._lock:
            self._snapshot = snapshot
            if snapshot.round and snapshot.round.winner:
                self._winner = snapshot.round.winner

    def _run(self, factory: Callable[[], SessionRunner]) -> None:
        try:
            factory().run(self.stop)
        except Exception:  # noqa: BLE001 - never expose external exceptions in Tk or logs
            logger.error("Unexpected session failure")
            self._publish(SessionSnapshot(
                SessionState.ERROR, "Unexpected session failure. Check the configuration and retry.", None
            ))
