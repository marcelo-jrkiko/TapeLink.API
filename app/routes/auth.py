from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import auth, users

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


class TokenRequest(BaseModel):
    name: str = Field("", max_length=64, description="Label to recognize the token later")
    expires_days: Optional[float] = Field(None, gt=0, le=3650, description="Omit for a token that does not expire")


@router.post("/login")
def login(body: LoginRequest):
    user = users.authenticate(body.username, body.password)
    if not user:
        raise HTTPException(401, "Invalid username or password")
    token, expires_in = auth.create_token(user["username"], user.get("role", "user"))
    return {"access_token": token, "token_type": "bearer", "expires_in": expires_in}


@router.get("/me")
def me(user: dict = Depends(auth.current_user)):
    return user


@router.get("/tokens")
def list_tokens(user: dict = Depends(auth.session_user)):
    """Your API tokens (the secret is never shown again)."""
    return users.list_api_tokens(user["username"]) or []


@router.post("/tokens", status_code=201)
def create_token(body: TokenRequest, user: dict = Depends(auth.session_user)):
    """Create an API token for your own user. The `token` value is returned only in this response."""
    created = users.create_api_token(user["username"], body.name, body.expires_days)
    if created is None:
        raise HTTPException(401, "Invalid or missing token")
    token, meta = created
    return {**meta, "token": token}


@router.delete("/tokens/{token_id}", status_code=204)
def revoke_token(token_id: str, user: dict = Depends(auth.session_user)):
    if not users.revoke_api_token(user["username"], token_id):
        raise HTTPException(404, "Token not found")
