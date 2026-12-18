"""Tests for installer helpers (sheets seeding, zshrc idempotency, autolaunch script)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from iterm_sidekick.installer import (
    ZSHRC_END,
    ZSHRC_START,
    install_zsh_hook,
    remove_zsh_hook,
    seed_sheets,
    write_autolaunch_script,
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

    def test_write_autolaunch_script(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "AutoLaunch" / "iterm_sidekick.py"
            py = Path("/opt/homebrew/bin/python3")
            write_autolaunch_script(py, autolaunch_path=dest)
            content = dest.read_text(encoding="utf-8")
            self.assertTrue(content.startswith("#!/opt/homebrew/bin/python3\n"))
            self.assertIn("run_daemon()", content)


if __name__ == "__main__":
    unittest.main()
