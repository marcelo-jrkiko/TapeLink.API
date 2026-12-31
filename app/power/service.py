"""Process-wide power service used by the API (one operation at a time)."""
from __future__ import annotations

import logging
import threading
from typing import Callable, Optional

from .client import MockRmiClient, Msl2024Client, RmiClient
from .controller import DrivePowerController, PowerResult
from .safety import LibraryActivityCheck, LinuxTapeUsageCheck, UsageCheck
from .settings import RmiSettings

log = logging.getLogger("tapelib.power")


def configure_logging(log_file: str) -> None:
    """Optional file log. Messages never include passwords, cookies or POST bodies."""
    if not log_file:
        return
    root = logging.getLogger("tapelib.power")
    if any(getattr(h, "_msl_file", None) == log_file for h in root.handlers):
        return
    try:
        h = logging.FileHandler(log_file)
    except OSError as e:
        log.warning("Cannot open log file %s: %s", log_file, e)
        return
    h._msl_file = log_file  # type: ignore[attr-defined]
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root.addHandler(h)
    if root.getEffectiveLevel() > logging.INFO:     # never override a more verbose level (CLI --verbose)
        root.setLevel(logging.INFO)


def build_controller(settings: RmiSettings, extra_checks: tuple[UsageCheck, ...] = (), client: Optional[RmiClient] = None):
    configure_logging(settings.log_file)
    return DrivePowerController(
        client or Msl2024Client(settings),
        host=settings.host,
        checks=[LinuxTapeUsageCheck(), *extra_checks],
        poll_interval=settings.poll_interval,
        poll_timeout=settings.poll_timeout,
    )


class PowerService:
    """Serialises power operations. `mock=True` uses an in-memory library."""

    def __init__(self, mock: bool, activity: Callable[[int], Optional[str]] = lambda d: None):
        self.mock, self.activity = mock, activity
        self._lock = threading.Lock()
        self._mock_client = MockRmiClient() if mock else None

    def _controller(self, drive: int) -> DrivePowerController:
        activity_check = LibraryActivityCheck(drive, self.activity)
        if self._mock_client:
            return DrivePowerController(self._mock_client, "mock", checks=[activity_check], poll_interval=0, poll_timeout=0)
        return build_controller(RmiSettings.load(), (activity_check,))

    def status(self, drive: int) -> PowerResult:
        with self._lock:
            c = self._controller(drive)
            try:
                return c.status(drive)
            finally:
                c.client.close()

    def set_power(self, drive: int, on: bool, force: bool = False) -> PowerResult:
        with self._lock:
            c = self._controller(drive)
            try:
                return c.power_on(drive) if on else c.power_off(drive, force)
            finally:
                c.client.close()

    def system_status(self) -> dict:
        """System Status page of the library RMI, plus the host it came from."""
        with self._lock:
            if self._mock_client:
                client, host = self._mock_client, "mock"
            else:
                settings = RmiSettings.load()
                client, host = Msl2024Client(settings), settings.host
            try:
                client.login()
                return {"host": host, **client.read_system_status()}
            finally:
                client.close()
