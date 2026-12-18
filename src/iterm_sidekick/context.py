"""Directory context detection for project-specific and general shell commands."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


@dataclass(frozen=True)
class CommandGroup:
    title: str
    commands: tuple[tuple[str, str], ...]


GENERAL_SHELL_GROUP = CommandGroup(
    title="General Shell",
    commands=(
        ("ls -la", "List all files with sizes and permissions"),
        ("cd <dir>", "Change directory (cd - goes back)"),
        ("pwd", "Print current folder path"),
        ("mkdir -p <dir>", "Create nested directories"),
        ("cp -r <src> <dst>", "Copy files or folders"),
        ("mv <src> <dst>", "Move or rename a file"),
        ("rm -i <file>", "Remove file (prompt before delete)"),
        ("find . -name '*x*'", "Find files matching a pattern"),
        ("rg <text>", "Fast recursive text search"),
        ("open .", "Open current folder in Finder"),
    ),
)

GIT_GROUP = CommandGroup(
    title="Git",
    commands=(
        ("git status", "Show modified and staged files"),
        ("git diff", "View unstaged changes"),
        ("git add -p", "Stage changes interactively"),
        ("git commit -m 'msg'", "Commit staged changes"),
        ("git log --oneline -10", "Show last 10 commits"),
        ("git switch -c <br>", "Create and switch to a branch"),
        ("git pull --rebase", "Fetch and rebase current branch"),
        ("git push -u origin HEAD", "Push branch and set upstream"),
    ),
)

DOCKER_GROUP = CommandGroup(
    title="Docker",
    commands=(
        ("docker compose up -d", "Start services in background"),
        ("docker compose logs -f", "Stream container logs"),
        ("docker compose down", "Stop and remove containers"),
        ("docker ps", "List running containers"),
    ),
)

PYTHON_GROUP = CommandGroup(
    title="Python",
    commands=(
        ("python3 -m venv .venv", "Create virtual environment"),
        ("source .venv/bin/activate", "Activate virtual environment"),
        ("python3 -m pytest", "Run pytest test suite"),
        ("python3 -m unittest", "Run stdlib unit tests"),
    ),
)

GRADLE_GROUP = CommandGroup(
    title="Gradle",
    commands=(
        ("./gradlew test", "Run unit tests"),
        ("./gradlew build", "Compile and package project"),
        ("./gradlew tasks", "List available Gradle tasks"),
    ),
)

CARGO_GROUP = CommandGroup(
    title="Rust / Cargo",
    commands=(
        ("cargo run", "Build and run binary"),
        ("cargo test", "Run test suite"),
        ("cargo check", "Fast type and borrow check"),
        ("cargo clippy", "Run linter"),
    ),
)

GO_GROUP = CommandGroup(
    title="Go",
    commands=(
        ("go test ./...", "Run all package tests"),
        ("go run .", "Build and run main package"),
        ("go vet ./...", "Check for common bugs"),
    ),
)


def _has_git_root(path: Path) -> bool:
    for parent in (path, *path.parents):
        if (parent / ".git").exists():
            return True
    return False


def _read_package_json_scripts(pkg_file: Path) -> CommandGroup:
    commands: list[tuple[str, str]] = []
    try:
        data = json.loads(pkg_file.read_text(encoding="utf-8"))
        scripts = data.get("scripts", {})
        if isinstance(scripts, dict):
            for name in list(scripts.keys())[:6]:
                commands.append((f"npm run {name}", str(scripts[name])[:42]))
    except (OSError, ValueError):
        pass
    if not commands:
        commands = [
            ("npm install", "Install dependencies"),
            ("npm test", "Run tests"),
            ("npm run build", "Build project"),
        ]
    else:
        commands.append(("npm install", "Install dependencies"))
    return CommandGroup(title="Node / npm", commands=tuple(commands))


def _read_makefile_targets(makefile: Path) -> CommandGroup:
    targets: list[tuple[str, str]] = []
    try:
        for line in makefile.read_text(encoding="utf-8", errors="ignore").splitlines():
            if not line or line[0].isspace() or line.startswith(("#", ".")):
                continue
            if ":" in line and "=" not in line.split(":", 1)[0]:
                target = line.split(":", 1)[0].strip()
                if target and " " not in target and not target.startswith("$"):
                    targets.append((f"make {target}", "Run Makefile target"))
                    if len(targets) >= 6:
                        break
    except OSError:
        pass
    if not targets:
        targets = [("make", "Run default Makefile target")]
    return CommandGroup(title="Makefile", commands=tuple(targets))


def detect_directory_groups(cwd: str | Path) -> list[CommandGroup]:
    """Return ordered project-specific groups followed by general shell commands."""
    path = Path(cwd).expanduser()
    groups: list[CommandGroup] = []

    if path.is_dir():
        if _has_git_root(path):
            groups.append(GIT_GROUP)

        pkg_json = path / "package.json"
        if pkg_json.is_file():
            groups.append(_read_package_json_scripts(pkg_json))

        makefile = path / "Makefile"
        if makefile.is_file():
            groups.append(_read_makefile_targets(makefile))

        if (path / "pyproject.toml").is_file() or (path / "requirements.txt").is_file():
            groups.append(PYTHON_GROUP)

        if (path / "build.gradle").is_file() or (path / "build.gradle.kts").is_file():
            groups.append(GRADLE_GROUP)

        if (path / "Cargo.toml").is_file():
            groups.append(CARGO_GROUP)

        if (path / "go.mod").is_file():
            groups.append(GO_GROUP)

        if (
            (path / "Dockerfile").is_file()
            or (path / "docker-compose.yml").is_file()
            or (path / "compose.yml").is_file()
        ):
            groups.append(DOCKER_GROUP)

    groups.append(GENERAL_SHELL_GROUP)
    return groups


def format_groups(groups: Iterable[CommandGroup], header: str) -> str:
    """Format command groups with readable ANSI styling."""
    bold = "\033[1m"
    cyan = "\033[36m"
    yellow = "\033[33m"
    dim = "\033[2m"
    reset = "\033[0m"

    lines: list[str] = [f"{bold}{cyan}{header}{reset}", f"{dim}{'─' * 36}{reset}"]
    for group in groups:
        lines.append("")
        lines.append(f"{bold}{yellow}{group.title}{reset}")
        for cmd, desc in group.commands:
            lines.append(f"  {bold}{cmd}{reset}")
            lines.append(f"    {dim}{desc}{reset}")
    return "\n".join(lines) + "\n"
