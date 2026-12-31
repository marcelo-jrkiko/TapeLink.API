# Endpoint reference

Base URL: `http://<host>:8000`. All bodies are JSON. Interactive OpenAPI docs are served by FastAPI at `/docs` (Swagger UI), `/redoc` and `/openapi.json`.

Every library endpoint lives under `/api/libraries/{key}/...`. `{key}` is the library key from `libraries.json` (see [configuration.md](configuration.md)). There is no unkeyed library endpoint.

## Authentication

Every endpoint except `GET /api/health` and `POST /api/auth/login` needs credentials. Two kinds are accepted:

| Credential | How to send | Source |
|---|---|---|
| JWT session token | `Authorization: Bearer <jwt>` | `POST /api/auth/login`, expires after `TOKEN_TTL_MINUTES` |
| API token (`tl_...`) | `Authorization: Bearer tl_...` or `X-API-Key: tl_...` | `POST /api/auth/tokens` or `tapelib users token create` |

An API token acts as its user, with the same role and access rules, until it expires or is revoked. API tokens cannot create, list or revoke tokens. Those endpoints need a login session. More in [users-and-access.md](users-and-access.md).

Missing, malformed, expired or revoked credentials, and tokens of deleted users, return `401` with `WWW-Authenticate: Bearer`.

Roles: `admin` and `user`. Admins can use every library and tape. A `user` can use the libraries and tapes granted by their access rules. Only `admin` can change drive power.

## Summary

| Method | Path | Who | Description |
|---|---|---|---|
| GET | `/api/health` | none | Liveness check |
| POST | `/api/auth/login` | none | Exchange credentials for a JWT |
| GET | `/api/auth/me` | any | Current user and access rules |
| GET | `/api/auth/tokens` | login session | Your API tokens |
| POST | `/api/auth/tokens` | login session | Create an API token |
| DELETE | `/api/auth/tokens/{token_id}` | login session | Revoke an API token |
| GET | `/api/libraries` | any | Libraries you may use |
| GET | `/api/libraries/{key}` | library access | One library |
| GET | `/api/libraries/{key}/inventory` | library access | Drives, slots, mailslots, recent operations |
| GET | `/api/libraries/{key}/status` | library access | System status of the library's management interface |
| GET | `/api/libraries/{key}/tapes` | library access | Tapes you may see, with their location |
| GET | `/api/libraries/{key}/tapes/{barcode}` | library access | One tape |
| GET | `/api/libraries/{key}/drives/{drive}/power` | library access | Drive power state |
| POST | `/api/libraries/{key}/drives/{drive}/power` | admin | Power a drive on or off |

Which of the `{key}` endpoints a library answers depends on its `capabilities` (`inventory`, `system_status`, `drive_power`). The others return `501`.

## Errors

FastAPI error shape: `{"detail": <string or object>}`.

| Status | Meaning |
|---|---|
| 401 | Missing or invalid credentials, or wrong login |
| 403 | Role not allowed (power change by a non-admin), no access to the library, or token management with an API token |
| 404 | Unknown library key, tape not found (or not visible to you), or drive number without a known mapping |
| 409 | Drive is in use, power off refused. `detail` is `{"message": str, "details": [str]}` |
| 422 | Invalid request body or path parameter |
| 501 | The library's module does not implement this operation |
| 502 | Changer or management interface failed (mtx error, login failure, timeout, unexpected page, power verification failed) |
| 503 | The library's settings are missing or invalid |

Management interface login failures return `502`, not `401`, so the web client does not log the user out.

---

## `GET /api/health`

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

```json
{
  "username": "alice",
  "role": "user",
  "access": {"admin": false, "libraries": {"main": ["ABC*", "KRS001L5"]}},
  "auth_method": "jwt",
  "token_id": null
}
```

`auth_method` is `jwt` or `api_token`. For an API token, `token_id` is its id. `access.libraries` maps library keys (or `*`) to tape barcode patterns. Admins show `{"admin": true, "libraries": {"*": ["*"]}}`.

## `GET /api/auth/tokens`

Login session only. Lists your API tokens. The secret is never returned.

```json
[{"id": "9f2c41ab", "name": "backup-job", "created_at": "2025-01-01T12:00:00+00:00", "expires_at": null}]
```

## `POST /api/auth/tokens`

Login session only. Creates an API token for your own user.

```json
{"name": "backup-job", "expires_days": 90}
```

| Field | Type | Description |
|---|---|---|
| `name` | string, max 64 | Optional label |
| `expires_days` | number, greater than 0, up to 3650 | Optional. Omit for a token that does not expire |

Response `201`:

```json
{"id": "9f2c41ab", "name": "backup-job", "created_at": "...", "expires_at": "...", "token": "tl_9f2c41ab_<secret>"}
```

`token` appears only in this response. Only a hash is stored.

```bash
curl -s -X POST localhost:8000/api/auth/tokens -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"name":"backup-job"}'
curl -s localhost:8000/api/libraries -H "X-API-Key: tl_9f2c41ab_..."
```

## `DELETE /api/auth/tokens/{token_id}`

Login session only. Revokes one of your tokens. `204` on success, `404` if it does not exist.

## `GET /api/libraries`

Libraries you may use. Libraries you cannot use are not listed.

```json
[
  {"key": "main", "name": "Main MSL2024", "type": "msl2024", "model": "HPE StoreEver MSL2024",
   "mock": false, "capabilities": ["drive_power", "inventory", "system_status"], "available": true},
  {"key": "old", "name": "Old library", "type": "msl2024", "available": false,
   "error": "management.password is not set"}
]
```

`available: false` means the library's settings are invalid. Its endpoints return `503`.

## `GET /api/libraries/{key}`

The same object, without `available`, plus `allowed_tapes`: the tape barcode patterns your access rules grant for this library (`["*"]` for all tapes).

