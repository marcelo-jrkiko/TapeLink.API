import json
import os

os.environ["USERS_FILE"] = "/tmp/tapelib-test-users.json"
os.environ["MOCK_LIBRARY"] = "true"
os.environ["ADMIN_PASSWORD"] = "secret"
if os.path.exists(os.environ["USERS_FILE"]):
    os.remove(os.environ["USERS_FILE"])

from fastapi.testclient import TestClient  # noqa: E402

from app.library import parse_mtx_status  # noqa: E402
import pytest  # noqa: E402
from app.devices.base import LibraryError  # noqa: E402
from app.main import app  # noqa: E402


def token(c):
    r = c.post("/api/auth/login", json={"username": "admin", "password": "secret"})
    assert r.status_code == 200
    return {"Authorization": "Bearer " + r.json()["access_token"]}


def test_auth_and_library():
    with TestClient(app) as c:
        assert c.get("/api/library").status_code == 401
        assert c.post("/api/auth/login", json={"username": "admin", "password": "x"}).status_code == 401
        h = token(c)
        assert c.get("/api/auth/me", headers=h).json()["username"] == "admin"
        lib = c.get("/api/library", headers=h).json()
        assert lib["mock"] is True
        assert len(lib["drives"]) == 1 and len(lib["slots"]) == 24 and lib["mailslots"] == []
        assert lib["operations"]
        tape = next(s["tape"] for s in lib["slots"] if s["full"])
        assert tape["generation"] == "LTO-5"
        found = c.get("/api/tapes/" + tape["barcode"], headers=h).json()
        assert found["barcode"] == tape["barcode"]
        assert c.get("/api/tapes/NOPE", headers=h).status_code == 404
        assert c.get("/api/library", headers={"Authorization": "Bearer bad"}).status_code == 401


def test_password_is_hashed():
    data = json.load(open(os.environ["USERS_FILE"]))
    pw = data["users"][0]["password"]
    assert pw.startswith("sha256$") and "secret" not in pw


def test_parser_real_format():
    out = parse_mtx_status(
        "  Storage Changer /dev/sg3:1 Drives, 2 Slots ( 1 Import/Export )\n"
        "Data Transfer Element 0:Empty\n"
        "      Storage Element 1:Full :VolumeTag=ABC001L5            \n"
        "      Storage Element 2 IMPORT/EXPORT:Empty\n")
    assert out["drives"][0]["full"] is False
    assert out["slots"][0]["tape"]["generation"] == "LTO-5"
    assert out["slots"][1]["mailslot"] is True


def test_mock_library_random_operations():
    import random
    from app.devices import MockTapeLibrary
    for seed in range(20):
        lib = MockTapeLibrary(rng=random.Random(seed))
        for _ in range(200):
            lib.random_operation()
            st = lib.status()
            codes = [s["tape"]["barcode"] for s in st["slots"] if s["full"]]
            if st["drives"][0]["full"]:
                codes.append(st["drives"][0]["tape"]["barcode"])
            assert len(codes) == len(set(codes))  # no duplicated/lost tape
            assert len(st["slots"]) == 24
            assert all(c.endswith("L5") for c in codes)
            d = st["drives"][0]
            assert (d["activity"] is None) == (not d["full"])


def test_mock_library_operations():
    import random
    from app.devices import MockTapeLibrary
    lib = MockTapeLibrary(rng=random.Random(1))
    lib.drive_activity = "idle"
    if lib.drive_tape:
        lib.unload_drive()
    assert lib.move_to_drive()
    with pytest.raises(LibraryError):
        lib.move_to_drive()
    assert lib.status()["drives"][0]["full"]
    assert lib.set_drive_activity()
    lib.drive_activity = "idle"
    assert lib.unload_drive()
    with pytest.raises(LibraryError):
        lib.unload_drive()
    assert not lib.set_drive_activity()
