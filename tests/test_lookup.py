"""Tests for cheatsheet lookup priority and rendering."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from iterm_sidekick.lookup import (
    detect_remote_app_from_screen,
    extract_help_commands,
    extract_help_options,
    extract_prompt_base_command,
    extract_typed_command_from_line,
    is_remote_shell_job,
    is_shell,
    normalize_command,
    parse_command_tokens,
    render_context,
)

OLLAMA_HELP = """\
Large language model runner

Usage:
  ollama [flags]
  ollama [command]

Available Commands:
  serve       Start Ollama
  create      Create a model
  show        Show information for a model
  run         Run a model
  stop        Stop a running model
  pull        Pull a model from a registry
  push        Push a model to a registry
  list        List models
  ps          List running models
  rm          Remove a model
  help        Help about any command

Flags:
  -h, --help  help for ollama
"""

OLLAMA_STOP_HELP = """\
Stop a running model

Usage:
  ollama stop MODEL [flags]

Flags:
  -h, --help   help for stop
"""

GH_HELP = """\
Work seamlessly with GitHub from the command line.

CORE COMMANDS
  auth:        Authenticate gh and git with GitHub
  pr:          Manage pull requests
  repo:        Manage repositories

ADDITIONAL COMMANDS
  api:         Make an authenticated GitHub API request
"""


RG_SHORT_HELP = """\
ripgrep 16.0.0

Use -h for short descriptions and --help for more details.

USAGE:
  rg [OPTIONS] PATTERN [PATH ...]

INPUT OPTIONS:
  -e, --regexp=PATTERN            A pattern to search for.
  -z, --search-zip                Search in compressed files.

SEARCH OPTIONS:
  -i, --ignore-case               Case insensitive search.
  -S, --smart-case                Smart case search.

FILTER OPTIONS:
  -g, --glob=GLOB                 Include or exclude file paths.
  -., --hidden                    Search hidden files and directories.
  --ignore-file-case-insensitive  Process ignore files case insensitively.
