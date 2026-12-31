"""JSON-file user store. Passwords and API tokens are kept as hashes (the token is shown once, when created)."""
import hashlib
import hmac
import json
import logging
import os
import secrets
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from typing import Optional

from . import config
from .access import validate_access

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


def _find(data: dict, username: str) -> Optional[dict]:
    return next((u for u in data["users"] if u["username"] == username), None)


def set_user(username: str, password: str, role: str = "user", access: Optional[dict] = None) -> None:
    """Create a user or reset the password/role of an existing one. API tokens and access rules of an
    existing user are kept unless `access` is given. A new user without `access` has no access."""
    with _lock:
        data = _read()
        user = _find(data, username)
        if user is None:
            user = {"username": username, "api_tokens": []}
            data["users"].append(user)
            user["access"] = {}
        user["password"] = hash_password(password)
        user["role"] = role
        if access is not None:
            user["access"] = validate_access(access)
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
        return [
            {"username": u["username"], "role": u.get("role", "user"), "access": u.get("access"),
             "api_tokens": len(u.get("api_tokens", []))}
            for u in _read()["users"]
        ]


def authenticate(username: str, password: str) -> Optional[dict]:
    user = get_user(username)
    # Hash against a dummy value for unknown users to keep timing similar.
    stored = user["password"] if user else hash_password("x", "0" * 32)
    ok = verify_password(password, stored)
    return user if (user and ok) else None


# ---- access ----
def get_access(username: str) -> Optional[dict]:
    """The user's access rules. None: the user predates access rules (full access)."""
    user = get_user(username)
    return None if user is None else user.get("access")


def set_access(username: str, access: dict) -> bool:
    with _lock:
        data = _read()
        user = _find(data, username)
        if user is None:
            return False
        user["access"] = validate_access(access)
        _write(data)
        return True


# ---- API tokens ----
TOKEN_PREFIX = "tl"


def _token_hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _public_token(t: dict) -> dict:
    return {k: t.get(k) for k in ("id", "name", "created_at", "expires_at")}


def create_api_token(username: str, name: str = "", expires_days: Optional[float] = None) -> Optional[tuple[str, dict]]:
    """Create a token for a user. Returns (token, metadata), or None for an unknown user.
    The token has the form `tl_<id>_<secret>` and cannot be read again."""
    if expires_days is not None and expires_days <= 0:
        raise ValueError("expires_days must be positive")
    with _lock:
        data = _read()
        user = _find(data, username)
        if user is None:
            return None
        taken = {t["id"] for u in data["users"] for t in u.get("api_tokens", [])}
        token_id = secrets.token_hex(4)
        while token_id in taken:
            token_id = secrets.token_hex(4)
        secret = secrets.token_urlsafe(32)
        meta = {
            "id": token_id, "name": name.strip()[:64], "hash": _token_hash(secret),
            "created_at": _now().isoformat(timespec="seconds"),
            "expires_at": (_now() + timedelta(days=expires_days)).isoformat(timespec="seconds") if expires_days else None,
        }
        user.setdefault("api_tokens", []).append(meta)
        _write(data)
        return f"{TOKEN_PREFIX}_{token_id}_{secret}", _public_token(meta)


def list_api_tokens(username: str) -> Optional[list]:
    user = get_user(username)
    return None if user is None else [_public_token(t) for t in user.get("api_tokens", [])]


def revoke_api_token(username: str, token_id: str) -> bool:
    with _lock:
        data = _read()
        user = _find(data, username)
        if user is None:
            return False
        before = len(user.get("api_tokens", []))
        user["api_tokens"] = [t for t in user.get("api_tokens", []) if t["id"] != token_id]
        if len(user["api_tokens"]) == before:
            return False
        _write(data)
        return True


def looks_like_api_token(raw: str) -> bool:
    return raw.startswith(TOKEN_PREFIX + "_")


def authenticate_api_token(raw: str) -> Optional[tuple[dict, dict]]:
    """Return (user, token metadata) for a valid, unexpired token, else None."""
    parts = raw.split("_", 2)
    if len(parts) != 3 or parts[0] != TOKEN_PREFIX:
        return None
    _, token_id, secret = parts
    with _lock:
        users = _read()["users"]
    found_user, found_token = None, None
    for user in users:
        for t in user.get("api_tokens", []):
            if t["id"] == token_id:
                found_user, found_token = user, t
    # Compare against a dummy hash when the id is unknown, to keep timing similar.
    expected = found_token["hash"] if found_token else _token_hash("x")
    ok = hmac.compare_digest(_token_hash(secret), expected)
    if not (found_token and ok):
        return None
    expires = found_token.get("expires_at")
    if expires and datetime.fromisoformat(expires) <= _now():
        return None
    return found_user, _public_token(found_token)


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
