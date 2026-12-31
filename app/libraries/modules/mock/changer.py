"""Simulated medium changer: 1 drive, 24 slots, LTO-5 cartridges.

State changes every `interval` seconds through a random operation, driven by a
background thread (start()/stop()). Operations can also be called directly.
"""
import logging
import random
import threading
import time
from collections import deque
from typing import Optional

from ...errors import LibraryError
from ...inventory.base import ChangerDevice, tape_info

log = logging.getLogger("tapelib.mock")

DEFAULT_SLOTS = 24
DEFAULT_GENERATION = 5
DEFAULT_PREFIX = "KRS"
MAX_SLOTS = 500      # barcodes have 3 digits
OPERATIONS = ("move_to_slot", "move_to_drive", "unload_drive", "inventory", "drive_activity")


DRIVE_OPS = ("move_to_drive", "unload_drive", "drive_activity")


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class MockChanger(ChangerDevice):
    mock = True

    def __init__(self, device: str = "/dev/mock-changer", interval: float = 30.0,
                 rng: Optional[random.Random] = None, slots: int = DEFAULT_SLOTS,
                 generation: int = DEFAULT_GENERATION, barcode_prefix: str = DEFAULT_PREFIX):
        """`interval <= 0` disables the background thread (operations then only run when called)."""
        if not 1 <= slots <= MAX_SLOTS:
            raise ValueError(f"slots must be between 1 and {MAX_SLOTS}")
        if not 1 <= generation <= 9:
            raise ValueError("generation must be between 1 and 9")
        self.device = device
        self.interval = interval
        self.slot_count, self.generation, self.prefix = slots, generation, barcode_prefix
        self.rng = rng or random.Random()
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.operations: deque = deque(maxlen=20)
        self.slots: dict = {}            # slot index -> barcode | None
        self.drive_tape: Optional[str] = None
        self.drive_source: Optional[int] = None
        self.drive_activity: str = "idle"  # idle | reading | writing
        self._wait_ops: int = 0          # random ops left before a busy drive is freed
        self.inventory(log_it=False)
        self._log("init", f"Random inventory: {self.tape_count()} tapes")

    # ---- helpers -------------------------------------------------------
    def _log(self, op: str, message: str) -> None:
        known = [b for b in [*self.slots.values(), self.drive_tape] if b]
        self.operations.appendleft({"at": _now(), "operation": op, "message": message,
                                    "barcodes": [b for b in known if b in message]})
        log.info("mock library: %s", message)

    def tape_count(self) -> int:
        return sum(1 for b in self.slots.values() if b) + (1 if self.drive_tape else 0)

    def _empty_slots(self) -> list:
        return [i for i, b in self.slots.items() if b is None]

    def _full_slots(self) -> list:
        return [i for i, b in self.slots.items() if b is not None]

    def _new_barcodes(self, n: int) -> list:
        nums = self.rng.sample(range(1, 1000), n)
        return [f"{self.prefix}{num:03d}L{self.generation}" for num in nums]

    # ---- operations ----------------------------------------------------
    def inventory(self, log_it: bool = True) -> None:
        """Regenerate a random set of tapes (drive included)."""
        with self._lock:
            count = self.rng.randint(max(1, self.slot_count // 3), self.slot_count)
            barcodes = self._new_barcodes(count)
            positions = self.rng.sample(range(1, self.slot_count + 1), count)
            self.slots = {i: None for i in range(1, self.slot_count + 1)}
            for pos, code in zip(positions, barcodes):
                self.slots[pos] = code
            self.drive_tape = None
            self.drive_source = None
            self.drive_activity = "idle"
            self._wait_ops = 0
            # Occasionally leave a tape in the drive.
            if self.rng.random() < 0.3:
                self.move_to_drive()
            if log_it:
                self._log("inventory", f"New random inventory: {self.tape_count()} tapes")

    def _check_slot(self, n: int) -> None:
        if n not in self.slots:
            raise LibraryError(f"Slot {n} does not exist")

    def _drive_busy(self) -> bool:
        return self.drive_tape is not None and self.drive_activity in ("reading", "writing")

    def move_to_slot(self, src: Optional[int] = None, dst: Optional[int] = None) -> bool:
        """Move a tape between slots. Random source/destination when omitted.

        Raises LibraryError for an empty source, an occupied destination or
        unknown slots. Returns False only if a random move is impossible.
        """
        with self._lock:
            if src is None or dst is None:
                full, empty = self._full_slots(), self._empty_slots()
                if not full or not empty:
                    return False
                src = self.rng.choice(full) if src is None else src
                dst = self.rng.choice(empty) if dst is None else dst
            self._check_slot(src)
            self._check_slot(dst)
            if src == dst:
                raise LibraryError(f"Source and destination are the same slot ({src})")
            if self.slots[src] is None:
                raise LibraryError(f"Slot {src} is empty, nothing to move")
            if self.slots[dst] is not None:
                raise LibraryError(f"Slot {dst} is already occupied by {self.slots[dst]}")
            self.slots[dst], self.slots[src] = self.slots[src], None
            self._log("move_to_slot", f"Moved {self.slots[dst]} from slot {src} to slot {dst}")
            return True

    def move_to_drive(self, src: Optional[int] = None) -> bool:
        """Load a tape from a slot into the drive. Random source when omitted.

        Raises LibraryError if the drive is busy or full, or the slot is empty.
        """
        with self._lock:
            if self.drive_tape:
                if self._drive_busy():
                    raise LibraryError(
                        f"Drive 0 is busy ({self.drive_activity} {self.drive_tape}), cannot load")
                raise LibraryError(f"Drive 0 already holds {self.drive_tape}, unload it first")
            if src is None:
                full = self._full_slots()
                if not full:
                    return False
                src = self.rng.choice(full)
            self._check_slot(src)
            if self.slots[src] is None:
                raise LibraryError(f"Slot {src} is empty, nothing to load")
            self.drive_tape, self.slots[src] = self.slots[src], None
            self.drive_source = src
            self.drive_activity = "idle"
            self._log("move_to_drive", f"Loaded {self.drive_tape} from slot {src} into drive 0")
            return True

    def unload_drive(self, dst: Optional[int] = None) -> bool:
        """Move the tape in the drive to a slot (random empty slot when omitted).

        Raises LibraryError if the drive is empty or busy, or the slot is taken.
        """
        with self._lock:
            if not self.drive_tape:
                raise LibraryError("Drive 0 is empty, nothing to unload")
            if self._drive_busy():
                raise LibraryError(
                    f"Drive 0 is busy ({self.drive_activity} {self.drive_tape}), cannot unload")
            if dst is None:
                empty = self._empty_slots()
                if not empty:
                    return False
                dst = self.rng.choice(empty)
            self._check_slot(dst)
            if self.slots[dst] is not None:
                raise LibraryError(f"Slot {dst} is already occupied by {self.slots[dst]}")
            code = self.drive_tape
            self.slots[dst] = code
            self.drive_tape = None
            self.drive_source = None
            self.drive_activity = "idle"
            self._log("unload_drive", f"Unloaded {code} from drive 0 to slot {dst}")
            return True

    def set_drive_activity(self) -> bool:
        """Pick a random read/write/idle state for the tape in the drive."""
        with self._lock:
            if not self.drive_tape:
                return False
            self.drive_activity = self.rng.choice(["idle", "reading", "writing"])
            self._log("drive_activity", f"Drive 0 is now {self.drive_activity} ({self.drive_tape})")
            return True

    def _finish_wait(self) -> None:
        """The drive finished its job: stop activity and eject the tape."""
        self._wait_ops = 0
        self.drive_activity = "idle"
        self._log("drive_wait", f"Drive 0 finished, releasing {self.drive_tape}")
        if not self.unload_drive():
            self._log("drive_wait", "No empty slot to receive the tape from drive 0")

    def random_operation(self) -> str:
        """Run one random operation that is possible in the current state.

        If a load is wanted while the drive is busy, the library waits for two
        further random operations and then removes the tape from the drive.
        """
        with self._lock:
            waiting = self._wait_ops > 0
            # While waiting, the drive stays busy: no load/unload/activity changes.
            names = [n for n in OPERATIONS if not (waiting and n in DRIVE_OPS)]
            self.rng.shuffle(names)
            result = "none"
            for name in names:
                try:
                    if name == "move_to_drive" and self._drive_busy():
                        self._wait_ops = 2
                        self._log("drive_wait", f"Drive 0 is busy ({self.drive_activity} "
                                  f"{self.drive_tape}), waiting 2 operations before unloading")
                        return "drive_wait"
                    fn = {
                        "move_to_slot": self.move_to_slot,
                        "move_to_drive": self.move_to_drive,
                        "unload_drive": self.unload_drive,
                        "drive_activity": self.set_drive_activity,
                    }.get(name)
                    if fn is not None and fn() is not False:
                        result = name
                        break
                except LibraryError:
                    continue
            if waiting:
                self._wait_ops -= 1
                if self._wait_ops == 0:
                    self._finish_wait()
            return result

    # ---- lifecycle -----------------------------------------------------
    def start(self) -> None:
        if self.interval <= 0 or (self._thread and self._thread.is_alive()):
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="mock-library", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                self.random_operation()
            except Exception:  # keep the simulation alive
                log.exception("mock operation failed")

    # ---- status --------------------------------------------------------
    def status(self) -> dict:
        with self._lock:
            drive = {
                "index": 0,
                "full": self.drive_tape is not None,
                "source_slot": self.drive_source,
                "activity": self.drive_activity if self.drive_tape else None,
                "tape": tape_info(self.drive_tape),
            }
            slots = [
                {"index": i, "mailslot": False, "full": b is not None, "tape": tape_info(b)}
                for i, b in sorted(self.slots.items())
            ]
            return {
                "device": self.device,
                "drives": [drive],
                "slots": slots,
                "operations": list(self.operations),
            }
