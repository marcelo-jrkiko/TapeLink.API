"""Real changer, driven through the `mtx` command line tool."""
import re
import subprocess

from ..errors import LibraryBusy, LibraryError
from .base import ChangerDevice, tape_info

_TAG = re.compile(r"VolumeTag\s*=\s*(\S+)")
_SLOT = re.compile(r"^\s*Storage Element (\d+)(\s+IMPORT/EXPORT)?\s*:\s*(Full|Empty)\b(.*)$")
_DRIVE = re.compile(r"^\s*Data Transfer Element (\d+)\s*:\s*(Full|Empty)\b(.*)$")
_LOADED = re.compile(r"Storage Element (\d+) Loaded")
_HEADER = re.compile(r"Storage Changer\s+(\S+?):\s*(\d+) Drives?,\s*(\d+) Slots")
_NOT_READY = re.compile(r"Sense Key=Not Ready|Additional Sense Code\s*=\s*04\b")
_UNLABELED = {"barcode": None, "generation": None, "cleaning": False}


def parse_mtx_status(text: str) -> dict:
    drives, slots = [], []
    header = {}
    for line in text.splitlines():
        if m := _HEADER.search(line):
            header = {"device": m.group(1)}
            continue
        if m := _DRIVE.match(line):
            rest = m.group(3)
            tag = _TAG.search(rest)
            src = _LOADED.search(rest)
            full = m.group(2) == "Full"
            drives.append({
                "index": int(m.group(1)),
                "full": full,
                "source_slot": int(src.group(1)) if src else None,
                "activity": None,
                "tape": (tape_info(tag.group(1)) if tag else dict(_UNLABELED)) if full else None,
            })
        elif m := _SLOT.match(line):
            tag = _TAG.search(m.group(4))
            full = m.group(3) == "Full"
            slots.append({
                "index": int(m.group(1)),
                "mailslot": bool(m.group(2)),
                "full": full,
                "tape": (tape_info(tag.group(1)) if tag else dict(_UNLABELED)) if full else None,
            })
    if not drives and not slots:
        raise LibraryError("Unable to parse mtx status output")
    return {"device": header.get("device"), "drives": drives, "slots": slots}


class MtxChanger(ChangerDevice):
    mock = False

    def __init__(self, device: str, timeout: int = 60):
        self.device = device
        self.timeout = timeout

    def status(self) -> dict:
        try:
            out = subprocess.run(
                ["mtx", "-f", self.device, "status"],
                capture_output=True, text=True, timeout=self.timeout, check=True,
            ).stdout
        except FileNotFoundError:
            raise LibraryError("mtx is not installed")
        except subprocess.TimeoutExpired:
            raise LibraryError("Timed out talking to the changer")
        except subprocess.CalledProcessError as e:
            err = (e.stderr or "").strip()
            if _NOT_READY.search(err):  # changer busy, e.g. moving a tape
                raise LibraryBusy("Library is busy (not ready)")
            raise LibraryError(f"mtx failed: {err}")
        data = parse_mtx_status(out)
        data["device"] = data["device"] or self.device
        data["operations"] = []
        return data
