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

REMOTE_SHELL_JOBS = frozenset({"ssh", "mosh", "mosh-client", "slogin"})

INTERACTIVE_REMOTE_APPS = frozenset(
    {
        "vim",
        "nvim",
        "vi",
        "view",
        "htop",
        "top",
        "btop",
        "less",
        "more",
        "man",
        "python",
        "python3",
        "ipython",
        "nano",
        "tmux",
        "lazygit",
    }
)

_WRAPPER_COMMANDS = frozenset({"sudo", "env", "nohup"})

_VIM_MODE_RE = re.compile(
    r"-- (?:INSERT|VISUAL(?: LINE| BLOCK)?|REPLACE|COMMAND|TERMINAL|SELECT) --"
)
_VIM_RULER_RE = re.compile(r"\b\d+,\d+(?:-\d+)?\s+(?:Top|Bot|All|\d+%)\s*$")
_IPYTHON_PROMPT_RE = re.compile(r"^In \[\d+\]:(?:\s|$)")
_LESS_STATUS_RE = re.compile(r"^(?::|\(END\)|lines \d+-\d+|byte \d+|Pattern not found)")
_LAZYGIT_PANEL_RE = re.compile(
    r"(?:\[\d\]-|\b[1-5]\s+)(?:Status|Files|Local branches|Branches|Commits|Stash)\b"
)
_TMUX_STATUS_RE = re.compile(r"^\[[^\]]+(?:\]\s+|[^\s\]]*)\d+:\S+[*#-](?:\s|$)")

_PROMPT_CORE = (
    r"^(?:"
    r"(?:\([^)]+\)\s*)*"
    r"(?:"
    r"[\w.-]+@[\w.-]+[^\n$#%>❯➜›»]*?[$#%>❯➜›»]"
    r"|\[[^\]]+\]\s*[$#%]"
    r"|➜\s+\S+"
    r"|(?:~|/[^\s$#%]*)\s*#"
    r"|(?:(?:~|/[^\s$#%]*)\s+)?[$%❯›»>]"
    r")"
    r")"
)
_PROMPT_PREFIX_RE = re.compile(_PROMPT_CORE + r"\s+")
_PROMPT_LINE_RE = re.compile(_PROMPT_CORE + r"(?:\s+|$)")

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

# Commands where `<cmd> <subcmd> --help` opens a pager/manpage; use `-h` instead
SUBCOMMAND_SHORT_HELP_COMMANDS = frozenset({"git"})

_VALID_CMD_RE = re.compile(r"^[A-Za-z0-9._+-]+$")
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_CMD_HEADING_RE = re.compile(r"\b(sub)?commands?\b", re.IGNORECASE)
_CMD_ENTRY_SPACES_RE = re.compile(
    r"^(\s+)([A-Za-z0-9][A-Za-z0-9._*:-]*(?:,\s*[A-Za-z0-9._-]+)*)\s{2,}(.+)$"
)
_CMD_ENTRY_COLON_RE = re.compile(r"^(\s+)([A-Za-z0-9][A-Za-z0-9._*-]*):\s+(.+)$")
_OPT_SINGLE_LINE_RE = re.compile(
    r"^(\s+)(-(?:-[A-Za-z0-9\[]|[A-Za-z0-9.?@#]).*?)\s{2,}(\S.*)$"
)
_OPT_FLAG_ONLY_RE = re.compile(
    r"^(\s+)(-(?:-[A-Za-z0-9\[]|[A-Za-z0-9.?@#])[^\n]*)$"
)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def normalize_command(name: str | None) -> str:
    """Normalize a raw command or jobName to a clean base executable name."""
    if not name:
        return ""
    cleaned = name.strip().split()[0]
    cleaned = os.path.basename(cleaned)
    if cleaned.startswith("-"):
        cleaned = cleaned[1:]
    return cleaned


