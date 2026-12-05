from __future__ import annotations

import argparse
import os
import sys
import traceback

from . import __version__
from .engine import ScanTargetError, scan
from .guide import GuideWriteError, write_guide
from .report import render_json, render_text, should_color


def _configure_stdio() -> None:
    """Prefer UTF-8 on Windows and other redirected terminals.

    Python picks the legacy locale encoding for piped stdout (for example GBK),
    while the surrounding terminal often expects UTF-8. Output is read-only
    here, so reconfiguring the streams is safe.
    """

    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        encoding = (getattr(stream, "encoding", "") or "").lower().replace("-", "")
        if encoding == "utf8":
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="termprecheck",
        description="TermPrecheck（TPC）— 只读、离线的 AI Agent 配置预检器。",
        epilog=(
            "示例：\n"
            "  termprecheck scan . --user\n"
            "  termprecheck scan . --json\n"
            "  termprecheck scan . --guide tpc-command-guide.md\n"
            "  termprecheck gui .\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"termprecheck {__version__}")
    subparsers = parser.add_subparsers(dest="command")

    scan_parser = subparsers.add_parser("scan", help="执行一次命令行扫描", description="执行一次只读扫描。")
    scan_parser.add_argument("path", nargs="?", default=".", help="扫描目录，默认当前目录")
    scan_parser.add_argument("--user", action="store_true", help="同时读取受支持的用户级 Agent 配置")
    scan_parser.add_argument("--json", action="store_true", dest="json_output", help="输出 JSON")
    scan_parser.add_argument("--no-color", action="store_true", help="禁用 ANSI 颜色")
    scan_parser.add_argument(
        "--guide",
        metavar="PATH",
        help="扫描结束后生成 Markdown 终端操作手册；仅创建新文件，不覆盖旧文件",
    )

    gui_parser = subparsers.add_parser("gui", help="启动本地桌面界面", description="启动 Tkinter 桌面界面。")
    gui_parser.add_argument("path", nargs="?", default=".", help="界面默认扫描目录")
    gui_parser.add_argument("--user", action="store_true", help="界面默认同时读取用户级配置")

    return parser


def _run_scan(args: argparse.Namespace) -> int:
    try:
        report = scan(args.path, include_user=args.user)
    except ScanTargetError as exc:
        print(f"termprecheck: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - keep exit codes stable and safe
        if os.environ.get("TPC_DEBUG"):
            traceback.print_exc()
        print(f"termprecheck: 扫描过程中发生内部错误（{type(exc).__name__}）。", file=sys.stderr)
        return 2

    if args.json_output:
        print(render_json(report))
    else:
        color = should_color(sys.stdout, no_color=args.no_color)
        sys.stdout.write(render_text(report, color=color))

    if args.guide:
        try:
            target = write_guide(report, args.guide)
        except GuideWriteError as exc:
            print(f"termprecheck: {exc}", file=sys.stderr)
            return 2
        print(f"学习手册已生成：{target}", file=sys.stderr)

    return report.exit_code


def _run_gui(args: argparse.Namespace) -> int:
    from .gui import main as gui_main

    return gui_main(path=args.path, include_user=args.user)


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "scan":
        return _run_scan(args)
    if args.command == "gui":
        return _run_gui(args)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
