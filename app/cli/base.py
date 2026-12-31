"""Shared CLI infrastructure: context (I/O + dependencies) and the Command base class."""
from __future__ import annotations

import getpass
import json
import sys
from abc import ABC, abstractmethod
from argparse import ArgumentParser, Namespace, _SubParsersAction
from dataclasses import dataclass, field
from typing import Any, Callable, TextIO

EXIT_OK = 0


@dataclass
class CliContext:
    """Everything a command needs from the outside world, injectable for tests."""
    json_output: bool = False
    out: TextIO = field(default_factory=lambda: sys.stdout)
    err: TextIO = field(default_factory=lambda: sys.stderr)
    stdin: TextIO = field(default_factory=lambda: sys.stdin)
    prompt_password: Callable[[str], str] = getpass.getpass
    # Built lazily so user commands never need the library settings. Tests inject a manager.
    manager: Any = None

    def connector(self, key: str | None):
        """Connector for `--library KEY`. Without a key, the only configured library."""
        from ..libraries import LibraryManager
        from ..libraries.errors import InvalidArguments
        if self.manager is None:
            self.manager = LibraryManager.from_config()
        key = key or self.manager.default_key()
        if key is None:
            raise InvalidArguments(
                f"Several libraries are configured: choose one with --library KEY ({', '.join(self.manager.keys())})")
        return self.manager.get(key)

    def emit(self, data: dict, text: str | None = None) -> None:
        """Print `data` as JSON in --json mode, otherwise `text`."""
        if self.json_output:
            print(json.dumps(data, indent=2), file=self.out)
        elif text is not None:
            print(text, file=self.out)

    def warn(self, message: str) -> None:
        print(f"WARNING: {message}", file=self.err)

    def fail(self, message: str, code: int, **extra) -> int:
        if self.json_output:
            print(json.dumps({"status": "error", "error": message, "exit_code": code, **extra}, indent=2), file=self.out)
        else:
            print(f"ERROR: {message}", file=self.err)
        return code


class Command(ABC):
    """One top-level CLI command (with its own sub-commands, if any)."""
    name: str
    help: str

    @abstractmethod
    def register(self, sub: _SubParsersAction, common: ArgumentParser) -> None: ...

    @abstractmethod
    def run(self, args: Namespace, ctx: CliContext) -> int: ...
