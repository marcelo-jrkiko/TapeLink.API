"""Per-user access: which libraries a user may use and which tapes they may see in each.

Stored on the user as `access`: {library key or "*": [tape barcode pattern, ...]}.
- A library that is not listed (and no "*" entry) is not accessible.
- Patterns use shell wildcards (`*`, `?`, `[abc]`), case sensitive: "ABC*", "KRS00?L5", "*".
- Admins can use every library and see every tape.
- Users stored before this field existed keep full access (`LEGACY_ACCESS`).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from typing import Iterable, Mapping, Optional

from .libraries.definitions import valid_key

LEGACY_ACCESS: dict[str, list[str]] = {"*": ["*"]}
_PATTERN = re.compile(r"^[A-Za-z0-9._\-*?\[\]]+$")


class AccessSpecError(ValueError):
    pass


def validate_access(access: Mapping[str, Iterable[str]]) -> dict[str, list[str]]:
    clean: dict[str, list[str]] = {}
    for key, patterns in access.items():
        if key != "*" and not valid_key(key):
            raise AccessSpecError(f"Invalid library key '{key}'")
        pats = list(dict.fromkeys(patterns))
        if not pats:
            raise AccessSpecError(f"Library '{key}': no tape patterns (use '*' for all tapes)")
        for p in pats:
            if not _PATTERN.match(p):
                raise AccessSpecError(f"Invalid tape pattern '{p}'")
        clean[key] = pats
    return clean


def parse_access_spec(spec: str) -> tuple[str, list[str]]:
    """'main' -> ('main', ['*']);  'main=ABC*,XYZ001L5' -> ('main', ['ABC*', 'XYZ001L5']);  '*' -> ('*', ['*'])"""
    key, sep, tapes = spec.strip().partition("=")
    patterns = [p.strip() for p in tapes.split(",") if p.strip()] if sep else ["*"]
    if sep and not patterns:
        raise AccessSpecError(f"'{spec}': no tape patterns after '='")
    validate_access({key.strip(): patterns})
    return key.strip(), patterns


def parse_access_specs(specs: Iterable[str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for spec in specs:
        key, patterns = parse_access_spec(spec)
        out[key] = list(dict.fromkeys([*out.get(key, []), *patterns]))
    return out


@dataclass(frozen=True)
class Access:
    admin: bool = False
    rules: Mapping[str, list[str]] = field(default_factory=dict)

    @classmethod
    def for_user(cls, user: Mapping) -> "Access":
        raw = user.get("access")
        return cls(admin=user.get("role") == "admin", rules=LEGACY_ACCESS if raw is None else raw)

    @classmethod
    def from_identity(cls, identity: Mapping) -> "Access":
        """Rebuild from the dict returned by auth.current_user."""
        return cls(admin=identity["role"] == "admin", rules=identity["access"]["libraries"])

    def patterns(self, library: str) -> Optional[list[str]]:
        """Tape patterns for a library, or None when the library is not accessible."""
        if self.admin:
            return ["*"]
        return self.rules.get(library, self.rules.get("*"))

    def can_use_library(self, library: str) -> bool:
        return self.patterns(library) is not None

    def sees_all_tapes(self, library: str) -> bool:
        pats = self.patterns(library)
        return pats is not None and "*" in pats

    def allows_tape(self, library: str, barcode: Optional[str]) -> bool:
        pats = self.patterns(library)
        if pats is None:
            return False
        if "*" in pats:
            return True
        return barcode is not None and any(fnmatchcase(barcode, p) for p in pats)

    def libraries(self, keys: Iterable[str]) -> list[str]:
        return [k for k in keys if self.can_use_library(k)]

    # ---- filtering of connector output ----
    def filter_tapes(self, library: str, tapes: list) -> list:
        if self.sees_all_tapes(library):
            return tapes
        return [t for t in tapes if self.allows_tape(library, t.get("barcode"))]

    def filter_inventory(self, library: str, inv: dict) -> dict:
        """Hide tapes the user may not see. Positions stay visible (`full`), the tape is replaced by a
        placeholder. Operations and position changes that mention a hidden tape are dropped."""
        if self.sees_all_tapes(library):
            return inv

        def mask(tape):
            if tape is None or self.allows_tape(library, tape.get("barcode")):
                return tape
            return {"barcode": None, "generation": None, "cleaning": False, "restricted": True}

        def elements(items):
            return [{**i, "tape": mask(i.get("tape"))} for i in items]

        def visible(barcodes):
            return all(self.allows_tape(library, b) for b in barcodes)

        out = dict(inv)
        for k in ("drives", "slots", "mailslots"):
            if k in out:
                out[k] = elements(out[k])
        out["operations"] = [o for o in inv.get("operations", []) if visible(o.get("barcodes", []))]
        out["position_changes"] = [c for c in inv.get("position_changes", []) if visible([c["barcode"]])]
        return out

    def describe(self) -> dict:
        return {"admin": self.admin, "libraries": {"*": ["*"]} if self.admin else dict(self.rules)}
