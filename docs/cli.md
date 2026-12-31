# Command line (`tapelib`)

```bash
./tapelib [--json] [-v] COMMAND ...
```

Global options, accepted before or after the command: `--json` for machine-readable output, `-v` for debug logs on stderr (never passwords, cookies or token values). The CLI runs on the server and reads the same configuration as the API.

## Choosing the library

`power`, `drive` and `status` act on one library: pass `-l KEY` / `--library KEY`. The option may be omitted when only one library is configured. With several, the command fails with exit code 2 and lists the keys.

```bash
./tapelib libraries list                 # configured libraries
./tapelib libraries types                # library types this installation supports
./tapelib status -l main                 # System Status of the library's management interface
./tapelib power status -l main           # configured power state (drive 1)
./tapelib power on  -l main --drive 1
./tapelib power off -l main --drive 1 [--force]
./tapelib drive 1 off -l main            # shortcut
./tapelib power test-connection -l main
./tapelib power info -l main             # library settings and local tape devices
```

`--force` bypasses the Linux in-use checks and can lose data. It applies to `off` only.

Commands that need a capability the library's module does not have exit with code 2.

## Users

```bash
./tapelib users add alice --role user --access main --access 'lab=ABC*'   # prompts for the password (or --password-stdin)
./tapelib users list
./tapelib users remove alice

./tapelib users access alice                                # show rules
./tapelib users access alice --set main --set 'lab=ABC*'    # replace all rules
./tapelib users access alice --grant 'lab=XYZ*'             # add or replace one library
./tapelib users access alice --revoke lab
./tapelib users access alice --clear

./tapelib users token create alice --name backup-job --expires-days 90   # prints the token once
./tapelib users token list alice
./tapelib users token revoke alice 9f2c41ab
```

Access rule syntax: `LIBRARY`, `LIBRARY=PATTERN[,PATTERN...]` or `*`. See [users-and-access.md](users-and-access.md).

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Success |
| 1 | Error |
| 2 | Invalid arguments, unknown library, or operation not supported by the library |
| 3 | Authentication to the library's management interface failed |
| 4 | Library unavailable (unreachable, timeout, HTTP 5xx) |
| 5 | Drive in use, power off refused |
| 6 | Power operation failed |
| 7 | Verification failed (the setting was not applied) |

With `--json`, errors are printed as `{"status": "error", "error": "...", "exit_code": N}`.
