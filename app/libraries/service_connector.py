"""Connector for modules built from the shared parts: an `InventoryService` (changer) and a `PowerService`
(management interface). A module subclasses it, sets `type`/`model` and passes its two services."""
from __future__ import annotations

from typing import Callable, Optional

from . import connector as caps
from .connector import LibraryConnector
from .inventory import InventoryService
from .power import PowerService


class ServiceConnector(LibraryConnector):
    capabilities = frozenset({caps.INVENTORY, caps.SYSTEM_STATUS, caps.DRIVE_POWER})

    def __init__(self, key: str, name: str, inventory: InventoryService, power: PowerService,
                 mock: bool = False, diagnostics: Optional[Callable[[], dict]] = None):
        super().__init__(key, name)
        self.inventory, self.power, self._mock, self._diagnostics = inventory, power, mock, diagnostics

    @property
    def is_mock(self) -> bool:
        return self._mock

    def start(self) -> None:
        self.inventory.start()

    def stop(self) -> None:
        self.inventory.stop()

    def diagnostics(self) -> dict:
        return self._diagnostics() if self._diagnostics else {}

    # ---- inventory ----
    def get_inventory(self, refresh: bool = False) -> dict:
        data = self.inventory.get_status(refresh)
        return {
            "device": data["device"],
            "mock": data["mock"],
            "updated_at": data["updated_at"],
            "drives": data["drives"],
            "slots": [s for s in data["slots"] if not s["mailslot"]],
            "mailslots": [s for s in data["slots"] if s["mailslot"]],
            "operations": data.get("operations", []),
            "busy": data.get("busy", False),
            "position_changes": data.get("position_changes", []),
        }

    def list_tapes(self) -> list:
        return self.inventory.list_tapes()

    # ---- management ----
    def system_status(self) -> dict:
        return {"host": self.power.host, **self.power.system_status()}

    def get_drive_power(self, drive: int) -> dict:
        return self.power.status(drive).to_dict()

    def set_drive_power(self, drive: int, on: bool, force: bool = False) -> dict:
        return self.power.set_power(drive, on, force).to_dict()

    def test_connection(self) -> str:
        return self.power.test_connection()


def drive_activity(inventory: InventoryService) -> Callable[[int], Optional[str]]:
    def activity(drive: int) -> Optional[str]:
        """Activity of drive N (1-based) from the cached status; changers index drives from 0."""
        for d in inventory.get_status().get("drives", []):
            if d["index"] == drive - 1:
                return d.get("activity")
        return None
    return activity
