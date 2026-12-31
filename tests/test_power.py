import io
import json

import pytest
import requests

from app.cli import CliApp
from app.cli.base import CliContext
from app.libraries import LibraryManager
from app.libraries.errors import (
    AuthenticationError, ConfigurationError, DriveBusyError, LibraryUnavailable, UnsupportedDriveError,
    VerificationFailed,
)
from app.libraries.modules.msl2024 import Msl2024Connector, Msl2024RmiClient, Msl2024Settings
from app.libraries.modules.msl2024.parser import parse_drive_config
from app.libraries.inventory import InventoryService
from app.libraries.modules.mock import MockChanger
from app.libraries.power import DrivePowerController, PowerService
from app.libraries.power.safety import CommandResult, LinuxTapeUsageCheck, UsageCheck, UsageReport

# ---------- fake RMI server ----------
class Resp:
    def __init__(self, status=200, text="", headers=None):
        self.status_code, self.text, self.headers = status, text, headers or {}


def page(checked: bool) -> str:
    return f'<form action="/RMUConfigDrive"><input type="checkbox" name="PWR_ON_0"{" checked" if checked else ""}></form>'


LOGIN_HTML = '<form action="/RMULogin"><input type="password" name="password"></form>'


class FakeSession:
    """Behaves like the MSL2024: login sets a flag, config POST toggles the checkbox."""

    def __init__(self, password="pw", powered=True, apply_post=True, expire_after=None):
        self.password, self.powered, self.apply_post = password, powered, apply_post
        self.logged_in, self.calls, self.posts = False, [], []
        self.cookies = requests.cookies.RequestsCookieJar()
        self.expire_after = expire_after  # expire the session after N authenticated requests

    def request(self, method, url, data=None, headers=None, timeout=None, verify=None, allow_redirects=None):
        path = url.split("/", 3)[3]
        self.calls.append((method, "/" + path))
        if path == "login.ssi":
            return Resp(text=LOGIN_HTML)
        if path == "RMULogin":
            if self.cookies.get("cockiecheck1") != "testcookie1":      # the real library needs the JS-set cookies
                return Resp(text="<SCRIPT>alert('Unable to retrieve login cookie  browser may have too many stored cookies');location='logout.ssi';</SCRIPT>")
            self.logged_in = data["password"] == self.password
            if not self.logged_in:
                return Resp(text="<SCRIPT>location='login.ssi';</SCRIPT>")
            return Resp(text='<SCRIPT>document.cookie = "RMU_LEVEL=3";document.cookie = "RMU_LOGIN=9999";'
                             "location='loginlevel3.ssi'; eraseCookie('cockiecheck1');</SCRIPT>")
        if path == "loginlevel3.ssi":
            return Resp(text="<HTML>welcome</HTML>")
        if self.expire_after is not None:
            self.expire_after -= 1
            if self.expire_after < 0:
                self.logged_in, self.expire_after = False, None
        if self.logged_in and self.cookies.get("RMU_LOGIN") != "9999":      # the session lives in the JS-set cookie
            return Resp(text="<SCRIPT>top.location.href='logout.ssi';</SCRIPT>")
        if not self.logged_in:
            return Resp(text=LOGIN_HTML)
        if path == "drive_config.ssi":
            return Resp(text=page(self.powered))
        if path == "RMUConfigDrive":
            self.posts.append(dict(data))
            if self.apply_post:
                self.powered = "PWR_ON_0" in data
            return Resp(text="done")
        return Resp(404)

    def close(self):
        pass


def settings(**kw):
    return Msl2024Settings(host="192.0.2.1", password="pw", **kw)


def controller(session, checks=(), timeout=0.0):
    client = Msl2024RmiClient(settings(), session)
    return DrivePowerController(client, "192.0.2.1", checks, poll_interval=0, poll_timeout=timeout, sleep=lambda s: None)


class Fixed(UsageCheck):
    def __init__(self, busy=False, details=()):
        self.r = UsageReport(busy=busy, details=list(details))

    def check(self):
        return self.r


# ---------- parser / settings ----------
def test_parser_checkbox_states():
    assert parse_drive_config(page(True)).checkboxes == {"PWR_ON_0": True}
    assert parse_drive_config(page(False)).checkboxes == {"PWR_ON_0": False}
    assert parse_drive_config(LOGIN_HTML).is_login_page


