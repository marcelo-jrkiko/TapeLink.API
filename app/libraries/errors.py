"""Exceptions shared by every library module. Each one carries the CLI exit code."""


class TapeLinkError(Exception):
    exit_code = 1


# ---- configuration and lookup ----
class ConfigurationError(TapeLinkError):
    """Missing or invalid library configuration."""


class InvalidArguments(TapeLinkError):
    exit_code = 2


class UnknownLibraryError(InvalidArguments):
    """No library is configured with that key."""


class UnsupportedOperation(InvalidArguments):
    """The library's module does not implement this operation (see connector capabilities)."""


# ---- inventory (changer) ----
class LibraryError(TapeLinkError):
    """The changer failed or returned something that cannot be interpreted."""


class LibraryBusy(LibraryError):
    """The changer is not ready (e.g. moving a tape); status is temporarily unavailable."""


# ---- drive power / management interface ----
class PowerError(TapeLinkError):
    pass


class UnsupportedDriveError(InvalidArguments):
    """The drive number has no known mapping in the management interface."""


class AuthenticationError(PowerError):
    exit_code = 3


class LibraryUnavailable(PowerError):
    """Unreachable, timeout, or a 5xx response."""
    exit_code = 4


class DriveBusyError(PowerError):
    exit_code = 5

    def __init__(self, message: str, details: list[str] | None = None):
        super().__init__(message)
        self.details = details or []


class PowerOperationFailed(PowerError):
    exit_code = 6


class VerificationFailed(PowerError):
    exit_code = 7


class RmiProtocolError(PowerError):
    """Unexpected redirect or a page that cannot be interpreted."""
    exit_code = 1


class SessionExpired(RmiProtocolError):
    """Internal: the server asked for a new login."""
