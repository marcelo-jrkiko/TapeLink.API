"""The `mock` library type: configurable simulated library."""
import pytest

from app.libraries import LibraryManager, available_modules
from app.libraries.definitions import legacy_definitions, parse_definitions
from app.libraries.errors import ConfigurationError, UnsupportedDriveError


def lib(**options):
    m = LibraryManager(parse_definitions({"libraries": {"m": {"type": "mock", **options}}}, {}))
    return m.get("m")


def test_registered_and_defaults():
    assert "mock" in available_modules()
    c = lib()
    d = c.describe()
    assert d["type"] == "mock" and d["mock"] is True and d["model"] == "Simulated tape library"
    assert d["capabilities"] == ["drive_power", "inventory", "system_status"]
    inv = c.get_inventory()
    assert len(inv["slots"]) == 24 and len(inv["drives"]) == 1 and inv["device"] == "mock:m" and inv["mock"] is True
    assert all(t["barcode"].startswith("KRS") and t["barcode"].endswith("L5") for t in c.list_tapes())
    c.stop()


def test_options():
    c = lib(slots=10, generation=6, barcode_prefix="abc", interval_seconds=0)
    assert len(c.get_inventory()["slots"]) == 10
    tapes = c.list_tapes()
    assert tapes and all(t["barcode"].startswith("ABC") and t["barcode"].endswith("L6") and t["generation"] == "LTO-6"
                         for t in tapes)
    assert c.diagnostics()["slots"] == 10 and c.diagnostics()["barcode_prefix"] == "ABC"
    assert c.inventory.device._thread is None
    c.start()
    assert c.inventory.device._thread is None            # interval 0: nothing runs in the background


def test_seed_is_reproducible():
    assert [t["barcode"] for t in lib(seed=7).list_tapes()] == [t["barcode"] for t in lib(seed=7).list_tapes()]
    assert [t["barcode"] for t in lib(seed=7).list_tapes()] != [t["barcode"] for t in lib(seed=8).list_tapes()]


def test_drive_power_and_status():
    c = lib(drive_power=False)
    assert c.get_drive_power(1)["configured_power"] is False
    assert c.set_drive_power(1, True)["configured_power"] is True
    assert c.system_status()["host"] == "mock" and c.system_status()["drives"][0]["drive"] == 1
    assert c.test_connection() == "mock"
    with pytest.raises(UnsupportedDriveError):
        c.get_drive_power(2)


def test_invalid_options():
    for bad in ({"slots": 0}, {"slots": 501}, {"slots": "x"}, {"generation": 10}, {"barcode_prefix": "a b"},
                {"drive_power": "yes"}, {"seed": "x"}):
        with pytest.raises(ConfigurationError):
            lib(**bad)


def test_mock_option_removed_from_msl2024():
    m = LibraryManager(parse_definitions({"libraries": {"x": {"type": "msl2024", "mock": True}}}, {}))
    with pytest.raises(ConfigurationError, match='"type": "mock"'):
        m.get("x")


def test_legacy_definition_follows_mock_library_setting(monkeypatch):
    from app import config
    monkeypatch.setattr(config, "MOCK_LIBRARY", True)
    assert legacy_definitions()["default"].type == "mock"
    monkeypatch.setattr(config, "MOCK_LIBRARY", False)
    d = legacy_definitions()["default"]
    assert d.type == "msl2024" and d.options["management"] == {"source": "legacy"}
