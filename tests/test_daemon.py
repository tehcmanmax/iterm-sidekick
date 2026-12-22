"""Tests for daemon screen-reading helpers used during SSH sessions."""

from __future__ import annotations

import unittest
from dataclasses import dataclass

from iterm_sidekick.daemon import _extract_command_from_screen, _inspect_remote_screen


@dataclass
class _FakePoint:
    x: int
    y: int


@dataclass
class _FakeLine:
    string: str
    hard_eol: bool = True


class _FakeScreen:
    def __init__(
        self,
        lines: list[_FakeLine],
        cursor_x: int,
        cursor_y: int,
        lines_above: int = 0,
    ) -> None:
        self._lines = lines
        self.number_of_lines = len(lines)
        self.cursor_coord = _FakePoint(cursor_x, cursor_y)
        self.number_of_lines_above_screen = lines_above

    def line(self, index: int) -> _FakeLine:
        return self._lines[index]


class TestDaemonScreenExtraction(unittest.TestCase):
    def test_pads_trailing_space_using_cursor_x(self) -> None:
        # iTerm2 strips trailing spaces from line.string; cursor_x after "ls " is 18
        line = "user@ai-dev:~$ ls"
        screen = _FakeScreen([_FakeLine(line)], cursor_x=len(line) + 1, cursor_y=0)
        self.assertEqual(_extract_command_from_screen(screen), "ls")

        # Without trailing space, cursor_x == len(line) -> no trigger yet
        screen_no_space = _FakeScreen([_FakeLine(line)], cursor_x=len(line), cursor_y=0)
        self.assertEqual(_extract_command_from_screen(screen_no_space), "")

    def test_handles_scrollback_offset_in_cursor_y(self) -> None:
        lines = [
            _FakeLine("user@ai-dev:~$ pwd"),
            _FakeLine("/home/user"),
            _FakeLine("user@ai-dev:~$ rg --files"),
        ]
        # Screen-relative cursor_y (standard iTerm2 ScreenContents) with scrollback above screen
        screen_rel = _FakeScreen(lines, cursor_x=len(lines[2].string) + 1, cursor_y=2, lines_above=1)
        self.assertEqual(_extract_command_from_screen(screen_rel), "rg")

        # Absolute cursor_y = lines_above (120) + row_idx (2)
        screen_abs = _FakeScreen(lines, cursor_x=len(lines[2].string) + 1, cursor_y=122, lines_above=120)
        self.assertEqual(_extract_command_from_screen(screen_abs), "rg")

    def test_detects_python_repl_after_scrollback(self) -> None:
        lines = [
            _FakeLine("user@ai-dev:~$ python3"),
            _FakeLine("Python 3.12.3 (main) on linux"),
            _FakeLine('Type "help", "copyright", "credits" or "license" for more information.'),
            _FakeLine(">>>"),
        ]
        screen = _FakeScreen(lines, cursor_x=4, cursor_y=3, lines_above=2)
        cmd, app, _ = _inspect_remote_screen(screen, "")
        self.assertEqual((cmd, app), ("", "python3"))

    def test_falls_back_to_last_nonempty_line_when_cursor_y_exceeds_buffer(self) -> None:
        lines = [
            _FakeLine("user@ai-dev:~$ exit()"),
            _FakeLine("user@ai-dev:~$ git status"),
            _FakeLine(""),
            _FakeLine(""),
        ]
        # Simulates iTerm2 reporting cursor_y > number_of_lines with lines_above=0 after alt-screen exit
        screen = _FakeScreen(lines, cursor_x=26, cursor_y=158, lines_above=0)
        self.assertEqual(_extract_command_from_screen(screen), "git status")

    def test_tmux_shows_sheet_when_idle_and_command_help_when_typing(self) -> None:
        status = '[0] 0:bash*                                             "ai-dev" 00:45 22-Dec-26'
        s_idle = _FakeScreen([_FakeLine("user@ai-dev:~$"), _FakeLine(status)], cursor_x=15, cursor_y=0)
        cmd, app, _ = _inspect_remote_screen(s_idle, "")
        self.assertEqual((cmd, app), ("", "tmux"))

        s_typing = _FakeScreen([_FakeLine("user@ai-dev:~$ rg"), _FakeLine(status)], cursor_x=18, cursor_y=0)
        cmd, app, _ = _inspect_remote_screen(s_typing, "")
        self.assertEqual((cmd, app), ("rg", ""))

    def test_joins_soft_wrapped_prompt_lines(self) -> None:
        lines = [
            _FakeLine("user@ai-dev:~/very/long/path$ git", hard_eol=False),
            _FakeLine(" status", hard_eol=True),
        ]
        screen = _FakeScreen(lines, cursor_x=len(lines[1].string) + 1, cursor_y=1)
        self.assertEqual(_extract_command_from_screen(screen), "git status")

    def test_inspect_remote_screen_tracks_vim_htop_and_return_to_prompt(self) -> None:
        # 1. User types "htop" at prompt (no trailing space yet)
        s_prompt = _FakeScreen([_FakeLine("user@ai-dev:~$ htop")], cursor_x=19, cursor_y=0)
        cmd, app, last = _inspect_remote_screen(s_prompt, "")
        self.assertEqual((cmd, app, last), ("", "", "htop"))

        # 2. htop renders full-screen
        s_htop = _FakeScreen(
            [
                _FakeLine("  Mem[||||  1G/8G] Tasks: 20"),
                _FakeLine("  Swp[      0K/0K] Load average: 0.1 0.1 0.1"),
                _FakeLine("F1Help F2Setup F10Quit"),
            ],
            cursor_x=0,
            cursor_y=0,
        )
        cmd, app, last = _inspect_remote_screen(s_htop, last)
        self.assertEqual((cmd, app), ("", "htop"))

        # 3. User exits htop and returns to bash prompt
        s_back = _FakeScreen([_FakeLine("user@ai-dev:~$")], cursor_x=15, cursor_y=0)
        cmd, app, last = _inspect_remote_screen(s_back, last)
        self.assertEqual((cmd, app, last), ("", "", ""))

        # 4. Inside vim editing a line starting with "> " still detects vim (not shell prompt)
        s_vim = _FakeScreen(
            [
                _FakeLine("> markdown quote"),
                _FakeLine("~"),
                _FakeLine("~"),
                _FakeLine("~"),
                _FakeLine("-- INSERT --   1,16  All"),
            ],
            cursor_x=16,
            cursor_y=0,
        )
        cmd, app, _ = _inspect_remote_screen(s_vim, "")
        self.assertEqual((cmd, app), ("", "vim"))


if __name__ == "__main__":
    unittest.main()
