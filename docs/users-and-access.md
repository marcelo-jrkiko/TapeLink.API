# Users, access rules and API tokens

## Users

Users are stored in `USERS_FILE` (JSON, mode `0600`) with salted SHA-256 password hashes. On startup, if the file has no users, the first admin is created from `ADMIN_USERNAME` and `ADMIN_PASSWORD` (a random password is logged once when `ADMIN_PASSWORD` is empty).

Roles:

| Role | Libraries and tapes | Drive power |
|---|---|---|
| `admin` | all | change allowed |
| `user` | what the access rules grant | read only |

```bash
./tapelib users add alice --role user --access main --access 'lab=ABC*,KRS001L5'
./tapelib users list
./tapelib users remove alice
```

`users add` on an existing user resets the password and role. Existing access rules and API tokens are kept, unless `--access` is given.

## Access rules

Each user has rules mapping a **library key** to the **tape barcode patterns** they may see in it:

```json
{"access": {"main": ["*"], "lab": ["ABC*", "KRS001L5"]}}
```

- A library without a rule is not accessible (`403`, and it is not listed by `GET /api/libraries`).
- The key `*` matches every library without its own rule: `{"*": ["*"]}` is full access.
- Patterns are shell wildcards (`*`, `?`, `[abc]`), case sensitive. Allowed characters: letters, digits, `. _ - * ? [ ]`.
- `*` as a pattern means all tapes. A tape without a readable barcode is visible only to users with `*`.
- Admins ignore the rules.
- **Existing users** stored before access rules existed have no `access` field and keep full access. **New users** start with no access, until you grant some.

What a restriction hides in the library endpoints:

| Endpoint | Behavior |
|---|---|
| `.../tapes` | only allowed tapes |
| `.../tapes/{barcode}` | `404` for a tape that is not allowed |
| `.../inventory` | positions stay visible (`full: true`), a hidden tape becomes `{"barcode": null, ..., "restricted": true}`. Operations and position changes that mention a hidden tape are removed |
| `.../status`, `.../drives/{drive}/power` | not tape specific, available with library access (power changes still need `admin`) |

Rules are enforced by the API. The CLI runs on the host and is not restricted by them.

### Managing rules

```bash
./tapelib users access alice                          # show
./tapelib users access alice --set main --set 'lab=ABC*'   # replace all rules
./tapelib users access alice --grant 'lab=XYZ*'       # add or replace the rule of one library
./tapelib users access alice --revoke lab             # remove one library
./tapelib users access alice --clear                  # no access
```

Rule syntax: `LIBRARY` (all tapes), `LIBRARY=PATTERN[,PATTERN...]`, or `*` for every library. Library keys are validated, they do not have to exist yet.

Rules are read on every request, so changes apply at once to both login sessions and API tokens.

## API tokens

An API token lets a script or service call the API as a user without the password and without refreshing a JWT. Each user can have several tokens (one per integration is a good practice), each with a name and an optional expiry.

Format: `tl_<id>_<secret>`. The `id` (8 hex characters) is not secret and identifies the token for listing and revoking. Only a SHA-256 hash of the secret is stored. The full token is shown once, at creation.

Create, list and revoke with the CLI:

```bash
./tapelib users token create alice --name backup-job --expires-days 90
./tapelib users token list alice
./tapelib users token revoke alice 9f2c41ab
```

or through the API, with a login session (see [endpoints.md](endpoints.md#post-apiauthtokens)).

Use a token in either header:

```bash
curl -H "Authorization: Bearer tl_9f2c41ab_..." http://localhost:8000/api/libraries
curl -H "X-API-Key: tl_9f2c41ab_..."            http://localhost:8000/api/libraries
```

Rules:

- A token has the role and access rules of its user, evaluated at each request. Changing the user's rules, or deleting the user, affects the token at once.
- An expired or revoked token returns `401`.
- Tokens cannot manage tokens: creating, listing and revoking over the API needs a login session (`403` otherwise). A leaked token cannot create more tokens.
- `GET /api/auth/me` reports `auth_method` (`jwt` or `api_token`) and the `token_id`.

Treat a token like a password. Give it an expiry when you can, serve the API over HTTPS, and revoke tokens that are no longer used.
