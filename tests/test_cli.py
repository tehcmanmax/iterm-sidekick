"""Tests for CLI entry point."""

from __future__ import annotations

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from iterm_sidekick.cli import main


class TestCLI(unittest.TestCase):
    def test_render_command_outputs_directory_help(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main(["render", "--cwd", tmp, "--sheets-dir", tmp])
            self.assertEqual(rc, 0)
            self.assertIn("General Shell", buf.getvalue())

    def test_render_command_for_interactive_job(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "htop.txt").write_text("# Sort\nM  Sort by memory\n", encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main(["render", "--cwd", tmp, "--job", "htop", "--sheets-dir", tmp])
            self.assertEqual(rc, 0)
            self.assertIn("Sort by memory", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
