"""Drive power and system status for one library (one operation at a time)."""
from __future__ import annotations

import logging
import threading
from typing import Callable, Optional, Sequence

from .client import ManagementClient
from .controller import DrivePowerController, PowerResult
from .safety import LibraryActivityCheck, LinuxTapeUsageCheck, UsageCheck

log = logging.getLogger("tapelib.power")


def configure_logging(log_file: str) -> None:
    """Optional file log. Messages never include passwords, cookies or POST bodies."""
    if not log_file:
        return
    root = logging.getLogger("tapelib.power")
    if any(getattr(h, "_tapelink_file", None) == log_file for h in root.handlers):
        return
    try:
        h = logging.FileHandler(log_file)
    except OSError as e:
        log.warning("Cannot open log file %s: %s", log_file, e)
        return
    h._tapelink_file = log_file  # type: ignore[attr-defined]
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root.addHandler(h)
    if root.getEffectiveLevel() > logging.INFO:     # never override a more verbose level (CLI --verbose)
        root.setLevel(logging.INFO)


def build_controller(client: ManagementClient, host: str, extra_checks: Sequence[UsageCheck] = (),
                     tape_devices: Optional[list[str]] = None, poll_interval: float = 2.0,
                     poll_timeout: float = 30.0, log_file: str = "") -> DrivePowerController:
    configure_logging(log_file)
    return DrivePowerController(
        client, host=host,
        checks=[LinuxTapeUsageCheck(devices=tape_devices), *extra_checks],
        poll_interval=poll_interval, poll_timeout=poll_timeout,
    )


class PowerService:
    """Serialises power operations of one library.

    `client_factory` returns a fresh `ManagementClient` for each operation (the sessions are short
    lived). `controller_builder(drive)` replaces the default controller construction, for modules
    whose settings (timing, log file) are only known when an operation starts.
    """

    def __init__(self, client_factory: Callable[[], ManagementClient], host: Callable[[], str] | str,
                 activity: Callable[[int], Optional[str]] = lambda d: None,
                 tape_devices: Optional[list[str]] = None, poll_interval: float = 2.0,
                 poll_timeout: float = 30.0, log_file: str = "", local_checks: bool = True,
                 controller_builder: Optional[Callable[[int], DrivePowerController]] = None):
        self.client_factory = client_factory
        self._host = host
        self.activity = activity
        self.tape_devices, self.log_file = tape_devices, log_file
        self.poll_interval, self.poll_timeout = poll_interval, poll_timeout
        self.local_checks = local_checks
        self.controller_builder = controller_builder
        self._lock = threading.Lock()

    @property
    def host(self) -> str:
        return self._host() if callable(self._host) else self._host

    def controller(self, drive: int) -> DrivePowerController:
        if self.controller_builder:
            return self.controller_builder(drive)
        client = self.client_factory()
        activity_check = LibraryActivityCheck(drive, self.activity)
        if not self.local_checks:       # simulated library: nothing on this machine to inspect
            return DrivePowerController(client, self.host, checks=[activity_check], poll_interval=0, poll_timeout=0)
        return build_controller(client, self.host, (activity_check,), self.tape_devices,
                                self.poll_interval, self.poll_timeout, self.log_file)

    def status(self, drive: int) -> PowerResult:
        with self._lock:
            c = self.controller(drive)
            try:
                return c.status(drive)
            finally:
                c.client.close()

    def set_power(self, drive: int, on: bool, force: bool = False) -> PowerResult:
        with self._lock:
            c = self.controller(drive)
            try:
                return c.power_on(drive) if on else c.power_off(drive, force)
            finally:
                c.client.close()

    def system_status(self) -> dict:
        with self._lock:
            c = self.controller(1)
            try:
                return c.system_status()
            finally:
                c.client.close()

    def test_connection(self) -> str:
        with self._lock:
            c = self.controller(1)
            try:
                c.client.login()
                return c.host
            finally:
                c.client.close()
