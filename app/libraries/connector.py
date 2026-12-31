"""The contract between the HTTP/CLI layer and one tape library.

Endpoints never talk to `mtx`, a web interface or any vendor protocol. They call a
`LibraryConnector`, and each library module (app/libraries/modules/<type>/) supplies the
implementation for its hardware and for whichever management interface it uses.

A connector declares what it can do in `capabilities`. Operations a module does not
implement raise `UnsupportedOperation` (HTTP 501).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional

from .errors import UnsupportedOperation

INVENTORY = "inventory"          # drives, slots, mailslots, tapes
SYSTEM_STATUS = "system_status"  # status page of the library's own management interface
DRIVE_POWER = "drive_power"      # read and change drive power


class LibraryConnector(ABC):
    """One configured library. Instances are created by the module's factory and live as long as the app."""

    #: module type, e.g. "msl2024"
    type: str = ""
    #: human readable model name, e.g. "HPE StoreEver MSL2024"
    model: str = ""
    capabilities: frozenset[str] = frozenset()

    def __init__(self, key: str, name: str = ""):
        self.key = key
        self.name = name or key

    # ---- lifecycle ----
    def start(self) -> None:
        """Called on application startup."""

    def stop(self) -> None:
        """Called on application shutdown."""

    # ---- description ----
    def describe(self) -> dict:
        """Public description (no secrets)."""
        return {
            "key": self.key,
            "name": self.name,
            "type": self.type,
            "model": self.model,
            "mock": self.is_mock,
            "capabilities": sorted(self.capabilities),
        }

    @property
    def is_mock(self) -> bool:
        return False

    def diagnostics(self) -> dict:
        """Extra settings for the CLI `info` command. Never include secrets."""
        return {}

    # ---- inventory ----
    def get_inventory(self, refresh: bool = False) -> dict:
        """{device, mock, updated_at, drives, slots, operations, busy, position_changes}.
        `slots` holds storage slots and mailslots (flagged by `mailslot`)."""
        raise self._unsupported(INVENTORY)

    def list_tapes(self) -> list:
        raise self._unsupported(INVENTORY)

    # ---- management interface ----
    def system_status(self) -> dict:
        raise self._unsupported(SYSTEM_STATUS)

    def get_drive_power(self, drive: int) -> dict:
        raise self._unsupported(DRIVE_POWER)

    def set_drive_power(self, drive: int, on: bool, force: bool = False) -> dict:
        raise self._unsupported(DRIVE_POWER)

    def test_connection(self) -> str:
        """Log in to the management interface. Returns the host that answered."""
        raise self._unsupported(DRIVE_POWER)

    # ---- helpers ----
    def _unsupported(self, capability: str) -> UnsupportedOperation:
        return UnsupportedOperation(f"Library '{self.key}' ({self.type}) does not support: {capability}")

    def require(self, capability: str) -> None:
        if capability not in self.capabilities:
            raise self._unsupported(capability)


def tape_location(tape: dict, kind: str, index: int, **extra) -> dict:
    return {**tape, "location": {"type": kind, "index": index, **extra}}
