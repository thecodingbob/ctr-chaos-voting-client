"""Run one session off the Tk thread and share immutable display data."""

import logging
from pathlib import Path
from threading import Event, Lock, Thread

from chaos_voting.game.files import GameFiles
from chaos_voting.runner import SessionRunner
from chaos_voting.session import Session, SessionSnapshot, SessionState
from chaos_voting.twitch.auth import TwitchCredentials
from chaos_voting.twitch.chat import TwitchPlatform

logger = logging.getLogger(__name__)


class SessionWorker:
    def __init__(self) -> None:
        self.stop = Event()
        self._thread: Thread | None = None
        self._lock = Lock()
        self._snapshot = SessionSnapshot(SessionState.WAITING_CONNECTION, "Starting session…", None)
        self._winner: str | None = None

    def start(self, directory: Path, duration: float, client_id: str,
              credentials: TwitchCredentials) -> None:
        if self._thread is not None:
            raise RuntimeError("Session worker already started")
        self._thread = Thread(target=self._run, args=(directory, duration, client_id, credentials))
        self._thread.start()

    def is_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def read(self) -> tuple[SessionSnapshot, str | None]:
        with self._lock:
            return self._snapshot, self._winner

    def _publish(self, snapshot: SessionSnapshot) -> None:
        with self._lock:
            self._snapshot = snapshot
            if snapshot.round and snapshot.round.winner:
                self._winner = snapshot.round.winner

    def _run(self, directory: Path, duration: float, client_id: str,
             credentials: TwitchCredentials) -> None:
        try:
            account = client_id, credentials.access_token, credentials.user_id
            session = Session(GameFiles(directory), TwitchPlatform(*account), duration)
            runner = SessionRunner(session, *account, on_update=self._publish)
            runner.run(self.stop)
        except Exception:  # noqa: BLE001 - never expose external exceptions in Tk or logs
            logger.error("Unexpected session failure")
            self._publish(SessionSnapshot(
                SessionState.ERROR, "Unexpected session failure. Check the configuration and retry.", None
            ))
