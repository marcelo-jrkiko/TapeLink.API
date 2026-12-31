from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from .. import auth
from ..access import Access
from ..libraries import LibraryManager
from ..libraries.errors import TapeLinkError
from .deps import LibraryContext, get_manager, library_context, require_admin

router = APIRouter(prefix="/api/libraries", tags=["libraries"])


class PowerRequest(BaseModel):
    state: Literal["on", "off"]
    force: bool = False


@router.get("")
def list_libraries(user: dict = Depends(auth.current_user), manager: LibraryManager = Depends(get_manager)):
    """Libraries you may use. A library whose configuration is broken is listed with `available: false`."""
    access = Access.from_identity(user)
    out = []
    for key in access.libraries(manager.keys()):
        definition = manager.definition(key)
        try:
            out.append({**manager.get(key).describe(), "available": True})
        except TapeLinkError as e:
            out.append({"key": key, "name": definition.name, "type": definition.type, "available": False,
                        "error": str(e)})
    return out


@router.get("/{key}")
def get_library(ctx: LibraryContext = Depends(library_context)):
    return {**ctx.connector.describe(), "allowed_tapes": ctx.access.patterns(ctx.key)}


@router.get("/{key}/inventory")
def get_inventory(refresh: bool = Query(False), ctx: LibraryContext = Depends(library_context)):
    """Drives, storage slots and mailslots, each with its tape (tapes you may not see are masked)."""
    return {"library": ctx.key, **ctx.access.filter_inventory(ctx.key, ctx.connector.get_inventory(refresh))}


@router.get("/{key}/status")
def get_status(ctx: LibraryContext = Depends(library_context)):
    """System status as reported by the library's management interface."""
    return {"library": ctx.key, **ctx.connector.system_status()}


@router.get("/{key}/tapes")
def get_tapes(ctx: LibraryContext = Depends(library_context)):
    return ctx.access.filter_tapes(ctx.key, ctx.connector.list_tapes())


@router.get("/{key}/tapes/{barcode}")
def get_tape(barcode: str, ctx: LibraryContext = Depends(library_context)):
    # A tape the user may not see is reported as missing.
    for tape in ctx.access.filter_tapes(ctx.key, ctx.connector.list_tapes()):
        if tape["barcode"] == barcode:
            return tape
    raise HTTPException(404, "Tape not found")


@router.get("/{key}/drives/{drive}/power")
def get_drive_power(drive: int, ctx: LibraryContext = Depends(library_context)):
    return {"library": ctx.key, **ctx.connector.get_drive_power(drive)}


@router.post("/{key}/drives/{drive}/power")
def set_drive_power(drive: int, body: PowerRequest, ctx: LibraryContext = Depends(require_admin)):
    if body.force and body.state == "on":
        raise HTTPException(422, "force only applies to power off")
    return {"library": ctx.key, **ctx.connector.set_drive_power(drive, body.state == "on", body.force)}
