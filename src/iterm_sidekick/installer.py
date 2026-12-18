"""Installer, uninstaller, and status checker for iterm-sidekick."""

from __future__ import annotations

import importlib.resources
import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

from .lookup import DEFAULT_SHEETS_DIR

CONFIG_DIR = Path.home() / ".config" / "iterm-sidekick"
VENV_DIR = CONFIG_DIR / "venv"
ZSH_HOOK_FILE = CONFIG_DIR / "sidekick.zsh"
DAEMON_SCRIPT = CONFIG_DIR / "run_daemon.py"
LOG_DIR = Path.home() / "Library" / "Logs" / "iterm-sidekick"

LAUNCH_AGENT_LABEL = "com.tehcmanmax.iterm-sidekick"
LAUNCH_AGENTS_DIR = Path.home() / "Library" / "LaunchAgents"
LAUNCH_AGENT_PLIST = LAUNCH_AGENTS_DIR / f"{LAUNCH_AGENT_LABEL}.plist"

LEGACY_AUTOLAUNCH_DIR = (
    Path.home() / "Library" / "Application Support" / "iTerm2" / "Scripts" / "AutoLaunch"
)
LEGACY_AUTOLAUNCH_BUNDLE = LEGACY_AUTOLAUNCH_DIR / "iterm_sidekick"
LEGACY_AUTOLAUNCH_SCRIPT = LEGACY_AUTOLAUNCH_DIR / "iterm_sidekick.py"

ZSHRC_PATH = Path.home() / ".zshrc"
ZSHRC_START = "# >>> iterm-sidekick >>>"
ZSHRC_END = "# <<< iterm-sidekick <<<"


def _package_root() -> Path:
    return Path(__file__).resolve().parent


def seed_sheets(sheets_dir: Path | None = None, overwrite: bool = False) -> list[str]:
    """Copy starter cheatsheets into sheets_dir without overwriting user edits."""
    target = sheets_dir or DEFAULT_SHEETS_DIR
    target.mkdir(parents=True, exist_ok=True)
    seeded: list[str] = []
    sheets_pkg = importlib.resources.files("iterm_sidekick").joinpath("sheets")
    for entry in sheets_pkg.iterdir():
        if not entry.name.endswith((".txt", ".md")):
            continue
        dest = target / entry.name
        if dest.exists() and not overwrite:
            continue
        dest.write_text(entry.read_text(encoding="utf-8"), encoding="utf-8")
        seeded.append(entry.name)
    return sorted(seeded)


def install_zsh_hook(
    zshrc_path: Path | None = None,
    hook_dest: Path | None = None,
) -> Path:
    """Write sidekick.zsh and add an idempotent source block to ~/.zshrc."""
    dest = hook_dest or ZSH_HOOK_FILE
    dest.parent.mkdir(parents=True, exist_ok=True)
    src = importlib.resources.files("iterm_sidekick").joinpath("zsh", "sidekick.zsh")
    dest.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")

    zshrc = zshrc_path or ZSHRC_PATH
    block = (
        f"{ZSHRC_START}\n"
        f'[[ -f "{dest}" ]] && source "{dest}"\n'
        f"{ZSHRC_END}\n"
    )
    existing = zshrc.read_text(encoding="utf-8") if zshrc.exists() else ""
    if ZSHRC_START in existing and ZSHRC_END in existing:
        before, rest = existing.split(ZSHRC_START, 1)
        _, after = rest.split(ZSHRC_END, 1)
        updated = before.rstrip("\n") + "\n\n" + block + after.lstrip("\n")
    else:
        sep = "\n" if existing and not existing.endswith("\n") else ""
        updated = existing + sep + ("\n" if existing else "") + block
    zshrc.write_text(updated, encoding="utf-8")
    return dest


def remove_zsh_hook(zshrc_path: Path | None = None, hook_dest: Path | None = None) -> None:
    """Remove the sidekick block from ~/.zshrc and delete sidekick.zsh."""
    zshrc = zshrc_path or ZSHRC_PATH
    if zshrc.exists():
        text = zshrc.read_text(encoding="utf-8")
        if ZSHRC_START in text and ZSHRC_END in text:
            before, rest = text.split(ZSHRC_START, 1)
            _, after = rest.split(ZSHRC_END, 1)
            cleaned = before.rstrip("\n") + "\n" + after.lstrip("\n")
            zshrc.write_text(cleaned, encoding="utf-8")
    dest = hook_dest or ZSH_HOOK_FILE
    dest.unlink(missing_ok=True)


def ensure_iterm2_venv(venv_dir: Path | None = None) -> Path:
    """Create a dedicated venv with the iterm2 Python API package installed."""
    target = venv_dir or VENV_DIR
    venv_py = target / "bin" / "python3"
    if not venv_py.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([sys.executable, "-m", "venv", str(target)], check=True)

    probe = subprocess.run(
        [str(venv_py), "-c", "import iterm2"],
        capture_output=True,
        check=False,
    )
    if probe.returncode != 0:
        subprocess.run(
            [str(venv_py), "-m", "pip", "install", "--quiet", "--upgrade", "iterm2"],
            check=True,
        )
    return venv_py


def write_daemon_script(
    python_bin: Path,
    script_path: Path | None = None,
    extra_sys_path: Path | None = None,
) -> Path:
    """Write the standalone daemon runner script."""
    dest = script_path or DAEMON_SCRIPT
    dest.parent.mkdir(parents=True, exist_ok=True)
    pkg_parent = extra_sys_path or _package_root().parent
    script = (
        f"#!{python_bin}\n"
        '"""Background daemon entry point for iterm-sidekick."""\n\n'
        "import sys\n\n"
        f"sys.path.insert(0, {str(pkg_parent)!r})\n\n"
        "from iterm_sidekick.daemon import run_daemon\n\n"
        'if __name__ == "__main__":\n'
        "    run_daemon()\n"
    )
    dest.write_text(script, encoding="utf-8")
    dest.chmod(0o755)
    return dest


