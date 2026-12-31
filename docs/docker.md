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
| Volume | `/data` (user store, `USERS_FILE=/data/users.json`) |
| Command | `uvicorn app.main:app --host 0.0.0.0 --port 8000` |
| User | root (needed to open `/dev/sg*` and `/dev/st*` unless device permissions are adjusted) |

`.dockerignore` excludes `tests/`, `.env`, caches and `data/`, so no secrets are baked into the image.

## Build

```bash
docker build -t tapelink-api .
```

## Run with the simulated library

```bash
docker run -d --name tapelink-api -p 8000:8000 \
  -e MOCK_LIBRARY=true \
  -e ADMIN_PASSWORD=change-me \
  -e JWT_SECRET="$(openssl rand -hex 32)" \
  -v tapelink-data:/data \
  tapelink-api
```

## Run with a real library

Pass the changer (and the tape drive, so the in-use check can inspect it) into the container:

```bash
docker run -d --name tapelink-api -p 8000:8000 \
  --device /dev/sg3 --device /dev/nst0 --device /dev/sg2 \
  -e MOCK_LIBRARY=false \
  -e CHANGER_DEVICE=/dev/sg3 \
  -e JWT_SECRET="$(openssl rand -hex 32)" \
  -e MSL_HOST=192.172.1.172 \
  -e MSL_PASSWORD='<rmi password>' \
  -v tapelink-data:/data \
  tapelink-api
```

Find the device names on the host with `lsscsi -g`. The container must be able to reach `MSL_HOST` over the network.

Limit to what you need: the power-off safety check runs `fuser` inside the container, so it only sees processes in the container's PID namespace. If the tape drive is used by a backup job running on the host, `fuser` in the container will not see it. Either run with `--pid=host` (grants visibility into all host processes; weigh the exposure) or rely on the library activity check and avoid powering off during backups.

Alternatively, mount a config file instead of environment variables:

```bash
-v /etc/msl2024.conf:/etc/msl2024.conf:ro
```

## Docker Compose

```yaml
services:
  tapelink-api:
    build: .
    image: tapelink-api
    restart: unless-stopped
    ports:
      - "8000:8000"
    devices:
      - /dev/sg3:/dev/sg3
      - /dev/nst0:/dev/nst0
      - /dev/sg2:/dev/sg2
    environment:
      MOCK_LIBRARY: "false"
      CHANGER_DEVICE: /dev/sg3
      JWT_SECRET: ${JWT_SECRET}
      MSL_HOST: 192.172.1.172
      MSL_PASSWORD: ${MSL_PASSWORD}
    volumes:
      - tapelink-data:/data
volumes:
  tapelink-data:
```

## Managing users in a container

```bash
docker exec -it tapelink-api ./tapelib users add alice --role admin
docker exec tapelink-api ./tapelib users list
```

The first admin is created automatically. With no `ADMIN_PASSWORD`, read the generated password from `docker logs tapelink-api`.

## Health check

`GET /api/health` returns `{"status":"ok"}`. Example:

```bash
docker run ... --health-cmd "python -c \"import urllib.request as u; u.urlopen('http://localhost:8000/api/health')\"" \
  --health-interval 30s tapelink-api
```

## Notes

- Run a single replica. Status caching, the operation log and the power lock live in process memory.
- The API serves plain HTTP. Put it behind a TLS-terminating reverse proxy.
- Persist `/data`, or users are recreated on each new container.
