"""Exceptions of the drive power feature. Each one carries the CLI exit code."""


class PowerError(Exception):
    exit_code = 1


class InvalidArguments(PowerError):
    exit_code = 2


class UnsupportedDriveError(InvalidArguments):
    """The drive number has no documented PWR_ON_<n> mapping."""


class ConfigurationError(PowerError):
    """Missing or invalid MSL_* settings."""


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
    """Unexpected redirect or an HTML page that cannot be interpreted."""
    exit_code = 1


class SessionExpired(RmiProtocolError):
    """Internal: the server asked for a new login."""