def write_launch_agent(
    python_bin: Path,
    daemon_script: Path,
    plist_path: Path | None = None,
) -> Path:
    """Write the macOS LaunchAgent plist so iterm-sidekick starts automatically."""
    dest = plist_path or LAUNCH_AGENT_PLIST
    dest.parent.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    plist_data = {
        "Label": LAUNCH_AGENT_LABEL,
        "ProgramArguments": [str(python_bin), str(daemon_script)],
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 2,
        "StandardOutPath": str(LOG_DIR / "stdout.log"),
        "StandardErrorPath": str(LOG_DIR / "stderr.log"),
        "EnvironmentVariables": {
            "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin",
        },
    }
    dest.write_bytes(plistlib.dumps(plist_data))
    return dest


def _launchctl_domain() -> str:
    return f"gui/{os.getuid()}"


def reload_launch_agent(plist_path: Path | None = None) -> bool:
    """Load (or reload) the LaunchAgent via launchctl so it runs immediately."""
    launchctl = shutil.which("launchctl")
    if not launchctl:
        return False
    plist = plist_path or LAUNCH_AGENT_PLIST
    domain = _launchctl_domain()
    subprocess.run(
        [launchctl, "bootout", f"{domain}/{LAUNCH_AGENT_LABEL}"],
        capture_output=True,
        check=False,
    )
    res = subprocess.run(
        [launchctl, "bootstrap", domain, str(plist)],
        capture_output=True,
        check=False,
    )
    return res.returncode == 0


def unload_launch_agent() -> None:
    """Stop and unload the LaunchAgent if running."""
    launchctl = shutil.which("launchctl")
    if not launchctl:
        return
    subprocess.run(
        [launchctl, "bootout", f"{_launchctl_domain()}/{LAUNCH_AGENT_LABEL}"],
        capture_output=True,
        check=False,
    )


def _cleanup_legacy_autolaunch() -> None:
    """Remove older Scripts/AutoLaunch artifacts so iTerm2 never prompts for iterm2env."""
    LEGACY_AUTOLAUNCH_SCRIPT.unlink(missing_ok=True)
    if LEGACY_AUTOLAUNCH_BUNDLE.exists():
        shutil.rmtree(LEGACY_AUTOLAUNCH_BUNDLE)


def enable_iterm2_api() -> bool:
    """Enable iTerm2's Python API server via macOS defaults."""
    defaults = shutil.which("defaults")
    if not defaults:
        return False
    res = subprocess.run(
        [defaults, "write", "com.googlecode.iterm2", "EnableAPIServer", "-bool", "true"],
        capture_output=True,
        check=False,
    )
    return res.returncode == 0


def install_all(skip_venv: bool = False) -> dict[str, str]:
    """Run full installation: sheets, ZSH hook, iTerm2 API, venv, LaunchAgent."""
    _cleanup_legacy_autolaunch()
    seeded = seed_sheets()
    hook_path = install_zsh_hook()
    api_ok = enable_iterm2_api()
    py_bin = Path(sys.executable) if skip_venv else ensure_iterm2_venv()
    script_path = write_daemon_script(py_bin)
    plist_path = write_launch_agent(py_bin, script_path)
    agent_ok = reload_launch_agent(plist_path)
    return {
        "sheets_dir": str(DEFAULT_SHEETS_DIR),
        "sheets_seeded": str(len(seeded)),
        "zsh_hook": str(hook_path),
        "launch_agent": str(plist_path),
        "daemon_running": "yes" if agent_ok else "no",
        "python": str(py_bin),
        "api_enabled": "yes" if api_ok else "no",
    }


def uninstall_all() -> None:
    """Stop and remove LaunchAgent, daemon script, and ZSH hook (keeps user sheets)."""
    unload_launch_agent()
    LAUNCH_AGENT_PLIST.unlink(missing_ok=True)
    DAEMON_SCRIPT.unlink(missing_ok=True)
    _cleanup_legacy_autolaunch()
    remove_zsh_hook()


def get_status() -> dict[str, str]:
    """Return current installation health for diagnostics."""
    api_val = "unknown"
    defaults = shutil.which("defaults")
    if defaults:
        res = subprocess.run(
            [defaults, "read", "com.googlecode.iterm2", "EnableAPIServer"],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0:
            api_val = "enabled" if res.stdout.strip() == "1" else "disabled"

    agent_state = "missing"
    if LAUNCH_AGENT_PLIST.is_file():
        launchctl = shutil.which("launchctl")
        if launchctl:
            res = subprocess.run(
                [launchctl, "print", f"{_launchctl_domain()}/{LAUNCH_AGENT_LABEL}"],
                capture_output=True,
                text=True,
                check=False,
            )
            agent_state = "running" if res.returncode == 0 else "installed (not loaded)"
        else:
            agent_state = "installed"

    sheet_count = (
        len(list(DEFAULT_SHEETS_DIR.glob("*.txt"))) + len(list(DEFAULT_SHEETS_DIR.glob("*.md")))
        if DEFAULT_SHEETS_DIR.is_dir()
        else 0
    )
    return {
        "iterm2_api": api_val,
        "launch_agent": agent_state,
        "zsh_hook": "installed" if ZSH_HOOK_FILE.is_file() else "missing",
        "tldr": shutil.which("tldr") or "missing (install with: brew install tealdeer)",
        "sheets_dir": f"{DEFAULT_SHEETS_DIR} ({sheet_count} sheets)",
    }
