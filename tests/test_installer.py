"""Tests for installer helpers (sheets seeding, zshrc idempotency, LaunchAgent)."""

from __future__ import annotations

import plistlib
import tempfile
import unittest
from pathlib import Path

from iterm_sidekick.installer import (
    LAUNCH_AGENT_LABEL,
    ZSHRC_END,
    ZSHRC_START,
    install_zsh_hook,
    remove_zsh_hook,
    seed_sheets,
    write_daemon_script,
    write_launch_agent,
)


class TestInstaller(unittest.TestCase):
    def test_seed_sheets_preserves_user_edits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "sheets"
            seeded = seed_sheets(sheets_dir=target)
            self.assertIn("vim.txt", seeded)
            self.assertIn("git.txt", seeded)

            (target / "vim.txt").write_text("# Custom\nmy custom key\n", encoding="utf-8")
            seeded_again = seed_sheets(sheets_dir=target, overwrite=False)
            self.assertEqual(seeded_again, [])
            self.assertIn("my custom key", (target / "vim.txt").read_text(encoding="utf-8"))

    def test_zsh_hook_install_is_idempotent_and_removable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            zshrc = Path(tmp) / ".zshrc"
            hook = Path(tmp) / "sidekick.zsh"
            zshrc.write_text("export FOO=1\n", encoding="utf-8")

            install_zsh_hook(zshrc_path=zshrc, hook_dest=hook)
            install_zsh_hook(zshrc_path=zshrc, hook_dest=hook)
            text = zshrc.read_text(encoding="utf-8")
            self.assertEqual(text.count(ZSHRC_START), 1)
            self.assertEqual(text.count(ZSHRC_END), 1)
            self.assertTrue(hook.is_file())

            remove_zsh_hook(zshrc_path=zshrc, hook_dest=hook)
            cleaned = zshrc.read_text(encoding="utf-8")
            self.assertNotIn(ZSHRC_START, cleaned)
            self.assertIn("export FOO=1", cleaned)
            self.assertFalse(hook.exists())

    def test_write_daemon_script_and_launch_agent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "run_daemon.py"
            plist = root / f"{LAUNCH_AGENT_LABEL}.plist"
            py = Path("/opt/homebrew/bin/python3")

            write_daemon_script(py, script_path=script)
            content = script.read_text(encoding="utf-8")
            self.assertTrue(content.startswith("#!/opt/homebrew/bin/python3\n"))
            self.assertIn("run_daemon()", content)

            write_launch_agent(py, script, plist_path=plist)
            data = plistlib.loads(plist.read_bytes())
            self.assertEqual(data["Label"], LAUNCH_AGENT_LABEL)
            self.assertTrue(data["RunAtLoad"])
            self.assertTrue(data["KeepAlive"])
            self.assertEqual(data["ProgramArguments"], [str(py), str(script)])


if __name__ == "__main__":
    unittest.main()
