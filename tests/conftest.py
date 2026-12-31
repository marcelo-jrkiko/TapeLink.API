"""Test environment, set before any app module is imported."""
import os
import tempfile

_dir = tempfile.mkdtemp(prefix="tapelink-tests-")
os.environ["USERS_FILE"] = os.path.join(_dir, "users.json")
os.environ["LIBRARIES_FILE"] = os.path.join(_dir, "no-such-libraries.json")   # forces the legacy single library
os.environ["MOCK_LIBRARY"] = "true"
os.environ["ADMIN_PASSWORD"] = "secret"
os.environ["JWT_SECRET"] = "test-secret"
