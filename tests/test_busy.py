from app.libraries.errors import LibraryBusy
from app.libraries.inventory import InventoryService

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


def test_busy_serves_shadow_and_reports_changes():
    f = Fake()
    inv = InventoryService(f, cache_seconds=0)
    f.calls = [snap("A"), LibraryBusy("busy"), snap(None)]
    assert inv.get_status(force=True)["busy"] is False
    st = inv.get_status(force=True)
    assert st["busy"] is True and st["slots"][0]["tape"]["barcode"] == "A"
    f.calls = [snap(None)]
    st = inv.get_status(force=True)
    assert st["position_changes"] == [{"barcode": "A", "from": ("slot", 1), "to": ("slot", 2)}]
    assert st["operations"][0]["barcodes"] == ["A"]
