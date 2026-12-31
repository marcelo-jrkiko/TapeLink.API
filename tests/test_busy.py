import pytest
from app import library
from app.devices import LibraryBusy


class Fake:
    mock = False

    def __init__(self):
        self.calls = []

    def status(self):
        r = self.calls.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def snap(slot_tape):
    return {"device": "x", "drives": [], "operations": [], "slots": [
        {"index": 1, "mailslot": False, "full": slot_tape is not None,
         "tape": {"barcode": slot_tape} if slot_tape else None},
        {"index": 2, "mailslot": False, "full": slot_tape is None,
         "tape": {"barcode": "A"} if slot_tape is None else None}]}


def test_busy_serves_shadow_and_reports_changes(monkeypatch):
    f = Fake()
    monkeypatch.setattr(library, "_device", f)
    monkeypatch.setattr(library.config, "STATUS_CACHE_SECONDS", 0)
    library._cache.update(at=0.0, data=None, updated_at=None)
    library._shadow.update(positions={}, changes=[])
    library._ops.clear()
    f.calls = [snap("A"), LibraryBusy("busy"), snap(None)]
    assert library.get_status(force=True)["busy"] is False
    st = library.get_status(force=True)
    assert st["busy"] is True and st["slots"][0]["tape"]["barcode"] == "A"
    f.calls = [snap(None)]
    st = library.get_status(force=True)
    assert st["position_changes"] == [{"barcode": "A", "from": ("slot", 1), "to": ("slot", 2)}]
    assert st["operations"][0]["operation"] == "move_to_slot"
    assert st["operations"][0]["message"] == "Moved A from slot 1 to slot 2"


def test_first_call_busy_raises(monkeypatch):
    f = Fake()
    monkeypatch.setattr(library, "_device", f)
    library._cache.update(at=0.0, data=None, updated_at=None)
    f.calls = [LibraryBusy("busy")]
    with pytest.raises(LibraryBusy):
        library.get_status(force=True)