## `GET /api/libraries/{key}/inventory`

Full state of the changer.

Query parameters:

| Name | Type | Default | Description |
|---|---|---|---|
| `refresh` | bool | `false` | Bypass the status cache and query the changer now |

Response `200`:

```json
{
  "library": "main",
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
     "message": "Loaded ABC001L5 from slot 5 into drive 0", "barcodes": ["ABC001L5"]}
  ],
  "busy": false,
  "position_changes": []
}
```

Field notes:

- `drives[].index` is 0-based here. The power endpoints use 1-based drive numbers (`drive = index + 1`).
- `drives[].activity` is `"idle"`, `"reading"`, `"writing"` or `null`. It depends on the module. The MSL2024 real changer (`mtx`) always reports `null`; the `mock` module reports activity.
- `tape.generation` is derived from the barcode suffix `L<n>` (`LTO-<n>`), `null` when absent. `tape.cleaning` is true for barcodes starting with `CLN`. A full element without a readable label has `barcode: null`.
- `busy` is `true` when the changer was moving a tape and the response is the last known state.
- `operations` holds up to 20 entries, newest first. With a real changer they are inferred from position changes between reads. `operation` is one of `init`, `inventory`, `move_to_slot`, `move_to_drive`, `unload_drive`, `drive_activity`, `drive_wait`. `barcodes` lists the tapes the entry mentions.
- `position_changes` lists tapes whose location changed since the previous read: `{"barcode", "from": ["slot", 3], "to": ["drive", 0]}`. A `null` side means the tape was not present.

Tape restrictions: if your access rules for this library do not cover every tape, a tape you may not see keeps its position (`full: true`) but is replaced by `{"barcode": null, "generation": null, "cleaning": false, "restricted": true}`. `operations` and `position_changes` entries that mention a hidden tape are removed.

Errors: `502` when `mtx` fails, times out, or its output cannot be parsed.

## `GET /api/libraries/{key}/status`

System status as shown by the library's own management interface, read live.

```json
{
  "library": "main",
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

`level` is `"ok"`, `"warning"`, `"error"`, `"info"` or `null`. `other` holds rows not recognized, keyed by label. For a simulated library `host` is `"mock"`.

Errors: `502` (login or page failure), `503` (settings missing), `501` (module without a management interface).

## `GET /api/libraries/{key}/tapes`

Flat list of the tapes you may see (drives, storage slots, mailslots).

```json
[
  {"barcode": "ABC001L5", "generation": "LTO-5", "cleaning": false,
   "location": {"type": "drive", "index": 0, "source_slot": 5}},
  {"barcode": "ABC002L5", "generation": "LTO-5", "cleaning": false,
   "location": {"type": "slot", "index": 2}}
]
```

`location.type` is `drive`, `slot` or `mailslot`. Unlabeled tapes (`barcode: null`) appear only when you can see all tapes.

## `GET /api/libraries/{key}/tapes/{barcode}`

Returns one object as above. `404` `{"detail": "Tape not found"}` if no tape has that barcode, or if your access rules do not cover it.

## `GET /api/libraries/{key}/drives/{drive}/power`

`drive` is the 1-based drive number. The valid numbers depend on the module (MSL2024: only drive `1`; other numbers return `404`).

Response `200`:

```json
{
  "library": "main",
  "model": "MSL2024",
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

- `library` is the key, `model` the model name reported by the management interface.
- `configured_power`: the setting stored in the library.
- `actual_power`: `"on"` or `"off"` only when confirmed by the library, otherwise `"unknown"`.
- `requested`: `"on"`, `"off"`, or `null` for a status read.
- `changed`: false when the drive was already in the requested state.
- `warnings`: checks that could not run (for example `fuser not available`) and forced-power-off notices.

## `POST /api/libraries/{key}/drives/{drive}/power`

Admin only. Request:

```json
{"state": "off", "force": false}
```

| Field | Type | Description |
|---|---|---|
| `state` | `"on"` or `"off"` | Required |
| `force` | bool, default `false` | Skip the in-use checks. Valid only with `"off"` |

Response `200`: same object as the status endpoint, with `requested` set and `changed` true when the setting was modified. The service submits the change and then polls the library until the new setting is confirmed (polling interval and timeout are library settings).

Before a power off, these checks run. If any reports the drive in use, the request fails with `409`:

1. Linux: `fuser` on the library's `tape_devices` (or, when not configured, on every detected `/dev/st*`, `/dev/nst*` and `/dev/sg*`).
2. Library: the library's status reports the drive `reading` or `writing`.

`409` body:

```json
{"detail": {"message": "Drive is in use; refusing to power off (use force to override)",
            "details": ["/dev/nst0 is open: root 1234 f.... tar"]}}
```

Other errors: `403` (not admin, or no access to the library), `422` (`force` with `"on"`, or invalid body), `404` (unmapped drive), `502` (the setting was not applied or the interface failed), `503` (settings missing).

Power operations are serialized per library: one at a time, and different libraries do not block each other.

```bash
curl -X POST localhost:8000/api/libraries/main/drives/1/power \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"state":"off"}'
```

## Migrating from the unkeyed API

| Old | New |
|---|---|
| `GET /api/library` | `GET /api/libraries/{key}/inventory` |
| `GET /api/library/status` | `GET /api/libraries/{key}/status` |
| `GET /api/tapes`, `/api/tapes/{barcode}` | `GET /api/libraries/{key}/tapes`, `.../tapes/{barcode}` |
| `GET/POST /api/drives/{drive}/power` | `GET/POST /api/libraries/{key}/drives/{drive}/power` |

A deployment without `libraries.json` has one library, `default`. Power results changed: `library` is now the key, and the model name moved to `model`.
