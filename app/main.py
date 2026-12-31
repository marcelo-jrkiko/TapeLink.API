import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from . import config, users
from .libraries import LibraryManager
from .libraries import errors as lib_errors
from .routes import auth as auth_routes
from .routes import libraries as library_routes

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if config.JWT_SECRET_GENERATED:
        logging.getLogger("tapelib").warning("JWT_SECRET not set: using a random secret, tokens are invalidated on restart")
    users.bootstrap_admin()
    if not hasattr(app.state, "libraries"):
        app.state.libraries = LibraryManager.from_config()
    app.state.libraries.start()
    try:
        yield
    finally:
        app.state.libraries.stop()


app = FastAPI(title="TapeLink API", version="2.0.0", lifespan=lifespan)
app.include_router(auth_routes.router)
app.include_router(library_routes.router)


@app.get("/api/health")
def health():
    return {"status": "ok"}


def http_status(e: lib_errors.TapeLinkError) -> int:
    if isinstance(e, lib_errors.UnknownLibraryError | lib_errors.UnsupportedDriveError):
        return 404
    if isinstance(e, lib_errors.UnsupportedOperation):
        return 501
    if isinstance(e, lib_errors.DriveBusyError):
        return 409
    if isinstance(e, lib_errors.ConfigurationError):
        return 503
    # 502, not 401: a library login failure must not log the web user out.
    return 502


@app.exception_handler(lib_errors.TapeLinkError)
async def tapelink_error_handler(_: Request, e: lib_errors.TapeLinkError):
    if isinstance(e, lib_errors.DriveBusyError):
        return JSONResponse({"detail": {"message": str(e), "details": e.details}}, status_code=409)
    return JSONResponse({"detail": str(e)}, status_code=http_status(e))
