"""Tape library facade: picks the mock or real device and caches real status."""
import threading
import time
from collections import deque
from typing import Optional

from . import config
from .devices import LibraryBusy, LibraryDevice, LibraryError, MockTapeLibrary, RealTapeLibrary, parse_mtx_status

__all__ = ["LibraryError", "parse_mtx_status", "get_device", "start", "stop", "get_status", "list_tapes", "position_changes", "check_move"]

_lock = threading.Lock()
_cache: dict = {"at": 0.0, "data": None, "updated_at": None}
# Shadow copy of the last successfully read tape positions.
_shadow: dict = {"positions": {}, "changes": []}
# Operations log (newest first) synthesized from position changes. Same wording as the
# mock device, because the frontend animation parses the message text.
_ops: deque = deque(maxlen=20)
_device: Optional[LibraryDevice] = None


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


def _operations_from_changes(changes: list) -> list:
    """Convert position changes into mock-style operation entries, oldest first."""
    at, ops, other = _now(), [], 0
    for c in changes:
        old, new, code = c["from"], c["to"], c["barcode"]
        if old and new and old[0] == "drive" and new[0] != "drive":
            ops.append((0, "unload_drive", f"Unloaded {code} from drive {old[1]} to slot {new[1]}"))
        elif old and new and old[0] != "drive" and new[0] == "drive":
            ops.append((2, "move_to_drive", f"Loaded {code} from slot {old[1]} into drive {new[1]}"))
        elif old and new and old[0] != "drive" and new[0] != "drive":
            ops.append((1, "move_to_slot", f"Moved {code} from slot {old[1]} to slot {new[1]}"))
        else:
            other += 1  # tape added to / removed from the library
    ops.sort(key=lambda o: o[0])
    result = [{"at": at, "operation": op, "message": msg} for _, op, msg in ops]
    if other:
        result.append({"at": at, "operation": "inventory",
                       "message": f"New inventory: {other} tape(s) added or removed"})
    return result


def check_move(barcode: str, expected: tuple, refresh: bool = True) -> list:
    """Call before a move. Returns the tape position changes since the last known
    (shadow) state, plus a mismatch entry if `barcode` is no longer at `expected`.
    An empty list means the shadow copy is still valid. If the changer is busy the
    last known state is used."""
    with _lock:
        shadow = dict(_shadow["positions"])
    if refresh:
        get_status(force=True)
    with _lock:
        current = dict(_shadow["positions"])
    changes = position_changes(shadow, current)
    if current.get(barcode) != tuple(expected) and not any(c["barcode"] == barcode for c in changes):
        changes.append({"barcode": barcode, "from": tuple(expected), "to": current.get(barcode)})
    return changes


def get_device() -> LibraryDevice:
    global _device
    if _device is None:
        if config.MOCK_LIBRARY:
            _device = MockTapeLibrary(config.CHANGER_DEVICE, interval=config.MOCK_INTERVAL_SECONDS)
        else:
            _device = RealTapeLibrary(config.CHANGER_DEVICE, config.MTX_TIMEOUT)
    return _device


def start() -> None:
    get_device().start()


def stop() -> None:
    if _device:
        _device.stop()


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def get_status(force: bool = False) -> dict:
    device = get_device()
    if device.mock:  # in-memory, always live
        return {**device.status(), "mock": True, "updated_at": _now()}
    # Serialize access: the changer handles one SCSI command stream at a time.
    with _lock:
        now = time.monotonic()
        if force or _cache["data"] is None or now - _cache["at"] > config.STATUS_CACHE_SECONDS:
            try:
                data = device.status()
            except LibraryBusy:
                # Changer is moving a tape: ignore the error, serve the last known state.
                if _cache["data"] is None:
                    raise
                _cache["at"] = now
                return {**_cache["data"], "mock": False, "updated_at": _cache["updated_at"],
                        "busy": True, "position_changes": _shadow["changes"], "operations": list(_ops)}
            new_pos = _positions(data)
            if _shadow["positions"]:
                changes = position_changes(_shadow["positions"], new_pos)
                if changes:
                    _shadow["changes"] = changes
                    for op in _operations_from_changes(changes):
                        _ops.appendleft(op)
            _shadow["positions"] = new_pos
            _cache["data"] = data
            _cache["at"] = now
            _cache["updated_at"] = _now()
        return {**_cache["data"], "mock": False, "updated_at": _cache["updated_at"],
                "busy": False, "position_changes": _shadow["changes"], "operations": list(_ops)}


def list_tapes() -> list:
    status = get_status()
    tapes = []
    for d in status["drives"]:
        if d["full"]:
            tapes.append({**d["tape"], "location": {"type": "drive", "index": d["index"], "source_slot": d["source_slot"]}})
    for s in status["slots"]:
        if s["full"]:
            kind = "mailslot" if s["mailslot"] else "slot"
            tapes.append({**s["tape"], "location": {"type": kind, "index": s["index"]}})
    return tapes