def parse_command_tokens(raw: str | None) -> tuple[str, str | None]:
    """Extract (base_command, optional_subcommand) from a typed command string."""
    if not raw or not raw.strip():
        return "", None
    tokens = raw.strip().split()
    cmd = normalize_command(tokens[0])
    if not cmd:
        return "", None
    subcmd: str | None = None
    if len(tokens) >= 2:
        candidate = tokens[1]
        if not candidate.startswith("-") and _VALID_CMD_RE.match(candidate):
            subcmd = candidate
    return cmd, subcmd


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


def _is_command_section_heading(line: str) -> str | None:
    """Return section title if line starts a commands/subcommands section in --help."""
    if not line or line[0].isspace():
        return None
    stripped = line.strip()
    if len(stripped) > 60:
        return None
    is_colon_heading = stripped.endswith(":")
    is_upper_heading = stripped.isupper() and any(ch.isalpha() for ch in stripped)
    if not (is_colon_heading or is_upper_heading):
        return None
    title = stripped.rstrip(":").strip()
    lower = title.lower()
    if lower.startswith(("use ", "usage", "run ", "see ", "try ", "for ")):
        return None
    if not _CMD_HEADING_RE.search(lower):
        return None
    return title


def extract_help_commands(raw_help: str) -> list[tuple[str, list[tuple[str, str]]]]:
    """Parse command sections (e.g. 'Available Commands:') from --help output."""
    clean = _ANSI_RE.sub("", raw_help)
    sections: list[tuple[str, list[tuple[str, str]]]] = []
    current_title: str | None = None
    current_entries: list[tuple[str, str]] = []
    entry_indent: int | None = None

    def flush() -> None:
        nonlocal current_title, current_entries, entry_indent
        if current_title and current_entries:
            sections.append((current_title, current_entries))
        current_title = None
        current_entries = []
        entry_indent = None

    for raw_line in clean.splitlines():
        line = raw_line.rstrip()
        if not line:
            flush()
            continue

        if current_title is not None:
            if not line[0].isspace():
                flush()
                heading = _is_command_section_heading(line)
                if heading:
                    current_title = heading
                continue

            match = _CMD_ENTRY_SPACES_RE.match(line) or _CMD_ENTRY_COLON_RE.match(line)
            if not match:
                continue
            indent = len(match.group(1))
            if entry_indent is None:
                entry_indent = indent
            elif indent > entry_indent + 2:
                # Continuation line for a wrapped description
                continue
            name = match.group(2).strip().rstrip(":*")
            desc = match.group(3).strip()
            if name and desc:
                current_entries.append((name, desc))
            continue

        heading = _is_command_section_heading(line)
        if heading:
            current_title = heading

    flush()
    return sections


def _summarize_description(desc: str, max_len: int = 56) -> str:
    """Shorten a help description to a single neat phrase."""
    text = " ".join(desc.split()).strip()
    if not text:
        return ""
    parts = _SENTENCE_SPLIT_RE.split(text, maxsplit=1)
    if len(parts) > 1 and len(parts[0]) >= 12:
        text = parts[0]
    text = text.rstrip(".;:")
    if len(text) <= max_len:
        return text
    cut = text[: max_len - 3].rsplit(" ", 1)[0].rstrip(",;:-")
    if len(cut) < 12:
        cut = text[: max_len - 3]
    return cut + "..."


def _is_option_section_heading(line: str) -> str | None:
    """Return a neat section title if line starts an options/flags section in --help."""
    if not line or line[0].isspace():
        return None
    if _is_command_section_heading(line):
        return None
    stripped = line.strip()
    if len(stripped) > 55:
        return None
    is_colon_heading = stripped.endswith(":")
    is_upper_heading = stripped.isupper() and any(ch.isalpha() for ch in stripped)
    if not (is_colon_heading or is_upper_heading):
        return None
    title = stripped.rstrip(":").strip()
    lower = title.lower()
    if lower in {"usage", "arguments", "positional arguments", "args", "examples", "example"}:
        return None
    if lower.startswith(
        (
            "use ",
            "usage",
            "run ",
            "see ",
            "try ",
            "for ",
            "example",
            "project ",
            "note",
            "environment",
            "learn more",
            "inherited ",
        )
    ):
        return None
    if title.isupper():
        title = title.title()
    return title


