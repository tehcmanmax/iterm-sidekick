"""Scrollback-friendly plain-text viewer for the right split pane."""

from __future__ import annotations

import os
import signal
import sys
import time
from pathlib import Path


def _render_file(state_path: Path) -> None:
    try:
        content = state_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return
    # Clear screen AND scrollback (\033[3J\033[2J\033[H) using the normal buffer
    # so native iTerm2 mouse wheel scrolling works independently in this pane.
    sys.stdout.write("\033[3J\033[2J\033[H")
    sys.stdout.write(content)
    sys.stdout.flush()


def run_viewer(state_file: str | Path, poll_interval: float = 0.15) -> int:
    """Watch state_file and reprint whenever its mtime or size changes."""
    path = Path(state_file)
    running = True

    def _stop(_signum: int, _frame: object) -> None:
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    # Hide cursor in the read-only helper pane
    sys.stdout.write("\033[?25l")
    sys.stdout.flush()

    last_sig: tuple[int, int] | None = None
    try:
        while running:
            try:
                st = os.stat(path)
                sig = (st.st_mtime_ns, st.st_size)
                if sig != last_sig:
                    last_sig = sig
                    _render_file(path)
            except FileNotFoundError:
                pass
            time.sleep(poll_interval)
    finally:
        sys.stdout.write("\033[?25h")
        sys.stdout.flush()
    return 0
