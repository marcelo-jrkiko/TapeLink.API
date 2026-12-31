"""`tapelib libraries list|types`."""
from __future__ import annotations

from argparse import ArgumentParser, Namespace, _SubParsersAction

from ...libraries import LibraryManager, available_modules, get_module
from ...libraries.errors import TapeLinkError
from ..base import CliContext, Command


class LibrariesCommand(Command):
    name = "libraries"
    help = "list configured libraries and supported library types"

    def register(self, sub: _SubParsersAction, common: ArgumentParser) -> None:
        p = sub.add_parser(self.name, help=self.help, parents=[common])
        p.set_defaults(command=self)
        actions = p.add_subparsers(dest="action", required=True, metavar="ACTION")
        actions.add_parser("list", help="configured libraries", parents=[common])
        actions.add_parser("types", help="library types this installation supports", parents=[common])

    def run(self, args: Namespace, ctx: CliContext) -> int:
        try:
            return getattr(self, f"_{args.action}")(ctx)
        except TapeLinkError as e:
            return ctx.fail(str(e), e.exit_code)

    def _list(self, ctx: CliContext) -> int:
        if ctx.manager is None:
            ctx.manager = LibraryManager.from_config()
        rows = []
        for key in ctx.manager.keys():
            d = ctx.manager.definition(key)
            rows.append({"key": key, "name": d.name, "type": d.type})
        ctx.emit({"status": "success", "libraries": rows},
                 "\n".join(f"{r['key']}\t{r['type']}\t{r['name']}" for r in rows))
        return 0

    def _types(self, ctx: CliContext) -> int:
        rows = [{"type": t, "label": get_module(t).label, "description": get_module(t).description}
                for t in available_modules()]
        ctx.emit({"status": "success", "types": rows}, "\n".join(f"{r['type']}\t{r['label']}" for r in rows))
        return 0
