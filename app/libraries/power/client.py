"""What the power controller needs from a library's management interface.

A library module implements `ManagementClient` for each management interface it supports (a web
interface, SNMP, a REST API, ...).
"""
from __future__ import annotations

from abc import ABC, abstractmethod



class ManagementClient(ABC):
    """Talks to one library's management interface. One instance per operation (closed afterwards)."""

    #: model name shown in power results
    MODEL_LABEL = "Tape library"

    @abstractmethod
    def login(self) -> None: ...

    @abstractmethod
    def read_configured_power(self, drive: int) -> bool:
        """Configured (not necessarily physical) power state of the drive."""

    @abstractmethod
    def submit_configured_power(self, drive: int, on: bool) -> None: ...

    def read_actual_power(self, drive: int) -> str:
        """Return "on"/"off" only when the interface can confirm the physical state."""
        return "unknown"

    @abstractmethod
    def read_system_status(self) -> dict:
        """System status in the shape documented in docs/endpoints.md (GET .../status)."""

    def close(self) -> None:
        pass
