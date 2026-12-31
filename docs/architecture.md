# Architecture

TapeLink API manages any number of tape libraries of different types. Each configured library has a **key** (for example `main`). Every API endpoint and CLI command that operates on a library takes that key.

```
HTTP (FastAPI)                       CLI (tapelib)
  app/routes/*                         app/cli/*
        \                               /
         \   key + user access check   /
          v                           v
        LibraryManager  (app/libraries/manager.py)
          |  builds one connector per configured library, from libraries.json
          v
        LibraryConnector  (app/libraries/connector.py)         <- the contract
          |
          +-- Msl2024Connector   (app/libraries/modules/msl2024/)
          |       inventory:   mtx changer             -> app/libraries/inventory/
          |       management:  RMI web interface client -> app/libraries/power/ (controller, safety)
          +-- MockConnector      (app/libraries/modules/mock/)  simulated library, same parts
          +-- <your module>      (app/libraries/modules/<type>/)
```

## Layers

| Layer | Location | Knows about |
|---|---|---|
| Routes, CLI commands | `app/routes/`, `app/cli/` | HTTP/terminal, users, access rules. Never a vendor protocol. |
| Access control | `app/access.py` | Which libraries and tapes a user may see. Filters connector output. |
| Manager | `app/libraries/manager.py` | Library keys, lazy creation of connectors. |
| Connector | `app/libraries/connector.py` | The operations an endpoint can ask of a library, and its `capabilities`. |
| Module | `app/libraries/modules/<type>/` | One library type: its hardware, management interfaces and settings. |
| Shared building blocks | `app/libraries/inventory/`, `app/libraries/power/` | `mtx` changer, inventory cache and change detection, drive power controller, in-use safety checks, `ManagementClient` interface. Modules reuse them or bring their own. |

## Connector contract

A connector implements the operations its library supports and lists them in `capabilities`:

| Capability | Methods | Endpoints |
|---|---|---|
| `inventory` | `get_inventory`, `list_tapes` | `.../inventory`, `.../tapes`, `.../tapes/{barcode}` |
| `system_status` | `system_status` | `.../status` |
| `drive_power` | `get_drive_power`, `set_drive_power`, `test_connection` | `.../drives/{drive}/power` |

A method the connector does not implement raises `UnsupportedOperation`, which the API returns as `501` and the CLI as exit code 2. A library type with only an inventory is therefore valid.

Some libraries have several management interfaces (a web UI, SNMP, a REST API). The module decides which one it uses, usually through a `management.interface` option, so the endpoints do not change. The MSL2024 module maps `interface` names to a settings loader and a `ManagementClient` class in `INTERFACES` (`modules/msl2024/connector.py`).

## Lifecycle

1. On startup `LibraryManager` reads the definitions (`libraries.json`, or the legacy variables) and validates their shape: keys, `type`, JSON syntax. An invalid file stops the application with a clear message.
2. It then tries to build every connector. A library whose own settings are wrong (missing password, unset `env:` variable, unknown management interface) is logged and answers `503` on its endpoints. The other libraries keep working.
3. Connectors are created once and live until shutdown. Each owns its caches, its operation log and, for a `mock` library, its background thread. Nothing is shared between libraries.

## Packages

```
app/
  main.py                 FastAPI app, error mapping
  config.py               application settings (environment)
  auth.py                 JWT sessions and API token authentication
  users.py                user store: password hashes, access rules, API tokens
  access.py               access rules and filtering
  routes/                 auth.py, libraries.py, deps.py
  libraries/
    connector.py          LibraryConnector contract
    registry.py           module registry (register_module, TAPELINK_MODULES)
    definitions.py        libraries.json loading, env: references, legacy fallback
    manager.py            LibraryManager
    errors.py             exceptions and CLI exit codes
    service_connector.py  ServiceConnector: connector built from an InventoryService and a PowerService
    inventory/            ChangerDevice, MtxChanger, InventoryService
    power/                ManagementClient, DrivePowerController, safety checks, PowerService
    modules/msl2024/      the MSL2024 module
    modules/mock/         the simulated library module
  cli/                    tapelib command line
```

Adding a library type: see [modules.md](modules.md).
