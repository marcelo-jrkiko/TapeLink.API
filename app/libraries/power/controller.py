"""Power ON / OFF workflows (docs/msl2024-rmi-protocol.md section 7)."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Callable, Sequence

from ..errors import DriveBusyError, PowerError, PowerOperationFailed, VerificationFailed
from .client import ManagementClient
from .safety import UsageCheck

log = logging.getLogger("tapelib.power")


@dataclass
class PowerResult:
    drive: int
    host: str
    configured_power: bool
    actual_power: str = "unknown"          # never "on"/"off" unless confirmed
    requested: str | None = None           # "on" | "off" | None (status only)
    changed: bool = False
    forced: bool = False
    warnings: list[str] = field(default_factory=list)
    status: str = "success"
    model: str = ""

    def to_dict(self) -> dict:
        return {
            "model": self.model,
            "host": self.host,
            "drive": self.drive,
            "configured_power": self.configured_power,
            "actual_power": self.actual_power,
            "requested": self.requested,
            "changed": self.changed,
            "forced": self.forced,
            "warnings": self.warnings,
            "status": self.status,
        }


class DrivePowerController:
    def __init__(
        self,
        client: ManagementClient,
        host: str,
        checks: Sequence[UsageCheck] = (),
        poll_interval: float = 2.0,
        poll_timeout: float = 30.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.client, self.host, self.checks = client, host, list(checks)
        self.poll_interval, self.poll_timeout = poll_interval, poll_timeout
        self._sleep, self._clock = sleep, clock

    # ---- public ----
    def status(self, drive: int) -> PowerResult:
        self.client.login()
        configured = self.client.read_configured_power(drive)
        return self._result(drive, configured, None)

    def system_status(self) -> dict:
        log.debug("Reading system status from %s", self.host)
        self.client.login()
        data = {"host": self.host, **self.client.read_system_status()}
        log.debug("System status read OK")
        return data

    def power_on(self, drive: int) -> PowerResult:
        return self._set(drive, True, force=False)

    def power_off(self, drive: int, force: bool = False) -> PowerResult:
        return self._set(drive, False, force)

    # ---- internals ----
    def _result(self, drive: int, configured: bool, requested, **kw) -> PowerResult:
        return PowerResult(
            drive, self.host, configured, self.client.read_actual_power(drive),
            requested=requested, model=self.client.MODEL_LABEL, **kw,
        )

    def _set(self, drive: int, on: bool, force: bool) -> PowerResult:
        word = "on" if on else "off"
        log.info("Requested power %s for drive %d (force=%s)", word, drive, force)
        self.client.login()
        warnings: list[str] = []
        if not on:
            warnings += self._safety(force)
        before = self.client.read_configured_power(drive)
        log.info("Drive %d configured power before: %s", drive, before)
        if before == on:
            return self._result(drive, before, word, forced=force and not on, warnings=warnings)

        post_error: PowerError | None = None
        try:
            self.client.submit_configured_power(drive, on)
        except PowerError as e:
            # The outcome is uncertain: do not resubmit, read the configuration instead.
            post_error = e
            log.warning("Power request outcome uncertain: %s", e)

        if not self._wait_for(drive, on):
            if post_error:
                raise post_error
            raise VerificationFailed(
                f"Drive {drive} power setting was not applied (still configured {'OFF' if on else 'ON'})"
            )
        if post_error:
            warnings.append(f"Request returned an error but the setting is applied: {post_error}")
        result = self._result(drive, on, word, changed=True, forced=force and not on, warnings=warnings)
        log.info("Drive %d configured power after: %s, actual: %s", drive, on, result.actual_power)
        return result

    def _safety(self, force: bool) -> list[str]:
        warnings: list[str] = []
        busy: list[str] = []
        for check in self.checks:
            rep = check.check()
            warnings += rep.warnings
            if rep.busy:
                busy += rep.details
        if busy and not force:
            raise DriveBusyError("Drive is in use; refusing to power off (use force to override)", busy)
        if busy:
            warnings.append("FORCED power off while the drive is in use: " + "; ".join(busy))
            log.warning("Forced power off: %s", "; ".join(busy))
        return warnings

    def _wait_for(self, drive: int, on: bool) -> bool:
        deadline = self._clock() + self.poll_timeout
        while True:
            try:
                if self.client.read_configured_power(drive) == on:
                    return True
            except PowerOperationFailed:
                raise
            except PowerError as e:
                log.warning("Verification read failed: %s", e)
            if self._clock() >= deadline:
                return False
            self._sleep(self.poll_interval)
