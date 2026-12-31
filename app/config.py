import logging
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

log = logging.getLogger("tapelib")

# Load <app root>/.env (the directory containing the `app` package), regardless
# of the current working directory. Variables already set in the environment win.
APP_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(APP_ROOT / ".env", override=False)


def _bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


USERS_FILE = os.getenv("USERS_FILE", "users.json")
# Library definitions: see app/libraries/definitions.py. When the file does not exist, one library
# ("default") is built from the legacy variables below.
LIBRARIES_FILE = os.getenv("LIBRARIES_FILE", "libraries.json")

# Legacy single-library variables (only used when LIBRARIES_FILE does not exist).
CHANGER_DEVICE = os.getenv("CHANGER_DEVICE", "/dev/sg3")
# MOCK_LIBRARY: "true" forces simulation, "false" forces real device,
# unset means simulate only when the changer device does not exist.
MOCK_LIBRARY = _bool("MOCK_LIBRARY", not os.path.exists(CHANGER_DEVICE))
MTX_TIMEOUT = int(os.getenv("MTX_TIMEOUT", "60"))
MOCK_INTERVAL_SECONDS = float(os.getenv("MOCK_INTERVAL_SECONDS", "30"))
STATUS_CACHE_SECONDS = float(os.getenv("STATUS_CACHE_SECONDS", "5"))

JWT_ALGORITHM = "HS256"
TOKEN_TTL_MINUTES = int(os.getenv("TOKEN_TTL_MINUTES", "60"))
JWT_SECRET = os.getenv("JWT_SECRET")
JWT_SECRET_GENERATED = not JWT_SECRET
if not JWT_SECRET:
    JWT_SECRET = secrets.token_hex(32)    # the API warns about this at startup

ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
