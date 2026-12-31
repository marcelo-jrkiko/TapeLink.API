"""Library definitions, registry, manager, connectors and the per-library endpoints."""
import json

import pytest
from fastapi.testclient import TestClient

from app.libraries import (
    DRIVE_POWER, INVENTORY, LibraryConnector, LibraryDefinition, LibraryManager, LibraryModule, available_modules,
    register_module,
)
from app.libraries.definitions import load_definitions, parse_definitions
from app.libraries.errors import ConfigurationError, UnknownLibraryError, UnsupportedOperation
from app.main import app


def defs(libs, env=None):
    return parse_definitions({"libraries": libs}, env or {})


# ---------- definitions ----------
def test_parse_definitions_and_env_references():
    d = defs({"main": {"type": "MSL2024", "name": "Main", "management": {"password": "env:PW"}, }},
             {"PW": "s3cret"})
    assert d["main"].type == "msl2024" and d["main"].name == "Main"
    assert d["main"].options["management"]["password"] == "s3cret" and "name" not in d["main"].options
    assert "s3cret" not in repr(d["main"])


def test_invalid_definitions():
    for bad in ({}, {"libraries": {}}, {"libraries": {"Bad Key": {"type": "msl2024"}}},
                {"libraries": {"a": {}}}, {"libraries": {"a": {"type": ""}}}, [], {"libraries": []}):
        with pytest.raises(ConfigurationError):
            parse_definitions(bad, {})


def test_load_definitions_file_and_legacy_fallback(tmp_path):
    f = tmp_path / "libs.json"
    f.write_text(json.dumps({"libraries": {"a": {"type": "mock"}}}))
    assert list(load_definitions(str(f), {})) == ["a"]
    assert list(load_definitions(str(tmp_path / "missing.json"), {})) == ["default"]
    f.write_text("{not json")
    with pytest.raises(ConfigurationError):
        load_definitions(str(f), {})


# ---------- registry / manager ----------
def test_msl2024_registered_and_unknown_type():
    assert "msl2024" in available_modules()
    m = LibraryManager(defs({"x": {"type": "nope"}}))
    with pytest.raises(ConfigurationError, match="Unknown library type"):
        m.get("x")


def test_manager_unknown_key_default_key_and_isolation():
    m = LibraryManager(defs({"a": {"type": "mock"}, "b": {"type": "mock"}}))
    with pytest.raises(UnknownLibraryError):
        m.get("zzz")
    assert m.default_key() is None
    a, b = m.get("a"), m.get("b")
    assert a is m.get("a") and a is not b
    a.set_drive_power(1, False)                      # power state is per library
    assert a.get_drive_power(1)["configured_power"] is False
    assert b.get_drive_power(1)["configured_power"] is True
    assert a.get_inventory()["device"] != b.get_inventory()["device"]
    m.stop()
    assert LibraryManager(defs({"only": {"type": "mock"}})).default_key() == "only"


def test_misconfigured_library_does_not_stop_others():
    m = LibraryManager(defs({"ok": {"type": "mock"},
                             "bad": {"type": "msl2024", "management": {"host": "h"}}}))     # no password
    m.start()
    assert m.get("ok")
    with pytest.raises(ConfigurationError):
        m.get("bad")
    m.stop()


def test_unset_env_reference_fails_only_that_library():
    m = LibraryManager(defs({"x": {"type": "msl2024", "management": {"host": "h", "password": "env:NOPE_PW"}}}, {}))
    with pytest.raises(ConfigurationError, match="environment variable"):
        m.get("x")


def test_real_library_settings_from_definition():
    m = LibraryManager(defs({"r": {"type": "msl2024", "changer_device": "/dev/sg9", "tape_devices": ["/dev/nst1"],
                                   "management": {"host": "10.1.1.1", "password": "pw", "timeout": 3}}}))
    c = m.get("r")
    d = c.diagnostics()
    assert d["changer_device"] == "/dev/sg9" and d["management"]["url"] == "http://10.1.1.1:80"
    assert "pw" not in json.dumps(d) and not c.is_mock
    assert c.describe()["capabilities"] == ["drive_power", "inventory", "system_status"]


def test_unknown_management_interface():
    m = LibraryManager(defs({"r": {"type": "msl2024", "management": {"interface": "snmp", "host": "h"}}}))
    with pytest.raises(ConfigurationError, match="management interface"):
        m.get("r")


# ---------- a module with fewer capabilities ----------
class InventoryOnly(LibraryConnector):
    type, model, capabilities = "inv-only", "Inventory only", frozenset({INVENTORY})

    def list_tapes(self):
        return [{"barcode": "T1", "generation": None, "cleaning": False, "location": {"type": "slot", "index": 1}}]

    def get_inventory(self, refresh=False):
        return {"device": "x", "mock": False, "updated_at": "now", "drives": [], "slots": [], "mailslots": [],
                "operations": [], "busy": False, "position_changes": []}


def test_connector_without_capability_raises_unsupported():
    register_module(LibraryModule("inv-only", "Inventory only", lambda d: InventoryOnly(d.key, d.name)))
    c = LibraryManager(defs({"io": {"type": "inv-only"}})).get("io")
    assert DRIVE_POWER not in c.capabilities
    for call in (c.system_status, lambda: c.get_drive_power(1), lambda: c.set_drive_power(1, True), c.test_connection):
        with pytest.raises(UnsupportedOperation):
            call()


def login(c, user="admin", password="secret"):
    r = c.post("/api/auth/login", json={"username": user, "password": password})
    return {"Authorization": "Bearer " + r.json()["access_token"]}


def test_endpoints_with_several_libraries_and_501():
    register_module(LibraryModule("inv-only", "Inventory only", lambda d: InventoryOnly(d.key, d.name)))
    manager = LibraryManager(defs({"a": {"type": "mock", "name": "Lib A"},
                                   "b": {"type": "mock"}, "io": {"type": "inv-only"},
                                   "broken": {"type": "msl2024", "management": {"host": "h"}}}))
    app.state.libraries = manager
    try:
        with TestClient(app) as c:
            h = login(c)
            listing = {x["key"]: x for x in c.get("/api/libraries", headers=h).json()}
            assert set(listing) == {"a", "b", "io", "broken"} and listing["a"]["name"] == "Lib A"
            assert listing["broken"]["available"] is False and "password" in listing["broken"]["error"]
            assert listing["io"]["capabilities"] == ["inventory"]
            assert c.get("/api/libraries/a", headers=h).json()["allowed_tapes"] == ["*"]
            assert c.get("/api/libraries/a/inventory", headers=h).json()["library"] == "a"
            assert c.get("/api/libraries/nope/inventory", headers=h).status_code == 404
            assert c.get("/api/libraries/broken/inventory", headers=h).status_code == 503
            assert c.get("/api/libraries/io/tapes", headers=h).json()[0]["barcode"] == "T1"
            assert c.get("/api/libraries/io/status", headers=h).status_code == 501
            assert c.get("/api/libraries/io/drives/1/power", headers=h).status_code == 501
            # the old unkeyed routes are gone
            assert c.get("/api/library", headers=h).status_code == 404
            # power state is independent per library
            c.post("/api/libraries/a/drives/1/power", json={"state": "off"}, headers=h)
            assert c.get("/api/libraries/a/drives/1/power", headers=h).json()["configured_power"] is False
            assert c.get("/api/libraries/b/drives/1/power", headers=h).json()["configured_power"] is True
    finally:
        del app.state.libraries
