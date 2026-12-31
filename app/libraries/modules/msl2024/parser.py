"""HTML parsing of the RMI pages."""
from __future__ import annotations

from dataclasses import dataclass, field
import re
from html.parser import HTMLParser


@dataclass
class DriveConfigPage:
    checkboxes: dict[str, bool] = field(default_factory=dict)
    is_login_page: bool = False


class _Parser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.page = DriveConfigPage()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form" and "RMULogin" in (a.get("action") or ""):
            self.page.is_login_page = True
        if tag != "input":
            return
        kind = (a.get("type") or "").lower()
        if kind == "password":
            self.page.is_login_page = True
        elif kind == "checkbox" and a.get("name"):
            # A bare `checked` attribute is parsed with value None, so test the key.
            self.page.checkboxes[a["name"]] = "checked" in a


def parse_drive_config(html: str) -> DriveConfigPage:
    p = _Parser()
    p.feed(html)
    p.close()
    return p.page


# ---- System Status page (status icons: status_ok.gif, status_warn.gif, ...) ----
_ICON = re.compile(r"status_([a-z]+)\.gif", re.I)
_LEVELS = {"ok": "ok", "warn": "warning", "warning": "warning", "error": "error", "fail": "error",
           "critical": "error", "info": "info"}


class _StatusParser(HTMLParser):
    """Collects the rows of the status table as lists of cells; a cell is a list of {icon, text} lines."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows: list[list[list[dict]]] = []
        self._row = None
        self._cell = None
        self._icon = None
        self._skip = 0

    def _line(self):
        if self._cell is not None and (not self._cell or self._cell[-1]["text"] or self._cell[-1]["icon"]):
            self._cell.append({"icon": None, "text": ""})
        return self._cell[-1] if self._cell else None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style"):
            self._skip += 1
        elif tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell, self._icon = [{"icon": None, "text": ""}], None
        elif tag == "br" and self._cell is not None:
            self._line()
        elif tag == "img" and self._cell is not None:
            m = _ICON.search(a.get("src") or "")
            if m:
                line = self._cell[-1]
                if line["text"].strip():
                    line = self._line()
                line["icon"] = _LEVELS.get(m.group(1).lower(), m.group(1).lower())

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
        elif tag in ("td", "th") and self._cell is not None and self._row is not None:
            for line in self._cell:
                line["text"] = " ".join(line["text"].split())
            self._row.append([ln for ln in self._cell if ln["text"] or ln["icon"]])
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None and not self._skip:
            self._cell[-1]["text"] += data


def _text(cell: list[dict]) -> str:
    return " ".join(ln["text"] for ln in cell if ln["text"])


def _entry(cell: list[dict]) -> dict:
    """First line is the value (with its icon); further lines are messages (e.g. warnings)."""
    first = cell[0] if cell else {"icon": None, "text": ""}
    return {
        "text": first["text"], "level": first["icon"],
        "messages": [{"level": ln["icon"], "text": ln["text"]} for ln in cell[1:]],
    }


def parse_system_status(html: str) -> dict:
    """Parse the RMI System Status table. Unknown rows are kept in `other` keyed by their label."""
    p = _StatusParser()
    p.feed(html)
    p.close()
    out: dict = {"updated": None, "status": None, "drives": [], "slots": None, "mailslot": None,
                 "library_time": None, "other": {}}
    found = False
    for row in p.rows:
        if len(row) == 1:
            t = _text(row[0])
            if t.startswith("Updated:"):
                out["updated"] = t[len("Updated:"):].strip() or None
            continue
        if len(row) != 2:
            continue
        label, e = _text(row[0]), _entry(row[1])
        low = label.lower()
        if low == "status":
            out["status"], found = e, True
        elif m := re.fullmatch(r"drive\s+(\d+)\s+status", low):
            out["drives"].append({"drive": int(m.group(1)), **e})
            found = True
        elif low.startswith("slots"):
            found = True
            m = re.fullmatch(r"\s*(\d+)\s*/\s*(\d+)\s*", e["text"])
            out["slots"] = {"free": int(m.group(1)), "total": int(m.group(2))} if m else None
            if not m:
                out["other"][label] = e
        elif low == "mailslot":
            out["mailslot"], found = e, True
        elif low == "library time":
            out["library_time"], found = e, True
        else:
            out["other"][label] = e
    out["found"] = found
    return out


_FRAME_SRC = re.compile(r"<i?frame\b[^>]*?\bsrc\s*=\s*[\"']?([^\"'\s>]+)", re.I)


def parse_frame_sources(html: str) -> list[str]:
    """Return the `src` of each <frame>/<iframe>, in document order, without duplicates."""
    return list(dict.fromkeys(_FRAME_SRC.findall(html)))
