import re
from abc import ABC, abstractmethod
from typing import Optional


class LibraryError(Exception):
    pass


class LibraryBusy(LibraryError):
    """The changer is not ready (e.g. moving a tape); status is temporarily unavailable."""


def tape_info(barcode: Optional[str]) -> Optional[dict]:
    if barcode is None:
        return None
    gen = re.search(r"L(\d)$", barcode)
    return {
        "barcode": barcode,
        "generation": f"LTO-{gen.group(1)}" if gen else None,
        "cleaning": barcode.upper().startswith("CLN"),
    }


class LibraryDevice(ABC):
    """A tape library. Implementations return the same status structure."""

    mock = False

    @abstractmethod
    def status(self) -> dict:
        """Return {device, drives, slots, ...}. Raises LibraryError."""

    def start(self) -> None:
        """Called on application startup."""

    def stop(self) -> None:
        """Called on application shutdown."""
