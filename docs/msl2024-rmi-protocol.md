> Design and protocol notes for the RMI client of the `msl2024` module (`app/libraries/modules/msl2024/`). The module itself is described in [modules/msl2024.md](modules/msl2024.md). This document predates the multi-library architecture and still describes the original standalone CLI.

# Project: HPE MSL2024 Linux Drive Power Controller

## 1. Objective

Develop a lightweight Python CLI utility to remotely control the power state of individual tape drives installed in an HPE StoreEver MSL2024 tape library.

The utility must run on Linux servers and communicate directly with the MSL2024 Remote Management Interface (RMI) over HTTP.

The primary goal is to power ON and OFF the LTO tape drive on demand, without rebooting or powering down the entire library.

The implementation must support authentication, session management, state verification, error handling, and protection against accidentally powering off an active tape drive.

## 2. Hardware and Firmware

Target hardware:

- Manufacturer: HPE
- Model: StoreEver MSL2024
- Library firmware: 6.40
- Drive firmware: Z6DW
- Tape drive: Single installed LTO drive (LTO-5 in the current installation)
- Management interface: RMI (Remote Management Interface)

Network configuration:

- Management IP: 192.172.1.172
- Protocol: HTTP
- Drive configuration page: `/drive_config.ssi`

The implementation should allow changing the IP address through a configuration file or command-line argument.

## 3. Reverse-Engineered RMI Endpoints

The following HTTP requests were captured directly from the MSL2024 web interface.

### 3.1 Authentication

Endpoint:

POST /RMULogin

Content-Type:

application/x-www-form-urlencoded

POST parameters:

```text
user_level=3
password=ADMIN_PASSWORD
adminpassword=
servicepassword=
login=Log in
```

The authentication process must:

1. Initialize an HTTP session by accessing `/login.ssi`.
2. Preserve cookies received from the server.
3. Submit the authentication POST request.
4. Reuse the same session for subsequent requests.
5. Verify authentication by accessing `/drive_config.ssi`.

Cookies observed during browser authentication:

- RMU_SESSIONNO
- RMU_LEVEL
- RMU_LOGIN
- naviCookie
- cockiecheck1
- cockiecheck2
- cockiecheck3

Do not hardcode cookies. Use Python `requests.Session()` to manage them automatically.

The exact authentication success conditions must be validated against the actual server response.

### 3.2 Drive Configuration

Endpoint:

POST /RMUConfigDrive

Referer:

`/drive_config.ssi`

The drive power state is controlled through the `PWR_ON_0` checkbox.

#### Power ON

POST body:

```text
rf=2&PWR_ON_0=on&submit=Submit
```

Equivalent Python:

```python
data = {
    "rf": "2",
    "PWR_ON_0": "on",
    "submit": "Submit"
}
```

#### Power OFF

POST body:

```text
rf=2&submit=Submit
```

Equivalent Python:

```python
data = {
    "rf": "2",
    "submit": "Submit"
}
```

Important:

The absence of `PWR_ON_0` represents an unchecked checkbox and therefore requests that the drive be powered OFF.

The parameter `rf=2` must remain present in both requests.

### 3.3 Drive Configuration State

GET:

`/drive_config.ssi`

Parse the HTML response and inspect:

```html
<input type="checkbox" name="PWR_ON_0" checked>
```

The presence of the `checked` attribute indicates that Power On is enabled in the configuration.

IMPORTANT:

Do not assume that this checkbox necessarily represents the actual physical drive power state.

The application must distinguish between:

- Configured power state.
- Actual drive operational state.

Investigate whether another RMI status page exposes actual drive status.

## 4. CLI Interface

Create an executable command named:

`msl2024`

The CLI must support:

### Basic operations

```bash
msl2024 status
msl2024 on
msl2024 off
```

### Explicit drive selection

Although the current installation has one drive, design the application to support future expansion:

```bash
msl2024 drive 1 on
msl2024 drive 1 off
msl2024 drive 1 status
```

The current hardware mapping is:

```text
Drive 1 -> PWR_ON_0
```

Do not assume the parameter naming for additional drives. Discover and document the mapping before implementing multi-drive support.

### Connection diagnostics

```bash
msl2024 test-connection
msl2024 info
```

### Optional automation support

```bash
msl2024 --json status
```

JSON output should be suitable for integration with shell scripts, monitoring systems, and backup automation.

Example:

```json
{
  "library": "MSL2024",
  "host": "192.172.1.172",
  "drive": 1,
  "configured_power": true,
  "actual_power": "unknown",
  "status": "success"
}
```

Never report an unknown actual power state as confirmed ON or OFF.

## 5. Configuration

Store configuration in:

`/etc/msl2024.conf`

Example:

```ini
MSL_HOST=192.172.1.172
MSL_PORT=80
MSL_PROTOCOL=http
MSL_USER_LEVEL=3
MSL_USERNAME=admin
MSL_PASSWORD=CHANGE_ME
MSL_TIMEOUT=15
MSL_VERIFY_SSL=false
```

Requirements:

- Configuration must support environment-variable overrides.
- Password must never appear in application logs.
- Configuration file permissions must be restricted to root or the designated service account.
- Never store session cookies persistently.
- Support self-signed certificates if HTTPS is available.

The current captured login form uses a password field rather than a username field. Do not submit `MSL_USERNAME` unless the actual firmware authentication form requires it.

