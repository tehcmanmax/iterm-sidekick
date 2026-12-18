"""Tests for directory context detection."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from iterm_sidekick.context import detect_directory_groups, format_groups


class TestContext(unittest.TestCase):
    def test_empty_dir_returns_general_shell(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            groups = detect_directory_groups(tmp)
            self.assertEqual([g.title for g in groups], ["General Shell"])

    def test_git_and_node_and_makefile_detected_before_general(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".git").mkdir()
            (root / "package.json").write_text(
                json.dumps({"scripts": {"dev": "vite", "test": "vitest"}}),
                encoding="utf-8",
            )
            (root / "Makefile").write_text("build:\n\techo hi\ntest:\n\techo ok\n", encoding="utf-8")

            groups = detect_directory_groups(root)
            titles = [g.title for g in groups]
            self.assertEqual(titles, ["Git", "Node / npm", "Makefile", "General Shell"])

            node_cmds = [c for c, _ in groups[1].commands]
            self.assertIn("npm run dev", node_cmds)
            self.assertIn("npm run test", node_cmds)

            make_cmds = [c for c, _ in groups[2].commands]
            self.assertIn("make build", make_cmds)

    def test_format_groups_contains_header_and_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            groups = detect_directory_groups(tmp)
            rendered = format_groups(groups, header="Dir: ~/demo")
            self.assertIn("Dir: ~/demo", rendered)
            self.assertIn("General Shell", rendered)
            self.assertIn("ls -la", rendered)


if __name__ == "__main__":
    unittest.main()
