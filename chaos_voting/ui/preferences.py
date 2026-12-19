"""Per-user desktop settings. Twitch authorization stays in memory."""

import json
import logging
import os
from dataclasses import dataclass, field
from math import isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile

from chaos_voting.simulation import Simulation
from chaos_voting.twitch.audience import VoteAudience

logger = logging.getLogger(__name__)


def preferences_path() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    base = Path(local) if local else Path.home() / "AppData" / "Local"
    return base / "CTRE Chaos Voting" / "preferences.json"


def parse_duration(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError:
        raise ValueError("Voting duration must be a number of seconds.") from None
    if not isfinite(seconds) or seconds <= 0:
        raise ValueError("Voting duration must be a positive finite number.")
    return seconds


@dataclass(frozen=True)
class Preferences:
    game_directory: str = ""
    duration: str = "20"
    client_id: str = field(default="", repr=False)
    audience: VoteAudience = VoteAudience.EVERYONE
    overlay_enabled: bool = False
    simulating: bool = False
    simulation: Simulation = field(default_factory=Simulation)

    @classmethod
    def load(cls, path: Path) -> Preferences:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return cls()
        except (OSError, ValueError, RecursionError):
            logger.warning("Could not read preferences. Using defaults.")
            return cls()
        if not isinstance(data, dict):
            logger.warning("Invalid preferences. Using defaults.")
            return cls()

        def text(key: str, default: str = "") -> str:
            value = data.get(key)
            if not isinstance(value, str) or "\x00" in value:
                return default
            try:
                value.encode("utf-8")
            except UnicodeEncodeError:
                return default
            return value

        duration = text("duration", cls.duration)
        try:
            parse_duration(duration)
        except ValueError:
            duration = cls.duration
        simulation = Simulation()
        viewers = data.get("viewers", simulation.viewers)
        if type(viewers) is int:
            try:
                simulation = Simulation(viewers, data.get("tie") is True)
            except ValueError:
                logger.warning("Invalid simulation preferences. Using defaults.")
        return cls(
            game_directory=text("game_directory"),
            duration=duration,
            client_id=text("client_id"),
            audience=VoteAudience.__members__.get(text("audience"), VoteAudience.EVERYONE),
            overlay_enabled=data.get("overlay_enabled") is True,
            simulating=data.get("simulating") is True,
            simulation=simulation,
        )

    def save(self, path: Path) -> None:
        data = {
            "game_directory": self.game_directory,
            "duration": self.duration,
            "client_id": self.client_id,
            "audience": self.audience.name,
            "overlay_enabled": self.overlay_enabled,
            "simulating": self.simulating,
            "viewers": self.simulation.viewers,
            "tie": self.simulation.tie,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                delete_on_close=False) as temp:
            json.dump(data, temp, indent=2)
            temp.close()
            Path(temp.name).replace(path)
