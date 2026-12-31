# Configuration and environment variables

TapeLink API reads settings from two places:

1. **Application settings** (`app/config.py`): environment variables, optionally loaded from a `.env` file in the project root (the directory that contains `app/`). Variables already present in the environment win over `.env`.
2. **Library RMI settings** (`app/power/settings.py`): `MSL_*` keys in a `KEY=VALUE` config file (default `/etc/msl2024.conf`), overridden by `MSL_*` environment variables. These are read on each power/status request, so changes apply without a restart. `.env` is also loaded for them.

## Application variables

| Variable | Default | Description |
|---|---|---|
| `MOCK_LIBRARY` | auto | `true` simulates a library in memory. `false` uses the real changer. Unset: simulate only when `CHANGER_DEVICE` does not exist. Also selects the in-memory RMI client for drive power. Accepts `1/true/yes/on`. |
| `CHANGER_DEVICE` | `/dev/sg3` | SCSI generic device of the medium changer, passed to `mtx -f`. |
| `MTX_TIMEOUT` | `60` | Seconds before an `mtx status` call is aborted. |
| `STATUS_CACHE_SECONDS` | `5` | How long a real changer status is cached. `refresh=true` bypasses it. |
| `MOCK_INTERVAL_SECONDS` | `30` | Mock only: seconds between random simulated operations. |
| `USERS_FILE` | `users.json` | Path of the JSON user store. The Docker image sets `/data/users.json`. Written with mode `0600`. |
| `ADMIN_USERNAME` | `admin` | Username of the first admin, created when the user store is empty. |
| `ADMIN_PASSWORD` | empty | Password of the first admin. If empty, a random one is generated and written once to the log. |
| `JWT_SECRET` | random | HS256 signing key. If unset, a random key is generated at startup and every token is invalidated on restart. Set it in production, and set the same value on all replicas. |
| `TOKEN_TTL_MINUTES` | `60` | Token lifetime. |

The JWT algorithm (HS256) is fixed.

## Library RMI variables (`MSL_*`)

Used for drive power control and the System Status page of an HPE StoreEver MSL2024. Not needed in mock mode.

| Key | Default | Description |
|---|---|---|
| `MSL_HOST` | none, required | Management IP or hostname of the library. |
| `MSL_PASSWORD` | none, required | RMI password. The value `CHANGE_ME` is rejected. |
| `MSL_PORT` | `80` (`443` for https) | RMI port. |
| `MSL_PROTOCOL` | `http` | `http` or `https`. |
| `MSL_USER_LEVEL` | `3` | `user_level` field of the login form (3 = administrator). |
| `MSL_USERNAME` | empty | Accepted for compatibility, never sent. |
| `MSL_TIMEOUT` | `15` | HTTP timeout in seconds. |
| `MSL_VERIFY_SSL` | `false` | Verify the TLS certificate when using https. |
| `MSL_POLL_INTERVAL` | `2` | Seconds between reads while confirming a power change. |
| `MSL_POLL_TIMEOUT` | `30` | Seconds to wait for the change to be confirmed. |
| `MSL_LOG_FILE` | empty | Optional log file for power operations. Never contains passwords, cookies or form values. |
| `MSL_STATUS_PAGE` | `/left.ssi` | RMI page holding the System Status table. May differ per firmware. |
| `MSL_CONFIG` | `/etc/msl2024.conf` | Env only. Path of the config file. |

Precedence, highest first: `MSL_*` environment variable (non-empty), config file, built-in default.

Config file format: one `KEY=VALUE` per line. Lines starting with `#`, `;` or `[` are ignored. Values may be wrapped in single or double quotes. See `msl2024.conf.example`:

```ini
MSL_HOST=192.172.1.172
MSL_PORT=80
MSL_PROTOCOL=http
MSL_USER_LEVEL=3
MSL_PASSWORD=CHANGE_ME
MSL_TIMEOUT=15
MSL_VERIFY_SSL=false
MSL_POLL_INTERVAL=2
MSL_POLL_TIMEOUT=30
#MSL_LOG_FILE=/var/log/msl2024.log
#MSL_STATUS_PAGE=/left.ssi
```

Protect the file: `chmod 600 /etc/msl2024.conf`.

Drive mapping: only drive 1 is mapped (RMI field `PWR_ON_0`), because it is the only one captured from the firmware. Other drive numbers are rejected.

## Example `.env`

```env
# Development: simulated library
MOCK_LIBRARY=true
ADMIN_PASSWORD=change-me
JWT_SECRET=<output of: openssl rand -hex 32>
```

```env
# Production: real library
MOCK_LIBRARY=false
CHANGER_DEVICE=/dev/sg3
JWT_SECRET=<openssl rand -hex 32>
MSL_HOST=192.172.1.172
MSL_PASSWORD=<rmi password>
```

## Users

Users are stored in `USERS_FILE` with salted SHA-256 password hashes. On startup, if the file has no users, the first admin is created from `ADMIN_USERNAME` and `ADMIN_PASSWORD`. Manage users afterwards with the CLI (`./tapelib users ...`, see the README).

## Logging

The application logs to stdout/stderr at `INFO`. Logger names: `tapelib` (application), `tapelib.power` (drive power), `tapelib.mock` (simulator). Use `./tapelib -v ...` for debug output from the CLI.
