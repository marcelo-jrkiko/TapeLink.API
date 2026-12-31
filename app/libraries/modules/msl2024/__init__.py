"""Library module for the HPE StoreEver MSL2024. Importing it registers the `msl2024` type."""
from ...registry import LibraryModule, register_module
from .connector import Msl2024Connector, build_connector
from .rmi_client import Msl2024RmiClient
from .settings import Msl2024Settings

register_module(LibraryModule(
    type="msl2024", label="HPE StoreEver MSL2024", connector_factory=build_connector,
    description="mtx inventory, RMI web management interface",
))

__all__ = ["Msl2024Connector", "Msl2024RmiClient", "Msl2024Settings", "build_connector"]
