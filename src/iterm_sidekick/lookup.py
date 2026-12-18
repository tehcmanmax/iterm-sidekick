"""Content resolution: custom sheets -> tldr -> trimmed --help -> directory context."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

from .context import detect_directory_groups, format_groups

DEFAULT_SHEETS_DIR = Path.home() / ".config" / "iterm-helper" / "sheets"

SHELL_NAMES = frozenset({"zsh", "-zsh", "bash", "-bash", "fish", "-fish", "sh", "login"})

COMMAND_ALIASES = {
    "nvim": "vim",
    "vi": "vim",
    "view": "vim",
    "python": "python3",
    "ipython": "python3",
    "top": "htop",
    "more": "less",
}

# Commands where running `<cmd> --help` is unsafe or hangs interactively
UNSAFE_HELP_COMMANDS = frozenset(
    {
        "rm",
        "sudo",
        "su",
        "reboot",
        "shutdown",
        "halt",
        "kill",
        "killall",
        "pkill",
        "dd",
        "mkfs",
        "passwd",
        "login",
        "exit",
        "logout",
        "clear",
        "reset",
    }
)

_VALID_CMD_RE = re.compile(r"^[A-Za-z0-9._+-]+$")


def normalize_command(name: str | None) -> str:
    """Normalize a raw command or jobName to a clean base executable name."""
    if not name:
        return ""
    cleaned = name.strip().split()[0]
    cleaned = os.path.basename(cleaned)
    if cleaned.startswith("-"):
        cleaned = cleaned[1:]
    return cleaned


def is_shell(job_name: str | None) -> bool:
    """Return True if job_name is an interactive login/command shell."""
    if not job_name:
        return True
    base = os.path.basename(job_name.strip())
    return base in SHELL_NAMES


def find_sheet(command: str, sheets_dir: Path | None = None) -> Path | None:
    """Look up a custom cheatsheet file for a command or its alias."""
    directory = sheets_dir or DEFAULT_SHEETS_DIR
    if not directory.is_dir():
        return None
    candidates = [command]
    alias = COMMAND_ALIASES.get(command)
    if alias and alias not in candidates:
        candidates.append(alias)
    for name in candidates:
        for ext in (".txt", ".md"):
            candidate = directory / f"{name}{ext}"
            if candidate.is_file():
                return candidate
    return None


def _style_sheet(title: str, raw_text: str) -> str:
    bold = "\033[1m"
    cyan = "\033[36m"
    yellow = "\033[33m"
    dim = "\033[2m"
    reset = "\033[0m"

    out = [f"{bold}{cyan}{title}{reset}", f"{dim}{'─' * 36}{reset}"]
    for line in raw_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            heading = stripped.lstrip("#").strip()
            out.append(f"\n{bold}{yellow}{heading}{reset}")
        elif "  " in line and not line.startswith(" "):
            parts = line.split("  ", 1)
            out.append(f"  {bold}{parts[0].strip()}{reset}")
            out.append(f"    {dim}{parts[1].strip()}{reset}")
        else:
            out.append(line)
    return "\n".join(out) + "\n"


@lru_cache(maxsize=128)
def _lookup_tldr(command: str) -> str | None:
    tldr_bin = shutil.which("tldr")
    if not tldr_bin:
        return None
    try:
        proc = subprocess.run(
            [tldr_bin, "--color", "always", command],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    output = proc.stdout.strip()
    if proc.returncode == 0 and output:
        return output + "\n"
    return None


@lru_cache(maxsize=128)
def _lookup_help(command: str, max_lines: int = 55) -> str | None:
    if command in UNSAFE_HELP_COMMANDS or not _VALID_CMD_RE.match(command):
        return None
    exe = shutil.which(command)
    if not exe:
        return None
    try:
        proc = subprocess.run(
            [exe, "--help"],
            capture_output=True,
            text=True,
            timeout=1.5,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    raw = (proc.stdout or proc.stderr or "").strip()
    if not raw:
        return None
    lines = [line.rstrip() for line in raw.splitlines()]
    # Collapse consecutive blank lines
    compact: list[str] = []
    prev_blank = False
    for line in lines:
        blank = line == ""
        if blank and prev_blank:
            continue
        compact.append(line)
        prev_blank = blank
    truncated = len(compact) > max_lines
    shown = compact[:max_lines]
    if truncated:
        shown.append(f"\n... (trimmed to {max_lines} lines; run `{command} --help` for all)")
    bold = "\033[1m"
    cyan = "\033[36m"
    dim = "\033[2m"
    reset = "\033[0m"
    header = f"{bold}{cyan}{command} --help{reset}\n{dim}{'─' * 36}{reset}\n"
    return header + "\n".join(shown) + "\n"


def render_command_help(
    command: str,
    sheets_dir: Path | None = None,
    source_label: str = "",
) -> str | None:
    """Resolve help for a single command: custom sheet -> tldr -> trimmed --help."""
    cmd = normalize_command(command)
    if not cmd:
        return None

    sheet = find_sheet(cmd, sheets_dir=sheets_dir)
    if sheet is not None:
        title = f"{cmd} ({source_label})" if source_label else cmd
        return _style_sheet(title, sheet.read_text(encoding="utf-8", errors="ignore"))

    tldr_out = _lookup_tldr(cmd)
    if tldr_out:
        bold = "\033[1m"
        cyan = "\033[36m"
        dim = "\033[2m"
        reset = "\033[0m"
        title = f"{cmd} ({source_label} · tldr)" if source_label else f"{cmd} (tldr)"
        return f"{bold}{cyan}{title}{reset}\n{dim}{'─' * 36}{reset}\n{tldr_out}"

    help_out = _lookup_help(cmd)
    if help_out:
        return help_out

    return None


def render_context(
    cwd: str | Path | None = None,
    job_name: str | None = None,
    typed_cmd: str | None = None,
    sheets_dir: Path | None = None,
) -> str:
    """Render the full right-pane content for the current terminal state."""
    # Priority 1: inside an interactive program
    if job_name and not is_shell(job_name):
        rendered = render_command_help(job_name, sheets_dir=sheets_dir, source_label="active app")
        if rendered:
            return rendered
        base = normalize_command(job_name)
        return (
            f"\033[1m\033[36m{base} (active app)\033[0m\n"
            f"\033[2m{'─' * 36}\033[0m\n\n"
            f"No cheatsheet found for '{base}'.\n"
            f"Add one at:\n  {(sheets_dir or DEFAULT_SHEETS_DIR) / f'{base}.txt'}\n"
        )

    # Priority 2: typing a command at the ZSH prompt (e.g. "git ")
    if typed_cmd:
        rendered = render_command_help(typed_cmd, sheets_dir=sheets_dir, source_label="typing")
        if rendered:
            return rendered

    # Priority 3: directory context + general shell
    target_cwd = Path(cwd).expanduser() if cwd else Path.cwd()
    short_cwd = str(target_cwd).replace(str(Path.home()), "~", 1)
    groups = detect_directory_groups(target_cwd)
    return format_groups(groups, header=f"Dir: {short_cwd}")
