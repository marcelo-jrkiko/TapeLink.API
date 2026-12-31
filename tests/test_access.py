"""Per-user library/tape access, API tokens and token authentication."""
import json
import os
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import users
from app.access import Access, AccessSpecError, parse_access_spec, parse_access_specs, validate_access
from app.libraries import LibraryManager
from app.libraries.definitions import parse_definitions
from app.main import app
from test_power import run_cli


# ---------- access rules ----------
def test_parse_specs():
    assert parse_access_spec("main") == ("main", ["*"])
    assert parse_access_spec("main=ABC*, KRS001L5") == ("main", ["ABC*", "KRS001L5"])
    assert parse_access_spec("*") == ("*", ["*"])
    assert parse_access_specs(["a=X*", "a=Y*", "b"]) == {"a": ["X*", "Y*"], "b": ["*"]}
    for bad in ("Bad Key", "a=", "a=x y", "a=;rm", ""):
        with pytest.raises(AccessSpecError):
            parse_access_spec(bad)
    with pytest.raises(AccessSpecError):
        validate_access({"a": []})


def test_access_rules():
    a = Access(rules={"main": ["ABC*", "KRS001L5"], "open": ["*"]})
    assert a.can_use_library("main") and not a.can_use_library("other")
    assert a.allows_tape("main", "ABC123L5") and a.allows_tape("main", "KRS001L5")
    assert not a.allows_tape("main", "KRS002L5") and not a.allows_tape("main", None)
    assert not a.allows_tape("main", "abc123") and a.allows_tape("open", None) and not a.allows_tape("other", "ABC")
    wild = Access(rules={"*": ["X*"]})
    assert wild.can_use_library("anything") and wild.allows_tape("anything", "X1") and not wild.allows_tape("anything", "Y1")
    assert Access(admin=True).allows_tape("zzz", None)
    assert not Access(rules={}).can_use_library("main")
    assert Access.for_user({"role": "user"}).can_use_library("main")                 # legacy user without rules
    assert not Access.for_user({"role": "user", "access": {}}).can_use_library("main")


def test_filter_inventory_masks_hidden_tapes():
    inv = {"drives": [{"index": 0, "full": True, "tape": {"barcode": "SEC001L5", "generation": "LTO-5", "cleaning": False}}],
           "slots": [{"index": 1, "full": True, "tape": {"barcode": "ABC001L5"}, "mailslot": False},
                     {"index": 2, "full": False, "tape": None, "mailslot": False}],
           "mailslots": [],
           "operations": [{"message": "Loaded SEC001L5", "barcodes": ["SEC001L5"]},
                          {"message": "Moved ABC001L5", "barcodes": ["ABC001L5"]}, {"message": "x", "barcodes": []}],
           "position_changes": [{"barcode": "SEC001L5"}, {"barcode": "ABC001L5"}]}
    out = Access(rules={"m": ["ABC*"]}).filter_inventory("m", inv)
    assert out["drives"][0]["full"] is True and out["drives"][0]["tape"]["barcode"] is None
    assert out["drives"][0]["tape"]["restricted"] is True
    assert out["slots"][0]["tape"]["barcode"] == "ABC001L5" and out["slots"][1]["tape"] is None
    assert [o["message"] for o in out["operations"]] == ["Moved ABC001L5", "x"]
    assert out["position_changes"] == [{"barcode": "ABC001L5"}]
    assert Access(rules={"m": ["*"]}).filter_inventory("m", inv) is inv


# ---------- user store ----------
@pytest.fixture
def store(tmp_path, monkeypatch):
    from app import config
    monkeypatch.setattr(config, "USERS_FILE", str(tmp_path / "u.json"))
    return tmp_path / "u.json"


