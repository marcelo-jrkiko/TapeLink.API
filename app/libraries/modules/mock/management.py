"""In-memory management interface of the simulated library."""
from __future__ import annotations

import threading

from ...errors import UnsupportedDriveError
from ...power.client import ManagementClient


class MockManagementClient(ManagementClient):
    """In-memory stand-in used with simulated libraries."""

    def __init__(self, model_label: str = "Simulated", drives: int = 1, initial: bool = True):
        self.MODEL_LABEL = model_label
        self._state = {n: initial for n in range(1, drives + 1)}
        self._lock = threading.Lock()

    def login(self) -> None:
        pass

    def read_configured_power(self, drive: int) -> bool:
        with self._lock:
            if drive not in self._state:
                raise UnsupportedDriveError(f"Drive {drive} does not exist")
            return self._state[drive]

    def read_system_status(self) -> dict:
        from datetime import datetime
        now = datetime.now()
        return {
            "updated": now.strftime("%A,%m/%d/%Y %H:%M:%S"),
            "status": {"text": "Ready", "level": "ok", "messages": []},
            "drives": [{"drive": n, "text": "Ready" if on else "Powered off",
                        "level": "ok" if on else "warning", "messages": []}
                       for n, on in sorted(self._state.items())],
            "slots": {"free": 4, "total": 23},
            "mailslot": {"text": "Closed", "level": None, "messages": []},
            "library_time": {"text": now.strftime("%m/%d/%y %H:%M"), "level": None,
                             "messages": [{"level": "warning", "text": "Timeserver not available!"}]},
            "other": {},
        }

    def submit_configured_power(self, drive: int, on: bool) -> None:
        with self._lock:
            if drive not in self._state:
                raise UnsupportedDriveError(f"Drive {drive} does not exist")
            self._state[drive] = on