def extract_help_options(raw_help: str) -> list[tuple[str, list[tuple[str, str]]]]:
    """Parse and summarize option/flag sections from -h or --help output."""
    clean = _ANSI_RE.sub("", raw_help)
    lines = [line.rstrip() for line in clean.splitlines()]
    sections: list[tuple[str, list[tuple[str, str]]]] = []
    current_title = "Options"
    current_entries: list[tuple[str, str]] = []
    in_command_section = False

    def flush() -> None:
        nonlocal current_entries
        if current_entries:
            sections.append((current_title, current_entries))
        current_entries = []

    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        if not line:
            in_command_section = False
            i += 1
            continue

        if not line[0].isspace():
            if _is_command_section_heading(line):
                flush()
                in_command_section = True
                i += 1
                continue
            in_command_section = False
            heading = _is_option_section_heading(line)
            if heading:
                flush()
                current_title = heading
            i += 1
            continue

        if in_command_section:
            i += 1
            continue

        single = _OPT_SINGLE_LINE_RE.match(line)
        if single:
            flag = " ".join(single.group(2).split()).strip()
            desc = _summarize_description(single.group(3))
            if flag and desc:
                current_entries.append((flag, desc))
            i += 1
            continue

        flag_only = _OPT_FLAG_ONLY_RE.match(line)
        if flag_only:
            flag_indent = len(flag_only.group(1))
            flag = " ".join(flag_only.group(2).split()).strip()
            if len(flag) <= 55 and not flag.endswith((".", ":")):
                # Look ahead for an indented description paragraph
                j = i + 1
                desc_parts: list[str] = []
                while j < n and lines[j]:
                    next_line = lines[j]
                    next_indent = len(next_line) - len(next_line.lstrip())
                    if next_indent <= flag_indent:
                        break
                    if _OPT_SINGLE_LINE_RE.match(next_line) or _OPT_FLAG_ONLY_RE.match(next_line):
                        break
                    desc_parts.append(next_line.strip())
                    joined = " ".join(desc_parts)
                    if "." in joined or len(joined) >= 70:
                        break
                    j += 1
                if desc_parts:
                    desc = _summarize_description(" ".join(desc_parts))
                    if desc:
                        current_entries.append((flag, desc))
                    # Advance past the rest of this option's description block
                    while j < n and lines[j]:
                        next_line = lines[j]
                        next_indent = len(next_line) - len(next_line.lstrip())
                        if next_indent <= flag_indent:
                            break
                        j += 1
                    i = j
                    continue

        i += 1

    flush()
    return sections


def _format_help_commands(sections: list[tuple[str, list[tuple[str, str]]]]) -> str:
    """Format parsed --help command sections with readable ANSI styling."""
    bold = "\033[1m"
    yellow = "\033[33m"
    dim = "\033[2m"
    reset = "\033[0m"

    out: list[str] = []
    for title, entries in sections:
        if out:
            out.append("")
        out.append(f"{bold}{yellow}{title}{reset}")
        pad = min(max(len(name) for name, _ in entries), 14)
        for name, desc in entries:
            out.append(f"  {bold}{name:<{pad}}{reset}  {dim}{desc}{reset}")
    return "\n".join(out) + "\n"


def _format_help_options(sections: list[tuple[str, list[tuple[str, str]]]]) -> str:
    """Format parsed and summarized --help option sections neatly."""
    bold = "\033[1m"
    yellow = "\033[33m"
    dim = "\033[2m"
    reset = "\033[0m"

    out: list[str] = []
    for title, entries in sections:
        if out:
            out.append("")
        out.append(f"{bold}{yellow}{title}{reset}")
        for flag, desc in entries:
            if len(flag) <= 20:
                out.append(f"  {bold}{flag:<20}{reset} {dim}{desc}{reset}")
            else:
                out.append(f"  {bold}{flag}{reset}")
                out.append(f"    {dim}{desc}{reset}")
    return "\n".join(out) + "\n"


