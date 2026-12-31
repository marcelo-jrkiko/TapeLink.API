"""Drive power commands: `power ...` and the `drive N ...` shortcut."""
from __future__ import annotations

from argparse import ArgumentParser, Namespace, _SubParsersAction

from ...power import PowerError, PowerResult, RmiSettings, build_controller
from ...power.errors import DriveBusyError
from ...power.safety import LinuxTapeUsageCheck
from ..base import CliContext, Command


def _describe(r: PowerResult) -> str:
    conf = "ON" if r.configured_power else "OFF"
    line = f"Drive {r.drive} ({r.host}): configured power {conf}, actual power {r.actual_power}"
    if r.requested:
        line += " (changed)" if r.changed else " (already in requested state)"
    return line


class _PowerBase(Command):
    """Runs a controller action and maps PowerError to exit codes."""

    @staticmethod
    def _controller(ctx: CliContext):
        if ctx.controller_factory:
            return ctx.controller_factory()
        return build_controller(RmiSettings.load())

    def _execute(self, ctx: CliContext, action: str, drive: int, force: bool = False) -> int:
        try:
            controller = self._controller(ctx)
            try:
                if action == "status":
                    result = controller.status(drive)
                elif action == "on":
                    result = controller.power_on(drive)
                else:
                    if force:
                        ctx.warn("--force: Linux tape usage checks are bypassed; powering off a drive in use can lose data")
                    result = controller.power_off(drive, force)
            finally:
                controller.client.close()
        except DriveBusyError as e:
            return ctx.fail(str(e), e.exit_code, details=e.details)
        except PowerError as e:
            return ctx.fail(str(e), e.exit_code)
        for w in result.warnings:
            ctx.warn(w)
        ctx.emit(result.to_dict(), _describe(result))
        return 0


class PowerCommand(_PowerBase):
    name = "power"
    help = "power the tape drive on/off via the library RMI"

    def register(self, sub: _SubParsersAction, common: ArgumentParser) -> None:
        p = sub.add_parser(self.name, help=self.help, parents=[common])
        p.set_defaults(command=self)
        actions = p.add_subparsers(dest="action", required=True, metavar="ACTION")
        for action, text in (("status", "show configured power state"), ("on", "power the drive on"),
                             ("off", "power the drive off")):
            a = actions.add_parser(action, help=text, parents=[common])
            a.add_argument("--drive", type=int, default=1, help="drive number (default 1)")
            if action == "off":
                a.add_argument("--force", action="store_true", help="bypass the Linux tape usage checks")
        actions.add_parser("test-connection", help="log in and read the drive page", parents=[common])
        actions.add_parser("info", help="show settings and local tape devices", parents=[common])

    def run(self, args: Namespace, ctx: CliContext) -> int:
        if args.action == "test-connection":
            return self._test_connection(ctx)
        if args.action == "info":
            return self._info(ctx)
        if args.drive < 1:
            return ctx.fail("Drive numbers start at 1", 2)
        return self._execute(ctx, args.action, args.drive, getattr(args, "force", False))

    def _test_connection(self, ctx: CliContext) -> int:
        try:
            controller = self._controller(ctx)
            try:
                controller.status(1)
            finally:
                controller.client.close()
        except PowerError as e:
            return ctx.fail(str(e), e.exit_code)
        ctx.emit({"status": "success", "host": controller.host}, f"Connection to {controller.host} OK")
        return 0

    def _info(self, ctx: CliContext) -> int:
        try:
            s = RmiSettings.load()
        except PowerError as e:
            return ctx.fail(str(e), e.exit_code)
        devices = LinuxTapeUsageCheck().discover()
        data = {
            "status": "success", "library": "MSL2024", "url": s.base_url, "protocol": s.protocol,
            "verify_ssl": s.verify_ssl, "timeout": s.timeout, "poll_interval": s.poll_interval,
            "poll_timeout": s.poll_timeout, "drive_fields": {str(k): v for k, v in s.drive_fields.items()},
            "log_file": s.log_file or None, "tape_devices": devices.tape, "generic_devices": devices.generic,
        }
        text = "\n".join([
            f"Library:      MSL2024 at {s.base_url} (verify_ssl={s.verify_ssl})",
            f"Drive fields: {data['drive_fields']}",
            f"Polling:      every {s.poll_interval}s, timeout {s.poll_timeout}s",
            f"Log file:     {s.log_file or '(none)'}",
            f"Tape devices: {', '.join(devices.tape) or '(not detected)'}; generic: {', '.join(devices.generic) or '(none)'}",
        ])
        ctx.emit(data, text)
        return 0


class DriveCommand(_PowerBase):
    name = "drive"
    help = "shortcut: drive N on|off|status"

    def register(self, sub: _SubParsersAction, common: ArgumentParser) -> None:
        p = sub.add_parser(self.name, help=self.help, parents=[common])
        p.set_defaults(command=self)
        p.add_argument("drive", type=int)
        p.add_argument("action", choices=["on", "off", "status"])
        p.add_argument("--force", action="store_true", help="bypass the Linux tape usage checks (off only)")

    def run(self, args: Namespace, ctx: CliContext) -> int:
        if args.drive < 1:
            return ctx.fail("Drive numbers start at 1", 2)
        if args.force and args.action != "off":
            return ctx.fail("--force only applies to 'off'", 2)
        return self._execute(ctx, args.action, args.drive, args.force)


_ICON = {"ok": "OK", "warning": "WARN", "error": "ERROR", "info": "INFO"}


def _entry_text(e: dict) -> str:
    tag = _ICON.get(e.get("level") or "")
    return f"{e['text']} [{tag}]" if tag else e["text"]


def _describe_status(d: dict) -> str:
    lines = [f"Library {d['host']}" + (f" (updated {d['updated']})" if d.get("updated") else "")]
    rows = []
    if d.get("status"):
        rows.append(("Status", d["status"]))
    rows += [(f"Drive {x['drive']} status", x) for x in d.get("drives", [])]
    if d.get("slots"):
        s = d["slots"]
        rows.append(("Slots (free/total)", {"text": f"{s['free']}/{s['total']}", "messages": []}))
    if d.get("mailslot"):
        rows.append(("Mailslot", d["mailslot"]))
    if d.get("library_time"):
        rows.append(("Library time", d["library_time"]))
    for label, e in rows:
        lines.append(f"{label + ':':<22}{_entry_text(e)}")
        for m in e.get("messages", []):
            lines.append(f"{'':<22}{_ICON.get(m.get('level') or '', '-')}: {m['text']}")
    return "\n".join(lines)


class StatusCommand(_PowerBase):
    name = "status"
    help = "show the library System Status from the RMI"

    def register(self, sub: _SubParsersAction, common: ArgumentParser) -> None:
        sub.add_parser(self.name, help=self.help, parents=[common]).set_defaults(command=self)

    def run(self, args: Namespace, ctx: CliContext) -> int:
        try:
            controller = self._controller(ctx)
            try:
                data = controller.system_status()
            finally:
                controller.client.close()
        except PowerError as e:
            return ctx.fail(str(e), e.exit_code)
        ctx.emit(data, _describe_status(data))
        return 0
