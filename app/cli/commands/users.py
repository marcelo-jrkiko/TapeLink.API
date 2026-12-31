"""`tapelib users add|remove|list`: replaces the old manage_users.py."""
from __future__ import annotations

from argparse import ArgumentParser, Namespace, _SubParsersAction

from ..base import CliContext, Command


class UsersCommand(Command):
    name = "users"
    help = "manage web users"

    def register(self, sub: _SubParsersAction, common: ArgumentParser) -> None:
        p = sub.add_parser(self.name, help=self.help, parents=[common])
        p.set_defaults(command=self)
        actions = p.add_subparsers(dest="action", required=True, metavar="ACTION")
        add = actions.add_parser("add", help="create a user or reset its password", parents=[common])
        add.add_argument("username")
        add.add_argument("--role", choices=["admin", "user"], default="user")
        add.add_argument("--password-stdin", action="store_true", help="read the password from stdin")
        rm = actions.add_parser("remove", help="delete a user", parents=[common])
        rm.add_argument("username")
        actions.add_parser("list", help="list users", parents=[common])

    def run(self, args: Namespace, ctx: CliContext) -> int:
        return getattr(self, f"_{args.action}")(args, ctx)

    def _list(self, args, ctx: CliContext) -> int:
        from ... import users  # lazy: importing it loads app.config
        rows = users.list_users()
        ctx.emit({"status": "success", "users": rows}, "\n".join(f"{u['username']}\t{u['role']}" for u in rows))
        return 0

    def _add(self, args, ctx: CliContext) -> int:
        from ... import users
        if args.password_stdin:
            password = ctx.stdin.readline().rstrip("\r\n")
        else:
            password = ctx.prompt_password("Password: ")
            if password != ctx.prompt_password("Repeat: "):
                return ctx.fail("Passwords do not match", 2)
        if not password:
            return ctx.fail("Empty password", 2)
        users.set_user(args.username, password, args.role)
        ctx.emit({"status": "success", "username": args.username, "role": args.role}, f"User '{args.username}' saved")
        return 0

    def _remove(self, args, ctx: CliContext) -> int:
        from ... import users
        if not users.delete_user(args.username):
            return ctx.fail("User not found", 1)
        ctx.emit({"status": "success", "username": args.username}, f"User '{args.username}' removed")
        return 0
