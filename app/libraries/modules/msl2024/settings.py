"""Settings of the MSL2024 RMI (web management interface).

Two sources:
- `Msl2024Settings.from_mapping(...)`: the `management` object of a library in libraries.json.
- `Msl2024Settings.load_legacy(...)`: the single-library `MSL_*` config file (default /etc/msl2024.conf)
  and environment variables, read on every call.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Optional

from dotenv import load_dotenv

from ...errors import ConfigurationError, UnsupportedDriveError

DEFAULT_CONFIG_FILE = "/etc/msl2024.conf"
APP_ROOT = Path(__file__).resolve().parents[4]
# Only drive 1 -> PWR_ON_0 was captured from the firmware. Other drives are not guessed.
DEFAULT_DRIVE_FIELDS = {1: "PWR_ON_0"}

log = logging.getLogger("tapelib.power")
_TRUE = ("1", "true", "yes", "on")


def parse_config_text(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(("#", ";", "[")) or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def parse_drive_fields(text: str) -> dict[int, str]:
    """'1=PWR_ON_0,2=PWR_ON_1' -> {1: 'PWR_ON_0', 2: 'PWR_ON_1'}"""
    out: dict[int, str] = {}
    for part in text.split(","):
        num, sep, name = part.partition("=")
        if not sep or not num.strip().isdigit() or not name.strip():
            raise ConfigurationError(f"Invalid drive field entry '{part.strip()}' (expected N=FIELD)")
        out[int(num)] = name.strip()
    return out


def _bool(value: Any) -> bool:
    return value if isinstance(value, bool) else str(value).strip().lower() in _TRUE


@dataclass(frozen=True)
class Msl2024Settings:
    host: str
    password: str = field(repr=False)
    port: int = 80
    protocol: str = "http"
    user_level: str = "3"
    username: str = ""            # kept for compatibility; never sent (the login form has no user field)
    timeout: float = 15.0
    verify_ssl: bool = False
    poll_interval: float = 2.0
    poll_timeout: float = 30.0
    log_file: str = ""
    status_page: str = "/left.ssi"
    drive_fields: Mapping[int, str] = field(default_factory=lambda: dict(DEFAULT_DRIVE_FIELDS))

    @property
    def base_url(self) -> str:
        return f"{self.protocol}://{self.host}:{self.port}"

    def field_for(self, drive: int) -> str:
        try:
            return self.drive_fields[drive]
        except KeyError:
            raise UnsupportedDriveError(
                f"Drive {drive} has no known RMI field mapping (only {sorted(self.drive_fields)} documented)"
            ) from None

    def public(self) -> dict:
        """Settings without the password, for `describe()` / CLI `info`."""
        return {
            "url": self.base_url, "protocol": self.protocol, "verify_ssl": self.verify_ssl,
            "timeout": self.timeout, "poll_interval": self.poll_interval, "poll_timeout": self.poll_timeout,
            "drive_fields": {str(k): v for k, v in self.drive_fields.items()}, "log_file": self.log_file or None,
        }

    # ---- sources ----
    @classmethod
    def from_mapping(cls, v: Mapping[str, Any]) -> "Msl2024Settings":
        """Build from the `management` object of a library definition."""
        host = str(v.get("host") or "").strip()
        if not host:
            raise ConfigurationError("management.host is not set")
        password = str(v.get("password") or "")
        if not password or password == "CHANGE_ME":
            raise ConfigurationError("management.password is not set")
        protocol = str(v.get("protocol", "http")).lower()
        if protocol not in ("http", "https"):
            raise ConfigurationError("management.protocol must be http or https")
        fields = v.get("drive_fields")
        if isinstance(fields, str):
            fields = parse_drive_fields(fields)
        elif isinstance(fields, Mapping):
            try:
                fields = {int(k): str(name) for k, name in fields.items()}
            except ValueError as e:
                raise ConfigurationError(f"Invalid management.drive_fields: {e}") from e
        else:
            fields = dict(DEFAULT_DRIVE_FIELDS)
        try:
            return cls(
                host=host,
                password=password,
                port=int(v.get("port", 443 if protocol == "https" else 80)),
                protocol=protocol,
                user_level=str(v.get("user_level", "3")),
                username=str(v.get("username", "")),
                timeout=float(v.get("timeout", 15)),
                verify_ssl=_bool(v.get("verify_ssl", False)),
                poll_interval=float(v.get("poll_interval", 2)),
                poll_timeout=float(v.get("poll_timeout", 30)),
                log_file=str(v.get("log_file", "")),
                status_page=str(v.get("status_page") or "/left.ssi"),
                drive_fields=fields,
            )
        except ValueError as e:
            raise ConfigurationError(f"Invalid numeric management setting: {e}") from e

    @classmethod
    def load_legacy(cls, config_file: Optional[str] = None, env: Optional[Mapping[str, str]] = None) -> "Msl2024Settings":
        """Read the MSL_* config file (if it exists) and apply MSL_* environment overrides."""
        load_dotenv(APP_ROOT / ".env", override=False)
        env = os.environ if env is None else env
        path = config_file or env.get("MSL_CONFIG") or DEFAULT_CONFIG_FILE
        values: dict[str, str] = {}
        try:
            values = parse_config_text(Path(path).read_text(encoding="utf-8"))
        except FileNotFoundError:
            pass
        except OSError as e:
            raise ConfigurationError(f"Cannot read {path}: {e}") from e
        overrides = sorted(k for k, v in env.items() if k.startswith("MSL_") and v != "")
        values.update({k: env[k] for k in overrides})
        log.debug("Settings: config file %s (%s), env overrides: %s", path,
                  "read" if values.keys() - set(overrides) else "missing or empty", ", ".join(overrides) or "none")
        return cls.from_legacy_values(values)

    @classmethod
    def from_legacy_values(cls, v: Mapping[str, str]) -> "Msl2024Settings":
        if not v.get("MSL_HOST", "").strip():
            raise ConfigurationError("MSL_HOST is not set (config file /etc/msl2024.conf or environment)")
        if not v.get("MSL_PASSWORD") or v["MSL_PASSWORD"] == "CHANGE_ME":
            raise ConfigurationError("MSL_PASSWORD is not set")
        mapped = {
            "host": v["MSL_HOST"], "password": v["MSL_PASSWORD"], "protocol": v.get("MSL_PROTOCOL", "http"),
            "user_level": v.get("MSL_USER_LEVEL", "3"), "username": v.get("MSL_USERNAME", ""),
            "timeout": v.get("MSL_TIMEOUT", "15"), "verify_ssl": v.get("MSL_VERIFY_SSL", "false"),
            "poll_interval": v.get("MSL_POLL_INTERVAL", "2"), "poll_timeout": v.get("MSL_POLL_TIMEOUT", "30"),
            "log_file": v.get("MSL_LOG_FILE", ""), "status_page": v.get("MSL_STATUS_PAGE", "/left.ssi"),
        }
        if v.get("MSL_PORT"):
            mapped["port"] = v["MSL_PORT"]
        if v.get("MSL_DRIVE_FIELDS", "").strip():
            mapped["drive_fields"] = v["MSL_DRIVE_FIELDS"]
        try:
            return cls.from_mapping(mapped)
        except ConfigurationError as e:
            raise ConfigurationError(str(e).replace("management.", "MSL_")) from e
