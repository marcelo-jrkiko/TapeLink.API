# Module `mock`: simulated library

A library that exists only in memory: one drive, a configurable number of slots, and cartridges of one LTO generation. Use it for development, demos, tests of clients, or to try access rules without hardware. It can sit in `libraries.json` next to real libraries.

| Capability | Behavior |
|---|---|
| `inventory` | Random tapes in the slots. A background thread applies a random operation every `interval_seconds` (move a tape between slots, load or unload the drive, start or finish reading/writing, new random inventory). Operations are logged, newest first, in the same wording as inferred operations of real libraries. |
| `system_status` | A fixed System Status page. Drive 1 shows `Ready`, or `Powered off` when its power is off. `host` is `"mock"`. |
| `drive_power` | In-memory drive power. Power changes are verified like for a real library. The in-use check uses the simulated drive activity (`reading`/`writing`) and does not look at devices of the machine. |

## Options

All optional. They sit in the library's object in `libraries.json`.

| Key | Default | Description |
|---|---|---|
| `slots` | `24` | Storage slots, 1 to 500. There are no mailslots. |
| `generation` | `5` | LTO generation of the cartridges, 1 to 9. Barcodes end with `L<generation>`. |
| `barcode_prefix` | `KRS` | Letters and digits at the start of the barcodes. Barcodes look like `KRS042L5`. Stored in upper case. |
| `interval_seconds` | `30` | Seconds between random operations. `0` keeps the library still. |
| `seed` | random | Integer. The same seed gives the same initial tapes. |
| `drive_power` | `true` | Initial configured power of the drive. |

## Example

```json
{
  "libraries": {
    "demo":  {"type": "mock", "name": "Demo", "slots": 12},
    "quiet": {"type": "mock", "name": "Fixed content", "seed": 1, "interval_seconds": 0, "generation": 7}
  }
}
```

## Notes

- State is lost on restart. Each mock library is independent: its tapes, operations and drive power do not affect the others.
- Drive numbers: only drive `1` exists.
- `GET /api/libraries/{key}/inventory` reports `mock: true`, and `GET /api/libraries` marks the library with `"mock": true`.
- With no `libraries.json`, `MOCK_LIBRARY=true` creates one `mock` library named `default` (`MOCK_INTERVAL_SECONDS` sets its interval).
- To use the simulation as a template for a new module, see `app/libraries/modules/mock/` and [../modules.md](../modules.md).