## 6. Safety Mechanisms

Powering off a tape drive while it is in use can cause data loss or backup failures.

Implement safety checks before executing OFF.

### 6.1 Linux SCSI checks

Use Linux utilities such as:

```bash
lsscsi -g
```

And inspect:

```bash
/sys/class/scsi_tape/
/sys/class/scsi_generic/
/sys/class/scsi_device/
```

Identify the installed tape device, for example:

```text
/dev/st0
/dev/nst0
/dev/sgX
```

### 6.2 Process checks

Check whether the tape device is currently open:

```bash
fuser -v /dev/st0
```

Also inspect `/dev/nst0` and the corresponding generic SCSI device.

The application should detect active processes using the tape drive.

### 6.3 SCSI operational status

Where possible, use `sg_turs` or equivalent SCSI commands to determine whether the drive is ready.

Do not treat a device disappearing from Linux after power-off as an error.

### 6.4 Force option

Provide an explicit override:

```bash
msl2024 off --force
```

The force option must bypass only the Linux usage checks, not authentication or HTTP response validation.

Display a warning before forced shutdown.

Do not issue a power-off command if the drive is known to be actively writing or reading unless the user explicitly overrides the protection.

## 7. Power Operation Workflow

### Power ON

1. Connect to the MSL2024.
2. Authenticate.
3. Retrieve current drive configuration.
4. If already configured ON, report the current state.
5. Submit `/RMUConfigDrive` with `PWR_ON_0=on`.
6. Check the HTTP response.
7. Retrieve the configuration again.
8. Verify that the checkbox is enabled.
9. Poll the actual drive operational state, if available.
10. Report the result.

### Power OFF

1. Connect to the MSL2024.
2. Authenticate.
3. Check Linux tape-device usage.
4. Check for active tape operations.
5. Retrieve current configuration.
6. Submit `/RMUConfigDrive` without `PWR_ON_0`.
7. Check the HTTP response.
8. Retrieve configuration again.
9. Verify that the checkbox is disabled.
10. Confirm actual power state where possible.

Use configurable polling intervals and timeouts.

## 8. Error Handling

Handle at least the following cases:

- Library unreachable.
- Connection timeout.
- Authentication failure.
- Expired session.
- Missing session cookie.
- HTTP 403/401.
- Unexpected HTTP redirects.
- Invalid RMI response.
- Drive configuration unavailable.
- Drive power setting not applied.
- Drive busy.
- Linux tape device not detected.
- SCSI status unavailable.
- Power operation timeout.

Automatically retry authentication once if the session expires.

Do not blindly retry a power operation if the result of the previous POST is uncertain. Retrieve the configuration first.

## 9. Logging

Provide optional logging to:

`/var/log/msl2024.log`

Log:

- Connection attempts.
- Authentication success/failure.
- Requested power operation.
- Configuration state before and after.
- Actual drive status, if available.
- Errors and timeouts.

Never log:

- Administrator password.
- Session cookies.
- Authentication POST bodies.

## 10. Implementation Requirements

Use:

- Python 3.10+
- requests
- argparse
- configparser or a simple INI parser
- HTMLParser or BeautifulSoup for HTML parsing
- subprocess for Linux SCSI/device checks

Avoid unnecessary dependencies.

The utility must:

- Be lightweight.
- Run without a graphical interface.
- Work on Debian and Ubuntu.
- Have no dependency on a browser.
- Be suitable for execution from cron and system scripts.
- Return appropriate exit codes.

Suggested exit codes:

```text
0  Success
1  General error
2  Invalid arguments
3  Authentication failure
4  Library unavailable
5  Drive busy
6  Power operation failed
7  Verification failed
```

## 11. Testing Plan

Before implementing automatic power operations, test the following:

1. Access `/login.ssi` and inspect returned cookies.
2. Authenticate using `/RMULogin`.
3. Confirm that `/drive_config.ssi` is accessible.
4. Parse the `PWR_ON_0` checkbox.
5. Submit an ON request.
6. Verify the checkbox state.
7. Submit an OFF request.
8. Verify the checkbox state.
9. Determine whether the operation is immediate or requires additional actions.
10. Determine how actual drive power state is exposed by the RMI.

Do not run destructive or disruptive tests against a drive containing an active tape or executing a backup operation.

### Important validation

The captured POST requests establish the configuration mechanism, but do not yet prove that the drive physically powers on or off immediately.

The implementation must distinguish successful configuration submission from verified hardware power transitions.

## 12. Deliverables

Produce:

1. Complete Python source code.
2. Executable `msl2024` CLI.
3. Example `/etc/msl2024.conf`.
4. Installation script.
5. Uninstallation script.
6. README with usage examples.
7. System integration examples.
8. Automated tests using mocked HTTP responses.
9. Documentation of the actual MSL2024 firmware 6.40 behavior.

The final result should be installable with:

```bash
sudo ./install.sh
```

And usable immediately with:

```bash
msl2024 status
msl2024 on
msl2024 off
```

## 13. Development Priority

Implement in this order:

1. RMI authentication.
2. Drive configuration retrieval.
3. Drive ON/OFF operations.
4. Configuration verification.
5. Actual hardware state verification.
6. Linux SCSI safety checks.
7. CLI and JSON output.
8. Logging and installation.

Do not invent undocumented API endpoints. Use the captured requests as the source of truth and inspect the firmware responses when additional information is needed.