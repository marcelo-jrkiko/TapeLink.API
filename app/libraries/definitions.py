"""Library definitions: which libraries exist, their key, type and options.

Source, in order:
1. The JSON file named by LIBRARIES_FILE (default `libraries.json`), if it exists.
2. Otherwise a single library with key `default`, built from the legacy single-library variables
   (MOCK_LIBRARY, CHANGER_DEVICE, MSL_*), so existing deployments keep working.

Any string value of the form `env:NAME` is replaced by the environment variable NAME. Use it for
passwords, so the file can be shared without secrets.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional

from .errors import ConfigurationError

KEY_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")
LEGACY_KEY = "default"


@dataclass(frozen=True)
class LibraryDefinition:
    key: str
    type: str
    name: str = ""
    options: Mapping[str, Any] = field(default_factory=dict, repr=False)   # may contain secrets


def valid_key(key: str) -> bool:
    return bool(KEY_PATTERN.match(key or ""))


def parse_definitions(data: Any, env: Optional[Mapping[str, str]] = None) -> dict[str, LibraryDefinition]:
    env = os.environ if env is None else env
    if not isinstance(data, dict) or not isinstance(data.get("libraries"), dict):
        raise ConfigurationError('The libraries file must be an object with a "libraries" object')
    out: dict[str, LibraryDefinition] = {}
    for key, raw in data["libraries"].items():
        if not valid_key(key):
            raise ConfigurationError(
                f"Invalid library key '{key}': use lowercase letters, digits, '-' and '_' (max 63 characters)"
            )
        if not isinstance(raw, dict) or not isinstance(raw.get("type"), str) or not raw["type"].strip():
            raise ConfigurationError(f"Library '{key}' needs a \"type\"")
        options = {k: v for k, v in raw.items() if k not in ("type", "name")}
        out[key] = LibraryDefinition(
            key=key, type=raw["type"].strip().lower(), name=str(raw.get("name") or key),
            options=resolve_env_lazy(options, env),
        )
    if not out:
        raise ConfigurationError("The libraries file defines no libraries")
    return out


class _Deferred(str):
    """Marks an `env:` reference that could not be resolved yet; resolved when the library is built."""


def resolve_env_lazy(options: dict, env: Mapping[str, str]) -> dict:
    """Resolve env references now when possible. A missing variable only fails the library that uses it."""
    def walk(v):
        if isinstance(v, str) and v.startswith("env:"):
            name = v[4:].strip()
            return env[name] if env.get(name) else _Deferred(v)
        if isinstance(v, dict):
            return {k: walk(x) for k, x in v.items()}
        if isinstance(v, list):
            return [walk(x) for x in v]
        return v
    return walk(options)


def check_resolved(options: Mapping[str, Any], key: str) -> None:
    """Raise if an option still holds an unresolved env reference (used by modules when building)."""
    def walk(v, path):
        if isinstance(v, _Deferred):
            raise ConfigurationError(f"Library '{key}': {path} refers to an unset environment variable ({v})")
        if isinstance(v, dict):
            for k, x in v.items():
                walk(x, f"{path}.{k}" if path else k)
        elif isinstance(v, list):
            for i, x in enumerate(v):
                walk(x, f"{path}[{i}]")
    walk(options, "")


def load_definitions(path: Optional[str] = None, env: Optional[Mapping[str, str]] = None) -> dict[str, LibraryDefinition]:
    env = os.environ if env is None else env
    from .. import config
    path = path or env.get("LIBRARIES_FILE") or config.LIBRARIES_FILE
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return legacy_definitions()
    except (OSError, ValueError) as e:
        raise ConfigurationError(f"Cannot read libraries file {path}: {e}") from e
    return parse_definitions(data, env)


def legacy_definitions() -> dict[str, LibraryDefinition]:
    """One library from the pre multi-library variables: a simulated one when MOCK_LIBRARY says so,
    otherwise an MSL2024."""
    from .. import config
    if config.MOCK_LIBRARY:
        return {LEGACY_KEY: LibraryDefinition(
            key=LEGACY_KEY, type="mock", name="Default library",
            options={"interval_seconds": config.MOCK_INTERVAL_SECONDS},
        )}
    return {LEGACY_KEY: LibraryDefinition(
        key=LEGACY_KEY, type="msl2024", name="Default library",
        options={
            "changer_device": config.CHANGER_DEVICE,
            "mtx_timeout": config.MTX_TIMEOUT,
            "status_cache_seconds": config.STATUS_CACHE_SECONDS,
            "management": {"source": "legacy"},
        },
    )}
