"""Shared FastAPI dependencies: the library manager and per-library access checks."""
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request

from .. import auth
from ..access import Access
from ..libraries import LibraryConnector, LibraryManager


def get_manager(request: Request) -> LibraryManager:
    return request.app.state.libraries


@dataclass
class LibraryContext:
    """A library the current user may use, with the user's access rules."""
    key: str
    connector: LibraryConnector
    user: dict
    access: Access


def library_context(
    key: str, user: dict = Depends(auth.current_user), manager: LibraryManager = Depends(get_manager),
) -> LibraryContext:
    access = Access.from_identity(user)
    manager.definition(key)             # UnknownLibraryError -> 404
    if not access.can_use_library(key):
        raise HTTPException(403, f"No access to library '{key}'")
    connector = manager.get(key)        # ConfigurationError -> 503
    return LibraryContext(key, connector, user, access)


def require_admin(ctx: LibraryContext = Depends(library_context)) -> LibraryContext:
    if ctx.user["role"] != "admin":
        raise HTTPException(403, "Only admins can change drive power")
    return ctx
