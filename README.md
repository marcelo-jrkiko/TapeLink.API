# TapeLink API

REST API and command line tool to monitor and manage SCSI tape libraries from Linux. One installation serves **several libraries of different types**, each identified by a key. It exposes each library's inventory (drives, slots, mailslots, tapes) and, where the library type supports it, its management interface: system status and drive power on/off, with checks that prevent powering off a drive in use.

## Features

- Multiple libraries, each with a key. Every endpoint and CLI command takes the key.
- One module per library type behind a common **connector** interface. Built in: HPE StoreEver MSL2024. New types plug in without touching the endpoints ([docs/modules.md](docs/modules.md)).
- Inventory of drives, storage slots, mailslots and tapes (barcode, LTO generation, cleaning cartridge) using `mtx`.
- A `mock` library type: configurable simulated libraries for development and demos (no hardware needed), usable next to real ones.
- Change detection: tape movements between reads are reported as operations and position changes.
- System status and drive power through the library's management interface, with verification and a refusal to power off a drive that is open by a process or reading/writing, unless forced.
- JWT login sessions and per-user **API tokens**, with `admin` and `user` roles.
- Per-user **access rules**: which libraries, and which tapes in each, a user may see.
- `tapelib` CLI for libraries, users, access rules, tokens and drive power.
- Docker image.

## Requirements

- Python 3.12
- For a real library: `mtx`, and optionally `fuser` (psmisc), `lsscsi`, `sg_turs` (sg3-utils)
- For drive power: network access to the library's management interface

## Quick start (simulated library)

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cat > .env <<'EOF'
MOCK_LIBRARY=true
ADMIN_PASSWORD=change-me
JWT_SECRET=dev-secret-change-me
EOF
uvicorn app.main:app --port 8000
```

Without a `libraries.json`, `MOCK_LIBRARY=true` creates one simulated library with the key `default`. Open `http://localhost:8000/docs` for the interactive API docs.

```bash
TOKEN=$(curl -s localhost:8000/api/auth/login -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"change-me"}' | jq -r .access_token)
curl -s localhost:8000/api/libraries                   -H "Authorization: Bearer $TOKEN" | jq
curl -s localhost:8000/api/libraries/default/inventory -H "Authorization: Bearer $TOKEN" | jq
curl -s localhost:8000/api/libraries/default/tapes     -H "Authorization: Bearer $TOKEN" | jq
```

## Configuring libraries

Copy `libraries.example.json` to `libraries.json`:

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
    "demo": {"type": "mock", "slots": 12}
  }
}
```

`"env:NAME"` reads a secret from the environment. Details: [docs/configuration.md](docs/configuration.md). Options per type: [MSL2024](docs/modules/msl2024.md), [mock](docs/modules/mock.md). Deployments that predate this file keep working with the old variables, as a library named `default`.

## API overview

All library endpoints are under `/api/libraries/{key}`.

| Method | Path | Who | Description |
|---|---|---|---|
| GET | `/api/health` | none | Liveness |
| POST | `/api/auth/login` | none | Get a JWT |
| GET | `/api/auth/me` | any | Current user and access rules |
| GET, POST | `/api/auth/tokens` | login session | List, create API tokens |
| DELETE | `/api/auth/tokens/{id}` | login session | Revoke an API token |
| GET | `/api/libraries` | any | Libraries you may use |
| GET | `/api/libraries/{key}` | library access | One library |
| GET | `/api/libraries/{key}/inventory` | library access | Drives, slots, mailslots, operations |
| GET | `/api/libraries/{key}/status` | library access | System status of the management interface |
| GET | `/api/libraries/{key}/tapes` | library access | Tapes you may see, with locations |
| GET | `/api/libraries/{key}/tapes/{barcode}` | library access | One tape |
| GET | `/api/libraries/{key}/drives/{drive}/power` | library access | Drive power state |
| POST | `/api/libraries/{key}/drives/{drive}/power` | admin | Power on/off (`{"state":"off","force":false}`) |

Send either a login JWT or an API token (`Authorization: Bearer tl_...` or `X-API-Key: tl_...`). Request and response details: [docs/endpoints.md](docs/endpoints.md).

## Users, access and API tokens

```bash
./tapelib users add alice --role user --access main --access 'lab=ABC*,KRS001L5'
./tapelib users access alice --grant demo
./tapelib users token create alice --name backup-job --expires-days 90
```

Alice can use the library `main` with all its tapes, `lab` with only tapes matching `ABC*` or `KRS001L5`, and `demo`. See [docs/users-and-access.md](docs/users-and-access.md).

## CLI

```bash
./tapelib libraries list
./tapelib status -l main                    # system status of the management interface
./tapelib power status -l main              # configured power state (drive 1)
./tapelib power off -l main --drive 1 [--force]
./tapelib drive 1 on -l main                # shortcut
./tapelib power test-connection -l main
./tapelib power info -l main                # library settings and detected tape devices
```

`-l` can be omitted when only one library is configured. Options: `--json`, `-v`. Full reference and exit codes: [docs/cli.md](docs/cli.md).

## Docker

```bash
docker run -d -p 8000:8000 -e MOCK_LIBRARY=true -e ADMIN_PASSWORD=change-me \
  -e JWT_SECRET="$(openssl rand -hex 32)" -v tapelink-data:/data \
  ghcr.io/marcelo-jrkiko/tapelink.api:latest
```
Pre-built images are published to GitHub Packages on every release. To build locally instead: `docker build -t tapelink-api .`.

Real hardware, `libraries.json`, Compose and caveats: [docs/docker.md](docs/docker.md).

## Drive power safety

Before powering a drive off, the API checks:

1. Linux: whether any process holds the library's tape device open (`fuser` on its `tape_devices`, or on every `/dev/st*`, `/dev/nst*`, `/dev/sg*` when not configured).
2. Library: whether the drive is reading or writing, when the module can report it.

If either says the drive is in use, the request fails (`409`, CLI exit code 5). `force` bypasses the checks and can lose data. Power on is never blocked. The change is verified by polling the library until the setting is confirmed.

## Project layout

```
app/
  main.py          FastAPI application, error mapping
  config.py        environment configuration
  auth.py          JWT and API token authentication
  users.py         user store: passwords, access rules, API tokens
  access.py        access rules and filtering
  routes/          HTTP endpoints
  libraries/       generic framework: connector, registry, manager, inventory, drive power
    modules/       one package per library type (msl2024, mock)
  cli/             tapelib command line
tests/             pytest suite
docs/              documentation
libraries.example.json
```

How the pieces fit: [docs/architecture.md](docs/architecture.md).

## Tests

```bash
pytest
```

## Security notes

- Set `JWT_SECRET` in production. Without it, login sessions are invalidated at each restart.
- Serve behind HTTPS (reverse proxy). The API itself speaks plain HTTP, and API tokens are bearer credentials.
- Prefer `"env:NAME"` for passwords in `libraries.json`. Do not commit `.env`, `users.json`, `libraries.json` or `/etc/msl2024.conf`.
- Give API tokens an expiry, and revoke unused ones.
- Run a single instance: caches and power locks are in-process.

## Documentation

- [Architecture](docs/architecture.md)
- [Endpoints](docs/endpoints.md)
- [Configuration and environment variables](docs/configuration.md)
- [Users, access rules and API tokens](docs/users-and-access.md)
- [Command line](docs/cli.md)
- [Library modules](docs/modules.md): [MSL2024](docs/modules/msl2024.md), [mock](docs/modules/mock.md)
- [Docker image](docs/docker.md)
- [MSL2024 RMI protocol notes](docs/msl2024-rmi-protocol.md)
