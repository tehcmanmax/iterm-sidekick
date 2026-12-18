"""CLI entry point for iterm-sidekick."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .installer import get_status, install_all, uninstall_all
from .lookup import DEFAULT_SHEETS_DIR, render_context
from .viewer import run_viewer


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="iterm-sidekick",
        description="Context-aware right split pane for iTerm2 showing commands and interactive app cheatsheets.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_install = sub.add_parser("install", help="Install AutoLaunch daemon, ZSH hooks, and starter sheets")
    p_install.add_argument(
        "--skip-venv",
        action="store_true",
        help="Use current Python instead of creating ~/.config/iterm-sidekick/venv",
    )

    sub.add_parser("uninstall", help="Remove AutoLaunch script and ZSH hooks")
    sub.add_parser("status", help="Show installation health")
    sub.add_parser("sheets", help="List custom cheatsheets")

    p_render = sub.add_parser("render", help="Render help output for a directory, job, or typed command")
    p_render.add_argument("--cwd", default=None, help="Directory path")
    p_render.add_argument("--job", default=None, help="Active foreground program name")
    p_render.add_argument("--cmd", default=None, help="Command currently typed at the prompt")
    p_render.add_argument("--sheets-dir", default=None, help="Override custom sheets directory")

    p_viewer = sub.add_parser("viewer", help="Run the scrollback viewer loop inside the right pane")
    p_viewer.add_argument("state_file", help="Path to the state file to render")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "install":
        info = install_all(skip_venv=args.skip_venv)
        print("iterm-sidekick installed:")
        for key, val in info.items():
            print(f"  {key}: {val}")
        print("\niterm-sidekick is now running automatically in the background.")
        print("Every new iTerm2 window and tab opens with the right pane visible by default.")
        print("Press Ctrl+Opt+H to close or reopen it.")
        return 0

    if args.command == "uninstall":
        uninstall_all()
        print("iterm-sidekick uninstalled. Your custom sheets in ~/.config/iterm-helper/sheets/ were kept.")
        return 0

    if args.command == "status":
        for key, val in get_status().items():
            print(f"{key}: {val}")
        return 0

    if args.command == "sheets":
        print(f"Sheets directory: {DEFAULT_SHEETS_DIR}")
        if DEFAULT_SHEETS_DIR.is_dir():
            for path in sorted(DEFAULT_SHEETS_DIR.iterdir()):
                if path.is_file():
                    print(f"  - {path.name}")
        return 0

    if args.command == "render":
        sheets_dir = Path(args.sheets_dir) if args.sheets_dir else None
        out = render_context(
            cwd=args.cwd,
            job_name=args.job,
            typed_cmd=args.cmd,
            sheets_dir=sheets_dir,
        )
        sys.stdout.write(out)
        return 0

    if args.command == "viewer":
        return run_viewer(args.state_file)

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