def _format_help_overview(
    cmd_sections: list[tuple[str, list[tuple[str, str]]]],
    opt_sections: list[tuple[str, list[tuple[str, str]]]],
) -> str:
    parts: list[str] = []
    if cmd_sections:
        parts.append(_format_help_commands(cmd_sections).rstrip("\n"))
    if opt_sections:
        parts.append(_format_help_options(opt_sections).rstrip("\n"))
    if not parts:
        return ""
    return "\n\n".join(parts) + "\n"


@lru_cache(maxsize=128)
def _lookup_tldr(command: str, subcommand: str | None = None) -> str | None:
    tldr_bin = shutil.which("tldr")
    if not tldr_bin:
        return None
    argv = [tldr_bin, "--color", "always", command]
    if subcommand:
        argv.append(subcommand)
    try:
        proc = subprocess.run(
            argv,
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


def _help_env() -> dict[str, str]:
    return {
        **os.environ,
        "PAGER": "cat",
        "GIT_PAGER": "cat",
        "MANPAGER": "cat",
        "NO_COLOR": "1",
    }


@lru_cache(maxsize=128)
def _run_help(command: str, subcommand: str | None = None) -> str | None:
    if command in UNSAFE_HELP_COMMANDS or not _VALID_CMD_RE.match(command):
        return None
    if subcommand and (subcommand.startswith("-") or not _VALID_CMD_RE.match(subcommand)):
        return None
    exe = shutil.which(command)
    if not exe:
        return None
    help_flag = "-h" if (subcommand and command in SUBCOMMAND_SHORT_HELP_COMMANDS) else "--help"
    argv = [exe, subcommand, help_flag] if subcommand else [exe, help_flag]
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=1.5,
            stdin=subprocess.DEVNULL,
            env=_help_env(),
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    raw = (proc.stdout or proc.stderr or "").strip()
    if not raw:
        return None
    if subcommand and proc.returncode != 0:
        first_line = raw.splitlines()[0].strip().lower()
        if "usage:" not in raw.lower() or first_line.startswith(
            ("error:", "unknown ", "invalid ", "unrecognized ")
        ):
            return None
    return raw


@lru_cache(maxsize=128)
def _run_short_help(command: str, subcommand: str | None = None) -> str | None:
    """Try `-h` for tools like ripgrep/clap whose `--help` is a huge manual."""
    if command in UNSAFE_HELP_COMMANDS or not _VALID_CMD_RE.match(command):
        return None
    if subcommand and (subcommand.startswith("-") or not _VALID_CMD_RE.match(subcommand)):
        return None
    exe = shutil.which(command)
    if not exe:
        return None
    argv = [exe, subcommand, "-h"] if subcommand else [exe, "-h"]
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=1.5,
            stdin=subprocess.DEVNULL,
            env=_help_env(),
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    raw = (proc.stdout or proc.stderr or "").strip()
    if proc.returncode != 0 or not raw or "usage:" not in raw.lower():
        return None
    return raw


def _run_best_help(command: str, subcommand: str | None = None) -> str | None:
    """Return `-h` when `--help` is huge and `-h` provides a compact summary."""
    long_help = _run_help(command, subcommand)
    if not long_help:
        return None
    long_lines = long_help.splitlines()
    lower = long_help.lower()
    hints_short = "use -h for short" in lower or "-h for short" in lower
    if hints_short or len(long_lines) > 120:
        short_help = _run_short_help(command, subcommand)
        if short_help and (hints_short or len(short_help.splitlines()) < len(long_lines)):
            return short_help
    return long_help


def _lookup_help_overview(
    command: str, subcommand: str | None = None
) -> tuple[
    list[tuple[str, list[tuple[str, str]]]],
    list[tuple[str, list[tuple[str, str]]]],
]:
    raw = _run_best_help(command, subcommand)
    if not raw:
        return [], []
    return extract_help_commands(raw), extract_help_options(raw)


def _lookup_help_commands(
    command: str, subcommand: str | None = None
) -> list[tuple[str, list[tuple[str, str]]]]:
    raw = _run_best_help(command, subcommand)
    if not raw:
        return []
    return extract_help_commands(raw)


def _known_help_subcommands(command: str) -> frozenset[str]:
    names: set[str] = set()
    for _, entries in _lookup_help_commands(command):
        for raw_name, _ in entries:
            for part in raw_name.split(","):
                cleaned = part.strip().rstrip(":*")
                if cleaned and _VALID_CMD_RE.match(cleaned):
                    names.add(cleaned)
    return frozenset(names)


def _lookup_help(
    command: str,
    subcommand: str | None = None,
    max_lines: int = 55,
    source_label: str = "",
) -> str | None:
    raw = _run_best_help(command, subcommand)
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

    display = f"{command} {subcommand}" if subcommand else command
    bold = "\033[1m"
    cyan = "\033[36m"
    dim = "\033[2m"
    reset = "\033[0m"
    title = f"{display} ({source_label} · --help)" if source_label else f"{display} --help"
    header = f"{bold}{cyan}{title}{reset}\n{dim}{'─' * 36}{reset}\n"

    # For large help outputs (e.g. rg, grep), show a neat summarized overview of all
    # commands and options instead of truncating mid-file.
    if len(compact) > max_lines:
        cmd_sections = extract_help_commands(raw)
        opt_sections = extract_help_options(raw)
        overview = _format_help_overview(cmd_sections, opt_sections)
        if overview:
            return header + overview

    truncated = len(compact) > max_lines
    shown = compact[:max_lines]
    if truncated:
        shown.append(f"\n... (trimmed to {max_lines} lines; run `{display} --help` for all)")
    return header + "\n".join(shown) + "\n"


def _render_tldr_with_help(
    display: str,
    tldr_out: str,
    cmd_sections: list[tuple[str, list[tuple[str, str]]]],
    opt_sections: list[tuple[str, list[tuple[str, str]]]] | None = None,
    source_label: str = "",
) -> str:
    bold = "\033[1m"
    cyan = "\033[36m"
    dim = "\033[2m"
    reset = "\033[0m"
    overview = _format_help_overview(cmd_sections, opt_sections or [])
    suffix = "tldr + help" if overview else "tldr"
    title = f"{display} ({source_label} · {suffix})" if source_label else f"{display} ({suffix})"
    body = f"{tldr_out.rstrip()}\n\n{overview}" if overview else tldr_out
    return f"{bold}{cyan}{title}{reset}\n{dim}{'─' * 36}{reset}\n{body}"


def render_command_help(
    command: str,
    sheets_dir: Path | None = None,
    source_label: str = "",
) -> str | None:
    """Resolve help for a command (or command + subcommand):
    custom sheet -> tldr (+ summarized --help commands & options) -> trimmed/summarized --help.
    """
    cmd, subcmd = parse_command_tokens(command)
    if not cmd:
        return None

    # Subcommand resolution (e.g. "ollama stop", "docker compose")
    if subcmd:
        known_subcmds = _known_help_subcommands(cmd)
        if subcmd in known_subcmds:
            sub_tldr = _lookup_tldr(cmd, subcmd)
            sub_cmds, sub_opts = _lookup_help_overview(cmd, subcmd)
            if sub_tldr:
                return _render_tldr_with_help(
                    f"{cmd} {subcmd}", sub_tldr, sub_cmds, sub_opts, source_label=source_label
                )
            sub_help = _lookup_help(cmd, subcmd, source_label=source_label)
            if sub_help:
                return sub_help
        elif not known_subcmds:
            sub_tldr = _lookup_tldr(cmd, subcmd)
            if sub_tldr:
                return _render_tldr_with_help(
                    f"{cmd} {subcmd}", sub_tldr, [], [], source_label=source_label
                )

    sheet = find_sheet(cmd, sheets_dir=sheets_dir)
    if sheet is not None:
        title = f"{cmd} ({source_label})" if source_label else cmd
        return _style_sheet(title, sheet.read_text(encoding="utf-8", errors="ignore"))

    tldr_out = _lookup_tldr(cmd)
    if tldr_out:
        cmd_sections, opt_sections = _lookup_help_overview(cmd)
        return _render_tldr_with_help(
            cmd, tldr_out, cmd_sections, opt_sections, source_label=source_label
        )

    help_out = _lookup_help(cmd, source_label=source_label)
    if help_out:
        return help_out

    return None


def is_remote_shell_job(job_name: str | None) -> bool:
    """Return True if job_name is a remote shell client (e.g. ssh, mosh)."""
    if not job_name:
        return False
    return normalize_command(job_name) in REMOTE_SHELL_JOBS


def extract_typed_command_from_line(line: str | None) -> str:
    """Extract '<command>' or '<command> <subcommand>' from a terminal prompt line.

    Triggers only once the user has typed a space after the command (matching sidekick.zsh).
    """
    if not line:
        return ""
    match = _PROMPT_PREFIX_RE.match(line)
    if not match:
        return ""
    buf = line[match.end() :]
    if " " not in buf:
        return ""
    trimmed = buf.lstrip()
    if not trimmed:
        return ""
    words = trimmed.split()
    idx = 0
    while idx < len(words) and (
        words[idx] in _WRAPPER_COMMANDS
        or ("=" in words[idx] and not words[idx].startswith("-"))
    ):
        idx += 1
    if idx >= len(words):
        return ""
    base = words[idx]
    if not _VALID_CMD_RE.match(normalize_command(base)):
        return ""
    base_pos = trimmed.find(base)
    rest = trimmed[base_pos + len(base) :]
    if not rest or not rest[0].isspace():
        return ""
    if idx + 1 < len(words):
        sub = words[idx + 1]
        if not sub.startswith("-") and _VALID_CMD_RE.match(sub):
            return f"{base} {sub}"
    return base


def is_prompt_line(line: str | None) -> bool:
    """Return True if line starts with a recognized shell prompt."""
    return bool(line and _PROMPT_LINE_RE.match(line))


def extract_prompt_base_command(line: str | None) -> str:
    """Return the normalized base command on a shell prompt line, even without a trailing space."""
    if not line:
        return ""
    match = _PROMPT_PREFIX_RE.match(line)
    if not match:
        return ""
    buf = line[match.end() :].strip()
    if not buf:
        return ""
    words = buf.split()
    idx = 0
    while idx < len(words) and (
        words[idx] in _WRAPPER_COMMANDS
        or ("=" in words[idx] and not words[idx].startswith("-"))
    ):
        idx += 1
    if idx >= len(words):
        return ""
    base = normalize_command(words[idx])
    return base if _VALID_CMD_RE.match(base) else ""


def detect_remote_app_from_screen(lines: list[str] | tuple[str, ...], cursor_line: str = "") -> str:
    """Detect an active full-screen/interactive app (vim, htop, top, man, less, python3, nano)
    from visible terminal screen lines inside a remote SSH session.
    """
    stripped_cursor = cursor_line.strip()
    if (
        cursor_line.startswith((">>> ", "... "))
        or stripped_cursor in (">>>", "...")
        or _IPYTHON_PROMPT_RE.match(cursor_line)
    ):
        return "python3"

    if not lines:
        return ""

    if not stripped_cursor:
        for line in reversed(lines):
            s = line.strip()
            if not s:
                continue
            if s in (">>>", "...") or line.startswith((">>> ", "... ")) or _IPYTHON_PROMPT_RE.match(line):
                return "python3"
            break

    top_lines = [line for line in lines[:6] if line.strip()]
    top_blob = "\n".join(top_lines)
    bottom = lines[-1].strip()
    bottom_two = "\n".join(line.strip() for line in lines[-2:])

    # htop: header has Mem[/Swp[ (or Tasks:/Load average:) and footer has F1Help/F10Quit
    if ("F1Help" in bottom_two or "F10Quit" in bottom_two) and (
        ("Mem[" in top_blob and "Swp[" in top_blob)
        or ("Tasks:" in top_blob and "Load average:" in top_blob)
    ):
        return "htop"

    # top (Linux procps or macOS)
    first_nonempty = top_lines[0].strip() if top_lines else ""
    if (first_nonempty.startswith("top - ") and "load average:" in first_nonempty) or (
        "Processes:" in top_blob and "Load Avg:" in top_blob
    ):
        return "top"

    # lazygit: numbered panel headers or menu footer with panel names
    full_blob = "\n".join(lines)
    if len(_LAZYGIT_PANEL_RE.findall(full_blob)) >= 2 or (
        "?: menu" in bottom_two and ("Files" in full_blob or "Commits" in full_blob)
    ):
        return "lazygit"

    # nano: header has GNU nano and footer has ^X
    if "GNU nano " in first_nonempty and "^X" in bottom_two:
        return "nano"

    # man pager
    if any(line.strip().startswith("Manual page ") for line in lines[-2:]):
        return "man"

    # vim / nvim: mode banner, ruler, splash text, or empty-buffer tilde column
    if (
        _VIM_MODE_RE.search(bottom_two)
        or any(_VIM_RULER_RE.search(line.strip()) for line in lines[-2:])
        or any("VIM - Vi IMproved" in line or "NVIM v" in line for line in lines)
    ):
        return "vim"
    tilde_rows = sum(1 for line in lines[:-1] if line.strip() == "~")
    if tilde_rows >= 3 and not is_prompt_line(cursor_line):
        return "vim"

    # less pager
    if stripped_cursor == bottom and _LESS_STATUS_RE.match(bottom):
        return "less"

    # tmux: status bar on the bottom line (checked last so inner apps like vim/htop win)
    if _TMUX_STATUS_RE.match(bottom):
        return "tmux"

    return ""


def render_context(
    cwd: str | Path | None = None,
    job_name: str | None = None,
    typed_cmd: str | None = None,
    sheets_dir: Path | None = None,
    remote_app: str | None = None,
) -> str:
    """Render the full right-pane content for the current terminal state."""
    # Priority 1: interactive app running inside a remote shell (e.g. vim/htop over ssh)
    if is_remote_shell_job(job_name) and remote_app:
        remote_name = normalize_command(job_name)
        rendered = render_command_help(
            remote_app,
            sheets_dir=sheets_dir,
            source_label=f"{remote_name} · active app",
        )
        if rendered:
            return rendered

    # Priority 2: remote shell (ssh/mosh) with a command typed at the remote prompt
    if is_remote_shell_job(job_name) and typed_cmd:
        remote_name = normalize_command(job_name)
        rendered = render_command_help(
            typed_cmd,
            sheets_dir=sheets_dir,
            source_label=f"{remote_name} · typing",
        )
        if rendered:
            return rendered

    # Priority 3: inside an interactive program (or idle at a remote ssh/mosh prompt)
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

    # Priority 4: typing a command at the local ZSH prompt (e.g. "git ")
    if typed_cmd:
        rendered = render_command_help(typed_cmd, sheets_dir=sheets_dir, source_label="typing")
        if rendered:
            return rendered

    # Priority 5: directory context + general shell
    target_cwd = Path(cwd).expanduser() if cwd else Path.cwd()
    short_cwd = str(target_cwd).replace(str(Path.home()), "~", 1)
    groups = detect_directory_groups(target_cwd)
    return format_groups(groups, header=f"Dir: {short_cwd}")
