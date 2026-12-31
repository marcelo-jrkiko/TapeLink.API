"""`tapelib users ...`: accounts, per-library tape access and API tokens."""
from __future__ import annotations

from argparse import ArgumentParser, Namespace, _SubParsersAction

from ...access import AccessSpecError, parse_access_specs
from ..base import CliContext, Command

ACCESS_HELP = ("LIBRARY[=TAPES]: a library key (or * for all libraries), optionally followed by comma separated "
               "tape barcode patterns (default: all tapes), e.g. main  |  main=ABC*,KRS001L5  |  '*'")


def _format_access(access) -> str:
    if access is None:
        return "all libraries, all tapes (legacy)"
    if not access:
        return "none"
    return "; ".join(f"{lib}: {', '.join(p)}" for lib, p in access.items())


class UsersCommand(Command):
    name = "users"
    help = "manage web users, their library/tape access and API tokens"

    def register(self, sub: _SubParsersAction, common: ArgumentParser) -> None:
        p = sub.add_parser(self.name, help=self.help, parents=[common])
        p.set_defaults(command=self)
        actions = p.add_subparsers(dest="action", required=True, metavar="ACTION")

        add = actions.add_parser("add", help="create a user or reset its password", parents=[common])
        add.add_argument("username")
        add.add_argument("--role", choices=["admin", "user"], default="user")
        add.add_argument("--password-stdin", action="store_true", help="read the password from stdin")
        add.add_argument("--access", action="append", default=None, metavar="SPEC", help=ACCESS_HELP + ". Repeatable")

        rm = actions.add_parser("remove", help="delete a user", parents=[common])
        rm.add_argument("username")
        actions.add_parser("list", help="list users", parents=[common])

        acc = actions.add_parser("access", help="show or change which libraries and tapes a user may use",
                                 parents=[common])
        acc.add_argument("username")
        acc.add_argument("--set", action="append", metavar="SPEC", help="replace all rules. " + ACCESS_HELP)
        acc.add_argument("--grant", action="append", metavar="SPEC", help="add or replace the rule of a library")
        acc.add_argument("--revoke", action="append", metavar="LIBRARY", help="remove the rule of a library")
        acc.add_argument("--clear", action="store_true", help="remove every rule (no access)")

        tok = actions.add_parser("token", help="manage API tokens", parents=[common])
        tactions = tok.add_subparsers(dest="token_action", required=True, metavar="TOKEN_ACTION")
        create = tactions.add_parser("create", help="create a token (shown once)", parents=[common])
        create.add_argument("username")
        create.add_argument("--name", default="", help="label")
        create.add_argument("--expires-days", type=float, default=None, help="lifetime in days (default: never)")
        tlist = tactions.add_parser("list", help="list a user's tokens", parents=[common])
        tlist.add_argument("username")
        trevoke = tactions.add_parser("revoke", help="delete a token", parents=[common])
        trevoke.add_argument("username")
        trevoke.add_argument("token_id")

    def run(self, args: Namespace, ctx: CliContext) -> int:
        try:
            if args.action == "token":
                return getattr(self, f"_token_{args.token_action}")(args, ctx)
            return getattr(self, f"_{args.action}")(args, ctx)
        except AccessSpecError as e:
            return ctx.fail(str(e), 2)

    def _list(self, args, ctx: CliContext) -> int:
        from ... import users  # lazy: importing it loads app.config
        rows = users.list_users()
        ctx.emit({"status": "success", "users": rows},
                 "\n".join(f"{u['username']}\t{u['role']}\t{_format_access(u['access'])}\t{u['api_tokens']} token(s)"
                           for u in rows))
        return 0

    def _add(self, args, ctx: CliContext) -> int:
        from ... import users
        access = parse_access_specs(args.access) if args.access else None
        if args.password_stdin:
            password = ctx.stdin.readline().rstrip("\r\n")
        else:
            password = ctx.prompt_password("Password: ")
            if password != ctx.prompt_password("Repeat: "):
                return ctx.fail("Passwords do not match", 2)
        if not password:
            return ctx.fail("Empty password", 2)
        existing = users.get_user(args.username)
        users.set_user(args.username, password, args.role, access)
        if args.role == "user" and access is None and (existing is None or existing.get("access") == {}):
            ctx.warn(f"'{args.username}' has no library access yet: use 'users access {args.username} --grant LIBRARY'")
        ctx.emit({"status": "success", "username": args.username, "role": args.role}, f"User '{args.username}' saved")
        return 0

    def _remove(self, args, ctx: CliContext) -> int:
        from ... import users
        if not users.delete_user(args.username):
            return ctx.fail("User not found", 1)
        ctx.emit({"status": "success", "username": args.username}, f"User '{args.username}' removed")
        return 0

    def _access(self, args, ctx: CliContext) -> int:
        from ... import users
        user = users.get_user(args.username)
        if user is None:
            return ctx.fail("User not found", 1)
        changing = args.set is not None or args.grant or args.revoke or args.clear
        current = user.get("access")
        if changing:
            if args.set is not None and (args.grant or args.revoke or args.clear):
                return ctx.fail("--set cannot be combined with --grant, --revoke or --clear", 2)
            if args.set is not None:
                new = parse_access_specs(args.set)
            else:
                new = {} if args.clear else dict(current if current is not None else {"*": ["*"]})
                new.update(parse_access_specs(args.grant or []))
                for lib in args.revoke or []:
                    new.pop(lib, None)
            users.set_access(args.username, new)
            current = new
            if user.get("role") == "admin":
                ctx.warn("admins can use every library and tape regardless of these rules")
        ctx.emit({"status": "success", "username": args.username, "role": user.get("role", "user"), "access": current},
                 f"{args.username}: {_format_access(current)}")
        return 0

    def _token_create(self, args, ctx: CliContext) -> int:
        from ... import users
        try:
            created = users.create_api_token(args.username, args.name, args.expires_days)
        except ValueError as e:
            return ctx.fail(str(e), 2)
        if created is None:
            return ctx.fail("User not found", 1)
        token, meta = created
        ctx.emit({"status": "success", "username": args.username, "token": token, **meta},
                 f"{token}\n(token id {meta['id']}; store it now, it cannot be shown again)")
        return 0

    def _token_list(self, args, ctx: CliContext) -> int:
        from ... import users
        rows = users.list_api_tokens(args.username)
        if rows is None:
            return ctx.fail("User not found", 1)
        ctx.emit({"status": "success", "username": args.username, "tokens": rows},
                 "\n".join(f"{t['id']}\t{t['name'] or '-'}\tcreated {t['created_at']}\texpires {t['expires_at'] or 'never'}"
                           for t in rows))
        return 0

    def _token_revoke(self, args, ctx: CliContext) -> int:
        from ... import users
        if not users.revoke_api_token(args.username, args.token_id):
            return ctx.fail("User or token not found", 1)
        ctx.emit({"status": "success", "username": args.username, "token_id": args.token_id},
                 f"Token {args.token_id} revoked")
        return 0
