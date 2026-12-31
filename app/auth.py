from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import config, users

bearer = HTTPBearer(auto_error=False)


def create_token(username: str, role: str) -> tuple[str, int]:
    expires = timedelta(minutes=config.TOKEN_TTL_MINUTES)
    payload = {
        "sub": username,
        "role": role,
        "exp": datetime.now(timezone.utc) + expires,
    }
    return jwt.encode(payload, config.JWT_SECRET, algorithm=config.JWT_ALGORITHM), int(expires.total_seconds())


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> dict:
    unauthorized = HTTPException(
        status.HTTP_401_UNAUTHORIZED, "Invalid or missing token", headers={"WWW-Authenticate": "Bearer"}
    )
    if creds is None:
        raise unauthorized
    try:
        payload = jwt.decode(creds.credentials, config.JWT_SECRET, algorithms=[config.JWT_ALGORITHM])
    except jwt.PyJWTError:
        raise unauthorized
    user = users.get_user(payload.get("sub", ""))
    if not user:
        raise unauthorized
    return {"username": user["username"], "role": user.get("role", "user")}
