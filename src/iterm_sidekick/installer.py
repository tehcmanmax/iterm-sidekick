"""Installer, uninstaller, and status checker for iterm-sidekick."""

from __future__ import annotations

import importlib.resources
import shutil
import subprocess
import sys
from pathlib import Path

from .lookup import DEFAULT_SHEETS_DIR

CONFIG_DIR = Path.home() / ".config" / "iterm-sidekick"
VENV_DIR = CONFIG_DIR / "venv"
ZSH_HOOK_FILE = CONFIG_DIR / "sidekick.zsh"
AUTOLAUNCH_DIR = (
    Path.home() / "Library" / "Application Support" / "iTerm2" / "Scripts" / "AutoLaunch"
)
AUTOLAUNCH_BUNDLE = AUTOLAUNCH_DIR / "iterm_sidekick"
AUTOLAUNCH_SCRIPT = AUTOLAUNCH_BUNDLE / "iterm_sidekick" / "iterm_sidekick.py"
LEGACY_AUTOLAUNCH_SCRIPT = AUTOLAUNCH_DIR / "iterm_sidekick.py"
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

    # Check if iterm2 is already importable inside the venv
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


def write_autolaunch_script(
    python_bin: Path,
    autolaunch_path: Path | None = None,
    extra_sys_path: Path | None = None,
) -> Path:
    """Write a Full-Environment iTerm2 AutoLaunch bundle so iTerm2 starts it automatically."""
    if autolaunch_path is not None:
        dest = autolaunch_path
        dest.parent.mkdir(parents=True, exist_ok=True)
    else:
        # Remove legacy single-file script if present
        LEGACY_AUTOLAUNCH_SCRIPT.unlink(missing_ok=True)
        bundle_root = AUTOLAUNCH_BUNDLE
        dest = AUTOLAUNCH_SCRIPT
        dest.parent.mkdir(parents=True, exist_ok=True)

        # Link our isolated venv into iTerm2's expected Full-Environment layout:
        # <bundle>/iterm2env/versions/<major.minor.micro>/bin/python3
        py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        versions_dir = bundle_root / "iterm2env" / "versions"
        versions_dir.mkdir(parents=True, exist_ok=True)
        ver_link = versions_dir / py_ver
        venv_root = python_bin.parent.parent
        if ver_link.is_symlink() or ver_link.exists():
            if ver_link.is_symlink():
                ver_link.unlink()
            else:
                shutil.rmtree(ver_link)
        ver_link.symlink_to(venv_root)

        setup_cfg = bundle_root / "setup.cfg"
        setup_cfg.write_text(
            "[metadata]\n"
            "name = iterm_sidekick\n"
            "version = 0.1.1\n\n"
            "[options]\n"
            "scripts = iterm_sidekick/iterm_sidekick.py\n"
            "install_requires = iterm2\n"
            "python_requires = >=3.10\n\n"
            "[iterm2]\n"
            "environment = >=78\n",
            encoding="utf-8",
        )

    pkg_parent = extra_sys_path or _package_root().parent
    script = (
        f"#!{python_bin}\n"
        '"""AutoLaunch entry point for iterm-sidekick."""\n\n'
        "import sys\n\n"
        f"sys.path.insert(0, {str(pkg_parent)!r})\n\n"
        "from iterm_sidekick.daemon import run_daemon\n\n"
        'if __name__ == "__main__":\n'
        "    run_daemon()\n"
    )
    dest.write_text(script, encoding="utf-8")
    dest.chmod(0o755)
    return dest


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
    """Run full installation: sheets, ZSH hook, iTerm2 API, venv, AutoLaunch script."""
    seeded = seed_sheets()
    hook_path = install_zsh_hook()
    api_ok = enable_iterm2_api()
    py_bin = Path(sys.executable) if skip_venv else ensure_iterm2_venv()
    script_path = write_autolaunch_script(py_bin)
    return {
        "sheets_dir": str(DEFAULT_SHEETS_DIR),
        "sheets_seeded": str(len(seeded)),
        "zsh_hook": str(hook_path),
        "autolaunch": str(script_path),
        "python": str(py_bin),
        "api_enabled": "yes" if api_ok else "no",
    }


def uninstall_all() -> None:
    """Remove AutoLaunch bundle and ZSH hook (keeps user sheets intact)."""
    LEGACY_AUTOLAUNCH_SCRIPT.unlink(missing_ok=True)
    if AUTOLAUNCH_BUNDLE.exists():
        shutil.rmtree(AUTOLAUNCH_BUNDLE)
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

    sheet_count = (
        len(list(DEFAULT_SHEETS_DIR.glob("*.txt"))) + len(list(DEFAULT_SHEETS_DIR.glob("*.md")))
        if DEFAULT_SHEETS_DIR.is_dir()
        else 0
    )
    return {
        "iterm2_api": api_val,
        "autolaunch_script": "installed" if AUTOLAUNCH_SCRIPT.is_file() else "missing",
        "zsh_hook": "installed" if ZSH_HOOK_FILE.is_file() else "missing",
        "tldr": shutil.which("tldr") or "missing (install with: brew install tealdeer)",
        "sheets_dir": f"{DEFAULT_SHEETS_DIR} ({sheet_count} sheets)",
    }
