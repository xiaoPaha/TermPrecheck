"""Entry point for the packaged TermPrecheck.exe desktop application."""

from __future__ import annotations

import sys


def main() -> int:
    args = sys.argv[1:]
    if args and args[0] == "--silent":
        from termprecheck.background import run_silent

        return run_silent(args[1:])

    path = "."
    include_user = False
    start_background = False
    for arg in args:
        if arg == "--user":
            include_user = True
        elif arg == "--background":
            start_background = True
        elif not arg.startswith("-"):
            path = arg

    from termprecheck.gui import main as gui_main

    return gui_main(
        path=path,
        include_user=include_user,
        start_background=start_background,
    )


if __name__ == "__main__":
    raise SystemExit(main())
