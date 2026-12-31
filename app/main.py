import logging
from typing import Literal
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel

from . import auth, config, library, users
from .power import PowerService
from .power import errors as power_errors

logging.basicConfig(level=logging.INFO)

@asynccontextmanager
async def lifespan(_: FastAPI):
    users.bootstrap_admin()
    library.start()
    try:
        yield
    finally:
        library.stop()


app = FastAPI(title="TapeLink API", version="1.0.0", lifespan=lifespan)


class LoginRequest(BaseModel):
    username: str
    password: str


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.post("/api/auth/login")
def login(body: LoginRequest):
    user = users.authenticate(body.username, body.password)
    if not user:
        raise HTTPException(401, "Invalid username or password")
    token, expires_in = auth.create_token(user["username"], user.get("role", "user"))
    return {"access_token": token, "token_type": "bearer", "expires_in": expires_in}


@app.get("/api/auth/me")
def me(user: dict = Depends(auth.current_user)):
    return user


def _guard(fn, *args):
    try:
        return fn(*args)
    except library.LibraryError as e:
        raise HTTPException(502, str(e))


@app.get("/api/library")
def get_library(refresh: bool = Query(False), _: dict = Depends(auth.current_user)):
    """Full state: drives, storage slots and mailslot, each with its tape."""
    data = _guard(library.get_status, refresh)
    storage = [s for s in data["slots"] if not s["mailslot"]]
    mailslots = [s for s in data["slots"] if s["mailslot"]]
    return {
        "device": data["device"],
        "mock": data["mock"],
        "updated_at": data["updated_at"],
        "drives": data["drives"],
        "slots": storage,
        "mailslots": mailslots,
        "operations": data.get("operations", []),
        "busy": data.get("busy", False),
        "position_changes": data.get("position_changes", []),
    }


@app.get("/api/library/status")
def get_library_status(_: dict = Depends(auth.current_user)):
    """System Status as reported by the library RMI (state, drives, free slots, mailslot, clock)."""
    return _power_call(power_service.system_status)


@app.get("/api/tapes")
def get_tapes(_: dict = Depends(auth.current_user)):
    return _guard(library.list_tapes)


@app.get("/api/tapes/{barcode}")
def get_tape(barcode: str, _: dict = Depends(auth.current_user)):
    for tape in _guard(library.list_tapes):
        if tape["barcode"] == barcode:
            return tape
    raise HTTPException(404, "Tape not found")


# ---- drive power (MSL2024 RMI) ----
def _drive_activity(drive: int):
    """Activity of drive N (1-based) from the cached library status; library indexes drives from 0."""
    for d in library.get_status().get("drives", []):
        if d["index"] == drive - 1:
            return d.get("activity")
    return None


power_service = PowerService(mock=config.MOCK_LIBRARY, activity=_drive_activity)


class PowerRequest(BaseModel):
    state: Literal["on", "off"]
    force: bool = False


def _power_call(fn, *args):
    try:
        result = fn(*args)
        return result.to_dict() if hasattr(result, "to_dict") else result
    except power_errors.UnsupportedDriveError as e:
        raise HTTPException(404, str(e))
    except power_errors.DriveBusyError as e:
        raise HTTPException(409, {"message": str(e), "details": e.details})
    except power_errors.ConfigurationError as e:
        raise HTTPException(503, str(e))
    except power_errors.PowerError as e:
        # 502, not 401: a library login failure must not log the web user out.
        raise HTTPException(502, str(e))


@app.get("/api/drives/{drive}/power")
def get_drive_power(drive: int, _: dict = Depends(auth.current_user)):
    return _power_call(power_service.status, drive)


@app.post("/api/drives/{drive}/power")
def set_drive_power(drive: int, body: PowerRequest, user: dict = Depends(auth.current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "Only admins can change drive power")
    if body.force and body.state == "on":
        raise HTTPException(422, "force only applies to power off")
    return _power_call(power_service.set_power, drive, body.state == "on", body.force)
