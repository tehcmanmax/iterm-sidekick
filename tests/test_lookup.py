"""Tests for cheatsheet lookup priority and rendering."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from iterm_sidekick.lookup import is_shell, normalize_command, render_context


class TestLookup(unittest.TestCase):
    def test_normalize_command(self) -> None:
        self.assertEqual(normalize_command("/usr/bin/vim -u NONE"), "vim")
        self.assertEqual(normalize_command("-zsh"), "zsh")
        self.assertEqual(normalize_command(""), "")

    def test_is_shell(self) -> None:
        self.assertTrue(is_shell("zsh"))
        self.assertTrue(is_shell("-zsh"))
        self.assertTrue(is_shell("/bin/bash"))
        self.assertFalse(is_shell("vim"))
        self.assertFalse(is_shell("python3"))

    def test_interactive_app_uses_custom_sheet_and_alias(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sheets = Path(tmp)
            (sheets / "vim.txt").write_text("# Save\n:wq  Save and quit\n", encoding="utf-8")

            out = render_context(cwd=tmp, job_name="nvim", sheets_dir=sheets)
            self.assertIn("nvim (active app)", out)
            self.assertIn(":wq", out)
            self.assertIn("Save and quit", out)

    def test_typing_command_uses_sheet_before_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sheets = Path(tmp)
            (sheets / "git.txt").write_text("# Git\ngit status  Check status\n", encoding="utf-8")

            out = render_context(cwd=tmp, job_name="zsh", typed_cmd="git", sheets_dir=sheets)
            self.assertIn("git (typing)", out)
            self.assertIn("git status", out)

    def test_tldr_fallback_used_when_no_sheet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch("iterm_sidekick.lookup._lookup_tldr", return_value="tar -xzf file.tar.gz\n"):
                out = render_context(cwd=tmp, job_name="zsh", typed_cmd="tar", sheets_dir=Path(tmp))
                self.assertIn("tar (typing · tldr)", out)
                self.assertIn("tar -xzf", out)

    def test_directory_context_when_at_shell_prompt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = render_context(cwd=tmp, job_name="zsh", typed_cmd="", sheets_dir=Path(tmp))
            self.assertIn("General Shell", out)


if __name__ == "__main__":
    unittest.main()
