"""Authentication: JWT sessions (login) and per-user API tokens. Both go in `Authorization: Bearer`;
API tokens may also be sent in the `X-API-Key` header."""
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from fastapi import Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer

from . import config, users
from .access import Access

bearer = HTTPBearer(auto_error=False, description="JWT from /api/auth/login, or an API token (tl_...)")
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False, description="API token (tl_...)")


def create_token(username: str, role: str) -> tuple[str, int]:
    expires = timedelta(minutes=config.TOKEN_TTL_MINUTES)
    payload = {
        "sub": username,
        "role": role,
        "exp": datetime.now(timezone.utc) + expires,
    }
    return jwt.encode(payload, config.JWT_SECRET, algorithm=config.JWT_ALGORITHM), int(expires.total_seconds())


def _unauthorized() -> HTTPException:
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED, "Invalid or missing token", headers={"WWW-Authenticate": "Bearer"}
    )


def _identity(user: dict, method: str, token_id: Optional[str] = None) -> dict:
    return {
        "username": user["username"],
        "role": user.get("role", "user"),
        "access": Access.for_user(user).describe(),
        "auth_method": method,          # "jwt" (login session) or "api_token"
        "token_id": token_id,
    }


def current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    api_key: str | None = Security(api_key_header),
) -> dict:
    raw = creds.credentials if creds else api_key
    if not raw:
        raise _unauthorized()
    if users.looks_like_api_token(raw):
        found = users.authenticate_api_token(raw)
        if not found:
            raise _unauthorized()
        user, meta = found
        return _identity(user, "api_token", meta["id"])
    try:
        payload = jwt.decode(raw, config.JWT_SECRET, algorithms=[config.JWT_ALGORITHM])
    except jwt.PyJWTError:
        raise _unauthorized()
    user = users.get_user(payload.get("sub", ""))
    if not user:
        raise _unauthorized()
    return _identity(user, "jwt")


def session_user(user: dict = Depends(current_user)) -> dict:
    """Login sessions only. Used to manage API tokens, so a leaked token cannot mint new ones."""
    if user["auth_method"] != "jwt":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Log in with username and password to manage API tokens")
    return user
