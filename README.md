# TapeLink API

REST API and command line tool to monitor and manage a SCSI tape library from Linux. It exposes the library inventory (drives, slots, mailslots, tapes) and can power the tape drive of an HPE StoreEver MSL2024 on or off through the library's Remote Management Interface (RMI), with checks that prevent powering off a drive in use.

## Features

- Inventory of drives, storage slots, mailslots and tapes (barcode, LTO generation, cleaning cartridge) using `mtx`.
- Simulated library for development and demos (no hardware needed).
- Change detection: tape movements between reads are reported as operations and position changes.
- Library System Status (state, drive status, free slots, clock) read from the MSL2024 RMI.
- Drive power on/off with verification, and a refusal to power off a drive that is open by a process or reading/writing, unless forced.
- JWT authentication with `admin` and `user` roles.
- `tapelib` CLI for user management and drive power.
- Docker image.

## Requirements

- Python 3.12
- For a real library: `mtx`, and optionally `fuser` (psmisc), `lsscsi`, `sg_turs` (sg3-utils)
- For drive power: network access to the library RMI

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

Open `http://localhost:8000/docs` for the interactive API docs.

```bash
TOKEN=$(curl -s localhost:8000/api/auth/login -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"change-me"}' | jq -r .access_token)

curl -s localhost:8000/api/library -H "Authorization: Bearer $TOKEN" | jq
curl -s localhost:8000/api/tapes   -H "Authorization: Bearer $TOKEN" | jq
```

## Real library

```env
MOCK_LIBRARY=false
CHANGER_DEVICE=/dev/sg3          # see: lsscsi -g
JWT_SECRET=<openssl rand -hex 32>
MSL_HOST=192.172.1.172           # only for power control and RMI status
MSL_PASSWORD=<rmi password>
```

Or put the `MSL_*` keys in `/etc/msl2024.conf` (template: `msl2024.conf.example`, `chmod 600`). Full list of variables: [docs/configuration.md](docs/configuration.md).

## API overview

| Method | Path | Role | Description |
|---|---|---|---|
| GET | `/api/health` | none | Liveness |
| POST | `/api/auth/login` | none | Get a bearer token |
| GET | `/api/auth/me` | any | Current user |
| GET | `/api/library` | any | Drives, slots, mailslots, operations |
| GET | `/api/library/status` | any | RMI System Status |
| GET | `/api/tapes` | any | All tapes and locations |
| GET | `/api/tapes/{barcode}` | any | One tape |
| GET | `/api/drives/{drive}/power` | any | Drive power state |
| POST | `/api/drives/{drive}/power` | admin | Power on/off (`{"state":"off","force":false}`) |

Request and response details: [docs/endpoints.md](docs/endpoints.md).

## CLI

```bash
./tapelib users add alice --role admin      # prompts for the password (or --password-stdin)
./tapelib users list
./tapelib users remove alice

./tapelib status                            # library System Status
./tapelib power status                      # configured power state (drive 1)
./tapelib power on --drive 1
./tapelib power off --drive 1 [--force]
./tapelib drive 1 off                       # shortcut
./tapelib power test-connection
./tapelib power info                        # settings and detected local tape devices
```

Options: `--json` for machine-readable output, `-v` for debug logs on stderr (never passwords or cookies).

Exit codes: `0` ok, `1` error, `2` invalid arguments, `3` authentication, `4` library unavailable, `5` drive busy, `6` power operation failed, `7` verification failed.

## Docker

```bash
docker build -t tapelink-api .
docker run -d -p 8000:8000 -e MOCK_LIBRARY=true -e ADMIN_PASSWORD=change-me \
  -e JWT_SECRET="$(openssl rand -hex 32)" -v tapelink-data:/data tapelink-api
```

Real hardware, Compose and caveats: [docs/docker.md](docs/docker.md).

## Drive power safety

Before powering a drive off, the API checks:

1. Linux: whether any process holds the tape device open (`fuser` on `/dev/st*`, `/dev/nst*`, `/dev/sg*`).
2. Library: whether the drive is reading or writing.

If either says the drive is in use, the request fails (`409`, CLI exit code 5). `force` bypasses the checks and can lose data. Power on is never blocked. The change is verified by polling the library until the setting is confirmed.

Only drive 1 (`PWR_ON_0`) is mapped, because it is the only one captured from the firmware.

## Project layout

```
app/
  main.py          FastAPI application and routes
  config.py        environment configuration
  auth.py          JWT creation and validation
  users.py         JSON user store
  library.py       status cache, change detection
  devices/         mock and real (mtx) changers
  power/           MSL2024 RMI client, power controller, safety checks
  cli/             tapelib command line
tests/             pytest suite
docs/              endpoint, configuration and Docker documentation
PowerDriveSequence.md   reverse-engineered RMI protocol notes
```

## Tests

```bash
pytest
```

## Security notes

- Set `JWT_SECRET` in production. Without it, tokens are invalidated at each restart.
- Serve behind HTTPS (reverse proxy). The API itself speaks plain HTTP.
- Do not commit `.env`, `users.json` or `/etc/msl2024.conf`.
- Run a single instance: the status cache and power lock are in-process.

## Documentation

- [Endpoints](docs/endpoints.md)
- [Configuration and environment variables](docs/configuration.md)
- [Docker image](docs/docker.md)
- [MSL2024 RMI protocol notes](PowerDriveSequence.md)
