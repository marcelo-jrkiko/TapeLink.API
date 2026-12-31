"""Connector of the HPE StoreEver MSL2024.

- Inventory: SCSI medium changer through `mtx`. To simulate a library, configure a library of type `mock`.
- Management interface: the web RMI. Other management interfaces can be added to `INTERFACES`
  and selected with `management.interface` in the library definition.

Library options (libraries.json):

    changer_device         SCSI generic device of the changer, e.g. /dev/sg3
    mtx_timeout            seconds before `mtx status` is aborted (default 60)
    status_cache_seconds   how long a real changer status is cached (default 5)
    tape_devices           device paths of the drive for the in-use check, e.g. ["/dev/nst0", "/dev/sg2"]
    management             required. {"interface": "rmi", ...} see settings.py; {"source": "legacy"} uses MSL_*
"""
from __future__ import annotations

from typing import Any, Callable, Mapping, NamedTuple

from ...definitions import LibraryDefinition, check_resolved
from ...errors import ConfigurationError
from ...inventory import InventoryService, MtxChanger
from ...power import ManagementClient, PowerService, build_controller
from ...power.safety import LibraryActivityCheck
from ...service_connector import ServiceConnector, drive_activity
from .rmi_client import Msl2024RmiClient
from .settings import Msl2024Settings

MODEL = "HPE StoreEver MSL2024"
DEFAULT_INTERFACE = "rmi"

class Interface(NamedTuple):
    """A management interface of this library. `load_settings(options)` returns an object with `host`,
    `poll_interval`, `poll_timeout`, `log_file` and `public()`; `client_class(settings)` is a ManagementClient."""
    load_settings: Callable[[Mapping[str, Any]], Msl2024Settings]
    client_class: Callable[[Msl2024Settings], ManagementClient]


def _load_rmi_settings(options: Mapping[str, Any]) -> Msl2024Settings:
    if options.get("source") == "legacy":
        return Msl2024Settings.load_legacy()
    return Msl2024Settings.from_mapping(options)


# Selected with management.interface. Add an entry to support another interface of the same hardware.
INTERFACES: dict[str, Interface] = {"rmi": Interface(_load_rmi_settings, Msl2024RmiClient)}


class Msl2024Connector(ServiceConnector):
    type = "msl2024"
    model = MODEL


def build_connector(definition: LibraryDefinition) -> Msl2024Connector:
    o = definition.options
    check_resolved(o, definition.key)
    if "mock" in o or "mock_interval_seconds" in o:
        raise ConfigurationError(
            f"Library '{definition.key}': the 'mock' option was removed, use \"type\": \"mock\" for a simulated library")
    device = str(o.get("changer_device", "/dev/sg3"))
    try:
        cache = float(o.get("status_cache_seconds", 5))
        mtx_timeout = int(o.get("mtx_timeout", 60))
    except (TypeError, ValueError) as e:
        raise ConfigurationError(f"Library '{definition.key}': invalid numeric option: {e}") from e
    tape_devices = o.get("tape_devices")
    if tape_devices is not None and not (isinstance(tape_devices, list) and all(isinstance(d, str) for d in tape_devices)):
        raise ConfigurationError(f"Library '{definition.key}': tape_devices must be a list of device paths")

    inventory = InventoryService(MtxChanger(device, mtx_timeout), cache_seconds=cache)
    activity = drive_activity(inventory)

    management = dict(o.get("management") or {})
    interface = str(management.pop("interface", DEFAULT_INTERFACE)).lower()
    if interface not in INTERFACES:
        raise ConfigurationError(
            f"Library '{definition.key}': unknown management interface '{interface}'. Available: {', '.join(sorted(INTERFACES))}"
        )
    iface = INTERFACES[interface]
    # Explicit settings are validated now. Legacy settings (MSL_* files) are re-read on every operation.
    fixed = None if management.get("source") == "legacy" else iface.load_settings(management)

    def settings() -> Msl2024Settings:
        return fixed or iface.load_settings(management)

    def controller(drive: int):
        s = settings()
        return build_controller(iface.client_class(s), s.host, (LibraryActivityCheck(drive, activity),),
                                tape_devices, s.poll_interval, s.poll_timeout, s.log_file)

    power = PowerService(lambda: iface.client_class(settings()), lambda: settings().host, activity,
                         controller_builder=controller)

    def diagnostics() -> dict:
        return {"changer_device": device, "tape_devices": tape_devices, "interface": interface,
                "management": settings().public()}

    return Msl2024Connector(definition.key, definition.name, inventory, power, diagnostics=diagnostics)