def test_parser_checked_attribute_variants():
    for attr in ("checked", 'checked=""', 'checked="checked"', "CHECKED"):
        assert parse_drive_config(f'<input type="checkbox" name="PWR_ON_0" {attr}>').checkboxes["PWR_ON_0"] is True
    assert parse_drive_config('<input type="checkbox" name="PWR_ON_0">').checkboxes["PWR_ON_0"] is False


def test_legacy_settings_file_and_env_override(tmp_path):
    f = tmp_path / "msl.conf"
    f.write_text("# c\nMSL_HOST=10.0.0.5\nMSL_PASSWORD=abc\nMSL_TIMEOUT=7\nMSL_VERIFY_SSL=false\n")
    s = Msl2024Settings.load_legacy(str(f), env={"MSL_TIMEOUT": "9"})
    assert (s.host, s.timeout, s.base_url) == ("10.0.0.5", 9.0, "http://10.0.0.5:80")
    assert "abc" not in repr(s)
    with pytest.raises(ConfigurationError):
        Msl2024Settings.load_legacy(str(tmp_path / "missing"), env={})
    with pytest.raises(UnsupportedDriveError):
        s.field_for(2)


def test_settings_from_mapping():
    s = Msl2024Settings.from_mapping({"host": "h", "password": "x", "protocol": "https", "verify_ssl": "true",
                                      "drive_fields": {"1": "A", "2": "B"}, "status_page": "/s.ssi"})
    assert (s.port, s.verify_ssl, s.status_page) == (443, True, "/s.ssi") and dict(s.drive_fields) == {1: "A", 2: "B"}
    assert "x" not in str(s.public())
    for bad in ({"password": "x"}, {"host": "h"}, {"host": "h", "password": "x", "protocol": "ftp"},
                {"host": "h", "password": "x", "timeout": "abc"}):
        with pytest.raises(ConfigurationError):
            Msl2024Settings.from_mapping(bad)
    assert dict(Msl2024Settings.from_mapping({"host": "h", "password": "x", "drive_fields": "1=X, 3=Z"}).drive_fields) == {1: "X", 3: "Z"}


# ---------- client / controller ----------
def test_power_off_and_on_send_documented_bodies():
    sess = FakeSession(powered=True)
    r = controller(sess).power_off(1)
    assert r.changed and r.configured_power is False and r.actual_power == "unknown"
    assert sess.posts[-1] == {"rf": "2", "submit": "Submit"}
    r = controller(sess).power_on(1)
    assert r.configured_power is True
    assert sess.posts[-1] == {"rf": "2", "submit": "Submit", "PWR_ON_0": "on"}


def test_already_in_state_does_not_post():
    sess = FakeSession(powered=True)
    r = controller(sess).power_on(1)
    assert not r.changed and sess.posts == []


def test_wrong_password():
    with pytest.raises(AuthenticationError):
        controller(FakeSession(password="other")).status(1)


def test_unreachable_and_timeout():
    class Boom:
        def __init__(self, exc):
            self.exc = exc

        def request(self, *a, **k):
            raise self.exc

    with pytest.raises(LibraryUnavailable):
        controller(Boom(requests.exceptions.ConnectionError())).status(1)
    with pytest.raises(LibraryUnavailable, match="Timeout"):
        controller(Boom(requests.exceptions.ConnectTimeout())).status(1)


def test_session_expiry_relogs_once():
    sess = FakeSession(expire_after=2)  # login verification + first read ok, then expires
    c = controller(sess)
    assert c.status(1).configured_power is True
    c.client.read_configured_power(1)
    assert [x for x in sess.calls if x[1] == "/RMULogin"].__len__() == 2


def test_not_applied_raises_verification_failed_without_resubmitting():
    sess = FakeSession(powered=True, apply_post=False)
    with pytest.raises(VerificationFailed):
        controller(sess).power_off(1)
    assert len(sess.posts) == 1


def test_uncertain_post_rechecks_config():
    class Flaky(FakeSession):
        def request(self, method, url, **kw):
            r = super().request(method, url, **kw)
            if method == "POST" and url.endswith("RMUConfigDrive"):
                raise requests.exceptions.ReadTimeout()
            return r

    sess = Flaky(powered=True)
    r = controller(sess).power_off(1)
    assert r.configured_power is False and r.warnings and len(sess.posts) == 1


