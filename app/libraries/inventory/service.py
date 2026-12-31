"""Inventory of one library: caches the changer status and detects tape movements.

One `InventoryService` per configured library, so caches, shadow copies and operation logs
never mix between libraries.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Optional

from ..errors import LibraryBusy
from .base import ChangerDevice


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _positions(data: dict) -> dict:
    """Map barcode -> ('drive'|'slot'|'mailslot', index) for every labeled tape."""
    pos = {}
    for d in data["drives"]:
        if d["full"] and d["tape"].get("barcode"):
            pos[d["tape"]["barcode"]] = ("drive", d["index"])
    for s in data["slots"]:
        if s["full"] and s["tape"].get("barcode"):
            pos[s["tape"]["barcode"]] = ("mailslot" if s["mailslot"] else "slot", s["index"])
    return pos


def position_changes(old: dict, new: dict) -> list:
    """Tapes whose location differs between two position maps (None = not present)."""
    return [
        {"barcode": b, "from": old.get(b), "to": new.get(b)}
        for b in sorted(set(old) | set(new))
        if old.get(b) != new.get(b)
    ]


def operations_from_changes(changes: list) -> list:
    """Convert position changes into mock-style operation entries, oldest first. Each entry lists
    the barcodes it mentions, so callers can hide entries about tapes a user may not see."""
    at, ops, other = _now(), [], []
    for c in changes:
        old, new, code = c["from"], c["to"], c["barcode"]
        if old and new and old[0] == "drive" and new[0] != "drive":
            ops.append((0, "unload_drive", f"Unloaded {code} from drive {old[1]} to slot {new[1]}", code))
        elif old and new and old[0] != "drive" and new[0] == "drive":
            ops.append((2, "move_to_drive", f"Loaded {code} from slot {old[1]} into drive {new[1]}", code))
        elif old and new and old[0] != "drive" and new[0] != "drive":
            ops.append((1, "move_to_slot", f"Moved {code} from slot {old[1]} to slot {new[1]}", code))
        else:
            other.append(code)  # tape added to / removed from the library
    ops.sort(key=lambda o: o[0])
    result = [{"at": at, "operation": op, "message": msg, "barcodes": [code]} for _, op, msg, code in ops]
    if other:
        result.append({"at": at, "operation": "inventory", "barcodes": other,
                       "message": f"New inventory: {len(other)} tape(s) added or removed"})
    return result


class InventoryService:
    def __init__(self, device: ChangerDevice, cache_seconds: float = 5.0):
        self.device = device
        self.cache_seconds = cache_seconds
        self._lock = threading.Lock()
        self._cache: dict = {"at": 0.0, "data": None, "updated_at": None}
        self._shadow: dict = {"positions": {}, "changes": []}   # last successfully read tape positions
        # Newest first. Same wording as the mock device, because the frontend animation parses the text.
        self._ops: deque = deque(maxlen=20)

    def start(self) -> None:
        self.device.start()

    def stop(self) -> None:
        self.device.stop()

    def check_move(self, barcode: str, expected: tuple, refresh: bool = True) -> list:
        """Call before a move. Returns the tape position changes since the last known (shadow) state,
        plus a mismatch entry if `barcode` is no longer at `expected`. An empty list means the shadow
        copy is still valid. If the changer is busy the last known state is used."""
        with self._lock:
            shadow = dict(self._shadow["positions"])
        if refresh:
            self.get_status(force=True)
        with self._lock:
            current = dict(self._shadow["positions"])
        changes = position_changes(shadow, current)
        if current.get(barcode) != tuple(expected) and not any(c["barcode"] == barcode for c in changes):
            changes.append({"barcode": barcode, "from": tuple(expected), "to": current.get(barcode)})
        return changes

    def get_status(self, force: bool = False) -> dict:
        device = self.device
        if device.mock:  # in-memory, always live
            data = device.status()
            return {**data, "mock": True, "updated_at": _now()}
        # Serialize access: the changer handles one SCSI command stream at a time.
        with self._lock:
            now = time.monotonic()
            c = self._cache
            if force or c["data"] is None or now - c["at"] > self.cache_seconds:
                try:
                    data = device.status()
                except LibraryBusy:
                    # Changer is moving a tape: ignore the error, serve the last known state.
                    if c["data"] is None:
                        raise
                    c["at"] = now
                    return {**c["data"], "mock": False, "updated_at": c["updated_at"], "busy": True,
                            "position_changes": self._shadow["changes"], "operations": list(self._ops)}
                new_pos = _positions(data)
                if self._shadow["positions"]:
                    changes = position_changes(self._shadow["positions"], new_pos)
                    if changes:
                        self._shadow["changes"] = changes
                        for op in operations_from_changes(changes):
                            self._ops.appendleft(op)
                self._shadow["positions"] = new_pos
                c["data"], c["at"], c["updated_at"] = data, now, _now()
            return {**c["data"], "mock": False, "updated_at": c["updated_at"], "busy": False,
                    "position_changes": self._shadow["changes"], "operations": list(self._ops)}

    def list_tapes(self) -> list:
        status = self.get_status()
        tapes = []
        for d in status["drives"]:
            if d["full"]:
                tapes.append({**d["tape"], "location": {"type": "drive", "index": d["index"], "source_slot": d["source_slot"]}})
        for s in status["slots"]:
            if s["full"]:
                kind = "mailslot" if s["mailslot"] else "slot"
                tapes.append({**s["tape"], "location": {"type": kind, "index": s["index"]}})
        return tapes
