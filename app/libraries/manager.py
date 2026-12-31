"""LibraryManager: the configured libraries, by key. Connectors are built on first use."""
from __future__ import annotations

import logging
import threading
from typing import Callable, Optional

from .connector import LibraryConnector
from .definitions import LibraryDefinition, load_definitions
from .errors import ConfigurationError, TapeLinkError, UnknownLibraryError
from .registry import get_module

log = logging.getLogger("tapelib")


class LibraryManager:
    def __init__(self, definitions: dict[str, LibraryDefinition]):
        self.definitions = dict(definitions)
        self._connectors: dict[str, LibraryConnector] = {}
        self._lock = threading.Lock()

    @classmethod
    def from_config(cls) -> "LibraryManager":
        return cls(load_definitions())

    @classmethod
    def with_connectors(cls, connectors: list[LibraryConnector]) -> "LibraryManager":
        """Manager over ready-made connectors (tests, embedding)."""
        m = cls({c.key: LibraryDefinition(c.key, c.type, c.name) for c in connectors})
        m._connectors = {c.key: c for c in connectors}
        return m

    def keys(self) -> list[str]:
        return sorted(self.definitions)

    def definition(self, key: str) -> LibraryDefinition:
        try:
            return self.definitions[key]
        except KeyError:
            raise UnknownLibraryError(
                f"Unknown library '{key}'. Configured: {', '.join(self.keys()) or 'none'}"
            ) from None

    def get(self, key: str) -> LibraryConnector:
        definition = self.definition(key)
        with self._lock:
            connector = self._connectors.get(key)
            if connector is None:
                connector = get_module(definition.type).connector_factory(definition)
                connector.start()
                self._connectors[key] = connector
            return connector

    def default_key(self) -> Optional[str]:
        """The only configured library, or None when there are several."""
        return self.keys()[0] if len(self.definitions) == 1 else None

    def start(self) -> None:
        for key in self.keys():
            try:
                self.get(key)
            except TapeLinkError as e:     # one broken library must not stop the others
                log.error("Library '%s' is not available: %s", key, e)

    def stop(self) -> None:
        with self._lock:
            for connector in self._connectors.values():
                try:
                    connector.stop()
                except Exception:
                    log.exception("Error stopping library '%s'", connector.key)
            self._connectors.clear()