def test_busy_blocks_off_unless_forced():
    sess = FakeSession(powered=True)
    busy = Fixed(True, ["/dev/st0 is open: tar"])
    with pytest.raises(DriveBusyError) as e:
        controller(sess, [busy]).power_off(1)
    assert sess.posts == [] and e.value.details
    r = controller(sess, [busy]).power_off(1, force=True)
    assert r.forced and r.configured_power is False and "FORCED" in r.warnings[0]


def test_busy_does_not_block_on():
    sess = FakeSession(powered=False)
    assert controller(sess, [Fixed(True, ["x"])]).power_on(1).configured_power is True


def test_unsupported_drive():
    with pytest.raises(UnsupportedDriveError):
        controller(FakeSession()).status(2)


# ---------- linux safety ----------
def test_linux_check(tmp_path):
    st = tmp_path / "sys/scsi_tape/st0/device/scsi_generic/sg2"
    st.mkdir(parents=True)
    (tmp_path / "sys/scsi_tape/st0l").mkdir()
    calls = []

    def run(argv):
        calls.append(argv)
        if argv[0] == "fuser" and argv[-1] == "/dev/st0":
            return CommandResult(0, "", "USER PID ACCESS COMMAND\nroot 12 F.... tar")
        if argv[0] == "fuser":
            return CommandResult(1, "", "")
        return CommandResult(0, "", "")

    rep = LinuxTapeUsageCheck(run, sysfs=str(tmp_path / "sys"), dev="/dev").check()
    assert rep.busy and "tar" in rep.details[0]
    assert ["sg_turs", "/dev/sg2"] in calls
    assert not any("st0l" in " ".join(c) for c in calls)


def test_linux_check_no_device_is_warning(tmp_path):
    rep = LinuxTapeUsageCheck(lambda a: None, sysfs=str(tmp_path), dev="/dev").check()
    assert not rep.busy and "not detected" in rep.warnings[0]


# ---------- CLI ----------
def connector(sess, checks=(), key="main"):
    """MSL2024 connector whose RMI client talks to a fake session."""
    from app.libraries.power.safety import LibraryActivityCheck
    c = Msl2024Connector.__new__(Msl2024Connector)
    inv = InventoryService(MockChanger("mock"))
    service = PowerService(lambda: Msl2024RmiClient(settings(), sess), "192.0.2.1",
                           controller_builder=lambda drive: controller(sess, checks))
    Msl2024Connector.__init__(c, key, "Test", inv, service)
    return c


def run_cli(argv, sess=None, checks=(), stdin="", connectors=None):
    out, err = io.StringIO(), io.StringIO()
    sess = sess or FakeSession()
    ctx = CliContext(out=out, err=err, stdin=io.StringIO(stdin),
                     manager=LibraryManager.with_connectors(connectors or [connector(sess, checks)]))
    code = CliApp().run(argv, ctx)
    return code, out.getvalue(), err.getvalue(), sess


def test_cli_json_status_and_actions():
    code, out, _, _ = run_cli(["--json", "power", "status"])
    d = json.loads(out)
    assert code == 0 and d["configured_power"] is True and d["actual_power"] == "unknown" and d["drive"] == 1
    code, out, _, s = run_cli(["drive", "1", "off", "--json"])
    assert code == 0 and json.loads(out)["configured_power"] is False and not s.powered


def test_cli_exit_codes():
    assert run_cli(["power", "on"], FakeSession(password="x"))[0] == 3
    assert run_cli(["power", "off"], checks=[Fixed(True, ["busy"])])[0] == 5
    code, _, err, _ = run_cli(["power", "off", "--force"], checks=[Fixed(True, ["busy"])])
    assert code == 0 and "--force" in err
    assert run_cli(["power", "status", "--drive", "2"])[0] == 2
    assert run_cli(["power", "status", "--drive", "0"])[0] == 2
    assert run_cli(["bogus"])[0] == 2
    assert run_cli(["drive", "1", "on", "--force"])[0] == 2
    code, out, _, _ = run_cli(["--json", "power", "off"], FakeSession(apply_post=False))
    assert code == 7 and json.loads(out)["status"] == "error"


def test_cli_users(tmp_path, monkeypatch):
    from app import config
    monkeypatch.setattr(config, "USERS_FILE", str(tmp_path / "u.json"))
    assert run_cli(["users", "add", "bob", "--role", "admin", "--password-stdin"], stdin="pw1\n")[0] == 0
    code, out, _, _ = run_cli(["users", "list", "--json"])
    assert json.loads(out)["users"] == [{"username": "bob", "role": "admin", "access": {}, "api_tokens": 0}]
    assert run_cli(["users", "remove", "bob"])[0] == 0
    assert run_cli(["users", "remove", "bob"])[0] == 1


