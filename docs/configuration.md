# Configuration and environment variables

TapeLink API reads settings from three places:

1. **Application settings** (`app/config.py`): environment variables, optionally loaded from a `.env` file in the project root (the directory that contains `app/`). Variables already present in the environment win over `.env`.
2. **Library definitions**: `libraries.json`, which lists the libraries, their keys and their settings. See below.
3. **Legacy single-library settings**: `CHANGER_DEVICE`, `MOCK_LIBRARY`, `MSL_*` and similar. Used only when `libraries.json` does not exist.

## Application variables

| Variable | Default | Description |
|---|---|---|
| `LIBRARIES_FILE` | `libraries.json` | Path of the library definitions. |
| `TAPELINK_MODULES` | empty | Comma separated import paths of extra library modules, see [modules.md](modules.md). |
| `USERS_FILE` | `users.json` | Path of the JSON user store (users, access rules, API token hashes). The Docker image sets `/data/users.json`. Written with mode `0600`. |
| `ADMIN_USERNAME` | `admin` | Username of the first admin, created when the user store is empty. |
| `ADMIN_PASSWORD` | empty | Password of the first admin. If empty, a random one is generated and written once to the log. |
| `JWT_SECRET` | random | HS256 signing key of login sessions. If unset, a random key is generated at startup and every session is invalidated on restart. Set it in production, and set the same value on all replicas. API tokens do not depend on it. |
| `TOKEN_TTL_MINUTES` | `60` | Lifetime of a login session token. |

The JWT algorithm (HS256) is fixed.

## Library definitions (`libraries.json`)

```json
{
  "libraries": {
    "main": {
      "type": "msl2024",
      "name": "Main MSL2024",
      "changer_device": "/dev/sg3",
      "tape_devices": ["/dev/nst0", "/dev/sg2"],
      "management": {"host": "192.172.1.172", "password": "env:MAIN_RMI_PASSWORD"}
    },
    "demo": {"type": "mock", "name": "Simulated", "slots": 12}
  }
}
```

A template is in `libraries.example.json`. Copy it to `libraries.json`.

| Part | Rules |
|---|---|
| Key (the object name) | The identifier used in URLs and CLI options. Lowercase letters, digits, `-` and `_`, starting with a letter or digit, up to 63 characters. It cannot be renamed without updating users' access rules. |
| `type` | Required. The library module: `msl2024` (real HPE MSL2024) or `mock` (simulated). `./tapelib libraries types` lists them. |
| `name` | Optional display name. Defaults to the key. |
| other keys | Passed to the module. See [modules/msl2024.md](modules/msl2024.md) and [modules/mock.md](modules/mock.md). |

**Secrets.** A string value `"env:NAME"` is replaced by the environment variable `NAME`. Use it for passwords, so the file can be committed or shared. If the variable is not set, only that library reports an error. Without `env:`, passwords are in the file: protect it with `chmod 600` and keep it out of version control (`libraries.json` is in `.gitignore` and `.dockerignore`).

**Errors.** A file that is not valid JSON, has an invalid key or lacks a `type` stops the application at startup. A library with wrong settings (missing password, unknown management interface) is logged at startup and answers `503`, while the other libraries keep working. The file is read at startup: restart the application after editing it.

## Legacy single-library mode

When `libraries.json` does not exist, one library with the key `default` is created from these variables: a `mock` library when `MOCK_LIBRARY` is true, otherwise an `msl2024` library, so deployments from before multi-library support keep working (only the URLs changed, see [endpoints.md](endpoints.md#migrating-from-the-unkeyed-api)).

| Variable | Default | Description |
|---|---|---|
| `MOCK_LIBRARY` | auto | `true` makes the `default` library a `mock` one. `false` makes it an `msl2024`. Unset: simulate only when `CHANGER_DEVICE` does not exist. The CLI uses the same rule, so set `MOCK_LIBRARY=false` on a host where you run `tapelib power` against a real library. Accepts `1/true/yes/on`. |
| `CHANGER_DEVICE` | `/dev/sg3` | SCSI generic device of the medium changer, passed to `mtx -f`. |
| `MTX_TIMEOUT` | `60` | Seconds before an `mtx status` call is aborted. |
| `STATUS_CACHE_SECONDS` | `5` | How long a real changer status is cached. |
| `MOCK_INTERVAL_SECONDS` | `30` | `mock` only (`interval_seconds`): seconds between simulated operations. |

### RMI variables (`MSL_*`)

Read from a `KEY=VALUE` file (default `/etc/msl2024.conf`, template `docs/msl2024.conf.example`), overridden by non-empty `MSL_*` environment variables. `.env` is also loaded. They are re-read on every request, so changes apply without a restart. Not needed with `MOCK_LIBRARY=true`.

| Variable | Default | Description |
|---|---|---|
| `MSL_HOST` | none, required | Management IP or hostname of the library. |
| `MSL_PASSWORD` | none, required | RMI password. `CHANGE_ME` is rejected. |
| `MSL_PORT` | `80` (`443` for https) | RMI port. |
| `MSL_PROTOCOL` | `http` | `http` or `https`. |
| `MSL_USER_LEVEL` | `3` | `user_level` field of the login form (3 = administrator). |
| `MSL_USERNAME` | empty | Accepted for compatibility, never sent. |
| `MSL_TIMEOUT` | `15` | HTTP timeout in seconds. |
| `MSL_VERIFY_SSL` | `false` | Verify the TLS certificate when using https. |
| `MSL_POLL_INTERVAL` | `2` | Seconds between reads while confirming a power change. |
| `MSL_POLL_TIMEOUT` | `30` | Seconds to wait for the change to be confirmed. |
| `MSL_LOG_FILE` | empty | Optional log file for power operations. |
| `MSL_STATUS_PAGE` | `/left.ssi` | RMI page holding the System Status table. |
| `MSL_DRIVE_FIELDS` | `1=PWR_ON_0` | Drive number to RMI checkbox mapping, `N=FIELD,N=FIELD`. |
| `MSL_CONFIG` | `/etc/msl2024.conf` | Env only. Path of the config file. |

Precedence, highest first: `MSL_*` environment variable (non-empty), config file, built-in default.

`MSL_MODEL` from earlier versions no longer exists, and neither does the `mock` option of `msl2024` libraries: choose the library type with `type` in `libraries.json` (`"type": "mock"` for a simulation).

Protect the file: `chmod 600 /etc/msl2024.conf`.

In `libraries.json`, `"management": {"source": "legacy"}` makes a library use this file and these variables instead of inline settings. Only one library should do so, because they all read the same `MSL_*` values.

## Example `.env`

```env
# Development: simulated library (legacy mode, library key "default")
MOCK_LIBRARY=true
ADMIN_PASSWORD=change-me
JWT_SECRET=<output of: openssl rand -hex 32>
```

```env
# Production: libraries from libraries.json, secrets from the environment
JWT_SECRET=<openssl rand -hex 32>
MAIN_RMI_PASSWORD=<rmi password>
```

## Logging

The application logs to stdout/stderr at `INFO`. Logger names: `tapelib` (application), `tapelib.power` (drive power and management interfaces), `tapelib.mock` (simulator). Use `./tapelib -v ...` for debug output from the CLI.
