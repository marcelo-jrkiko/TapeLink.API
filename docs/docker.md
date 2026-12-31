# Docker image

## Contents

`Dockerfile` builds from `python:3.12-slim` and installs:

- OS packages: `mtx` (changer control), `psmisc` (`fuser`), `lsscsi`, `sg3-utils` (`sg_turs`).
- Python dependencies from `requirements.txt`.
- The `app/` package and the `tapelib` CLI launcher in `/srv`.

Runtime defaults:

| Item | Value |
|---|---|
| Working directory | `/srv` |
| Port | `8000` |
| Volume | `/data` (user store `USERS_FILE=/data/users.json`, library definitions `LIBRARIES_FILE=/data/libraries.json`) |
| Command | `uvicorn app.main:app --host 0.0.0.0 --port 8000` |
| User | root (needed to open `/dev/sg*` and `/dev/st*` unless device permissions are adjusted) |

`.dockerignore` excludes `tests/`, `.env`, `libraries.json`, caches and `data/`, so no secrets are baked into the image.

## Get the image

Images are published to GitHub Packages (GHCR) by the `Publish Docker image` workflow whenever a GitHub Release is published.

```bash
docker pull ghcr.io/marcelo-jrkiko/tapelink.api:latest
```

Release `v1.2.3` is tagged `1.2.3`, `1.2`, `1` and `latest` (pre-releases do not update `latest`). Pin a version tag in production.

To build locally instead:

```bash
docker build -t tapelink-api .
```

## Run with the simulated library

With no `libraries.json`, `MOCK_LIBRARY=true` creates one simulated (`mock`) library with the key `default`. To simulate several, or to mix them with real ones, define them in `libraries.json` with `"type": "mock"`:

```bash
docker run -d --name tapelink-api -p 8000:8000 \
  -e MOCK_LIBRARY=true \
  -e ADMIN_PASSWORD=change-me \
  -e JWT_SECRET="$(openssl rand -hex 32)" \
  -v tapelink-data:/data \
  ghcr.io/marcelo-jrkiko/tapelink.api:latest
```

Its endpoints are under `/api/libraries/default/`.

## Run with real libraries

1. Write `libraries.json` (template: `libraries.example.json`) and put it in the data volume, or mount it:

```json
{
  "libraries": {
    "main": {
      "type": "msl2024",
      "changer_device": "/dev/sg3",
      "tape_devices": ["/dev/nst0", "/dev/sg2"],
      "management": {"host": "192.172.1.172", "password": "env:MAIN_RMI_PASSWORD"}
    }
  }
}
```

2. Pass each library's changer and tape drive devices into the container, so `mtx` and the in-use check can use them:

```bash
docker run -d --name tapelink-api -p 8000:8000 \
  --device /dev/sg3 --device /dev/nst0 --device /dev/sg2 \
  -e JWT_SECRET="$(openssl rand -hex 32)" \
  -e MAIN_RMI_PASSWORD='<rmi password>' \
  -v /etc/tapelink/libraries.json:/data/libraries.json:ro \
  -v tapelink-data:/data \
  ghcr.io/marcelo-jrkiko/tapelink.api:latest
```

The image reads `/data/libraries.json`. To keep the file elsewhere, set `-e LIBRARIES_FILE=<path>` and mount it there.

Find the device names on the host with `lsscsi -g`. The container must be able to reach every library's management host over the network. Add one `--device` set per library.

Limit to what you need: the power-off safety check runs `fuser` inside the container, so it only sees processes in the container's PID namespace. If the tape drive is used by a backup job running on the host, `fuser` in the container will not see it. Either run with `--pid=host` (grants visibility into all host processes; weigh the exposure) or rely on the library activity check and avoid powering off during backups.

Set `tape_devices` per library when the container sees several drives, so each power-off check inspects only its own library's drive.

For a single library you can still use the legacy `MSL_*` variables or a mounted `/etc/msl2024.conf` (`-v /etc/msl2024.conf:/etc/msl2024.conf:ro`), with `-e MOCK_LIBRARY=false -e CHANGER_DEVICE=/dev/sg3`.

## Docker Compose

```yaml
services:
  tapelink-api:
    image: ghcr.io/marcelo-jrkiko/tapelink.api:latest
    restart: unless-stopped
    ports:
      - "8000:8000"
    devices:
      - /dev/sg3:/dev/sg3
      - /dev/nst0:/dev/nst0
      - /dev/sg2:/dev/sg2
    environment:
      JWT_SECRET: ${JWT_SECRET}
      MAIN_RMI_PASSWORD: ${MAIN_RMI_PASSWORD}
    volumes:
      - tapelink-data:/data
      - ./libraries.json:/data/libraries.json:ro
volumes:
  tapelink-data:
```

## Managing users in a container

```bash
docker exec -it tapelink-api ./tapelib users add alice --access main
docker exec tapelink-api ./tapelib users list
docker exec tapelink-api ./tapelib users token create alice --name backup-job
docker exec tapelink-api ./tapelib libraries list
```

The first admin is created automatically. With no `ADMIN_PASSWORD`, read the generated password from `docker logs tapelink-api`.

## Health check

`GET /api/health` returns `{"status":"ok"}`. Example:

```bash
docker run ... --health-cmd "python -c \"import urllib.request as u; u.urlopen('http://localhost:8000/api/health')\"" \
  --health-interval 30s tapelink-api
```

## Notes

- Run a single replica. Status caching, the operation log and the power locks live in process memory.
- The API serves plain HTTP. Put it behind a TLS-terminating reverse proxy.
- Persist `/data`, or users are recreated on each new container.
