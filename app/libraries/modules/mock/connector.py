"""Simulated tape library, for development, demos and tests. No hardware, no `management` settings.

Library options (libraries.json), all optional:

    slots              storage slots, 1 to 500 (default 24). The library has one drive.
    generation         LTO generation of the cartridges, 1 to 9 (default 5)
    barcode_prefix     prefix of the generated barcodes (default "KRS"), barcodes look like KRS042L5
    interval_seconds   seconds between random operations (default 30). 0 keeps the library still.
    seed               integer for a reproducible random sequence (default: random)
    drive_power        initial configured power of the drive (default true)
"""
from __future__ import annotations

import random

from ...definitions import LibraryDefinition, check_resolved
from ...errors import ConfigurationError
from ...inventory import InventoryService
from ...power import PowerService
from ...service_connector import ServiceConnector, drive_activity
from .changer import DEFAULT_GENERATION, DEFAULT_PREFIX, DEFAULT_SLOTS, MAX_SLOTS, MockChanger
from .management import MockManagementClient

MODEL = "Simulated tape library"


class MockConnector(ServiceConnector):
    type = "mock"
    model = MODEL


def build_connector(definition: LibraryDefinition) -> MockConnector:
    o = definition.options
    check_resolved(o, definition.key)
    key = definition.key
    try:
        slots = int(o.get("slots", DEFAULT_SLOTS))
        generation = int(o.get("generation", DEFAULT_GENERATION))
        interval = float(o.get("interval_seconds", 30))
        seed = int(o["seed"]) if o.get("seed") is not None else None
    except (TypeError, ValueError) as e:
        raise ConfigurationError(f"Library '{key}': invalid numeric option: {e}") from e
    if not 1 <= slots <= MAX_SLOTS:
        raise ConfigurationError(f"Library '{key}': slots must be between 1 and {MAX_SLOTS}")
    if not 1 <= generation <= 9:
        raise ConfigurationError(f"Library '{key}': generation must be between 1 and 9")
    prefix = str(o.get("barcode_prefix", DEFAULT_PREFIX))
    if not prefix.isalnum() or not prefix.isascii():
        raise ConfigurationError(f"Library '{key}': barcode_prefix must be letters and digits")
    power_on = o.get("drive_power", True)
    if not isinstance(power_on, bool):
        raise ConfigurationError(f"Library '{key}': drive_power must be true or false")

    changer = MockChanger(f"mock:{key}", interval=interval, slots=slots, generation=generation,
                          barcode_prefix=prefix.upper(), rng=random.Random(seed))
    inventory = InventoryService(changer)
    management = MockManagementClient(initial=power_on)
    power = PowerService(lambda: management, "mock", drive_activity(inventory), local_checks=False)
    return MockConnector(key, definition.name, inventory, power, mock=True, diagnostics=lambda: {
        "slots": slots, "generation": generation, "barcode_prefix": prefix.upper(),
        "interval_seconds": interval, "seed": seed,
    })
