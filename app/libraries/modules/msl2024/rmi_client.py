"""HTTP client of the MSL2024 RMI (Remote Management Interface)."""
from __future__ import annotations

import logging
import re
import time
from typing import Optional

import requests

from ...errors import (
    AuthenticationError, LibraryUnavailable, RmiProtocolError,
    SessionExpired, UnsupportedDriveError,
)
from ...power.client import ManagementClient
from .parser import parse_drive_config, parse_frame_sources, parse_system_status
from .settings import Msl2024Settings

log = logging.getLogger("tapelib.power")


class Msl2024RmiClient(ManagementClient):
    """HTTP client for the MSL2024 RMI (firmware 6.40 captures)."""
    MODEL_LABEL = "MSL2024"

    LOGIN_PAGE = "/login.ssi"
    LOGIN_ACTION = "/RMULogin"
    DRIVE_PAGE = "/drive_config.ssi"
    DRIVE_ACTION = "/RMUConfigDrive"
    # The login form's onSubmit script sets these cookies; the library rejects the login without them.
    COOKIE_CHECKS = {"cockiecheck1": "testcookie1", "cockiecheck2": "testcookie2", "cockiecheck3": "testcookie3"}
    _LOGOUT_REDIRECT = re.compile(r"location(?:\.href)?\s*=\s*['\"]logout\.ssi", re.I)
    _JS_COOKIE = re.compile(r"""document\.cookie\s*=\s*["']([\w.\-]+)=([^"';]*)""")
    _JS_LOCATION = re.compile(r"""(?<![\w.])location(?:\.href)?\s*=\s*["']([\w.\-]+\.ssi)["']""", re.I)
    BODY_LOG_LIMIT = 50000      # max response-body characters written to the debug log

    def __init__(self, settings: Msl2024Settings, session: Optional[requests.Session] = None):
        self.s = settings
        self._http = session or requests.Session()   # cookies live only in this object
        self._logged_in = False

    # ---- transport ----
    def _raw(self, method: str, path: str, data: Optional[dict] = None, referer: Optional[str] = None):
        headers = {"Referer": self.s.base_url + referer} if referer else {}
        if data:    # field names only: values include the password
            log.debug("HTTP %s %s form fields: %s", method, path, ", ".join(sorted(data)))
        log.debug("HTTP %s %s%s (timeout %ss, verify_ssl=%s)", method, self.s.base_url, path,
                  self.s.timeout, self.s.verify_ssl)
        started = time.monotonic()
        try:
            r = self._http.request(
                method, self.s.base_url + path, data=data, headers=headers,
                timeout=self.s.timeout, verify=self.s.verify_ssl, allow_redirects=False,
            )
            log.debug("HTTP %s %s -> %s, %d bytes, %.0f ms", method, path, r.status_code,
                      len(getattr(r, "text", "") or ""), (time.monotonic() - started) * 1000)
            if log.isEnabledFor(logging.DEBUG):
                body = getattr(r, "text", "") or ""
                log.debug("HTTP %s %s response body (%d chars%s):\n%s", method, path, len(body),
                          f", truncated to {self.BODY_LOG_LIMIT}" if len(body) > self.BODY_LOG_LIMIT else "",
                          body[:self.BODY_LOG_LIMIT])
            return r
        except requests.exceptions.Timeout as e:
            log.debug("HTTP %s %s timed out after %.1fs", method, path, time.monotonic() - started)
            raise LibraryUnavailable(f"Timeout talking to {self.s.host}") from e
        except requests.exceptions.RequestException as e:
            log.debug("HTTP %s %s failed: %r", method, path, e)
            raise LibraryUnavailable(f"Library {self.s.host} unreachable: {type(e).__name__}") from e

    def _request(self, method: str, path: str, data: Optional[dict] = None, referer: Optional[str] = None):
        """Authenticated request. Re-logs in once if the session expired (the page was not processed)."""
        for attempt in (1, 2):
            try:
                return self._checked(self._raw(method, path, data, referer), path)
            except SessionExpired:
                if attempt == 2 or not self._logged_in:
                    raise AuthenticationError("Session expired and re-authentication failed") from None
                log.info("RMI session expired, logging in again")
                log.debug("Session expired on %s", path)
                self.login()

    def _checked(self, r, path: str):
        if r.status_code in (401, 403):
            raise SessionExpired(f"HTTP {r.status_code}")
        if 300 <= r.status_code < 400:
            if "login" in r.headers.get("Location", "").lower():
                raise SessionExpired("redirected to login")
            raise RmiProtocolError(f"Unexpected redirect (HTTP {r.status_code}) from {path}")
        if r.status_code >= 500:
            raise LibraryUnavailable(f"Library returned HTTP {r.status_code}")
        if r.status_code != 200:
            raise RmiProtocolError(f"Unexpected HTTP {r.status_code} from {path}")
        if parse_drive_config(r.text).is_login_page:
            raise SessionExpired("login page returned")
        if self._LOGOUT_REDIRECT.search(r.text or ""):      # no valid session: the page bounces to logout.ssi
            raise SessionExpired("redirected to logout")
        return r

    # ---- operations ----
    def login(self) -> None:
        log.info("Connecting to %s", self.s.base_url)
        self._logged_in = False
        r = self._raw("GET", self.LOGIN_PAGE)           # initialise the session cookies
        if r.status_code >= 500:
            raise LibraryUnavailable(f"Library returned HTTP {r.status_code}")
        for name, value in self.COOKIE_CHECKS.items():      # what the browser's CheckCookiesEnabled() does
            self._http.cookies.set(name, value, path="/")
        r = self._raw("POST", self.LOGIN_ACTION, referer=self.LOGIN_PAGE, data={
            "user_level": self.s.user_level,
            "password": self.s.password,
            "adminpassword": "",
            "servicepassword": "",
            "login": "Log in",
        })
        if r.status_code in (401, 403):
            log.warning("Authentication rejected (HTTP %s)", r.status_code)
            raise AuthenticationError("Authentication rejected by the library")
        if r.status_code >= 500:
            raise LibraryUnavailable(f"Library returned HTTP {r.status_code}")
        self._apply_login_script(r.text or "")
        if "Unable to retrieve login cookie" in (r.text or ""):
            log.warning("Authentication failed (library could not read the login cookie)")
            raise AuthenticationError("Authentication failed: the library did not accept the login cookies")
        # The success criterion is that the protected page is readable and is not the login form.
        try:
            self._checked(self._raw("GET", self.DRIVE_PAGE), self.DRIVE_PAGE)
        except SessionExpired:
            log.warning("Authentication failed (drive page not accessible)")
            raise AuthenticationError("Authentication failed: wrong password or no session cookie") from None
        self._logged_in = True
        log.info("Authentication succeeded")

    def _apply_login_script(self, html: str) -> None:
        """Do what the browser does with the login reply: store the cookies it sets via JS, then follow its redirect."""
        cookies = self._JS_COOKIE.findall(html)
        for name, value in cookies:
            self._http.cookies.set(name, value, path="/")
        log.debug("Cookies set by the login page script: %s", ", ".join(n for n, _ in cookies) or "none")
        m = self._JS_LOCATION.search(html)
        if m and m.group(1).lower() != "logout.ssi":
            log.debug("Following login redirect to /%s", m.group(1))
            self._raw("GET", "/" + m.group(1), referer=self.LOGIN_ACTION)
    def read_configured_power(self, drive: int) -> bool:
        name = self.s.field_for(drive)
        page = parse_drive_config(self._request("GET", self.DRIVE_PAGE).text)
        if name not in page.checkboxes:
            raise RmiProtocolError(f"Checkbox {name} not found in {self.DRIVE_PAGE}: drive configuration unavailable")
        return page.checkboxes[name]

    def submit_configured_power(self, drive: int, on: bool) -> None:
        name = self.s.field_for(drive)
        data = {"rf": "2", "submit": "Submit"}
        if on:
            data[name] = "on"           # an absent checkbox means OFF
        self._request("POST", self.DRIVE_ACTION, data=data, referer=self.DRIVE_PAGE)

    def read_system_status(self) -> dict:
        log.debug("Reading System Status from %s", self.s.status_page)
        html = self._request("GET", self.s.status_page).text
        data = parse_system_status(html)
        if not data["found"]:
            # The page may be a frameset: look for the table in its frames (e.g. left.ssi).
            base = self.s.status_page.rsplit("/", 1)[0]
            for src in parse_frame_sources(html):
                path = src if src.startswith("/") else f"{base}/{src}"
                log.debug("No status table in page; trying frame %s", path)
                candidate = parse_system_status(self._request("GET", path).text)
                if candidate["found"]:
                    data = candidate
                    break
        found = data.pop("found")
        log.debug("Parsed status: found=%s, status=%r, drives=%d, slots=%r, other rows=%s",
                  found, (data["status"] or {}).get("text"), len(data["drives"]), data["slots"], list(data["other"]))
        if not found:
            raise RmiProtocolError(f"System status table not found in {self.s.status_page}")
        return data

    def close(self) -> None:
        self._http.close()
        self._logged_in = False
