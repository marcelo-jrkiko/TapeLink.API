"""JSON-file user store. Passwords are kept as salted SHA-256 hashes."""
import hashlib
import hmac
import json
import logging
import os
import secrets
import tempfile
import threading
from typing import Optional

from . import config

log = logging.getLogger("tapelib")
_lock = threading.Lock()
SCHEME = "sha256"


def hash_password(password: str, salt: Optional[str] = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.sha256((salt + password).encode("utf-8")).hexdigest()
    return f"{SCHEME}${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt, _ = stored.split("$", 2)
    except ValueError:
        return False
    if scheme != SCHEME:
        return False
    return hmac.compare_digest(hash_password(password, salt), stored)


def _read() -> dict:
    try:
        with open(config.USERS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {"users": []}


def _write(data: dict) -> None:
    directory = os.path.dirname(config.USERS_FILE) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, config.USERS_FILE)


def get_user(username: str) -> Optional[dict]:
    with _lock:
        for user in _read()["users"]:
            if user["username"] == username:
                return user
    return None


def set_user(username: str, password: str, role: str = "user") -> None:
    with _lock:
        data = _read()
        data["users"] = [u for u in data["users"] if u["username"] != username]
        data["users"].append(
            {"username": username, "password": hash_password(password), "role": role}
        )
        _write(data)


def delete_user(username: str) -> bool:
    with _lock:
        data = _read()
        before = len(data["users"])
        data["users"] = [u for u in data["users"] if u["username"] != username]
        _write(data)
        return len(data["users"]) != before


def list_users() -> list:
    with _lock:
        return [{"username": u["username"], "role": u.get("role", "user")} for u in _read()["users"]]


def authenticate(username: str, password: str) -> Optional[dict]:
    user = get_user(username)
    # Hash against a dummy value for unknown users to keep timing similar.
    stored = user["password"] if user else hash_password("x", "0" * 32)
    ok = verify_password(password, stored)
    return user if (user and ok) else None


def bootstrap_admin() -> None:
    """Create the first admin if the users file has no users."""
    if _read()["users"]:
        return
    password = config.ADMIN_PASSWORD
    generated = False
    if not password:
        password = secrets.token_urlsafe(12)
        generated = True
    set_user(config.ADMIN_USERNAME, password, "admin")
    if generated:
        log.warning("Created initial user '%s' with generated password: %s", config.ADMIN_USERNAME, password)
    else:
        log.warning("Created initial user '%s' from ADMIN_PASSWORD", config.ADMIN_USERNAME)
