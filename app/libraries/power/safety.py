"""Pre-power-off checks: is the tape drive in use?"""
from __future__ import annotations

import glob
import logging
import os
import re
import subprocess
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Callable, Optional

log = logging.getLogger("tapelib.power")


@dataclass
class UsageReport:
    busy: bool = False
    details: list[str] = field(default_factory=list)    # why it is busy
    warnings: list[str] = field(default_factory=list)   # checks that could not run, etc.


class UsageCheck(ABC):
    @abstractmethod
    def check(self) -> UsageReport: ...


@dataclass
class CommandResult:
    returncode: int
    stdout: str
    stderr: str


Runner = Callable[[list[str]], Optional[CommandResult]]


def run_command(argv: list[str]) -> Optional[CommandResult]:
    """Run a command; None if the tool is not installed or times out."""
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=10)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    return CommandResult(p.returncode, p.stdout, p.stderr)


@dataclass
class TapeDevices:
    tape: list[str] = field(default_factory=list)       # /dev/st0, /dev/nst0
    generic: list[str] = field(default_factory=list)    # /dev/sg2


class LinuxTapeUsageCheck(UsageCheck):
    """Finds the tape device (sysfs, lsscsi fallback), then fuser and sg_turs."""

    def __init__(self, runner: Runner = run_command, sysfs: str = "/sys/class", dev: str = "/dev",
                 devices: Optional[list[str]] = None):
        """`devices`: device paths of this library's drive (e.g. /dev/nst0, /dev/sg2). When omitted,
        every tape device found on the machine is inspected."""
        self.run, self.sysfs, self.dev, self.devices = runner, sysfs, dev, devices

    def discover(self) -> TapeDevices:
        found = TapeDevices()
        if self.devices:
            for path in self.devices:
                (found.generic if re.search(r"/sg\d+$", path) else found.tape).append(path)
            return found
        for path in sorted(glob.glob(f"{self.sysfs}/scsi_tape/*")):
            name = os.path.basename(path)
            if re.fullmatch(r"n?st\d+", name):          # skip st0l/st0m/st0a density aliases
                found.tape.append(f"{self.dev}/{name}")
                for sg in glob.glob(f"{path}/device/scsi_generic/sg*"):
                    found.generic.append(f"{self.dev}/{os.path.basename(sg)}")
        if not found.tape:
            r = self.run(["lsscsi", "-g"])
            if r and r.returncode == 0:
                for line in r.stdout.splitlines():
                    if re.search(r"\btape\b", line):
                        found.tape += re.findall(r"/dev/n?st\d+", line)
                        found.generic += re.findall(r"/dev/sg\d+", line)
        for st in list(found.tape):                      # always inspect both st and nst
            m = re.fullmatch(rf"{re.escape(self.dev)}/(n?)st(\d+)", st)
            if m:
                other = f"{self.dev}/{'' if m.group(1) else 'n'}st{m.group(2)}"
                if other not in found.tape and os.path.exists(other):
                    found.tape.append(other)
        found.generic = sorted(set(found.generic))
        return found

    def check(self) -> UsageReport:
        report = UsageReport()
        dev = self.discover()
        if not dev.tape and not dev.generic:
            report.warnings.append("Linux tape device not detected; usage could not be checked")
            return report
        fuser_missing = False
        for path in dev.tape + dev.generic:
            r = self.run(["fuser", "-v", path])
            if r is None:
                fuser_missing = True
                break
            if r.returncode == 0:                        # fuser exits 0 when some process uses the file
                report.busy = True
                info = " ".join((r.stderr + r.stdout).split())
                report.details.append(f"{path} is open: {info}" if info else f"{path} is open")
        if fuser_missing:
            report.warnings.append("fuser not available; open-file check skipped")
        for sg in dev.generic[:1]:
            r = self.run(["sg_turs", sg])
            if r is None:
                report.warnings.append("sg_turs not available; SCSI status unavailable")
            elif r.returncode != 0:
                report.warnings.append(f"{sg} is not ready (sg_turs exit {r.returncode})")
        return report


class LibraryActivityCheck(UsageCheck):
    """Busy when the library's own status reports the drive reading or writing."""

    def __init__(self, drive: int, activity: Callable[[int], Optional[str]]):
        self.drive, self.activity = drive, activity

    def check(self) -> UsageReport:
        report = UsageReport()
        try:
            act = self.activity(self.drive)
        except Exception as e:  # status is advisory here
            report.warnings.append(f"Library activity unavailable: {e}")
            return report
        if act in ("reading", "writing"):
            report.busy = True
            report.details.append(f"Drive {self.drive} is {act}")
        return report
