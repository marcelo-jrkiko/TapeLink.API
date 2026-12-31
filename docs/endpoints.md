# Endpoint reference

Base URL: `http://<host>:8000`. All bodies are JSON. Interactive OpenAPI docs are served by FastAPI at `/docs` (Swagger UI), `/redoc` and `/openapi.json`.

## Authentication

Every endpoint except `GET /api/health` and `POST /api/auth/login` requires a bearer token:

```
Authorization: Bearer <access_token>
```

Missing, malformed, expired or revoked tokens (the user was deleted) return `401` with `WWW-Authenticate: Bearer`.

Roles: `admin` and `user`. Both can read everything. Only `admin` can change drive power.

## Summary

| Method | Path | Role | Description |
|---|---|---|---|
| GET | `/api/health` | none | Liveness check |
| POST | `/api/auth/login` | none | Exchange credentials for a token |
| GET | `/api/auth/me` | any | Current user |
| GET | `/api/library` | any | Drives, slots, mailslots, recent operations |
| GET | `/api/library/status` | any | System Status page of the library RMI |
| GET | `/api/tapes` | any | All tapes with their location |
| GET | `/api/tapes/{barcode}` | any | One tape |
| GET | `/api/drives/{drive}/power` | any | Drive power state |
| POST | `/api/drives/{drive}/power` | admin | Power a drive on or off |

## Errors

FastAPI error shape: `{"detail": <string or object>}`.

| Status | Meaning |
|---|---|
| 401 | Missing/invalid token, or wrong login credentials |
| 403 | Role not allowed (power change by a non-admin) |
| 404 | Tape not found, or drive number without a known RMI mapping |
| 409 | Drive is in use, power off refused. `detail` is `{"message": str, "details": [str]}` |
| 422 | Invalid request body or path parameter |
| 502 | Changer or library RMI failed (mtx error, RMI login failure, timeout, unexpected page, power verification failed) |
| 503 | RMI settings missing or invalid (`MSL_HOST`, `MSL_PASSWORD`, ...) |

RMI login failures return `502`, not `401`, so the web client does not log the user out.

---

## `GET /api/health`

Response `200`:

```json
{"status": "ok"}
```

## `POST /api/auth/login`

Request:

```json
{"username": "admin", "password": "secret"}
```

Response `200`:

```json
{"access_token": "<jwt>", "token_type": "bearer", "expires_in": 3600}
```

`expires_in` is in seconds (`TOKEN_TTL_MINUTES` x 60). The token is an HS256 JWT with claims `sub`, `role`, `exp`. Wrong credentials return `401`.

```bash
TOKEN=$(curl -s localhost:8000/api/auth/login -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"secret"}' | jq -r .access_token)
```

## `GET /api/auth/me`

Response `200`:

```json
{"username": "admin", "role": "admin"}
```

## `GET /api/library`

Full state of the changer.

Query parameters:

| Name | Type | Default | Description |
|---|---|---|---|
| `refresh` | bool | `false` | Bypass the status cache (`STATUS_CACHE_SECONDS`) and query the changer now |

Response `200`:

```json
{
  "device": "/dev/sg3",
  "mock": false,
  "updated_at": "2025-01-01T12:00:00Z",
  "drives": [
    {
      "index": 0,
      "full": true,
      "source_slot": 5,
      "activity": null,
      "tape": {"barcode": "ABC001L5", "generation": "LTO-5", "cleaning": false}
    }
  ],
  "slots": [
    {"index": 1, "mailslot": false, "full": false, "tape": null},
    {"index": 2, "mailslot": false, "full": true,
     "tape": {"barcode": "ABC002L5", "generation": "LTO-5", "cleaning": false}}
  ],
  "mailslots": [],
  "operations": [
    {"at": "2025-01-01T11:58:00Z", "operation": "move_to_drive",
     "message": "Loaded ABC001L5 from slot 5 into drive 0"}
  ],
  "busy": false,
  "position_changes": []
}
```

Field notes:

