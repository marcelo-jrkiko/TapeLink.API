"""Registry of library modules (one per library type).

A module package calls `register_module(...)` when imported. Built-in modules are imported by
`load_builtin_modules()`. Extra modules can be loaded from any importable package listed in the
TAPELINK_MODULES environment variable (comma separated import paths).
"""
from __future__ import annotations

import importlib
import logging
import os
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable, Optional

from .errors import ConfigurationError

if TYPE_CHECKING:
    from .connector import LibraryConnector
    from .definitions import LibraryDefinition

log = logging.getLogger("tapelib")

BUILTIN_MODULES = ("app.libraries.modules.msl2024", "app.libraries.modules.mock")


@dataclass(frozen=True)
class LibraryModule:
    type: str                                                   # value of "type" in the library definition
    label: str                                                  # shown in listings
    connector_factory: Callable[["LibraryDefinition"], "LibraryConnector"]
    description: str = ""


_MODULES: dict[str, LibraryModule] = {}
_loaded = False


def register_module(module: LibraryModule) -> LibraryModule:
    _MODULES[module.type.lower()] = module
    return module


def load_builtin_modules(extra: Optional[str] = None) -> None:
    global _loaded
    if _loaded:
        return
    names = list(BUILTIN_MODULES)
    names += [n.strip() for n in (extra if extra is not None else os.getenv("TAPELINK_MODULES", "")).split(",") if n.strip()]
    for name in names:
        try:
            importlib.import_module(name)
        except ImportError as e:
            raise ConfigurationError(f"Cannot import library module '{name}': {e}") from e
    _loaded = True


def get_module(type_: str) -> LibraryModule:
    load_builtin_modules()
    try:
        return _MODULES[(type_ or "").strip().lower()]
    except KeyError:
        raise ConfigurationError(
            f"Unknown library type '{type_}'. Available: {', '.join(available_modules()) or 'none'}"
        ) from None


def available_modules() -> list[str]:
    load_builtin_modules()
    return sorted(_MODULES)
