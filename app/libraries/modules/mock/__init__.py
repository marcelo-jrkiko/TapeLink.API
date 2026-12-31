"""Library module for a simulated library. Importing it registers the `mock` type."""
from ...registry import LibraryModule, register_module
from .changer import MockChanger
from .connector import MockConnector, build_connector
from .management import MockManagementClient

register_module(LibraryModule(
    type="mock", label="Simulated tape library", connector_factory=build_connector,
    description="in-memory changer and management interface, no hardware",
))

__all__ = ["MockChanger", "MockConnector", "MockManagementClient", "build_connector"]
