"""Settings from /etc/msl2024.conf (KEY=VALUE lines), overridden by environment variables."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Optional

from dotenv import load_dotenv

from .errors import ConfigurationError, UnsupportedDriveError

DEFAULT_CONFIG_FILE = "/etc/msl2024.conf"
APP_ROOT = Path(__file__).resolve().parent.parent.parent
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


@dataclass(frozen=True)
class RmiSettings:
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

    @classmethod
    def load(cls, config_file: Optional[str] = None, env: Optional[Mapping[str, str]] = None) -> "RmiSettings":
        """Read the config file (if it exists) and apply environment overrides."""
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
        return cls.from_values(values)

    @classmethod
    def from_values(cls, v: Mapping[str, str]) -> "RmiSettings":
        host = v.get("MSL_HOST", "").strip()
        if not host:
            raise ConfigurationError("MSL_HOST is not set (config file /etc/msl2024.conf or environment)")
        password = v.get("MSL_PASSWORD", "")
        if not password or password == "CHANGE_ME":
            raise ConfigurationError("MSL_PASSWORD is not set")
        protocol = v.get("MSL_PROTOCOL", "http").lower()
        if protocol not in ("http", "https"):
            raise ConfigurationError("MSL_PROTOCOL must be http or https")
        try:
            return cls(
                host=host,
                password=password,
                port=int(v.get("MSL_PORT", "443" if protocol == "https" else "80")),
                protocol=protocol,
                user_level=v.get("MSL_USER_LEVEL", "3"),
                username=v.get("MSL_USERNAME", ""),
                timeout=float(v.get("MSL_TIMEOUT", "15")),
                verify_ssl=v.get("MSL_VERIFY_SSL", "false").lower() in _TRUE,
                poll_interval=float(v.get("MSL_POLL_INTERVAL", "2")),
                poll_timeout=float(v.get("MSL_POLL_TIMEOUT", "30")),
                log_file=v.get("MSL_LOG_FILE", ""),
                status_page=v.get("MSL_STATUS_PAGE", "/left.ssi"),
            )
        except ValueError as e:
            raise ConfigurationError(f"Invalid numeric MSL_* setting: {e}") from e