def test_set_user_keeps_tokens_and_access(store):
    users.set_user("u", "pw1", "user", {"main": ["*"]})
    token, meta = users.create_api_token("u", "ci")
    users.set_user("u", "pw2", "user")                       # password reset
    u = users.get_user("u")
    assert u["access"] == {"main": ["*"]} and len(u["api_tokens"]) == 1
    assert users.authenticate("u", "pw2") and not users.authenticate("u", "pw1")
    users.set_user("new", "pw")                              # new users start without access
    assert users.get_user("new")["access"] == {}
    users.set_access("u", {"x": ["A*"]})
    assert users.get_access("u") == {"x": ["A*"]}
    assert users.set_access("ghost", {}) is False


def test_api_token_lifecycle(store):
    users.set_user("u", "pw")
    assert users.create_api_token("ghost") is None
    token, meta = users.create_api_token("u", "backup", expires_days=1)
    assert token.startswith("tl_" + meta["id"] + "_") and users.looks_like_api_token(token)
    raw = store.read_text()
    assert token not in raw and token.split("_", 2)[2] not in raw          # only the hash is stored
    user, m = users.authenticate_api_token(token)
    assert user["username"] == "u" and m["id"] == meta["id"] and "hash" not in m
    assert users.authenticate_api_token(token + "x") is None
    assert users.authenticate_api_token("tl_" + meta["id"] + "_wrong") is None
    assert users.authenticate_api_token("tl_ffffffff_" + token.split("_", 2)[2]) is None
    assert users.authenticate_api_token("garbage") is None
    assert [t["name"] for t in users.list_api_tokens("u")] == ["backup"] and "hash" not in users.list_api_tokens("u")[0]
    # expiry
    data = json.loads(store.read_text())
    data["users"][0]["api_tokens"][0]["expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    store.write_text(json.dumps(data))
    assert users.authenticate_api_token(token) is None
    # revoke
    assert users.revoke_api_token("u", meta["id"]) and not users.revoke_api_token("u", meta["id"])
    with pytest.raises(ValueError):
        users.create_api_token("u", expires_days=0)


def test_deleting_user_invalidates_tokens(store):
    users.set_user("u", "pw")
    token, _ = users.create_api_token("u")
    users.delete_user("u")
    assert users.authenticate_api_token(token) is None


# ---------- CLI ----------
def test_cli_users_access_and_tokens(store):
    assert run_cli(["users", "add", "bob", "--password-stdin"], stdin="pw\n")[2].count("no library access")
    assert run_cli(["users", "add", "amy", "--password-stdin", "--access", "main=ABC*", "--access", "lab"], stdin="pw\n")[0] == 0
    assert users.get_user("amy")["access"] == {"main": ["ABC*"], "lab": ["*"]}
    assert run_cli(["users", "add", "x", "--password-stdin", "--access", "bad key"], stdin="pw\n")[0] == 2
    code, out, _, _ = run_cli(["--json", "users", "access", "amy"])
    assert json.loads(out)["access"] == {"main": ["ABC*"], "lab": ["*"]}
    assert run_cli(["users", "access", "amy", "--grant", "main=XYZ*", "--revoke", "lab"])[0] == 0
    assert users.get_access("amy") == {"main": ["XYZ*"]}
    assert run_cli(["users", "access", "amy", "--set", "a", "--set", "b=T1"])[0] == 0
    assert users.get_access("amy") == {"a": ["*"], "b": ["T1"]}
    assert run_cli(["users", "access", "amy", "--set", "a", "--clear"])[0] == 2
    assert run_cli(["users", "access", "amy", "--clear"])[0] == 0 and users.get_access("amy") == {}
    assert run_cli(["users", "access", "ghost"])[0] == 1

    code, out, _, _ = run_cli(["--json", "users", "token", "create", "amy", "--name", "ci", "--expires-days", "7"])
    d = json.loads(out)
    assert code == 0 and d["token"].startswith("tl_") and d["name"] == "ci" and d["expires_at"]
    assert users.authenticate_api_token(d["token"])
    code, out, _, _ = run_cli(["--json", "users", "token", "list", "amy"])
    assert [t["id"] for t in json.loads(out)["tokens"]] == [d["id"]] and "token" not in json.loads(out)["tokens"][0]
    assert run_cli(["users", "token", "revoke", "amy", d["id"]])[0] == 0
    assert run_cli(["users", "token", "revoke", "amy", d["id"]])[0] == 1
    assert run_cli(["users", "token", "create", "ghost"])[0] == 1


def test_cli_library_selection():
    from test_power import FakeSession, connector
    two = [connector(FakeSession(), key="a"), connector(FakeSession(powered=False), key="b")]
    code, _, err, _ = run_cli(["power", "status"], connectors=two)
    assert code == 2 and "--library" in err and "a, b" in err
    code, out, _, _ = run_cli(["--json", "power", "status", "--library", "b"], connectors=two)
    assert code == 0 and json.loads(out)["configured_power"] is False and json.loads(out)["library"] == "b"
    assert json.loads(run_cli(["--json", "drive", "1", "status", "-l", "a"], connectors=two)[1])["configured_power"] is True
    assert run_cli(["power", "status", "-l", "zzz"], connectors=two)[0] == 2
    code, out, _, _ = run_cli(["--json", "libraries", "list"], connectors=two)
    assert [x["key"] for x in json.loads(out)["libraries"]] == ["a", "b"]
    assert run_cli(["libraries", "types"])[0] == 0
    assert run_cli(["power", "info", "-l", "a"], connectors=two)[0] == 0


# ---------- HTTP ----------
@pytest.fixture
def client(store):
    app.state.libraries = LibraryManager(parse_definitions(
        {"libraries": {"main": {"type": "mock"}, "lab": {"type": "mock"}}}, {}))
    users.set_user("admin", "secret", "admin")
    try:
        with TestClient(app) as c:
            yield c
    finally:
        del app.state.libraries


def bearer(c, user, pw):
    return {"Authorization": "Bearer " + c.post("/api/auth/login", json={"username": user, "password": pw}).json()["access_token"]}


def test_library_access_enforced(client):
    users.set_user("amy", "pw", "user", {"main": ["*"]})
    users.set_user("nobody", "pw", "user")
    h = bearer(client, "amy", "pw")
    assert client.get("/api/libraries/main/inventory", headers=h).status_code == 200
    assert client.get("/api/libraries/lab/inventory", headers=h).status_code == 403
    assert client.get("/api/libraries/lab/drives/1/power", headers=h).status_code == 403
    assert client.get("/api/libraries/ghost/inventory", headers=h).status_code == 404
    assert [x["key"] for x in client.get("/api/libraries", headers=h).json()] == ["main"]
    assert client.get("/api/libraries", headers=bearer(client, "nobody", "pw")).json() == []
    assert client.get("/api/auth/me", headers=h).json()["access"] == {"admin": False, "libraries": {"main": ["*"]}}
    users.set_user("legacy", "pw")
    from app import config
    data = json.loads(open(config.USERS_FILE).read())
    next(u for u in data["users"] if u["username"] == "legacy").pop("access")       # user stored before access rules
    open(config.USERS_FILE, "w").write(json.dumps(data))
    assert len(client.get("/api/libraries", headers=bearer(client, "legacy", "pw")).json()) == 2


def test_tape_restrictions_on_endpoints(client):
    inv = client.get("/api/libraries/main/inventory", headers=bearer(client, "admin", "secret")).json()
    codes = sorted(s["tape"]["barcode"] for s in inv["slots"] if s["full"])
    mine, other = codes[0], codes[1]
    users.set_user("amy", "pw", "user", {"main": [mine]})
    h = bearer(client, "amy", "pw")
    assert [t["barcode"] for t in client.get("/api/libraries/main/tapes", headers=h).json()] == [mine]
    assert client.get(f"/api/libraries/main/tapes/{mine}", headers=h).status_code == 200
    assert client.get(f"/api/libraries/main/tapes/{other}", headers=h).status_code == 404
    seen = client.get("/api/libraries/main/inventory", headers=h).json()
    assert len(seen["slots"]) == len(inv["slots"])                         # positions stay visible
    visible = [s["tape"]["barcode"] for s in seen["slots"] if s["tape"] and s["tape"]["barcode"]]
    assert visible == [mine]
    assert sum(1 for s in seen["slots"] if s["tape"] and s["tape"].get("restricted")) == len(codes) - 1
    assert all(other not in o["message"] for o in seen["operations"])
    assert client.get("/api/libraries/main/allowed", headers=h).status_code == 404
    assert client.get("/api/libraries/main", headers=h).json()["allowed_tapes"] == [mine]


def test_api_token_authentication(client):
    users.set_user("amy", "pw", "user", {"main": ["*"]})
    h = bearer(client, "amy", "pw")
    r = client.post("/api/auth/tokens", json={"name": "ci", "expires_days": 5}, headers=h)
    assert r.status_code == 201
    created = r.json()
    token = created["token"]
    assert token.startswith("tl_") and created["name"] == "ci" and "hash" not in created
    listed = client.get("/api/auth/tokens", headers=h).json()
    assert [t["id"] for t in listed] == [created["id"]] and "token" not in listed[0]
    # Bearer and X-API-Key
    bt = {"Authorization": "Bearer " + token}
    me = client.get("/api/auth/me", headers=bt).json()
    assert me["username"] == "amy" and me["auth_method"] == "api_token" and me["token_id"] == created["id"]
    assert client.get("/api/auth/me", headers={"X-API-Key": token}).json()["username"] == "amy"
    assert client.get("/api/libraries/main/tapes", headers=bt).status_code == 200
    assert client.get("/api/libraries/lab/tapes", headers=bt).status_code == 403          # same access rules as the user
    # tokens cannot manage tokens
    assert client.post("/api/auth/tokens", json={}, headers=bt).status_code == 403
    assert client.get("/api/auth/tokens", headers=bt).status_code == 403
    assert client.delete(f"/api/auth/tokens/{created['id']}", headers=bt).status_code == 403
    # bad tokens
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer " + token + "x"}).status_code == 401
    assert client.get("/api/auth/me", headers={"X-API-Key": "tl_00000000_abc"}).status_code == 401
    assert client.get("/api/auth/me").status_code == 401
    # a token follows later changes to the user's rules, and stops when revoked
    users.set_access("amy", {"lab": ["*"]})
    assert client.get("/api/libraries/lab/tapes", headers=bt).status_code == 200
    assert client.delete("/api/auth/tokens/nope", headers=h).status_code == 404
    assert client.delete(f"/api/auth/tokens/{created['id']}", headers=h).status_code == 204
    assert client.get("/api/auth/me", headers=bt).status_code == 401
    assert client.post("/api/auth/tokens", json={"expires_days": -1}, headers=h).status_code == 422


def test_token_of_deleted_user_and_non_admin_power(client):
    users.set_user("amy", "pw", "user", {"main": ["*"]})
    token = client.post("/api/auth/tokens", json={}, headers=bearer(client, "amy", "pw")).json()["token"]
    bt = {"X-API-Key": token}
    assert client.post("/api/libraries/main/drives/1/power", json={"state": "off"}, headers=bt).status_code == 403
    assert client.get("/api/libraries/main/drives/1/power", headers=bt).status_code == 200
    users.delete_user("amy")
    assert client.get("/api/libraries/main/drives/1/power", headers=bt).status_code == 401
    ha = bearer(client, "admin", "secret")
    atoken = client.post("/api/auth/tokens", json={}, headers=ha).json()["token"]
    assert client.post("/api/libraries/main/drives/1/power", json={"state": "off"},
                       headers={"Authorization": "Bearer " + atoken}).status_code == 200