- `drives[].index` is 0-based here. The power endpoints use 1-based drive numbers (`drive = index + 1`).
- `drives[].activity` is `"idle"`, `"reading"`, `"writing"` or `null`. The real device (`mtx`) always reports `null`; only the mock reports activity.
- `tape.generation` is derived from the barcode suffix `L<n>` (`LTO-<n>`), `null` when absent. `tape.cleaning` is true for barcodes starting with `CLN`. A full element without a readable label has `barcode: null`.
- `busy` is `true` when the changer was moving a tape and the response is the last known state.
- `operations` holds up to 20 entries, newest first. With a real changer they are inferred from position changes between reads. `operation` is one of `init`, `inventory`, `move_to_slot`, `move_to_drive`, `unload_drive`.
- `position_changes` lists tapes whose location changed since the previous read: `{"barcode", "from": ["slot", 3], "to": ["drive", 0]}`. A `null` side means the tape was not present.

Errors: `502` when `mtx` fails, times out, or its output cannot be parsed.

## `GET /api/library/status`

System Status as shown by the library's web interface (RMI), read live. Needs the `MSL_*` settings.

Response `200`:

```json
{
  "host": "192.172.1.172",
  "updated": "2025-01-01 12:00:00",
  "status": {"text": "Library OK", "level": "ok", "messages": []},
  "drives": [
    {"drive": 1, "text": "Drive OK", "level": "ok",
     "messages": [{"level": "warning", "text": "Cleaning requested"}]}
  ],
  "slots": {"free": 10, "total": 24},
  "mailslot": {"text": "Closed", "level": null, "messages": []},
  "library_time": {"text": "01/01/2025 12:00:00", "level": null, "messages": []},
  "other": {}
}
```

`level` is `"ok"`, `"warning"`, `"error"`, `"info"` or `null`. `other` holds rows not recognized, keyed by label. In mock mode `host` is `"mock"`.

Errors: `502` (login or page failure), `503` (settings missing).

## `GET /api/tapes`

Flat list of every tape (drive, storage slots, mailslots).

```json
[
  {"barcode": "ABC001L5", "generation": "LTO-5", "cleaning": false,
   "location": {"type": "drive", "index": 0, "source_slot": 5}},
  {"barcode": "ABC002L5", "generation": "LTO-5", "cleaning": false,
   "location": {"type": "slot", "index": 2}}
]
```

`location.type` is `drive`, `slot` or `mailslot`.

## `GET /api/tapes/{barcode}`

Returns one object as above. `404` `{"detail": "Tape not found"}` if no tape has that barcode.

## `GET /api/drives/{drive}/power`

`drive` is the 1-based drive number. Only drive `1` is mapped (`PWR_ON_0`); other numbers return `404`.

Response `200`:

```json
{
  "library": "MSL2024",
  "host": "192.172.1.172",
  "drive": 1,
  "configured_power": true,
  "actual_power": "unknown",
  "requested": null,
  "changed": false,
  "forced": false,
  "warnings": [],
  "status": "success"
}
```

- `configured_power`: the setting stored in the library.
- `actual_power`: `"on"` or `"off"` only when confirmed by the library, otherwise `"unknown"`.
- `requested`: `"on"`, `"off"`, or `null` for a status read.
- `changed`: false when the drive was already in the requested state.
- `warnings`: checks that could not run (for example `fuser not available`) and forced-power-off notices.

## `POST /api/drives/{drive}/power`

Admin only. Request:

```json
{"state": "off", "force": false}
```

| Field | Type | Description |
|---|---|---|
| `state` | `"on"` or `"off"` | Required |
| `force` | bool, default `false` | Skip the in-use checks. Valid only with `"off"` |

Response `200`: same object as the status endpoint, with `requested` set and `changed` true when the setting was modified. The service submits the change and then polls the library (`MSL_POLL_INTERVAL`, `MSL_POLL_TIMEOUT`) until the new setting is confirmed.

Before a power off, these checks run. If any reports the drive in use, the request fails with `409`:

1. Linux: `fuser` on the detected `/dev/st*`, `/dev/nst*` and `/dev/sg*` devices (open files).
2. Library: the cached library status reports the drive `reading` or `writing`.

`409` body:

```json
{"detail": {"message": "Drive is in use; refusing to power off (use force to override)",
            "details": ["/dev/nst0 is open: root 1234 f.... tar"]}}
```

Other errors: `403` (not admin), `422` (`force` with `"on"`, or invalid body), `404` (unmapped drive), `502` (the setting was not applied or the RMI failed), `503` (RMI settings missing).

Power operations are serialized: one at a time per process.

```bash
curl -X POST localhost:8000/api/drives/1/power \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"state":"off"}'
```