"""

RG_LONG_HELP = (
    "ripgrep 16.0.0\n\nUse -h for short descriptions and --help for more details.\n\n"
    "USAGE:\n    rg [OPTIONS] PATTERN [PATH ...]\n\n"
    "INPUT OPTIONS:\n"
    "    -e PATTERN, --regexp=PATTERN\n"
    "        A pattern to search for. This option can be provided multiple times,\n"
    "        where all patterns given are searched.\n\n"
    "SEARCH OPTIONS:\n"
    "    -i, --ignore-case\n"
    "        When this flag is provided, all patterns will be searched case\n"
    "        insensitively. This overrides --smart-case.\n"
)


class TestLookup(unittest.TestCase):
    def test_normalize_command(self) -> None:
        self.assertEqual(normalize_command("/usr/bin/vim -u NONE"), "vim")
        self.assertEqual(normalize_command("-zsh"), "zsh")
        self.assertEqual(normalize_command(""), "")

    def test_parse_command_tokens(self) -> None:
        self.assertEqual(parse_command_tokens("ollama"), ("ollama", None))
        self.assertEqual(parse_command_tokens("ollama stop"), ("ollama", "stop"))
        self.assertEqual(parse_command_tokens("ollama --verbose"), ("ollama", None))
        self.assertEqual(parse_command_tokens("/usr/local/bin/ollama stop model"), ("ollama", "stop"))
        self.assertEqual(parse_command_tokens(""), ("", None))

    def test_extract_help_commands_ollama_and_gh(self) -> None:
        sections = extract_help_commands(OLLAMA_HELP)
        self.assertEqual(len(sections), 1)
        title, entries = sections[0]
        self.assertEqual(title, "Available Commands")
        names = [name for name, _ in entries]
        self.assertIn("stop", names)
        self.assertIn("serve", names)
        self.assertIn("show", names)
        self.assertIn("push", names)

        gh_sections = extract_help_commands(GH_HELP)
        self.assertEqual([t for t, _ in gh_sections], ["CORE COMMANDS", "ADDITIONAL COMMANDS"])
        core_names = [name for name, _ in gh_sections[0][1]]
        self.assertEqual(core_names, ["auth", "pr", "repo"])

    def test_extract_help_commands_ignores_flag_only_help(self) -> None:
        flag_help = "Usage: tar [OPTIONS]\n\nOptions:\n  -x  extract\n  -f  archive file\n"
        self.assertEqual(extract_help_commands(flag_help), [])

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
            with (
                patch("iterm_sidekick.lookup._lookup_tldr", return_value="tar -xzf file.tar.gz\n"),
                patch("iterm_sidekick.lookup._run_help", return_value=None),
            ):
                out = render_context(cwd=tmp, job_name="zsh", typed_cmd="tar", sheets_dir=Path(tmp))
                self.assertIn("tar (typing · tldr)", out)
                self.assertIn("tar -xzf", out)

    def test_tldr_includes_help_available_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch("iterm_sidekick.lookup._lookup_tldr", return_value="ollama serve\nollama run model\n"),
                patch("iterm_sidekick.lookup._run_help", return_value=OLLAMA_HELP),
            ):
                out = render_context(cwd=tmp, job_name="zsh", typed_cmd="ollama", sheets_dir=Path(tmp))
                self.assertIn("ollama (typing · tldr + help)", out)
                self.assertIn("ollama serve", out)
                self.assertIn("Available Commands", out)
                self.assertIn("stop", out)
                self.assertIn("Stop a running model", out)
                self.assertIn("push", out)

    def test_subcommand_help_updates_for_known_subcommand(self) -> None:
        def fake_run_help(cmd: str, sub: str | None = None) -> str | None:
            if cmd == "ollama" and sub is None:
                return OLLAMA_HELP
            if cmd == "ollama" and sub == "stop":
                return OLLAMA_STOP_HELP
            return None

        def fake_tldr(cmd: str, sub: str | None = None) -> str | None:
            if cmd == "ollama" and sub is None:
                return "ollama serve\n"
            return None

        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch("iterm_sidekick.lookup._lookup_tldr", side_effect=fake_tldr),
                patch("iterm_sidekick.lookup._run_help", side_effect=fake_run_help),
            ):
                out_stop = render_context(cwd=tmp, job_name="zsh", typed_cmd="ollama stop", sheets_dir=Path(tmp))
                self.assertIn("ollama stop (typing · --help)", out_stop)
                self.assertIn("Stop a running model", out_stop)
                self.assertIn("ollama stop MODEL [flags]", out_stop)

                # Partial subcommand falls back cleanly to parent with Available Commands
                out_partial = render_context(cwd=tmp, job_name="zsh", typed_cmd="ollama st", sheets_dir=Path(tmp))
                self.assertIn("ollama (typing · tldr + help)", out_partial)
                self.assertIn("Available Commands", out_partial)
                self.assertIn("stop", out_partial)

    def test_extract_help_options_rg_short_and_long(self) -> None:
        short_sections = extract_help_options(RG_SHORT_HELP)
        self.assertEqual(
            [title for title, _ in short_sections],
            ["Input Options", "Search Options", "Filter Options"],
        )
        filter_flags = [flag for flag, _ in short_sections[2][1]]
        self.assertIn("-g, --glob=GLOB", filter_flags)
        self.assertIn("-., --hidden", filter_flags)
        self.assertIn("--ignore-file-case-insensitive", filter_flags)

        long_sections = extract_help_options(RG_LONG_HELP)
        self.assertEqual([title for title, _ in long_sections], ["Input Options", "Search Options"])
        self.assertEqual(long_sections[0][1][0][1], "A pattern to search for")

    def test_rg_prefers_short_help_and_includes_options_with_tldr(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch("iterm_sidekick.lookup._lookup_tldr", return_value="rg pattern\n"),
                patch("iterm_sidekick.lookup._run_help", return_value=RG_LONG_HELP),
                patch("iterm_sidekick.lookup._run_short_help", return_value=RG_SHORT_HELP),
            ):
                out = render_context(cwd=tmp, job_name="zsh", typed_cmd="rg", sheets_dir=Path(tmp))
                self.assertIn("rg (typing · tldr + help)", out)
                self.assertIn("rg pattern", out)
                self.assertIn("Input Options", out)
                self.assertIn("Search Options", out)
                self.assertIn("Filter Options", out)
                self.assertIn("-i, --ignore-case", out)
                self.assertIn("-., --hidden", out)

    def test_directory_context_when_at_shell_prompt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = render_context(cwd=tmp, job_name="zsh", typed_cmd="", sheets_dir=Path(tmp))
            self.assertIn("General Shell", out)

    def test_is_remote_shell_job(self) -> None:
        self.assertTrue(is_remote_shell_job("ssh"))
        self.assertTrue(is_remote_shell_job("/usr/bin/ssh"))
        self.assertTrue(is_remote_shell_job("mosh-client"))
        self.assertFalse(is_remote_shell_job("zsh"))
        self.assertFalse(is_remote_shell_job("vim"))

    def test_extract_typed_command_from_line(self) -> None:
        self.assertEqual(extract_typed_command_from_line("user@ai-dev:~$ ls "), "ls")
        self.assertEqual(extract_typed_command_from_line("user@ai-dev:~$ ls rg "), "ls rg")
        self.assertEqual(extract_typed_command_from_line("user@ai-dev:~/repo (main)$ git diff "), "git diff")
        self.assertEqual(extract_typed_command_from_line("root@server:/var/log# tail -f "), "tail")
        self.assertEqual(extract_typed_command_from_line("[user@host ~]$ docker compose "), "docker compose")
        self.assertEqual(extract_typed_command_from_line("(.venv) user@ai-dev:~/app$ sudo docker ps "), "docker ps")
        self.assertEqual(extract_typed_command_from_line("user@host ~> rg foo "), "rg foo")
        self.assertEqual(extract_typed_command_from_line("❯ git status "), "git status")
        self.assertEqual(extract_typed_command_from_line("> rg "), "rg")
        self.assertEqual(extract_typed_command_from_line("user@ai-dev:~$ echo $HOME "), "echo")

        # No trailing space yet, empty prompt, or non-prompt lines should return ""
        self.assertEqual(extract_typed_command_from_line("user@ai-dev:~$ ls"), "")
        self.assertEqual(extract_typed_command_from_line("user@ai-dev:~$ "), "")
        self.assertEqual(extract_typed_command_from_line("# comment in vim "), "")
        self.assertEqual(extract_typed_command_from_line("Total: 100% done "), "")
        self.assertEqual(extract_typed_command_from_line("    $ indented line "), "")

    def test_ssh_shows_typed_command_help_and_falls_back_to_ssh_sheet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sheets = Path(tmp)
            (sheets / "ssh.txt").write_text("# SSH\n~.  Force-close\n", encoding="utf-8")
            (sheets / "git.txt").write_text("# Git\ngit status  Check status\n", encoding="utf-8")

            # Typing a command inside SSH refreshes to that command's help
            out_typing = render_context(cwd=tmp, job_name="ssh", typed_cmd="git", sheets_dir=sheets)
            self.assertIn("git (ssh · typing)", out_typing)
            self.assertIn("git status", out_typing)

            # Empty typed command inside SSH shows the SSH cheatsheet
            out_idle = render_context(cwd=tmp, job_name="ssh", typed_cmd="", sheets_dir=sheets)
            self.assertIn("ssh (active app)", out_idle)
            self.assertIn("Force-close", out_idle)

            # Active full-screen app inside SSH shows that app's cheatsheet
            (sheets / "vim.txt").write_text("# Vim\n:wq  Save and quit\n", encoding="utf-8")
            out_vim = render_context(
                cwd=tmp, job_name="ssh", typed_cmd="", remote_app="vim", sheets_dir=sheets
            )
            self.assertIn("vim (ssh · active app)", out_vim)
            self.assertIn("Save and quit", out_vim)

    def test_detect_remote_app_from_screen(self) -> None:
        # vim empty buffer / mode / ruler
        self.assertEqual(
            detect_remote_app_from_screen(
                ["hello", "~", "~", "~", "-- INSERT --                                      1,5           All"],
                "hello",
            ),
            "vim",
        )
        # htop header + footer
        self.assertEqual(
            detect_remote_app_from_screen(
                [
                    "  1  [|||       12.0%]   Tasks: 42, 120 thr; 1 running",
                    "  Mem[|||||     2.1G/16G]   Load average: 0.40 0.35 0.30",
                    "  Swp[          0K/0K]      Uptime: 10 days",
                    "F1Help  F2Setup F3Search F10Quit",
                ],
                "",
            ),
            "htop",
        )
        # top
        self.assertEqual(
            detect_remote_app_from_screen(
                ["top - 00:25:17 up 3 days,  1 user,  load average: 0.15, 0.10, 0.05", "Tasks: 200 total"],
                "",
            ),
            "top",
        )
        # man
        self.assertEqual(
            detect_remote_app_from_screen(
                ["LS(1)  User Commands", "Manual page ls(1) line 1 (press h for help or q to quit)"],
                "Manual page ls(1) line 1 (press h for help or q to quit)",
            ),
            "man",
        )
        # less
        self.assertEqual(
            detect_remote_app_from_screen(["line 1", "line 2", "(END)"], "(END)"),
            "less",
        )
        # python3 REPL
        self.assertEqual(
            detect_remote_app_from_screen(["Python 3.12.3", ">>> "], ">>> "),
            "python3",
        )
        # nano
        self.assertEqual(
            detect_remote_app_from_screen(
                ["  GNU nano 7.2                 test.txt", "hello", "^G Help  ^O Write Out  ^X Exit"],
                "hello",
            ),
            "nano",
        )
        # lazygit
        self.assertEqual(
            detect_remote_app_from_screen(
                [
                    "╭─[1]-Status──────╮",
                    "╭─[2]-Files───────╮",
                    "╭─[3]-Branches────╮",
                    "q: quit  ?: menu",
                ],
                "",
            ),
            "lazygit",
        )
        # tmux status bar (standard and truncated long session name)
        self.assertEqual(
            detect_remote_app_from_screen(
                [
                    "user@ai-dev:~$ ",
                    '[0] 0:bash*                                             "ai-dev" 00:45 22-Dec-26',
                ],
                "user@ai-dev:~$ ",
            ),
            "tmux",
        )
        self.assertEqual(
            detect_remote_app_from_screen(
                [
                    "user@ai-dev:~$ ",
                    '[sidekick-0:bash*                                       "ai-dev" 00:47 22-Dec-26',
                ],
                "user@ai-dev:~$ ",
            ),
            "tmux",
        )
        # vim running inside tmux still detects vim
        self.assertEqual(
            detect_remote_app_from_screen(
                [
                    "hello",
                    "~",
                    "~",
                    "~",
                    "-- INSERT --   1,5  All",
                    '[0] 0:vim*                                              "ai-dev" 00:45 22-Dec-26',
                ],
                "hello",
            ),
            "vim",
        )
        # Regular bash prompt is not detected as an interactive app
        self.assertEqual(
            detect_remote_app_from_screen(["user@ai-dev:~$ ls", "file.txt", "user@ai-dev:~$ "], "user@ai-dev:~$ "),
            "",
        )

    def test_extract_prompt_base_command(self) -> None:
        self.assertEqual(extract_prompt_base_command("user@ai-dev:~$ htop"), "htop")
        self.assertEqual(extract_prompt_base_command("user@ai-dev:~$ sudo vim /etc/hosts"), "vim")
        self.assertEqual(extract_prompt_base_command("user@ai-dev:~$ "), "")


if __name__ == "__main__":
    unittest.main()
