"""Library commands: `power ...`, the `drive N ...` shortcut and `status`. All take `--library KEY`."""
from __future__ import annotations

from argparse import ArgumentParser, Namespace, _SubParsersAction

from ...libraries.errors import DriveBusyError, TapeLinkError
from ...libraries.power.safety import LinuxTapeUsageCheck
from ..base import CliContext, Command


def _library_option(parser: ArgumentParser) -> None:
    parser.add_argument("-l", "--library", metavar="KEY", help="library key (optional when only one is configured)")


def _describe(r: dict) -> str:
    conf = "ON" if r["configured_power"] else "OFF"
    line = f"Drive {r['drive']} ({r['host']}): configured power {conf}, actual power {r['actual_power']}"
    if r["requested"]:
        line += " (changed)" if r["changed"] else " (already in requested state)"
    return line


class _LibraryCommand(Command):
    """Runs an action on a connector and maps TapeLinkError to exit codes."""

    def _with_connector(self, ctx: CliContext, args: Namespace, action) -> int:
        try:
            connector = ctx.connector(getattr(args, "library", None))
            return action(connector)
        except DriveBusyError as e:
            return ctx.fail(str(e), e.exit_code, details=e.details)
        except TapeLinkError as e:
            return ctx.fail(str(e), e.exit_code)

    def _power(self, ctx: CliContext, args: Namespace, action: str, drive: int, force: bool = False) -> int:
        def run(c) -> int:
            if action == "status":
                result = c.get_drive_power(drive)
            elif action == "on":
                result = c.set_drive_power(drive, True)
            else:
                if force:
                    ctx.warn("--force: Linux tape usage checks are bypassed; powering off a drive in use can lose data")
                result = c.set_drive_power(drive, False, force)
            for w in result["warnings"]:
                ctx.warn(w)
            ctx.emit({**result, "library": c.key}, _describe(result))
            return 0
        return self._with_connector(ctx, args, run)


class PowerCommand(_LibraryCommand):
    name = "power"
    help = "power the tape drive on/off via the library's management interface"

    def register(self, sub: _SubParsersAction, common: ArgumentParser) -> None:
        p = sub.add_parser(self.name, help=self.help, parents=[common])
        p.set_defaults(command=self)
        actions = p.add_subparsers(dest="action", required=True, metavar="ACTION")
        for action, text in (("status", "show configured power state"), ("on", "power the drive on"),
                             ("off", "power the drive off")):
            a = actions.add_parser(action, help=text, parents=[common])
            _library_option(a)
            a.add_argument("--drive", type=int, default=1, help="drive number (default 1)")
            if action == "off":
                a.add_argument("--force", action="store_true", help="bypass the Linux tape usage checks")
        for action, text in (("test-connection", "log in to the management interface"),
                             ("info", "show library settings and local tape devices")):
            _library_option(actions.add_parser(action, help=text, parents=[common]))

    def run(self, args: Namespace, ctx: CliContext) -> int:
        if args.action == "test-connection":
            return self._test_connection(ctx, args)
        if args.action == "info":
            return self._info(ctx, args)
        if args.drive < 1:
            return ctx.fail("Drive numbers start at 1", 2)
        return self._power(ctx, args, args.action, args.drive, getattr(args, "force", False))

    def _test_connection(self, ctx: CliContext, args: Namespace) -> int:
        def run(c) -> int:
            host = c.test_connection()
            ctx.emit({"status": "success", "library": c.key, "host": host}, f"Connection to {host} OK")
            return 0
        return self._with_connector(ctx, args, run)

    def _info(self, ctx: CliContext, args: Namespace) -> int:
        def run(c) -> int:
            info = {**c.describe(), **c.diagnostics()}
            devices = LinuxTapeUsageCheck(devices=info.get("tape_devices")).discover()
            data = {"status": "success", **info, "detected_tape_devices": devices.tape,
                    "detected_generic_devices": devices.generic}
            lines = [f"Library:      {c.key} ({c.name}), {c.model}{' [mock]' if c.is_mock else ''}",
                     f"Capabilities: {', '.join(info['capabilities'])}"]
            for k, v in info.get("management", {}).items():
                lines.append(f"  {k + ':':<14}{v}")
            lines.append(f"Tape devices: {', '.join(devices.tape) or '(not detected)'}; "
                         f"generic: {', '.join(devices.generic) or '(none)'}")
            ctx.emit(data, "\n".join(lines))
            return 0
        return self._with_connector(ctx, args, run)


class DriveCommand(_LibraryCommand):
    name = "drive"
    help = "shortcut: drive N on|off|status"

    def register(self, sub: _SubParsersAction, common: ArgumentParser) -> None:
        p = sub.add_parser(self.name, help=self.help, parents=[common])
        p.set_defaults(command=self)
        _library_option(p)
        p.add_argument("drive", type=int)
        p.add_argument("action", choices=["on", "off", "status"])
        p.add_argument("--force", action="store_true", help="bypass the Linux tape usage checks (off only)")

    def run(self, args: Namespace, ctx: CliContext) -> int:
        if args.drive < 1:
            return ctx.fail("Drive numbers start at 1", 2)
        if args.force and args.action != "off":
            return ctx.fail("--force only applies to 'off'", 2)
        return self._power(ctx, args, args.action, args.drive, args.force)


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


class StatusCommand(_LibraryCommand):
    name = "status"
    help = "show the library System Status from its management interface"

    def register(self, sub: _SubParsersAction, common: ArgumentParser) -> None:
        p = sub.add_parser(self.name, help=self.help, parents=[common])
        _library_option(p)
        p.set_defaults(command=self)

    def run(self, args: Namespace, ctx: CliContext) -> int:
        def run(c) -> int:
            data = {"library": c.key, **c.system_status()}
            ctx.emit(data, _describe_status(data))
            return 0
        return self._with_connector(ctx, args, run)
