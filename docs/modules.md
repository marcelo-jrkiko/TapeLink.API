# Library modules

A module teaches TapeLink API about one library type. The type is the `"type"` value in `libraries.json`. Built in: `msl2024` ([details](modules/msl2024.md)) and `mock`, a simulated library ([details](modules/mock.md)). List the types of an installation with `./tapelib libraries types`.

## Writing a module

Create a package `app/libraries/modules/<type>/` (or any importable package, see below) with:

1. A **connector** class derived from `LibraryConnector`. Set `type`, `model` and `capabilities`, and implement the methods for those capabilities.
2. A **factory** `build(definition: LibraryDefinition) -> LibraryConnector`. `definition.key` and `definition.name` identify the library. `definition.options` is every other key of the library's JSON object.
3. A **registration** in the package `__init__.py`:

```python
from app.libraries import LibraryModule, register_module
from .connector import build

register_module(LibraryModule(type="mytape", label="Vendor MyTape 9000", connector_factory=build,
                              description="what it talks to"))
```

Minimal connector:

```python
from app.libraries import INVENTORY, LibraryConnector

class MyTapeConnector(LibraryConnector):
    type = "mytape"
    model = "Vendor MyTape 9000"
    capabilities = frozenset({INVENTORY})

    def get_inventory(self, refresh=False) -> dict: ...
    def list_tapes(self) -> list: ...
```

### Return shapes

- `get_inventory` returns `{device, mock, updated_at, drives, slots, mailslots, operations, busy, position_changes}` as in [endpoints.md](endpoints.md#get-apilibrarieskeyinventory). Include `barcodes` (a list) in every `operations` entry: access rules use it to hide operations that mention tapes a user may not see.
- `list_tapes` returns `[{barcode, generation, cleaning, location: {type, index, ...}}]`.
- `system_status`, `get_drive_power` and `set_drive_power` return the objects documented in [endpoints.md](endpoints.md).
- Raise errors from `app.libraries.errors`: `LibraryError` (changer failed, 502), `LibraryBusy`, `AuthenticationError` and `LibraryUnavailable` (management interface, 502), `DriveBusyError` (409), `UnsupportedDriveError` (404), `ConfigurationError` (503). Never include passwords in messages.

### Reusable parts

| Need | Use |
|---|---|
| SCSI changer through `mtx`, cache, change detection | `MtxChanger` + `InventoryService` (`app/libraries/inventory/`). A device with `mock = True` skips the cache and is always read live |
| Connector from an inventory and a power service | `ServiceConnector` (`app/libraries/service_connector.py`): subclass it, set `type` and `model`, pass the two services. The `msl2024` and `mock` modules do this |
| Simulator for development | the `mock` module (`MockChanger`, `MockManagementClient`), or `"type": "mock"` in the configuration |
| Drive power with verification and in-use checks | implement `ManagementClient` (`app/libraries/power/client.py`), then use `PowerService` / `DrivePowerController` |
| Several management interfaces for one model | a dictionary `interface name -> (settings loader, client class)` like `INTERFACES` in the MSL2024 module, selected by `management.interface` |

### Configuration conventions

- Read your settings from `definition.options`. Call `check_resolved(options, key)` first, so an unset `env:` reference gives a clear `ConfigurationError`.
- Validate in the factory and raise `ConfigurationError`. The error then affects only that library.
- Keep secrets out of `describe()` and `diagnostics()`.

## Loading modules outside the repository

Set `TAPELINK_MODULES` to a comma separated list of import paths. Each package is imported at startup and registers itself:

```env
TAPELINK_MODULES=acme_tapelink.mytape,acme_tapelink.other
```

## Testing a module

Build the connector directly and exercise it, or wrap it with `LibraryManager.with_connectors([connector])` to run CLI commands against it, as `tests/test_libraries.py` and `tests/test_power.py` do. For HTTP tests, assign `app.state.libraries = LibraryManager(...)` before starting the `TestClient`.