# ---------- API (mock library) ----------
def test_api_power_mock():
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        assert c.get("/api/libraries/default/drives/1/power").status_code == 401
        t = c.post("/api/auth/login", json={"username": "admin", "password": "secret"}).json()["access_token"]
        h = {"Authorization": "Bearer " + t}
        p = "/api/libraries/default/drives/%d/power"
        assert c.get(p % 1, headers=h).json()["configured_power"] is True
        r = c.post(p % 1, json={"state": "off"}, headers=h)
        assert r.status_code == 200 and r.json()["configured_power"] is False and r.json()["library"] == "default"
        assert c.get(p % 1, headers=h).json()["configured_power"] is False
        assert c.post(p % 1, json={"state": "on"}, headers=h).json()["configured_power"] is True
        assert c.get(p % 2, headers=h).status_code == 404
        assert c.post(p % 1, json={"state": "x"}, headers=h).status_code == 422
        from app import users
        users.set_user("plain", "pw", "user", {"default": ["*"]})
        t2 = c.post("/api/auth/login", json={"username": "plain", "password": "pw"}).json()["access_token"]
        assert c.post(p % 1, json={"state": "off"}, headers={"Authorization": "Bearer " + t2}).status_code == 403


# ---------- system status page ----------
STATUS_HTML = """<table class="dataTable"><tbody><tr class="captionRow"><th colspan="2">System Status</th></tr>
<tr><td colspan="2"><a href="javascript: x()">View Legend</a></td></tr>
<tr><td colspan="2">Updated: <script language="javascript">getClock()</script>Friday,12/18/2026 23:18:50</td></tr>
<tr><td><b>Status</b></td><td><img src="status_ok.gif"> Ready</td></tr>
<tr><td><b>Drive 1 Status</b></td><td><img src="status_ok.gif"> Ready</td></tr>
<tr><td><b>Slots (Free/Total)</b></td><td>19/23</td></tr>
<tr><td><b>Mailslot</b></td><td>Closed</td></tr>
<tr><td><b>Library Time</b></td><td>12/18/26 23:18<br><img src="status_warn.gif">Timeserver not available!</td></tr>
</tbody></table>"""


def test_parse_system_status():
    from app.libraries.modules.msl2024.parser import parse_system_status
    d = parse_system_status(STATUS_HTML)
    assert d["found"] and d["updated"] == "Friday,12/18/2026 23:18:50"
    assert (d["status"]["text"], d["status"]["level"]) == ("Ready", "ok")
    assert d["drives"] == [{"drive": 1, "text": "Ready", "level": "ok", "messages": []}]
    assert d["slots"] == {"free": 19, "total": 23}
    assert d["mailslot"]["text"] == "Closed"
    lt = d["library_time"]
    assert lt["text"] == "12/18/26 23:18" and lt["level"] is None
    assert lt["messages"] == [{"level": "warning", "text": "Timeserver not available!"}]
    assert not parse_system_status("<html>nope</html>")["found"]


def test_status_endpoint():
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        assert c.get("/api/libraries/default/status").status_code == 401
        t = c.post("/api/auth/login", json={"username": "admin", "password": "secret"}).json()["access_token"]
        r = c.get("/api/libraries/default/status", headers={"Authorization": "Bearer " + t})
        assert r.status_code == 200
        assert r.json()["status"]["text"] == "Ready" and r.json()["drives"][0]["drive"] == 1


def test_cli_status():
    class Sess(FakeSession):
        def request(self, method, url, **kw):
            if url.endswith("/left.ssi") and self.logged_in:
                return Resp(text=STATUS_HTML)
            return super().request(method, url, **kw)
    code, out, _, _ = run_cli(["status"], Sess())
    assert code == 0 and "Slots (free/total):" in out and "19/23" in out
    assert "Ready [OK]" in out and "WARN: Timeserver not available!" in out
    code, out, _, _ = run_cli(["--json", "status"], Sess())
    assert code == 0 and json.loads(out)["slots"] == {"free": 19, "total": 23}
    assert run_cli(["status"], Sess(password="x"))[0] == 3


def test_cli_verbose_debug_log():
    class Sess(FakeSession):
        def request(self, method, url, **kw):
            if url.endswith("/left.ssi") and self.logged_in:
                return Resp(text=STATUS_HTML)
            return super().request(method, url, **kw)
    code, out, err, _ = run_cli(["status", "--verbose"], Sess())
    assert code == 0 and "DEBUG tapelib.power: HTTP GET" in err and "/left.ssi -> 200" in err
    assert "Parsed status: found=True" in err and "pw" not in err.replace("power", "")
    assert "Ready [OK]" in out and "DEBUG" not in out
    assert "DEBUG" not in run_cli(["status"], Sess())[2]
    assert "DEBUG" in run_cli(["-v", "--json", "status"], Sess())[2]


def test_parse_frame_sources():
    from app.libraries.modules.msl2024.parser import parse_frame_sources
    html = ('<FRAMESET><FRAME name="header" src="header.ssi"><FRAME name="left" noresize src="left.ssi" target="main">'
            '<FRAME name="main" src="loader_information.ssi"><FRAME src="left.ssi"></FRAMESET>')
    assert parse_frame_sources(html) == ["header.ssi", "left.ssi", "loader_information.ssi"]


LEFT_SSI_HTML = """<html><head><script>var x = "<tr><td>a</td></tr>";</script></head><body class="left">
<div class="greyPanel"><table class="dataTable"><tbody><tr class="captionRow"><th colspan="2">System Status</th></tr>
<tr class="altRowColor"><td colspan="2"><a href="javascript: openStatusIconDescriptions()">View Legend</a></td></tr>
<tr><td colspan="2">Updated: <script language="javascript">getClock()</script>Friday,12/18/2026 23:54:31</td>
</tr>
<tr><td><b>Status</b></td>	<td><img src="status_ok.gif"> Ready</td></tr>
<tr class="altRowColor"><td><b>Drive 1 Status</b></td>	<td><img src="status_ok.gif"> Ready</td></tr>
<tr><td><b>Slots (Free/Total)</b></td>	<td>19/23</td></tr>
<tr class="altRowColor"><td><b>Mailslot</b></td>	<td>Closed</td></tr>
<tr><td><b>Library Time</b></td>	<td>12/18/26 23:54<br><img src="status_warn.gif">Timeserver not available!</td></tr>
</tbody></table></div></body></html>"""


def test_parse_system_status_real_left_ssi():
    from app.libraries.modules.msl2024.parser import parse_system_status
    d = parse_system_status(LEFT_SSI_HTML)
    assert d["found"]
    assert d["updated"] == "Friday,12/18/2026 23:54:31"
    assert d["status"]["text"] == "Ready" and d["status"]["level"] == "ok"
    assert d["drives"][0]["drive"] == 1
    assert d["slots"] == {"free": 19, "total": 23}
    assert d["mailslot"]["text"] == "Closed"
    assert d["library_time"]["messages"] == [{"level": "warning", "text": "Timeserver not available!"}]


def test_parse_frame_sources_iframe():
    from app.libraries.modules.msl2024.parser import parse_frame_sources
    assert parse_frame_sources('<body><IFRAME id="x" src=\'left.ssi\'></IFRAME></body>') == ["left.ssi"]


def test_cli_verbose_logs_response_bodies_even_with_log_file(tmp_path, monkeypatch):
    monkeypatch.setenv("MSL_LOG_FILE", str(tmp_path / "msl.log"))
    class Sess(FakeSession):
        def request(self, method, url, **kw):
            if url.endswith("/left.ssi") and self.logged_in:
                return Resp(text=STATUS_HTML)
            return super().request(method, url, **kw)
    code, _, err, _ = run_cli(["status", "-v"], Sess())
    assert code == 0 and "response body" in err and "Slots (Free/Total)" in err
    assert "form fields: adminpassword, login, password" in err


def test_login_sets_cookie_checks_and_detects_logout_redirect():
    sess = FakeSession()
    Msl2024RmiClient(settings(), sess).login()
    assert sess.logged_in and sess.cookies.get("cockiecheck3") == "testcookie3"
    assert sess.cookies.get("RMU_LOGIN") == "9999" and ("GET", "/loginlevel3.ssi") in sess.calls

    class Bounce(FakeSession):          # library that answers every protected page with the logout redirect
        def request(self, method, url, **kw):
            r = super().request(method, url, **kw)
            if not self.logged_in and not url.endswith(("login.ssi", "RMULogin")):
                return Resp(text="<SCRIPT>top.location.href='logout.ssi';</SCRIPT>")
            return r
    with pytest.raises(AuthenticationError):
        Msl2024RmiClient(settings(), Bounce(password="x")).login()
